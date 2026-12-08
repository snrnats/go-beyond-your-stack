from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from go_beyond_your_stack.skills.models import SkillEntryRow
from go_beyond_your_stack.skills.schemas import SkillEntryView


async def list_skill_entries(session: AsyncSession, user_id: str) -> list[SkillEntryView]:
    """The user's Skill Entries by skill id; empty for a user id never seen (P1)."""
    rows = await session.execute(
        select(
            SkillEntryRow.skill_id.label("skill"),
            SkillEntryRow.level,
            SkillEntryRow.years,
            SkillEntryRow.source,
        )
        .where(SkillEntryRow.user_id == user_id)
        .order_by(SkillEntryRow.skill_id)
    )
    return [SkillEntryView.model_validate(row, from_attributes=True) for row in rows]


async def skill_levels(session: AsyncSession, user_id: str) -> dict[int, int]:
    """The user's stated level of each skill they have an entry for, by skill id (P2, P3)."""
    rows = await session.execute(
        select(SkillEntryRow.skill_id, SkillEntryRow.level).where(SkillEntryRow.user_id == user_id)
    )
    return dict(rows.all())
