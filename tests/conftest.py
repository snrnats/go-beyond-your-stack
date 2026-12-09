import os
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from uuid import uuid4

import pydantic_ai.models
import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool

from go_beyond_your_stack.settings import Settings
from go_beyond_your_stack.skill_graph.graph import SkillGraph
from go_beyond_your_stack.skill_graph.loader import parse_skill_graph
from tests.skill_graph_levels import LEVELS

REPO_ROOT = Path(__file__).resolve().parents[1]

# No test reaches a real LLM: the grader runs on the scripted models of `tests/grader_models.py`.
pydantic_ai.models.ALLOW_MODEL_REQUESTS = False
# Nor does it send traces to Phoenix: an empty endpoint turns tracing off.
os.environ["PHOENIX_COLLECTOR_ENDPOINT"] = ""


@contextmanager
def _database(name: str, template: str | None = None) -> Generator[str]:
    """Create a database, migrated or copied from `template`, yield its URL, then drop it.

    It lives on the server of `Settings().database_url` (the `make infra` one by default). Callers
    add a random suffix to `name` to keep test runs from other checkouts on the same server apart.
    """
    server = make_url(Settings().database_url)
    admin = create_engine(server, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    copy = f' TEMPLATE "{template}"' if template else ""
    try:
        with admin.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{name}"{copy}'))
    except OperationalError as error:
        admin.dispose()
        pytest.fail(
            f"PostgreSQL is not reachable at {server}. Start it with `make infra`.\n{error}",
            pytrace=False,
        )

    url = server.set(database=name).render_as_string(hide_password=False)
    try:
        if not template:
            config = Config(REPO_ROOT / "alembic.ini")
            config.set_main_option("sqlalchemy.url", url)
            config.attributes["configure_logger"] = False
            command.upgrade(config, "head")
        yield url
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture(scope="session")
def database_url(worker_id: str) -> Iterator[str]:
    """A migrated database for this xdist worker, created once per test session."""
    with _database(f"gbys_test_{worker_id}_{uuid4().hex[:8]}") as url:
        yield url


@pytest.fixture(scope="session")
def empty_database(worker_id: str) -> Iterator[str]:
    """The name of a migrated database for this xdist worker that no test writes to."""
    with _database(f"gbys_empty_{worker_id}_{uuid4().hex[:8]}") as url:
        yield str(make_url(url).database)


@pytest.fixture
def private_database_url(empty_database) -> Iterator[str]:
    """An empty migrated database for this test alone, copied from `empty_database`.

    For tests whose writes reach every user's data, such as recalculating outdated goals (C9),
    so they neither change nor see what other tests left behind.
    """
    with _database(f"{empty_database}_{uuid4().hex[:8]}", template=empty_database) as url:
        yield url


@pytest.fixture
def user_id() -> str:
    """A user id no other test uses, so tests that write share no data."""
    return f"test-user-{uuid4().hex}"


@pytest.fixture
def graph_data() -> dict:
    """A small valid Skill Graph file (fresh per test): JavaScript, TypeScript and Node.js."""
    return {
        "version": "tiny-1",
        "levels": deepcopy(LEVELS),
        "nodes": [
            {"id": 1, "name": "JavaScript"},
            {"id": 2, "name": "TypeScript"},
            {"id": 3, "name": "Node.js"},
        ],
        "prerequisites": [
            {"skill": 2, "requires": 1, "minLevel": 2, "_": "TypeScript needs JavaScript"},
            {"skill": 3, "requires": 1, "minLevel": 2},
        ],
        "transfers": [
            {"from": 1, "to": 2, "strength": "strong", "reason": "Same runtime", "_": "JS -> TS"},
        ],
        "goalTemplates": [
            {
                "id": "backend-node",
                "kind": "role",
                "name": "Backend Node.js engineer",
                "target": [{"skill": 3, "level": 3}, {"skill": 2, "level": 2}],
            },
        ],
        "topics": [
            {"id": "ts-types", "skill": 2, "level": 1, "order": 2, "title": "Types", "minutes": 20},
            {
                "id": "ts-why",
                "skill": 2,
                "level": 1,
                "order": 1,
                "title": "Why TypeScript",
                "minutes": 15,
                "summary": "What types buy you",
                "resources": [{"url": "https://www.typescriptlang.org/docs/", "title": "Docs"}],
            },
        ],
    }


@pytest.fixture
def skill_graph(graph_data) -> SkillGraph:
    return parse_skill_graph(graph_data)
