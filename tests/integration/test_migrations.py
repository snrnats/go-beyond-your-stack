from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, text
from sqlalchemy.pool import NullPool

from go_beyond_your_stack.db import Base
from go_beyond_your_stack.goals import models as goals_models
from go_beyond_your_stack.skill_checks import models as skill_checks_models
from go_beyond_your_stack.skills import models as skills_models
from go_beyond_your_stack.users import models as users_models
from tests.conftest import REPO_ROOT

del goals_models, skill_checks_models, skills_models, users_models  # imported for their tables only


def not_procrastinate(name, type_, _parent_names) -> bool:
    """Procrastinate's own schema defines its tables (revision 0004); no model does."""
    return not (type_ == "table" and name.startswith("procrastinate_"))


def test_migrations_match_the_models(database_url):
    engine = create_engine(database_url, poolclass=NullPool)
    options = {"compare_server_default": True, "include_name": not_procrastinate}
    with engine.connect() as connection:
        diff = compare_metadata(MigrationContext.configure(connection, opts=options), Base.metadata)
    engine.dispose()

    assert diff == []


# Everything Procrastinate keeps in the database: its tables, its functions and its types.
_PROCRASTINATE_OBJECTS = text(
    """
    SELECT
        (SELECT count(*) FROM pg_class WHERE relname LIKE 'procrastinate\\_%'),
        (SELECT count(*) FROM pg_proc WHERE proname LIKE 'procrastinate\\_%'),
        (SELECT count(*) FROM pg_type WHERE typname LIKE 'procrastinate\\_%')
    """
)


def test_the_queue_and_the_answers_migrate_down_and_up_again(private_database_url):
    # Revision 0004 drops Procrastinate's schema with a script written by hand.
    config = Config(REPO_ROOT / "alembic.ini")
    config.set_main_option("sqlalchemy.url", private_database_url)
    config.attributes["configure_logger"] = False
    engine = create_engine(private_database_url, poolclass=NullPool)
    options = {"compare_server_default": True, "include_name": not_procrastinate}

    def procrastinate_objects() -> tuple[int, int, int]:
        with engine.connect() as connection:
            tables, functions, types = connection.execute(_PROCRASTINATE_OBJECTS).one()
        return tables, functions, types

    at_head = procrastinate_objects()
    command.downgrade(config, "0003")
    at_0003 = procrastinate_objects()
    with engine.connect() as connection:
        verifications = connection.scalar(text("SELECT to_regclass('verifications')"))
    command.upgrade(config, "head")
    with engine.connect() as connection:
        diff = compare_metadata(MigrationContext.configure(connection, opts=options), Base.metadata)
    back_at_head = procrastinate_objects()
    engine.dispose()

    assert all(at_head)
    assert at_0003 == (0, 0, 0)
    assert verifications is None
    assert back_at_head == at_head
    assert diff == []
