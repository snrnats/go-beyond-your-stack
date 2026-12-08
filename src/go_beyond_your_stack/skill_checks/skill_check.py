"""The Skill Check lifecycle (core-capabilities §6: V8, V15, V20). Pure."""

from collections.abc import Mapping
from typing import Literal

type SkillCheckStatus = Literal["in_progress", "grading", "pending", "graded", "abandoned"]
type SkillCheckAction = Literal["abandon", "submit", "grade", "postpone"]

# The Skill Check lifecycle: `(status, action)` → the new status. Every other pair is not
# allowed. A Skill Check starts `in_progress`; `graded` and `abandoned` are terminal.
TRANSITIONS: Mapping[tuple[SkillCheckStatus, SkillCheckAction], SkillCheckStatus] = {
    ("in_progress", "abandon"): "abandoned",  # V8
    ("in_progress", "submit"): "grading",  # V15
    ("grading", "grade"): "graded",  # V15
    ("grading", "postpone"): "pending",  # V20
    ("pending", "grade"): "graded",  # V20
    ("pending", "postpone"): "pending",  # V20: the LLM is still unavailable
}


class SkillCheckClosedError(Exception):
    """Answers submitted to a Skill Check that takes none any more, with the problem code to
    answer it with.
    """

    code = "skill-check-closed"

    def __init__(self, detail: str) -> None:
        self.detail = detail
        super().__init__(detail)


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


def submit(status: SkillCheckStatus) -> SkillCheckStatus:
    """V15: `in_progress` → `grading`, when the user submits their answers.

    Raises `SkillCheckClosedError` for a check whose answers were already submitted, or that
    was abandoned.
    """
    new_status = TRANSITIONS.get((status, "submit"))
    if new_status is None:
        detail = f"The skill check is {status}: only an in_progress one takes answers"
        raise SkillCheckClosedError(detail)
    return new_status


def awaits_grading(status: SkillCheckStatus) -> bool:
    """Whether grading still has work on a Skill Check: it is `grading` or `pending`."""
    return (status, "grade") in TRANSITIONS


def after_grading(status: SkillCheckStatus, *, complete: bool) -> SkillCheckStatus:
    """The status a grading run leaves a `grading` or `pending` Skill Check in: `graded` when
    every question has its result (V15), `pending` while the LLM left some without one (V20).

    Not a user action: any other status is a bug in the caller, and a `ValueError`.
    """
    new_status = TRANSITIONS.get((status, "grade" if complete else "postpone"))
    if new_status is None:
        msg = f"Only a grading or pending skill check can be graded, not a {status} one"
        raise ValueError(msg)
    return new_status
