import json

import pytest
from fastapi.testclient import TestClient

from go_beyond_your_stack.main import create_app
from go_beyond_your_stack.settings import Settings


@pytest.fixture
def settings(tmp_path, graph_data) -> Settings:
    """Settings that point at `graph_data` written to a temporary file."""
    path = tmp_path / "skill-graph.json"
    path.write_text(json.dumps(graph_data), encoding="utf-8")
    return Settings(skill_graph_path=path)


@pytest.fixture
def client(settings):
    with TestClient(create_app(settings)) as client:
        yield client
