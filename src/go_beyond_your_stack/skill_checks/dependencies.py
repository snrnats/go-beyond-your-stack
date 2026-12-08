import functools
from typing import Annotated

from fastapi import Depends, Query, Request

from go_beyond_your_stack.skill_checks.commands import QueueGrading
from go_beyond_your_stack.skill_checks.questions import CheckLength
from go_beyond_your_stack.skill_checks.tasks import queue_grading


def get_check_length(request: Request) -> CheckLength:
    """The service-wide check length, set at startup (see `main.lifespan`)."""
    return request.app.state.check_length


def get_queue_grading(request: Request) -> QueueGrading:
    """Queues the grading job of a submitted Skill Check on the queue made at startup (see
    `main.lifespan`).
    """
    return functools.partial(queue_grading, request.app.state.queue)


# `?skill=`: narrows a list to one skill. Any id the `skill_id` columns can hold, a 4-byte
# integer, is taken, in the Skill Graph or not (api.md §2.1); no other can match anything.
SkillFilter = Annotated[int | None, Query(ge=-(2**31), le=2**31 - 1)]
CheckLengthDep = Annotated[CheckLength, Depends(get_check_length)]
QueueGradingDep = Annotated[QueueGrading, Depends(get_queue_grading)]
