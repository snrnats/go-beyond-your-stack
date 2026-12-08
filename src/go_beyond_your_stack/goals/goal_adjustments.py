"""Goal Adjustment rules (core-capabilities §3, G1, G2, G4, G5). Pure."""

from dataclasses import dataclass
from typing import Literal

from go_beyond_your_stack.skill_graph.graph import SkillGraph

type AdjustmentKind = Literal["addition", "exclusion"]


@dataclass(frozen=True)
class GoalAdjustment:
    """An Addition of `skill` at `level` (G1), or an Exclusion of `skill` with no level (G2)."""

    skill: int
    kind: AdjustmentKind
    level: int | None = None


def adjustment_problems(adjustment: GoalAdjustment, graph: SkillGraph) -> list[dict[str, str]]:
    """Every problem in a new adjustment: the skill must be in the graph, an Addition needs a
    level and an Exclusion takes none. The skill is a path parameter, the level a body field.
    """
    problems = []
    if graph.skill(adjustment.skill) is None:
        problems.append({"detail": f"Unknown skill id {adjustment.skill}", "parameter": "skillId"})
    if adjustment.kind == "addition" and adjustment.level is None:
        problems.append({"detail": "An addition needs a level", "pointer": "/level"})
    if adjustment.kind == "exclusion" and adjustment.level is not None:
        problems.append({"detail": "An exclusion takes no level", "pointer": "/level"})
    return problems
