"""Alembic environment: migrates `Settings().database_url`, or the URL a caller sets (tests)."""

from logging.config import fileConfig

from alembic import context
from sqlalchemy import create_engine, pool

from go_beyond_your_stack.db import Base
from go_beyond_your_stack.goals import models as goals_models
from go_beyond_your_stack.settings import Settings
from go_beyond_your_stack.skill_checks import models as skill_checks_models
from go_beyond_your_stack.skills import models as skills_models
from go_beyond_your_stack.users import models as users_models

config = context.config
if config.config_file_name and config.attributes.get("configure_logger", True):
    fileConfig(config.config_file_name)

# Imported for their tables only.
del goals_models, skill_checks_models, skills_models, users_models
target_metadata = Base.metadata
database_url = config.get_main_option("sqlalchemy.url") or Settings().database_url


def include_name(name: str | None, type_: str, _parent_names: object) -> bool:
    """Leave the tables of Procrastinate out of the comparison with the models: its own schema
    defines them (revision 0004), and no model does.
    """
    return not (type_ == "table" and name is not None and name.startswith("procrastinate_"))


def run_migrations_offline() -> None:
    context.configure(
        url=database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        include_name=include_name,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    engine = create_engine(database_url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        context.configure(
            connection=connection, target_metadata=target_metadata, include_name=include_name
        )
        with context.begin_transaction():
            context.run_migrations()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
