"""Verifications (core-capabilities §6, "Verification lifecycle"): which ones are current. Pure."""

from collections.abc import Iterable


def is_current(level: int, stated_level: int) -> bool:
    """A Verification for `level` of a skill is current while the user's stated level of that
    skill is at or above it. Below it, the Verification stays in history but isn't shown.
    """
    return stated_level >= level


def verified_level(levels: Iterable[int], stated_level: int) -> int | None:
    """The highest level among a skill's Verifications that is current, or None."""
    return max((level for level in levels if is_current(level, stated_level)), default=None)
