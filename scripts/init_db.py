"""Database initialization command: python -m scripts.init_db."""

from pathlib import Path

from alembic.config import Config

from alembic import command
from queuemind.config import get_settings


def initialize_database(database_url: str | None = None) -> None:
    """Apply all Alembic migrations to initialize the database."""
    repo_root = Path(__file__).resolve().parent.parent
    alembic_cfg = Config(str(repo_root / "alembic.ini"))
    alembic_cfg.set_main_option("script_location", str(repo_root / "alembic"))
    url = database_url or get_settings().database_url
    alembic_cfg.set_main_option("sqlalchemy.url", url)
    command.upgrade(alembic_cfg, "head")


def main() -> None:
    settings = get_settings()
    initialize_database(settings.database_url)
    print(f"Initialized database at {settings.database_url} (migrated to head).")


if __name__ == "__main__":
    main()
