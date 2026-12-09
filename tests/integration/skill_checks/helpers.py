"""Plain helpers for the skill check integration tests: a filled bank, a goal, a start, a
submit, and graders and a queue that need no LLM and no Procrastinate.

On the graph of `check_graph_data`, "check-goal" puts `skill` 1 and 2 and `other_skill` 1 in the
path.
"""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select

from go_beyond_your_stack.goals.commands import set_goal
from go_beyond_your_stack.skill_checks.answers import Answer
from go_beyond_your_stack.skill_checks.commands import (
    QueueGrading,
    grade_skill_check,
    start_skill_check,
    submit_skill_check,
)
from go_beyond_your_stack.skill_checks.grader import Grader
from go_beyond_your_stack.skill_checks.grading import (
    CriterionOutcome,
    CriterionResult,
    ExplainBackGrading,
    Scoring,
)
from go_beyond_your_stack.skill_checks.llm import LlmUnavailableError
from go_beyond_your_stack.skill_checks.models import (
    QuestionRow,
    SkillCheckQuestionRow,
    SkillCheckRow,
)
from go_beyond_your_stack.skill_checks.questions import CheckLength, Rubric
from go_beyond_your_stack.skill_checks.schemas import SkillCheckView
from tests.question_bank import questions

NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
# The check length of every start that doesn't pass its own.
LENGTH = CheckLength(mc=2, eb=3)
# The service defaults: MC weighs 1.0, EB 1.5, and 70% passes.
SCORING = Scoring(Decimal("1.0"), Decimal("1.5"), Decimal("0.7"))
# An explain-back answer long enough to be graded (V12).
EXPLAINED = "It hashes the key to find the bucket."
# What `fake_grader` says when it is down, and about a Criterion the code overrode.
PROVIDER_DOWN = "ModelHTTPError: status_code: 503"
NOT_IN_THE_ANSWER = "the evidence 'a sorted array' is not in the answer."


async def fill_bank(sessions, skill: int, level: int = 1, *, mc=2, eb=3) -> list[QuestionRow]:
    """Bank questions for an increment, in the order a new user is served them."""
    rows = questions(skill, level, mc=mc, eb=eb)
    async with sessions.begin() as session:
        session.add_all(rows)
    return rows


async def new_goal(sessions, graph, user_id) -> None:
    async with sessions() as session:
        await set_goal(session, graph, user_id, "check-goal", NOW)


async def start(sessions, graph, user_id, skill: int, level: int = 1, **changes) -> SkillCheckView:
    """Start a skill check at `NOW` with the check length `LENGTH`, unless `at` or `length` say
    otherwise."""
    at, length = changes.get("at", NOW), changes.get("length", LENGTH)
    async with sessions() as session:
        return await start_skill_check(session, graph, length, user_id, skill, level, at)


def ids(rows) -> list[UUID]:
    return [row.id for row in rows]


def recording_queue() -> tuple[QueueGrading, list[UUID]]:
    """A stand-in for the grading queue, and the skill checks whose grading it was asked to
    queue. Nothing runs them.
    """
    queued: list[UUID] = []

    async def queue_grading(session: object, check_id: UUID) -> None:
        del session
        queued.append(check_id)

    return queue_grading, queued


def answers_to(check: SkillCheckView, *, option: int | None = 0, text: str | None = EXPLAINED):
    """An answer to every question of the check: `option` for the MC ones (0 is the correct
    one in a bank of `fill_bank`), `text` for the EB ones. None leaves that kind unanswered.
    """
    answers = []
    for question in check.questions:
        if question.kind == "mc" and option is not None:
            answers.append(Answer(question.id, option=option))
        if question.kind == "eb" and text is not None:
            answers.append(Answer(question.id, text=text))
    return answers


async def submit(
    sessions,
    user_id,
    check: SkillCheckView,
    answers=None,
    queue_grading: QueueGrading | None = None,
):
    """Submit `answers`, by default a right answer to every question. The grading is queued
    with `queue_grading`, by default on a queue nothing reads.
    """
    answers = answers_to(check) if answers is None else answers
    queue_grading = queue_grading or recording_queue()[0]
    async with sessions() as session:
        return await submit_skill_check(session, queue_grading, user_id, check.id, answers)


async def grade(sessions, graph, check_id: UUID, grader: Grader, *, at: datetime = NOW):
    """Run the grading job of a skill check with `grader` and the default scoring, on a clock
    stopped at `at`.
    """
    return await grade_skill_check(sessions, graph, grader, SCORING, check_id, lambda: at)


def fake_grader(
    outcome: CriterionOutcome = "met", *, down_after: int | None = None, overridden=()
) -> tuple[Grader, list[str]]:
    """A grader that gives every Criterion `outcome`, and the answers it was asked about.

    A met Criterion quotes the whole answer; one not met gets a reason. `down_after` makes it
    unavailable once it has graded that many answers. `overridden` are the Criteria it reports
    the code overrode, which turns them `not_assessed`.
    """
    asked: list[str] = []

    async def grader(prompt: str, rubric: Rubric, answer: str) -> ExplainBackGrading:
        del prompt
        if down_after is not None and len(asked) >= down_after:
            raise LlmUnavailableError(PROVIDER_DOWN)
        asked.append(answer)
        criteria = [
            CriterionResult(id=criterion.id, result="not_assessed")
            if criterion.id in overridden
            else CriterionResult(
                id=criterion.id,
                result=outcome,
                evidence=answer if outcome == "met" else None,
                reason="Your answer misses it." if outcome == "not_met" else None,
            )
            for criterion in rubric.criteria
        ]
        problems = tuple(f"{criterion}: {NOT_IN_THE_ANSWER}" for criterion in overridden)
        return ExplainBackGrading(
            tuple(criteria), tuple(overridden), retries=len(overridden), problems=problems
        )

    return grader, asked


async def check_row(sessions, check_id: UUID) -> SkillCheckRow:
    async with sessions() as session:
        row = await session.get(SkillCheckRow, check_id)
    assert row is not None
    return row


async def check_gone(sessions, check_id: UUID) -> bool:
    async with sessions() as session:
        return await session.get(SkillCheckRow, check_id) is None


async def check_log(sessions, check_id: UUID) -> list[SkillCheckQuestionRow]:
    """The check log of a skill check, in the order its questions were served."""
    async with sessions() as session:
        rows = await session.scalars(
            select(SkillCheckQuestionRow)
            .where(SkillCheckQuestionRow.check_id == check_id)
            .order_by(SkillCheckQuestionRow.position)
        )
        return list(rows)
