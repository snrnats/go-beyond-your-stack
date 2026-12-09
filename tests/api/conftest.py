import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from sqlalchemy.pool import NullPool

from go_beyond_your_stack.settings import Settings
from go_beyond_your_stack.skill_checks.models import QuestionRow
from tests.api.helpers import make_settings, start
from tests.grader_models import all_met
from tests.question_bank import questions


@pytest.fixture
def settings(tmp_path, graph_data, database_url) -> Settings:
    """Settings that point at `graph_data` written to a temporary file and the test database."""
    path = tmp_path / "skill-graph.json"
    path.write_text(json.dumps(graph_data), encoding="utf-8")
    return make_settings(database_url, skill_graph_path=path)


@pytest.fixture
def client(settings):
    with start(settings) as client:
        yield client


@pytest.fixture
def example_client(database_url):
    """On the real example graph, for the acceptance tests that name real skills. The LLM that
    grades is a model that finds every Criterion met."""
    with start(make_settings(database_url), all_met()) as client:
        yield client


@pytest.fixture
def fill_bank(database_url):
    """Saves bank questions for an increment and returns them in the order a new user is served
    them. Nothing in the API fills the Question Bank yet.

    The bank is shared by every test of an xdist worker: fill it for skills no other test uses.
    """
    engine = create_engine(database_url, poolclass=NullPool)

    def fill(skill: int, level: int = 1, *, mc: int = 2, eb: int = 3) -> list[QuestionRow]:
        rows = questions(skill, level, mc=mc, eb=eb)
        with Session(engine, expire_on_commit=False) as session, session.begin():
            session.add_all(rows)
        return rows

    yield fill
    engine.dispose()
