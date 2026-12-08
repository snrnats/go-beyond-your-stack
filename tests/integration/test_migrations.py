from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine
from sqlalchemy.pool import NullPool

from go_beyond_your_stack.db import Base
from go_beyond_your_stack.goals import models as goals_models
from go_beyond_your_stack.skill_checks import models as skill_checks_models
from go_beyond_your_stack.skills import models as skills_models
from go_beyond_your_stack.users import models as users_models

del goals_models, skill_checks_models, skills_models, users_models  # imported for their tables only


def test_migrations_match_the_models(database_url):
    engine = create_engine(database_url, poolclass=NullPool)
    with engine.connect() as connection:
        diff = compare_metadata(
            MigrationContext.configure(connection, opts={"compare_server_default": True}),
            Base.metadata,
        )
    engine.dispose()

    assert diff == []
