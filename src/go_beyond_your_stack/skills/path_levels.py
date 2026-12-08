"""Skill Entry writes made by the learning path (C4)."""

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from go_beyond_your_stack.skills.models import SkillEntryRow


async def raise_level_from_path(
    session: AsyncSession, user_id: str, skill_id: int, level: int
) -> None:
    """Raise a skill to the level of a finished increment (C4): the entry gets `source: path`
    and keeps its years (0 for a new one).

    For the goals slice, inside its transaction: the caller holds the user lock, has checked
    that `level` raises the entry, and decides whether the path is recalculated (C5).
    """
    upsert = insert(SkillEntryRow).values(
        user_id=user_id, skill_id=skill_id, level=level, years=0, source="path"
    )
    await session.execute(
        upsert.on_conflict_do_update(
            index_elements=[SkillEntryRow.user_id, SkillEntryRow.skill_id],
            set_={"level": upsert.excluded.level, "source": upsert.excluded.source},
        )
    )
