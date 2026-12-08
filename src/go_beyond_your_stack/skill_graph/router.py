from fastapi import APIRouter

from go_beyond_your_stack.skill_graph.dependencies import SkillGraphDep
from go_beyond_your_stack.skill_graph.schemas import SkillGraphView

router = APIRouter(tags=["skill graph"])


@router.get("/skill-graph")
def read_skill_graph(graph: SkillGraphDep) -> SkillGraphView:
    """Skills with prerequisites and transfers; graph version and level names (§1)."""
    return SkillGraphView.model_validate(graph, from_attributes=True)
