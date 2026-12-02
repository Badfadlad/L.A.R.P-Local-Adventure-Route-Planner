# ======================================================================
# OWNER:  Person 4
# PART:   Phase 0 security fixes - database migrations
# STATUS: DONE
# ======================================================================

"""Helpers shared by the app, scripts and tests for working with Alembic."""

from pathlib import Path

from alembic.config import Config
from alembic.runtime.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy.engine import Engine, make_url

ALEMBIC_INI = Path(__file__).resolve().parents[3] / "alembic.ini"


def alembic_config(url: str | None = None) -> Config:
    """Alembic config for backend/alembic.ini. `url` overrides DATABASE_URL."""
    config = Config(str(ALEMBIC_INI))
    config.set_main_option("script_location", str(ALEMBIC_INI.parent / "migrations"))
    if url:
        # Config values go through %-interpolation.
        config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    return config


def head_revision() -> str:
    return ScriptDirectory.from_config(alembic_config()).get_current_head()


def current_revision(engine: Engine) -> str | None:
    with engine.connect() as connection:
        return MigrationContext.configure(connection).get_current_revision()


def is_in_memory_sqlite(url: str) -> bool:
    parsed = make_url(url)
    return parsed.get_backend_name() == "sqlite" and parsed.database in (None, "", ":memory:")


def mask_url(url: str) -> str:
    """The database URL with any password hidden, safe to print."""
    return make_url(url).render_as_string(hide_password=True)


def check_database_is_current(engine: Engine) -> None:
    """Raise RuntimeError unless the database is at the latest migration."""
    current, head = current_revision(engine), head_revision()
    if current != head:
        raise RuntimeError(
            f"Database is at revision {current} but the code expects {head}. "
            "Run `alembic upgrade head` from backend/ (back up first). "
            "Pre-Alembic database? See backend/README.md."
        )
