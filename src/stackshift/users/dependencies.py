from typing import Annotated

from fastapi import Path

# Opaque ids from the user API (api.md §1): URL-safe unreserved characters only.
UserIdPath = Annotated[
    str,
    Path(alias="userId", min_length=1, max_length=64, pattern=r"^[A-Za-z0-9._~-]+$"),
]
