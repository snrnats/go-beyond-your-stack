from typing import Annotated

from fastapi import Depends, Request

from go_beyond_your_stack.skill_checks.questions import CheckLength


def get_check_length(request: Request) -> CheckLength:
    """The service-wide check length, set at startup (see `main.lifespan`)."""
    return request.app.state.check_length


CheckLengthDep = Annotated[CheckLength, Depends(get_check_length)]
