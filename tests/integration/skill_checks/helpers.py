"""Plain helpers for the skill check integration tests: a filled bank, a goal and a start.

On the graph of `check_graph_data`, "check-goal" puts `skill` 1 and 2 and `other_skill` 1 in the
path.
"""

from datetime import UTC, datetime, timedelta
from uuid import UUID

from go_beyond_your_stack.goals.commands import set_goal
from go_beyond_your_stack.skill_checks.commands import start_skill_check
from go_beyond_your_stack.skill_checks.models import QuestionRow
from go_beyond_your_stack.skill_checks.questions import CheckLength
from go_beyond_your_stack.skill_checks.schemas import SkillCheckView
from tests.question_bank import questions

NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
# The check length of every start that doesn't pass its own.
LENGTH = CheckLength(mc=2, eb=3)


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
