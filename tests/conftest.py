from collections.abc import Iterator
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import NullPool

from go_beyond_your_stack.settings import Settings
from go_beyond_your_stack.skill_graph.graph import SkillGraph
from go_beyond_your_stack.skill_graph.loader import parse_skill_graph

REPO_ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="session")
def database_url(worker_id: str) -> Iterator[str]:
    """A migrated database for this xdist worker, created once per test session and then dropped.

    It lives on the server of `Settings().database_url` (the `make db` one by default). The
    random suffix keeps test runs from other checkouts on the same server apart.
    """
    server = make_url(Settings().database_url)
    name = f"gbys_test_{worker_id}_{uuid4().hex[:8]}"
    admin = create_engine(server, isolation_level="AUTOCOMMIT", poolclass=NullPool)
    try:
        with admin.connect() as connection:
            connection.execute(text(f'CREATE DATABASE "{name}"'))
    except OperationalError as error:
        admin.dispose()
        pytest.fail(
            f"PostgreSQL is not reachable at {server}. Start it with `make db`.\n{error}",
            pytrace=False,
        )

    url = server.set(database=name).render_as_string(hide_password=False)
    config = Config(REPO_ROOT / "alembic.ini")
    config.set_main_option("sqlalchemy.url", url)
    config.attributes["configure_logger"] = False
    try:
        command.upgrade(config, "head")
        yield url
    finally:
        with admin.connect() as connection:
            connection.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture
def user_id() -> str:
    """A user id no other test uses, so tests that write share no data."""
    return f"test-user-{uuid4().hex}"


@pytest.fixture
def graph_data() -> dict:
    """A small valid Skill Graph file (fresh per test): JavaScript, TypeScript and Node.js."""
    return {
        "version": "tiny-1",
        "levels": {"0": "None", "1": "Aware", "2": "Working", "3": "Proficient", "4": "Expert"},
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
