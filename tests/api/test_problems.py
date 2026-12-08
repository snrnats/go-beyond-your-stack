from typing import Annotated

import pytest
from fastapi import HTTPException, Path
from fastapi.testclient import TestClient
from pydantic import BaseModel, Field

from go_beyond_your_stack.main import create_app
from go_beyond_your_stack.problems import PROBLEM_TYPE_BASE, ProblemError


class Entry(BaseModel):
    skill: int
    level: Annotated[int, Field(ge=0, le=4)]


@pytest.fixture
def probe_client(settings):
    """An app with test-only routes that fail in the ways real endpoints will."""
    app = create_app(settings)

    @app.patch("/probe/{user_id}")
    def validate(user_id: Annotated[str, Path(min_length=3)], entries: list[Entry]) -> None:
        del user_id, entries

    @app.get("/probe/problem")
    def problem() -> None:
        raise ProblemError(
            code="not-found",
            detail="Goal 7 not found",
            extensions={"goalId": 7, "status": 200, "title": "Spoofed"},
        )

    @app.get("/probe/nonstandard")
    def nonstandard() -> None:
        raise HTTPException(status_code=499)

    @app.get("/probe/crash")
    def crash() -> None:
        raise RuntimeError

    with TestClient(app, raise_server_exceptions=False) as client:
        yield client


def assert_problem(response, status: int, code: str, instance: str) -> dict:
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["type"] == PROBLEM_TYPE_BASE + code
    assert body["status"] == status
    assert body["instance"] == instance
    assert body["title"]
    assert body["detail"]
    return body


def test_unknown_route_is_not_found(client):
    assert_problem(client.get("/nowhere"), 404, "not-found", "/nowhere")


def test_wrong_method_is_not_allowed(client):
    response = client.delete("/skill-graph")

    assert_problem(response, 405, "method-not-allowed", "/skill-graph")
    assert response.headers["allow"] == "GET"


def test_invalid_content_lists_every_error(probe_client):
    response = probe_client.patch(
        "/probe/u1", json=[{"skill": 1, "level": 5}, {"skill": "x", "level": 1}]
    )

    body = assert_problem(response, 422, "validation-failed", "/probe/u1")
    assert body["title"] == "The request has invalid content"
    assert body["detail"] == "3 problems found in the request"
    assert sorted(body["errors"], key=lambda e: e["detail"]) == sorted(
        [
            {"parameter": "user_id", "detail": "String should have at least 3 characters"},
            {"pointer": "/0/level", "detail": "Input should be less than or equal to 4"},
            {
                "pointer": "/1/skill",
                "detail": "Input should be a valid integer, unable to parse string as an integer",
            },
        ],
        key=lambda e: e["detail"],
    )


def test_malformed_json_is_a_bad_request(probe_client):
    response = probe_client.patch(
        "/probe/u12", content="[{", headers={"content-type": "application/json"}
    )

    assert_problem(response, 400, "malformed-request", "/probe/u12")


def test_raised_problem_carries_its_extensions(probe_client):
    body = assert_problem(probe_client.get("/probe/problem"), 404, "not-found", "/probe/problem")

    assert body["detail"] == "Goal 7 not found"
    assert body["goalId"] == 7
    assert (body["status"], body["title"]) == (404, "The resource was not found")


def test_unexpected_error_is_an_internal_error(probe_client):
    assert_problem(probe_client.get("/probe/crash"), 500, "internal-error", "/probe/crash")


def test_other_http_errors_keep_their_status(probe_client):
    response = probe_client.get("/probe/nonstandard")

    body = assert_problem(response, 499, "http-error", "/probe/nonstandard")
    assert body["title"] == "The request failed"
