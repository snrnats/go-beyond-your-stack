from fastapi import APIRouter

from stackshift.db import SessionDep
from stackshift.skill_graph.dependencies import SkillGraphDep
from stackshift.skills.commands import update_skills
from stackshift.skills.queries import list_skill_entries
from stackshift.skills.schemas import SkillEntryChange, SkillEntryView
from stackshift.skills.skill_entries import SkillChange
from stackshift.users.dependencies import UserIdPath

router = APIRouter(prefix="/users/{userId}/skills", tags=["user skills"])


@router.get("")
async def read_skill_entries(user_id: UserIdPath, session: SessionDep) -> list[SkillEntryView]:
    """The user's Skill Entries; empty for a new userId (P1, P2)."""
    return await list_skill_entries(session, user_id)


@router.patch("")
async def update_skill_entries(
    user_id: UserIdPath,
    changes: list[SkillEntryChange],
    session: SessionDep,
    graph: SkillGraphDep,
) -> list[SkillEntryView]:
    """Set each listed skill, all or nothing; level 0 removes it (P2, P3, P5)."""
    return await update_skills(
        session, graph, user_id, [SkillChange(c.skill, c.level, c.years) for c in changes]
    )
