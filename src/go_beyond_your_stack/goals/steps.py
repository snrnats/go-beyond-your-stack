"""Steps of a Learning Path and their states (core-capabilities §5). Pure."""

from dataclasses import dataclass, replace
from datetime import datetime
from typing import Literal
from uuid import UUID

type StepState = Literal["todo", "done", "skipped", "obsolete"]
type CompletionSource = Literal["user", "check"]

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


def make_obsolete(step: Step) -> Step:
    """`todo` → `obsolete`, only through recalculation (C10). Obsolete is terminal."""
    if step.state != "todo":
        msg = f"Only a todo step can become obsolete, not a {step.state} one"
        raise ValueError(msg)
    return replace(step, state="obsolete")
