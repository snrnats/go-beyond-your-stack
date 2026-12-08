from pathlib import Path

from pydantic_settings import BaseSettings

_REPO_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Service settings, read from environment variables (e.g. `SKILL_GRAPH_PATH`)."""

    skill_graph_path: Path = _REPO_ROOT / "docs" / "example-skill-graph.json"
    # The local database from `docker-compose.yml` (`make db`).
    database_url: str = (
        "postgresql+psycopg://gbys:gbys@localhost:5433/gbys"  # pragma: allowlist secret
    )
