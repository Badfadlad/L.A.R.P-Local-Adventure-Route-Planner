# ======================================================================
# OWNER:  Person 4
# PART:   Phase 0 security fixes - database migrations
# STATUS: DONE
# ======================================================================

"""Bring the database up to date on startup (used by the Docker image).

    python scripts/migrate.py

- Database already managed by Alembic        -> `alembic upgrade head`
- Empty database (no application tables)      -> `alembic upgrade head`
- Tables exist but no `alembic_version` table -> refuses and explains the
  one-time manual steps. It never stamps a database by itself.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from alembic import command  # noqa: E402
from sqlalchemy import create_engine, inspect  # noqa: E402

import app.models  # noqa: E402,F401
from app.core.database import Base  # noqa: E402
from app.core.migrations import alembic_config, mask_url  # noqa: E402
from app.core.settings import settings  # noqa: E402

PRE_ALEMBIC_HELP = """\
This database already has tables but was not created by Alembic, so it will not be
changed automatically. Back it up first, then run these once:

    docker compose run --rm backend alembic stamp 0001_baseline
    docker compose run --rm backend alembic upgrade head

(Without Docker, run `alembic stamp 0001_baseline` and `alembic upgrade head`
from the backend folder.) See backend/README.md, "Existing database created before Alembic"."""


def migrate(url: str) -> int:
    """Upgrade the database at `url` if it is safe to. Returns a process exit code."""
    print(f"Database: {mask_url(url)}")
    engine = create_engine(url)
    try:
        tables = set(inspect(engine).get_table_names())
    finally:
        engine.dispose()

    app_tables = tables & set(Base.metadata.tables)
    if "alembic_version" not in tables and app_tables:
        print(PRE_ALEMBIC_HELP)
        return 1

    command.upgrade(alembic_config(url), "head")
    print("Database is up to date.")
    return 0


if __name__ == "__main__":
    sys.exit(migrate(settings.DATABASE_URL))
