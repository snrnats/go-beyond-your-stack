"""Plain helpers for the API tests: a client on a fixed clock, URLs and common requests."""

import functools
from datetime import UTC, datetime

from fastapi import FastAPI
from fastapi.testclient import TestClient
from procrastinate.testing import InMemoryConnector
from pydantic_ai.models import Model

from go_beyond_your_stack.clock import utc_now
from go_beyond_your_stack.main import create_app
from go_beyond_your_stack.settings import Settings

PROBLEMS = "https://go-beyond-your-stack.internal/problems/"
NOW = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)


def make_settings(database_url: str, **changes: object) -> Settings:
    """Settings for an app under test, on the test database.

    Startup doesn't recalculate other tests' goals (only the C9 test turns that on), no worker
    runs by itself (a test runs the queued jobs with `run_queued_jobs`), and a call the LLM
    didn't answer is retried without waiting.
    """
    values = {
        "database_url": database_url,
        "recalculate_outdated_goals_on_startup": False,
        "run_worker": False,
        "llm_retry_delay_seconds": 0,
        **changes,
    }
    return Settings.model_validate(values)


def make_app(
    settings: Settings,
    grader_model: Model | None = None,
    queue_connector: InMemoryConnector | None = None,
) -> FastAPI:
    """An app whose clock is stopped at `NOW` and whose grading queue is in memory.

    `grader_model` stands in for the LLM that grades. `queue_connector` is the queue of an
    earlier app, for an app that takes over its jobs as a restarted service would.
    """
    app = create_app(
        settings, grader_model=grader_model, queue_connector=queue_connector or InMemoryConnector()
    )
    app.dependency_overrides[utc_now] = lambda: NOW
    return app


def start(
    settings: Settings,
    grader_model: Model | None = None,
    queue_connector: InMemoryConnector | None = None,
) -> TestClient:
    """A client for `make_app`."""
    return TestClient(make_app(settings, grader_model, queue_connector))


def run_queued_jobs(client: TestClient) -> None:
    """Run the jobs the app's queue holds that are due, as its worker would, and return."""
    app = client.app
    assert isinstance(app, FastAPI)
    assert client.portal is not None
    worker = functools.partial(
        app.state.queue.run_worker_async,
        wait=False,
        install_signal_handlers=False,
        listen_notify=False,
    )
    client.portal.call(worker)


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
