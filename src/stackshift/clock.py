"""The clock, injected at the edge so tests can set the time instead of patching it."""

from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends


def utc_now() -> datetime:
    """The current time in UTC. Tests override this dependency."""
    return datetime.now(UTC)


NowDep = Annotated[datetime, Depends(utc_now)]
