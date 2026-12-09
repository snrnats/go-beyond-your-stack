"""Transaction scripts for skill checks: each takes the user lock first (architecture
decision 3), except for `fill_question_bank`: the Question Bank belongs to no user.
"""

import asyncio
import logging
import random
from collections import defaultdict
from collections.abc import Awaitable, Callable, Iterable, Mapping, Sequence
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
from go_beyond_your_stack.skill_checks.generator import GenerationRequest, Generator, Solver
from go_beyond_your_stack.skill_checks.grader import Grader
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
from go_beyond_your_stack.skill_checks.llm import LlmUnavailableError
from go_beyond_your_stack.skill_checks.models import (
    QuestionRow,
    SkillCheckQuestionRow,
    SkillCheckRow,
)
from go_beyond_your_stack.skill_checks.queries import read_skill_check
from go_beyond_your_stack.skill_checks.question_bank import (
    Counts,
    ExplainBackDraft,
    FillReport,
    MultipleChoiceDraft,
    Outcome,
    answers_correctly,
    fill_report,
    meets_every_criterion,
    misses_a_criterion,
    multiple_choice_of,
    nothing_assessed,
    repeats,
    rubric_of,
)
from go_beyond_your_stack.skill_checks.questions import (
    KINDS,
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
# How many drafted questions a fill validates at a time: a validation mostly waits for the LLM.
_FILL_CONCURRENCY = 4
# Why a draft is rejected without being validated (V2).
_REPEAT = "its prompt repeats a question of the bank or an earlier one of this fill"


@dataclass(frozen=True)
class _Ungraded:
    """An explain-back question of a submitted Skill Check that has no result yet, with the
    user's answer: empty when they left the question unanswered.
    """

    question_id: UUID
    prompt: str
    rubric: Rubric
    answer: str


@dataclass(frozen=True)
class _Validated:
    """What became of one drafted question of a fill: `content` is what the bank stores of a
    question that passed V1 and V3, whose outcome is `stored`, and None for any other.
    """

    prompt: str
    outcome: Outcome
    content: MultipleChoice | Rubric | None = None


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


async def fill_question_bank(
    sessions: async_sessionmaker[AsyncSession],
    graph: SkillGraph,
    *,
    generate_multiple_choice: Generator[MultipleChoiceDraft],
    generate_explain_back: Generator[ExplainBackDraft],
    solver: Solver,
    grader: Grader,
    skill_id: int,
    level: int,
    requested: Counts,
    clock: Callable[[], datetime],
    rng: random.Random,
) -> FillReport:
    """Fill the Question Bank for the increment `(skill_id, level)` with up to `requested`
    new questions of each kind, and report what became of every one of them (V2-V4).

    One LLM call per kind drafts the questions, from the increment's Topics and knowing the
    prompts the bank already holds for it (V2). A draft whose prompt repeats one of those, or
    an earlier draft's, is rejected. Each other draft is then validated on its own:

    - *MC:* its options are shuffled with `rng`, and `solver` answers it without the key. It
      is kept only if that answer is the correct option (V3).
    - *EB:* `grader`, the one that grades users' answers, grades its two reference answers. It
      is kept only if the strong one meets every Criterion and the weak one misses at least
      one (V3). The reference answers are not stored.

    The LLM is asked outside any transaction. The questions kept are then stored in one, at
    the time `clock` gives then. An LLM call that fails never stops the fill (AV2): the
    questions that needed it are errors in the report, and nothing of them is stored.

    Raises `ValueError` for a skill that isn't in the Skill Graph.
    """
    skill = graph.skill(skill_id)
    if skill is None:
        msg = f"Unknown skill id {skill_id}"
        raise ValueError(msg)
    async with sessions() as session:
        banked = await session.scalars(
            select(QuestionRow.prompt)
            .where(QuestionRow.skill_id == skill_id, QuestionRow.level == level)
            .order_by(QuestionRow.created_at, QuestionRow.id)
        )
        request = GenerationRequest(
            skill=skill.name,
            level=level,
            level_name=graph.level(level).name,
            level_description=graph.level(level).description,
            topics=graph.topics_for(skill_id, level),
            banked_prompts=tuple(banked),
        )
    multiple_choice, explain_back = await asyncio.gather(
        _drafts(generate_multiple_choice, "mc", request, requested.mc),
        _drafts(generate_explain_back, "eb", request, requested.eb),
    )
    mc_prompts = [draft.prompt for draft in multiple_choice]
    eb_prompts = [draft.prompt for draft in explain_back]
    mc_repeats = repeats(mc_prompts, request.banked_prompts)
    eb_repeats = repeats(eb_prompts, (*request.banked_prompts, *mc_prompts))
    # What the code alone makes of each draft: the content to validate, or why it is rejected.
    # The options are shuffled one draft after another, so the same `rng` gives the same bank.
    contents = [
        _REPEAT if repeat else multiple_choice_of(draft, rng)
        for draft, repeat in zip(multiple_choice, mc_repeats, strict=True)
    ]
    rubrics = [
        _REPEAT if repeat else rubric_of(draft)
        for draft, repeat in zip(explain_back, eb_repeats, strict=True)
    ]
    validated: dict[QuestionKind, list[_Validated]] = {
        "mc": await _each_validated(
            mc_prompts,
            (
                _validated_multiple_choice(solver, draft, content)
                for draft, content in zip(multiple_choice, contents, strict=True)
            ),
        ),
        "eb": await _each_validated(
            eb_prompts,
            (
                _validated_explain_back(grader, draft, rubric)
                for draft, rubric in zip(explain_back, rubrics, strict=True)
            ),
        ),
    }
    async with sessions.begin() as session:
        now = clock()
        session.add_all(
            QuestionRow(
                id=uuid4(),
                skill_id=skill_id,
                level=level,
                kind=kind,
                prompt=question.prompt,
                content=question.content.model_dump(),
                created_at=now,
            )
            for kind in KINDS
            for question in validated[kind]
            if question.content is not None
        )
    return fill_report(
        requested,
        {kind: [question.outcome for question in validated[kind]] for kind in KINDS},
    )


async def _drafts[Draft](
    generate: Generator[Draft], kind: QuestionKind, request: GenerationRequest, count: int
) -> list[Draft]:
    """The questions of one kind the generator drafted, `count` at most. None when its call
    failed (V18), and none without a call when none is asked for.
    """
    if count == 0:
        return []
    try:
        drafts = await generate(request, count)
    except LlmUnavailableError as error:
        logger.error(  # noqa: TRY400 - the cause is in the message; no traceback needed
            "The generator gave none of the %d %s questions asked for: %s",
            count,
            kind.upper(),
            error,
        )
        return []
    if len(drafts) < count:
        logger.error(
            "The generator wrote %d of the %d %s questions asked for",
            len(drafts),
            count,
            kind.upper(),
        )
    return drafts[:count]


async def _each_validated(
    prompts: Sequence[str], validations: Iterable[Awaitable[_Validated]]
) -> list[_Validated]:
    """What became of each draft: the result of its validation, given in the order of the
    drafts' `prompts`, with `_FILL_CONCURRENCY` validations running at a time.

    A validation that fails in a way nobody foresaw is the error of its own draft, and not the
    end of the fill: the other questions were validated, and paid for.
    """
    limit = asyncio.Semaphore(_FILL_CONCURRENCY)

    async def one(prompt: str, validation: Awaitable[_Validated]) -> _Validated:
        async with limit:
            try:
                return await validation
            except Exception:
                logger.exception("Validating the question %r failed", prompt)
                return _Validated(prompt, "error")

    return list(
        await asyncio.gather(*(one(*draft) for draft in zip(prompts, validations, strict=True)))
    )


async def _validated_multiple_choice(
    solver: Solver, draft: MultipleChoiceDraft, content: MultipleChoice | str
) -> _Validated:
    """V3: a drafted MC question, kept only if the solver picks its correct option. `content`
    is what the code made of the draft: its content, or why it is rejected before that.
    """
    if isinstance(content, str):
        return _rejected(draft.prompt, content)
    try:
        chosen = await solver(draft.prompt, [option.text for option in content.options])
    except LlmUnavailableError as error:
        logger.error(  # noqa: TRY400 - the cause is in the message; no traceback needed
            "The solver gave no answer to the question %r: %s", draft.prompt, error
        )
        return _Validated(draft.prompt, "error")
    if not answers_correctly(content, chosen):
        return _rejected(draft.prompt, f"the solver chose option {chosen}, which isn't the key")
    return _Validated(draft.prompt, "stored", content)


async def _validated_explain_back(
    grader: Grader, draft: ExplainBackDraft, rubric: Rubric | str
) -> _Validated:
    """V3: a drafted EB question, kept only if the grader finds every Criterion met in its
    strong reference answer and at least one not met in its weak one. The weak answer isn't
    graded for a question the strong one already failed. `rubric` is what the code made of the
    draft: its Rubric, or why it is rejected before that.
    """
    if isinstance(rubric, str):
        return _rejected(draft.prompt, rubric)
    strong = await _reference_grading(grader, draft.prompt, rubric, draft.strong_answer)
    if strong is None:
        return _Validated(draft.prompt, "error")
    if not meets_every_criterion(strong):
        return _rejected(draft.prompt, "its strong reference answer doesn't meet every criterion")
    weak = await _reference_grading(grader, draft.prompt, rubric, draft.weak_answer)
    if weak is None:
        return _Validated(draft.prompt, "error")
    if not misses_a_criterion(weak):
        return _rejected(draft.prompt, "its weak reference answer misses no criterion")
    return _Validated(draft.prompt, "stored", rubric)


async def _reference_grading(
    grader: Grader, prompt: str, rubric: Rubric, answer: str
) -> ExplainBackGrading | None:
    """The grader's grading of a reference answer of a drafted question. None, with the reason
    in the log, when it says nothing about the question: the grader gave no response (V18), or
    output so unusable that it assessed nothing (V11).
    """
    try:
        grading = await grader(prompt, rubric, answer)
    except LlmUnavailableError as error:
        logger.error(  # noqa: TRY400 - the cause is in the message; no traceback needed
            "The grader is unavailable for the question %r: %s", prompt, error
        )
        return None
    if nothing_assessed(grading):
        logger.error(
            "The grader assessed nothing of a reference answer of the question %r: %s",
            prompt,
            " ".join(grading.problems),
        )
        return None
    return grading


def _rejected(prompt: str, reason: str) -> _Validated:
    """A drafted question that failed V1 or V3, with the reason in the log."""
    logger.warning("Rejected the question %r: %s", prompt, reason)
    return _Validated(prompt, "rejected")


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
            except LlmUnavailableError as error:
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
