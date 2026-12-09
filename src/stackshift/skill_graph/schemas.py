from pydantic import Field

from stackshift.schemas import CamelModel
from stackshift.skill_graph.graph import Strength


class LevelView(CamelModel):
    level: int
    name: str
    description: str


class SkillView(CamelModel):
    id: int
    name: str


class PrerequisiteView(CamelModel):
    skill: int
    requires: int
    min_level: int


class TransferView(CamelModel):
    from_skill: int = Field(alias="from")
    to_skill: int = Field(alias="to")
    strength: Strength
    reason: str


class SkillGraphView(CamelModel):
    version: str
    levels: list[LevelView]
    skills: list[SkillView]
    prerequisites: list[PrerequisiteView]
    transfers: list[TransferView]
