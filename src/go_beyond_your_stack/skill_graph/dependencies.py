from typing import Annotated

from fastapi import Depends, Request

from go_beyond_your_stack.skill_graph.graph import SkillGraph


def get_skill_graph(request: Request) -> SkillGraph:
    """The Skill Graph loaded at startup (see `main.lifespan`)."""
    return request.app.state.skill_graph


SkillGraphDep = Annotated[SkillGraph, Depends(get_skill_graph)]
