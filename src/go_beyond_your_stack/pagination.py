"""Cursor pagination for the lists that grow without bound (api.md §2.1). Pure."""

import base64
import json
from collections.abc import Mapping

from pydantic import BaseModel

from go_beyond_your_stack.problems import ProblemError
from go_beyond_your_stack.schemas import CamelModel

DEFAULT_LIMIT = 20
MAX_LIMIT = 100


class Page[Item](CamelModel):
    """One page of a list. `next_cursor` is null on the last page."""

    items: list[Item]
    next_cursor: str | None


def encode_cursor(filters: Mapping[str, object], position: BaseModel) -> str:
    """The opaque cursor for the page after `position`, the sort key of a page's last item.

    It carries the list's `filters`, so `decode_cursor` can tell a cursor issued for other ones.
    """
    payload = {"filters": dict(filters), "position": position.model_dump(mode="json")}
    return base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")


def decode_cursor[Position: BaseModel](
    cursor: str, filters: Mapping[str, object], position_type: type[Position]
) -> Position:
    """The position a cursor from `encode_cursor` stands for.

    Raises `400 invalid-cursor` for a cursor that is malformed or was issued for other filters.
    """
    try:
        padded = cursor + "=" * (-len(cursor) % 4)
        payload = json.loads(base64.b64decode(padded, altchars=b"-_", validate=True))
        issued_for, position = payload["filters"], payload["position"]
        decoded = position_type.model_validate(position)
    except (ValueError, KeyError, TypeError, RecursionError):  # bad base64, JSON, shape, position
        raise ProblemError(code="invalid-cursor", detail="The cursor is malformed") from None
    if issued_for != dict(filters):
        detail = "The cursor was issued for other filters"
        raise ProblemError(code="invalid-cursor", detail=detail)
    return decoded
