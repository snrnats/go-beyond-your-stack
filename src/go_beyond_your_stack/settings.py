from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings

_REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Service settings, read from environment variables (e.g. `SKILL_GRAPH_PATH`)."""

    skill_graph_path: Path = _REPO_ROOT / "docs" / "example-skill-graph.json"
    # The local database from `docker-compose.yml` (`make db`).
    database_url: str = (
        "postgresql+psycopg://gbys:gbys@localhost:5433/gbys"  # pragma: allowlist secret
    )
    # C9: recalculate active goals built from another graph version when the service starts.
    recalculate_outdated_goals_on_startup: bool = True
    # Check length: how many MC and EB questions a skill check has (core-capabilities §6).
    check_length_mc: int = Field(default=2, ge=0)
    check_length_eb: int = Field(default=3, ge=0)
