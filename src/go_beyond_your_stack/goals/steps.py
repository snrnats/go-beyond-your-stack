"""Steps of a Learning Path and their state machine (core-capabilities §5). Pure."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal
from uuid import UUID

type StepState = Literal["todo", "done", "skipped", "obsolete"]
type StepAction = Literal["complete", "skip", "reopen"]
type CompletionSource = Literal["user", "check"]
# Problem codes of the refused step changes (api.md §2.2).
type StepRefusal = Literal["invalid-step-transition", "step-obsolete", "skip-limit"]

# The step lifecycle ("Step states"): `(state, user action)` → the new state. Every other
# pair is refused. `todo` → `obsolete` is not a user action: only a recalculation makes a step
# obsolete (`make_obsolete`, C10).
TRANSITIONS: Mapping[tuple[StepState, StepAction], StepState] = {
    ("todo", "complete"): "done",  # C1
    ("todo", "skip"): "skipped",  # C2
    ("done", "reopen"): "todo",  # C3
    ("skipped", "reopen"): "todo",  # C3
}

# States a recalculation never removes or changes (C10).
FINISHED_STATES: frozenset[StepState] = frozenset({"done", "skipped"})


@dataclass(frozen=True)
class Completion:
    """When and how a step was marked done (C1): by the user, or by a passed Skill Check."""

    source: CompletionSource
    at: datetime
    note: str | None = None


@dataclass(frozen=True)
class Step:
    """One step of increment `(skill, level)`: one Topic, or a placeholder if `topic` is None."""

    id: UUID
    skill: int
    level: int
    topic: str | None
    state: StepState
    completion: Completion | None = None


class StepRefusedError(Exception):
    """A step change the rules refuse, with the problem code to answer it with."""

    def __init__(self, *, code: StepRefusal, detail: str) -> None:
        self.code = code
        self.detail = detail
        super().__init__(detail)


def next_state(step: Step, action: StepAction) -> StepState:
    """The state `action` moves `step` to (`TRANSITIONS`).

    Raises `step-obsolete` for any action on an obsolete step (C6), and
    `invalid-step-transition` for any other pair the table doesn't allow.
    """
    if (state := TRANSITIONS.get((step.state, action))) is not None:
        return state
    if step.state == "obsolete":
        detail = f"Step {step.id} is obsolete and can't {action}"
        raise StepRefusedError(code="step-obsolete", detail=detail)
    detail = f"Can't {action} step {step.id}: it is {step.state}"
    raise StepRefusedError(code="invalid-step-transition", detail=detail)


def change_step(
    step: Step,
    action: StepAction,
    increment_steps: Iterable[Step],
    at: datetime,
    note: str | None = None,
) -> Step:
    """A user's change to a step (C1-C3): `step` after `action`, or `StepRefusedError`.

    `increment_steps` are the steps of the step's increment (for the skip limit), `at` and
    `note` are for a completion.
    """
    match action:
        case "complete":
            return complete(step, at, note)
        case "skip":
            return skip(step, increment_steps)
        case "reopen":
            return reopen(step)


def complete(step: Step, at: datetime, note: str | None = None) -> Step:
    """C1: `todo` → `done`, with a completion by the user."""
    return replace(
        step, state=next_state(step, "complete"), completion=Completion("user", at, note)
    )


def complete_by_check(step: Step, at: datetime) -> Step:
    """V16: `todo` → `done`, with a completion by a passed Skill Check, which has no note.

    Not a user action, but the same transition as C1, with the same refusals.
    """
    return replace(step, state=next_state(step, "complete"), completion=Completion("check", at))


def skip(step: Step, increment_steps: Iterable[Step]) -> Step:
    """C2: `todo` → `skipped`, while the increment's skips stay within `skip_limit`.

    `increment_steps` are the steps of the step's increment; obsolete ones don't count.
    """
    state = next_state(step, "skip")
    current = [s for s in increment_steps if s.state != "obsolete"]
    limit = skip_limit(len(current))
    if sum(s.state == "skipped" for s in current) >= limit:
        detail = f"Increment ({step.skill}, {step.level}) allows {limit} skipped step(s)"
        raise StepRefusedError(code="skip-limit", detail=detail)
    return replace(step, state=state)


def skip_limit(steps_in_increment: int) -> int:
    """C2: an increment may have at most `floor(0.2 * stepsInIncrement)` skipped steps."""
    return steps_in_increment // 5


def reopen(step: Step) -> Step:
    """C3: `done` or `skipped` → `todo`; the completion is cleared."""
    return replace(step, state=next_state(step, "reopen"), completion=None)


def make_obsolete(step: Step) -> Step:
    """`todo` → `obsolete`, only through recalculation (C10). Obsolete is terminal.

    Not a user action: any other state is a bug in the recalculation, so a `ValueError`.
    """
    if step.state != "todo":
        msg = f"Only a todo step can become obsolete, not a {step.state} one"
        raise ValueError(msg)
    return replace(step, state="obsolete")
