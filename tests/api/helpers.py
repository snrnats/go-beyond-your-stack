"""Plain helpers for the API tests: a client on a fixed clock, URLs and common requests."""

from datetime import UTC, datetime

from fastapi.testclient import TestClient

from go_beyond_your_stack.clock import utc_now
from go_beyond_your_stack.main import create_app
from go_beyond_your_stack.settings import Settings

PROBLEMS = "https://go-beyond-your-stack.internal/problems/"
NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)


def start(settings: Settings) -> TestClient:
    """A client for an app whose clock is stopped at `NOW`."""
    app = create_app(settings)
    app.dependency_overrides[utc_now] = lambda: NOW
    return TestClient(app)


def goals_url(user_id: str, *path: object) -> str:
    return "/".join([f"/users/{user_id}/goals", *map(str, path)])


def set_skills(client, user_id, *entries: tuple[int, int]) -> None:
    response = client.patch(
        f"/users/{user_id}/skills", json=[{"skill": s, "level": lv} for s, lv in entries]
    )
    assert response.status_code == 200


def new_goal(client, user_id, template_id="backend-node") -> dict:
    response = client.post(goals_url(user_id), json={"templateId": template_id})
    assert response.status_code == 201
    return response.json()


def item_skills(goal: dict) -> list[int]:
    return [item["skill"] for item in goal["gap"]["items"]]


def assert_problem(response, status: int, code: str) -> dict:
    assert response.status_code == status
    assert response.headers["content-type"] == "application/problem+json"
    body = response.json()
    assert body["type"] == PROBLEMS + code
    return body


def step_url(user_id: str, step: dict, action: str, goal_id="current") -> str:
    return goals_url(user_id, goal_id, "steps", step["id"], action)


def change_step(client, user_id, step: dict, action: str, **kwargs) -> dict:
    response = client.post(step_url(user_id, step, action), **kwargs)
    assert response.status_code == 200
    return response.json()
