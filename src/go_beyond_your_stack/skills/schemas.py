from pydantic import Field

from go_beyond_your_stack.schemas import CamelModel
from go_beyond_your_stack.skills.skill_entries import Source


class SkillEntryChange(CamelModel):
    """One item of `PATCH /users/{userId}/skills`. Level 0 removes the entry.

    `years` left out keeps the entry's current years (0 for a new entry).
    """

    skill: int
    level: int = Field(ge=0, le=4)
    years: int | None = Field(default=None, ge=0, le=80)


class SkillEntryView(CamelModel):
    """A Skill Entry. `verified_level` is the highest level of the skill the user has a current
    Verification for, if any.
    """

    skill: int
    level: int
    years: int
    source: Source
    verified_level: int | None
