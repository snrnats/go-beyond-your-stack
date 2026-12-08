"""Transaction scripts for skill checks: each takes the user lock first (architecture
decision 3).
"""

import logging
from collections import defaultdict
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from fractions import Fraction
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from go_beyond_your_stack.goals.commands import complete_increment_by_check
from go_beyond_your_stack.goals.queries import increment_in_path
from go_beyond_your_stack.problems import ProblemError, validation_failed
from go_beyond_your_stack.skill_checks.answers import Answer, answer_problems
from go_beyond_your_stack.skill_checks.grader import Grader, GraderUnavailableError
from go_beyond_your_stack.skill_checks.grading import (
    CriterionResult,
    ExplainBackGrading,
    Scoring,
    check_score,
    explain_back_score,
    multiple_choice_score,
    none_met,
    too_short_to_grade,
    verdict,
)
from go_beyond_your_stack.skill_checks.models import (
    QuestionRow,
    SkillCheckQuestionRow,
    SkillCheckRow,
)
from go_beyond_your_stack.skill_checks.queries import read_skill_check
from go_beyond_your_stack.skill_checks.questions import (
    CheckLength,
    MultipleChoice,
    NoQuestionsError,
    QuestionKind,
    Rubric,
    select_questions,
)
from go_beyond_your_stack.skill_checks.schemas import SkillCheckView
from go_beyond_your_stack.skill_checks.skill_check import (
    SkillCheckClosedError,
    SkillCheckStatus,
    abandon,
    after_grading,
    awaits_grading,
    submit,
)
from go_beyond_your_stack.skill_graph.graph import SkillGraph
from go_beyond_your_stack.skills.commands import record_verification
from go_beyond_your_stack.users.commands import lock_existing_user, lock_user

logger = logging.getLogger(__name__)

# Queues the grading job of a Skill Check on the session's connection, so the job commits or
# rolls back with the session's transaction (`tasks.queue_grading`).
type QueueGrading = Callable[[AsyncSession, UUID], Awaitable[None]]
# One question a Skill Check served: its row in the check log, and the bank question.
type _Served = tuple[SkillCheckQuestionRow, QuestionRow]


@dataclass(frozen=True)
class _Ungraded:
    """An explain-back question of a submitted Skill Check that has no result yet, with the
    user's answer: empty when they left the question unanswered.
    """

    question_id: UUID
    prompt: str
    rubric: Rubric
    answer: str


async def start_skill_check(
    session: AsyncSession,
    graph: SkillGraph,
    check_length: CheckLength,
    user_id: str,
    skill_id: int,
    level: int,
    now: datetime,
) -> SkillCheckView:
    """Start a Skill Check for the increment `(skill_id, level)` with questions from the
    Question Bank (V5, V6), and abandon the one the user has open for that increment (V8).

    Raises `422 validation-failed` for a skill that isn't in the Skill Graph, `409 not-in-path`
    for an increment with no step in the user's current path that isn't obsolete (V5), and
    `409 no-questions` when the bank is short of questions for it (V6). Nothing is saved then,
    and the open Skill Check stays open.
    """
    if graph.skill(skill_id) is None:
        raise validation_failed([{"detail": f"Unknown skill id {skill_id}", "pointer": "/skill"}])
    async with session.begin():
        await lock_user(session, user_id)
        if not await increment_in_path(session, user_id, skill_id, level):
            detail = f"Increment ({skill_id}, {level}) is not in the user's current path"
            raise ProblemError(code="not-in-path", detail=detail)
        try:
            selected = select_questions(
                await _bank(session, skill_id, level),
                await _last_served(session, user_id, skill_id, level),
                check_length,
            )
        except NoQuestionsError as error:
            raise ProblemError(code=error.code, detail=error.detail) from error
        await _abandon_open_check(session, user_id, skill_id, level)
        check = SkillCheckRow(
            id=uuid4(),
            user_id=user_id,
            skill_id=skill_id,
            level=level,
            status="in_progress",
            started_at=now,
        )
        session.add(check)
        # Saved before its log: the unit of work doesn't order the two tables by itself.
        await session.flush()
        session.add_all(
            SkillCheckQuestionRow(
                check_id=check.id,
                position=position,
                question_id=question.id,
                repeat=question.repeat,
            )
            for position, question in enumerate(selected)
        )
        return await read_skill_check(session, user_id, check.id)


async def submit_skill_check(
    session: AsyncSession,
    queue_grading: QueueGrading,
    user_id: str,
    check_id: UUID,
    answers: Sequence[Answer],
) -> SkillCheckView:
    """Take the user's answers to an `in_progress` Skill Check: save them, score the MC ones
    (V9), and start grading (V15).

    The check becomes `grading`, and `queue_grading` queues its grading job in the same
    transaction, so a saved submit is never left without one (AV10). Nothing here calls the
    LLM or decides the verdict: `grade_skill_check` does, in the job. A question without an
    answer is left unanswered (V12).

    Raises `404 not-found` for an id that isn't one of the user's Skill Checks, `409
    skill-check-closed` for one that isn't `in_progress`, and `422 validation-failed` for
    answers the check can't take (`answer_problems`). Nothing is saved or queued then.
    """
    async with session.begin():
        await lock_user(session, user_id)
        check = await session.scalar(
            select(SkillCheckRow).where(
                SkillCheckRow.user_id == user_id, SkillCheckRow.id == check_id
            )
        )
        if check is None:
            raise ProblemError(code="not-found", detail=f"Skill check {check_id} not found")
        try:
            check.status = submit(check.status)
        except SkillCheckClosedError as error:
            raise ProblemError(code=error.code, detail=error.detail) from error
        served = await _served(session, check_id)
        kinds = {question.id: question.kind for _, question in served}
        if problems := answer_problems(answers, kinds):
            raise validation_failed(problems)
        by_question = {answer.question: answer for answer in answers}
        for log, question in served:
            answer = by_question.get(question.id)
            if question.kind == "mc":
                log.chosen_option = answer.option if answer else None
                multiple_choice = MultipleChoice.model_validate(question.content)
                log.score = float(multiple_choice_score(multiple_choice, log.chosen_option))
            else:
                log.answer_text = answer.text if answer else None
        await queue_grading(session, check_id)
        return await read_skill_check(session, user_id, check_id)


async def grade_skill_check(
    sessions: async_sessionmaker[AsyncSession],
    graph: SkillGraph,
    grader: Grader,
    scoring: Scoring,
    check_id: UUID,
    clock: Callable[[], datetime],
) -> SkillCheckStatus | None:
    """The grading job of one submitted Skill Check (V10-V17, V20): grade the explain-back
    answers that have no result yet, and finish the check once every question has one.

    The grader is asked outside any transaction. An answer too short to grade never reaches it
    (V12), and after it gave no response it isn't asked again in this run (V18). What was
    graded is then saved in one transaction, under the user lock, at the time `clock` gives
    then:

    - With a result for every question the check is `graded`, with its score and verdict (V13,
      V14). A pass records the Verification and marks the increment's `todo` steps done, which
      can raise the Skill Entry and recalculate the path (V16). A fail changes nothing else
      (V17).
    - Otherwise it is `pending` and keeps the results it has; a later run asks only for the
      missing ones (V20).

    Returns the status the check was left in, or None when there was nothing to grade: the
    check or its user is gone (api.md §3.5), or it isn't `grading` or `pending`, so running the
    job twice is harmless. Nothing is written then, and an erased user isn't brought back.
    """
    submitted = await _ungraded_answers(sessions, check_id)
    if submitted is None:
        return None
    user_id, ungraded = submitted
    gradings = await _grade_answers(grader, check_id, ungraded)
    async with sessions.begin() as session:
        if not await lock_existing_user(session, user_id):
            return None
        # Read now, not before the grader was asked: grading can take minutes.
        now = clock()
        check = await session.get(SkillCheckRow, check_id)
        if check is None or not awaits_grading(check.status):
            return None
        served = await _served(session, check_id)
        _save_gradings(check, served, gradings)
        complete = all(log.score is not None for log, _ in served)
        check.status = after_grading(check.status, complete=complete)
        if not complete:
            check.pending_fallback = True
            return check.status
        score = check_score(_question_scores(served), scoring)
        check.score = float(score)
        check.verdict = verdict(score, scoring.pass_mark)
        if check.verdict == "pass":
            await record_verification(session, user_id, check.skill_id, check.level, now)
            await complete_increment_by_check(
                session, graph, user_id, check.skill_id, check.level, now
            )
        return check.status


async def _ungraded_answers(
    sessions: async_sessionmaker[AsyncSession], check_id: UUID
) -> tuple[str, list[_Ungraded]] | None:
    """The user of a Skill Check that awaits grading, and its explain-back questions that
    have no result yet; None for a check that is gone or doesn't await grading.
    """
    async with sessions() as session:
        check = await session.get(SkillCheckRow, check_id)
        if check is None or not awaits_grading(check.status):
            return None
        ungraded = [
            _Ungraded(
                question_id=question.id,
                prompt=question.prompt,
                rubric=Rubric.model_validate(question.content),
                answer=log.answer_text or "",
            )
            for log, question in await _served(session, check_id)
            if question.kind == "eb" and log.score is None
        ]
        return check.user_id, ungraded


async def _grade_answers(
    grader: Grader, check_id: UUID, ungraded: Sequence[_Ungraded]
) -> dict[UUID, ExplainBackGrading]:
    """The gradings of the answers that could be graded now, by question id.

    An answer too short to grade never reaches the grader (V12). Once the grader gave no
    response, it isn't asked about the answers left (V18): they stay without a result. Why it
    gave none, and why the code overrode it (V11), goes to the log for the operator.
    """
    gradings: dict[UUID, ExplainBackGrading] = {}
    unavailable = False
    for question in ungraded:
        if too_short_to_grade(question.answer):
            gradings[question.question_id] = none_met(question.rubric)
        elif not unavailable:
            try:
                grading = await grader(question.prompt, question.rubric, question.answer)
            except GraderUnavailableError as error:
                logger.error(  # noqa: TRY400 - the cause is in the message; no traceback needed
                    "Skill check %s, question %s: the grader is unavailable: %s",
                    check_id,
                    question.question_id,
                    error,
                )
                unavailable = True
                continue
            if grading.overridden:
                logger.warning(
                    "Skill check %s, question %s: the code overrode the grader on %s: %s",
                    check_id,
                    question.question_id,
                    ", ".join(grading.overridden),
                    " ".join(grading.problems),
                )
            gradings[question.question_id] = grading
    return gradings


def _save_gradings(
    check: SkillCheckRow, served: Sequence[_Served], gradings: Mapping[UUID, ExplainBackGrading]
) -> None:
    """Write each grading to the check log of its question, unless the question got a result
    meanwhile, and flag the check for grading review when the code overrode the grader (V11).
    """
    for log, question in served:
        grading = gradings.get(question.id)
        if grading is None or log.score is not None:
            continue
        rubric = Rubric.model_validate(question.content)
        log.criteria = [result.model_dump() for result in grading.criteria]
        log.overridden_criteria = list(grading.overridden)
        log.grader_retries = grading.retries
        log.score = float(explain_back_score(rubric, grading.criteria))
        check.grading_review = check.grading_review or bool(grading.overridden)


async def _served(session: AsyncSession, check_id: UUID) -> list[_Served]:
    """The questions a Skill Check served, in the order served."""
    rows = await session.execute(
        select(SkillCheckQuestionRow, QuestionRow)
        .join(QuestionRow, SkillCheckQuestionRow.question_id == QuestionRow.id)
        .where(SkillCheckQuestionRow.check_id == check_id)
        .order_by(SkillCheckQuestionRow.position)
    )
    return [(log, question) for log, question in rows]


def _question_scores(served: Sequence[_Served]) -> list[tuple[QuestionKind, Fraction]]:
    """The exact score of each question of a Skill Check whose questions all have a result."""
    scores: list[tuple[QuestionKind, Fraction]] = []
    for log, question in served:
        if question.kind == "mc":
            multiple_choice = MultipleChoice.model_validate(question.content)
            score = multiple_choice_score(multiple_choice, log.chosen_option)
        else:
            results = [CriterionResult.model_validate(result) for result in log.criteria or ()]
            score = explain_back_score(Rubric.model_validate(question.content), results)
        scores.append((question.kind, score))
    return scores


async def _bank(session: AsyncSession, skill_id: int, level: int) -> dict[QuestionKind, list[UUID]]:
    """The ids of the increment's questions in the Question Bank, by kind."""
    rows = await session.execute(
        select(QuestionRow.kind, QuestionRow.id).where(
            QuestionRow.skill_id == skill_id, QuestionRow.level == level
        )
    )
    bank: defaultdict[QuestionKind, list[UUID]] = defaultdict(list)
    for kind, question_id in rows:
        bank[kind].append(question_id)
    return bank


async def _last_served(
    session: AsyncSession, user_id: str, skill_id: int, level: int
) -> dict[UUID, datetime]:
    """V6: for each of the increment's questions the user was served, when the latest Skill
    Check that served it started. A check counts whatever its status.
    """
    rows = await session.execute(
        select(SkillCheckQuestionRow.question_id, func.max(SkillCheckRow.started_at))
        .join(SkillCheckRow, SkillCheckQuestionRow.check_id == SkillCheckRow.id)
        .where(
            SkillCheckRow.user_id == user_id,
            SkillCheckRow.skill_id == skill_id,
            SkillCheckRow.level == level,
        )
        .group_by(SkillCheckQuestionRow.question_id)
    )
    return dict(rows.all())


async def _abandon_open_check(
    session: AsyncSession, user_id: str, skill_id: int, level: int
) -> None:
    """V8: mark the user's `in_progress` Skill Check for the increment, if any, `abandoned`."""
    open_check = await session.scalar(
        select(SkillCheckRow).where(
            SkillCheckRow.user_id == user_id,
            SkillCheckRow.skill_id == skill_id,
            SkillCheckRow.level == level,
            SkillCheckRow.status == "in_progress",
        )
    )
    if open_check is not None:
        open_check.status = abandon(open_check.status)
        # Saved before the new check is: the unique index allows one open check at a time.
        await session.flush()
