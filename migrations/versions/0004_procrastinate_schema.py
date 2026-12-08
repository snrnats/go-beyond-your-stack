"""The grading queue: the tables, types and functions of Procrastinate.

This installs the schema of Procrastinate 3.12, as that version ships it; `pyproject.toml`
keeps the dependency in the 3.12 series, so the revision does the same wherever it runs. An
upgrade of Procrastinate that changes its schema needs a new revision here that applies its
delta migrations (`procrastinate.contrib.alembic`), together with the wider version range.

Revision ID: 0004
Revises: 0003
Create Date: 2026-12-08
"""

from collections.abc import Sequence

from procrastinate.contrib.alembic.migrations_utils import execute_script
from procrastinate.schema import SchemaManager

revision: str = "0004"
down_revision: str | None = "0003"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

# Everything Procrastinate created is named `procrastinate_…`. Dropping its tables takes their
# triggers and the functions that return their rows; then its other functions and its types go.
_DROP_SCHEMA = r"""
DROP TABLE IF EXISTS
    procrastinate_events, procrastinate_periodic_defers, procrastinate_jobs, procrastinate_workers
    CASCADE;
DO $$
DECLARE
    routine regprocedure;
    type_name name;
BEGIN
    FOR routine IN
        SELECT oid::regprocedure FROM pg_proc
        WHERE pronamespace = current_schema()::regnamespace AND proname LIKE 'procrastinate\_%'
    LOOP
        EXECUTE format('DROP FUNCTION %s CASCADE', routine);
    END LOOP;
    FOR type_name IN
        SELECT typname FROM pg_type
        WHERE typnamespace = current_schema()::regnamespace AND typname LIKE 'procrastinate\_%'
    LOOP
        EXECUTE format('DROP TYPE %I CASCADE', type_name);
    END LOOP;
END $$;
"""


def upgrade() -> None:
    execute_script(SchemaManager.get_schema())


def downgrade() -> None:
    execute_script(_DROP_SCHEMA)
