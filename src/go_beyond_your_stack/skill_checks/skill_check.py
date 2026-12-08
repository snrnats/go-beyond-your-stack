"""The Skill Check lifecycle (core-capabilities §6, "History"). Pure."""

from collections.abc import Mapping
from typing import Literal

type SkillCheckStatus = Literal["in_progress", "grading", "pending", "graded", "abandoned"]
type SkillCheckAction = Literal["abandon"]

# The Skill Check lifecycle: `(status, action)` → the new status. Every other pair is not
# allowed. A Skill Check starts `in_progress`.
TRANSITIONS: Mapping[tuple[SkillCheckStatus, SkillCheckAction], SkillCheckStatus] = {
    ("in_progress", "abandon"): "abandoned",  # V8
}


def abandon(status: SkillCheckStatus) -> SkillCheckStatus:
    """V8: `in_progress` → `abandoned`, when the user starts a new Skill Check for the increment.

    Not a user action: only a check whose answers weren't submitted is ever abandoned, so any
    other status is a bug in the caller, and a `ValueError`.
    """
    new_status = TRANSITIONS.get((status, "abandon"))
    if new_status is None:
        msg = f"Only an in_progress skill check can be abandoned, not a {status} one"
        raise ValueError(msg)
    return new_status
