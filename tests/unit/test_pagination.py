import base64
import json
from datetime import UTC, datetime
from uuid import UUID

import pytest
from pydantic import AwareDatetime, BaseModel

from go_beyond_your_stack.pagination import Page, decode_cursor, encode_cursor
from go_beyond_your_stack.problems import ProblemError


class Position(BaseModel):
    started_at: AwareDatetime
    id: UUID


POSITION = Position(started_at=datetime(2026, 12, 8, 10, 0, 0, 123456, tzinfo=UTC), id=UUID(int=7))
FILTERS = {"skill": 2, "level": None}


def encoded(payload: object) -> str:
    return base64.urlsafe_b64encode(json.dumps(payload).encode()).decode().rstrip("=")


def test_a_cursor_round_trips_its_position():
    cursor = encode_cursor(FILTERS, POSITION)

    assert decode_cursor(cursor, FILTERS, Position) == POSITION


def test_a_cursor_is_url_safe():
    cursor = encode_cursor(FILTERS, POSITION)

    assert cursor.replace("-", "").replace("_", "").isalnum()


@pytest.mark.parametrize(
    "filters",
    [
        pytest.param({"skill": 3, "level": None}, id="another value"),
        pytest.param({"skill": 2, "level": 1}, id="a filter added"),
        pytest.param({"skill": None, "level": None}, id="a filter dropped"),
        pytest.param({"skill": 2}, id="other filter names"),
    ],
)
def test_a_cursor_issued_for_other_filters_is_invalid(filters):
    cursor = encode_cursor(FILTERS, POSITION)

    with pytest.raises(ProblemError, match="other filters") as refused:
        decode_cursor(cursor, filters, Position)

    assert refused.value.code == "invalid-cursor"


@pytest.mark.parametrize(
    "cursor",
    [
        pytest.param("", id="empty"),
        pytest.param("not a cursor!", id="not base64"),
        pytest.param("a", id="impossible base64 length"),
        pytest.param(base64.urlsafe_b64encode(b"\xff\xfe").decode(), id="not text"),
        pytest.param(base64.urlsafe_b64encode(b"{").decode(), id="not JSON"),
        pytest.param(
            base64.urlsafe_b64encode(b"[" * 100_000 + b"]" * 100_000).decode(),
            id="JSON nested too deeply",
        ),
        pytest.param(encoded([1, 2]), id="not an object"),
        pytest.param(encoded("cursor"), id="a string"),
        pytest.param(encoded({"filters": FILTERS}), id="no position"),
        pytest.param(encoded({"position": {}}), id="no filters"),
        pytest.param(encoded({"filters": FILTERS, "position": {"id": 1}}), id="another position"),
        pytest.param(
            encoded(
                {"filters": FILTERS, "position": {"started_at": "soon", "id": str(UUID(int=7))}}
            ),
            id="a position of the wrong type",
        ),
    ],
)
def test_a_malformed_cursor_is_invalid(cursor):
    with pytest.raises(ProblemError, match="malformed") as refused:
        decode_cursor(cursor, FILTERS, Position)

    assert refused.value.code == "invalid-cursor"


def test_a_page_is_items_and_the_next_cursor_in_camel_case():
    page = Page[int](items=[1, 2], next_cursor=None)

    assert page.model_dump() == {"items": [1, 2], "nextCursor": None}
