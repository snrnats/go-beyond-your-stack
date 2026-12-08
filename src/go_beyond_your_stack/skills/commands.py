from collections.abc import Sequence
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from go_beyond_your_stack.goals.commands import recalculate_active_goal
from go_beyond_your_stack.problems import validation_failed
from go_beyond_your_stack.skill_graph.graph import SkillGraph
from go_beyond_your_stack.skills.models import SkillEntryRow, VerificationRow
from go_beyond_your_stack.skills.queries import list_skill_entries
from go_beyond_your_stack.skills.schemas import SkillEntryView
from go_beyond_your_stack.skills.skill_entries import (
    SkillChange,
    SkillEntry,
    apply_changes,
    change_problems,
)
from go_beyond_your_stack.users.commands import lock_user


async def update_skills(
    session: AsyncSession, graph: SkillGraph, user_id: str, changes: Sequence[SkillChange]
) -> list[SkillEntryView]:
    """Set the listed skills in one all-or-nothing transaction (P2, P3, P5), and recalculate the
    active goal once (C9).

    An invalid change raises `422 validation-failed` and saves nothing. Returns all of the
    user's entries after the change, by skill id; the goal is read from the goals slice.
    """
    if problems := change_problems(changes, graph):
        raise validation_failed(problems)
    async with session.begin():
        await lock_user(session, user_id)
        updated = apply_changes(await _load_entries(session, user_id), changes)
        await _save_changes(session, user_id, changes, updated)
        await recalculate_active_goal(session, graph, user_id)
        return await list_skill_entries(session, user_id)


async def record_verification(
    session: AsyncSession, user_id: str, skill_id: int, level: int, now: datetime
) -> None:
    """V16: record the Verification of a passed Skill Check; a later pass for the same skill
    and level keeps the first one.

    For the skill checks slice, inside its transaction: the caller holds the user lock.
    """
    await session.execute(
        insert(VerificationRow)
        .values(user_id=user_id, skill_id=skill_id, level=level, verified_at=now)
        .on_conflict_do_nothing()
    )


async def _load_entries(session: AsyncSession, user_id: str) -> dict[int, SkillEntry]:
    rows = await session.scalars(select(SkillEntryRow).where(SkillEntryRow.user_id == user_id))
    return {
        row.skill_id: SkillEntry(row.skill_id, row.level, row.years, row.source) for row in rows
    }


async def _save_changes(
    session: AsyncSession,
    user_id: str,
    changes: Sequence[SkillChange],
    updated: dict[int, SkillEntry],
) -> None:
    """Delete the skills listed at level 0, and upsert the other listed ones."""
    if removed := [change.skill for change in changes if change.level == 0]:
        await session.execute(
            delete(SkillEntryRow).where(
                SkillEntryRow.user_id == user_id, SkillEntryRow.skill_id.in_(removed)
            )
        )
    if saved := [updated[change.skill] for change in changes if change.level != 0]:
        upsert = insert(SkillEntryRow).values(
            [
                {
                    "user_id": user_id,
                    "skill_id": entry.skill,
                    "level": entry.level,
                    "years": entry.years,
                    "source": entry.source,
                }
                for entry in saved
            ]
        )
        await session.execute(
            upsert.on_conflict_do_update(
                index_elements=[SkillEntryRow.user_id, SkillEntryRow.skill_id],
                set_={
                    "level": upsert.excluded.level,
                    "years": upsert.excluded.years,
                    "source": upsert.excluded.source,
                },
            )
        )
