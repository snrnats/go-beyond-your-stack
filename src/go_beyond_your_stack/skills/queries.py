from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from go_beyond_your_stack.skills.models import SkillEntryRow, VerificationRow
from go_beyond_your_stack.skills.schemas import SkillEntryView
from go_beyond_your_stack.skills.verifications import is_current, verified_level


async def list_skill_entries(session: AsyncSession, user_id: str) -> list[SkillEntryView]:
    """The user's Skill Entries by skill id, each with its highest current verified level;
    empty for a user id never seen (P1).
    """
    rows = await session.execute(
        select(
            SkillEntryRow.skill_id,
            SkillEntryRow.level,
            SkillEntryRow.years,
            SkillEntryRow.source,
        )
        .where(SkillEntryRow.user_id == user_id)
        .order_by(SkillEntryRow.skill_id)
    )
    verified: dict[int, list[int]] = {}
    for skill_id, level in await current_verifications(session, user_id):
        verified.setdefault(skill_id, []).append(level)
    return [
        SkillEntryView(
            skill=row.skill_id,
            level=row.level,
            years=row.years,
            source=row.source,
            verified_level=verified_level(verified.get(row.skill_id, ()), row.level),
        )
        for row in rows
    ]


async def skill_levels(session: AsyncSession, user_id: str) -> dict[int, int]:
    """The user's stated level of each skill they have an entry for, by skill id (P2, P3)."""
    rows = await session.execute(
        select(SkillEntryRow.skill_id, SkillEntryRow.level).where(SkillEntryRow.user_id == user_id)
    )
    return dict(rows.all())


async def current_verifications(session: AsyncSession, user_id: str) -> set[tuple[int, int]]:
    """The `(skill id, level)` of each of the user's Verifications that is current
    (`is_current`): the ones a Skill Entry or a step of that increment shows.
    """
    rows = await session.execute(
        select(VerificationRow.skill_id, VerificationRow.level, SkillEntryRow.level)
        .join(
            SkillEntryRow,
            (SkillEntryRow.user_id == VerificationRow.user_id)
            & (SkillEntryRow.skill_id == VerificationRow.skill_id),
        )
        .where(VerificationRow.user_id == user_id)
    )
    return {(skill_id, level) for skill_id, level, stated in rows if is_current(level, stated)}
