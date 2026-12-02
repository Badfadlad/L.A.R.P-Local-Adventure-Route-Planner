# ======================================================================
# OWNER:  Person 4
# PART:   Phase 0 security fixes - database migrations
# STATUS: DONE
# ======================================================================

"""Alembic environment.

The URL is taken from the alembic config (`sqlalchemy.url`) when set (tests do
this), otherwise from `DATABASE_URL` in the app settings.
"""

import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import create_engine, pool, text

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import app.models  # noqa: E402,F401  (registers every table on Base)
from app.core.database import Base  # noqa: E402
from app.core.settings import settings  # noqa: E402

config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name, disable_existing_loggers=False)

target_metadata = Base.metadata


def _url() -> str:
    return config.get_main_option("sqlalchemy.url") or settings.DATABASE_URL


def run_migrations_offline() -> None:
    url = _url()
    context.configure(
        url=url,
        target_metadata=target_metadata,
        literal_binds=True,
        render_as_batch=url.startswith("sqlite"),
        compare_type=True,
        dialect_opts={"paramstyle": "named"},
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    url = _url()
    is_sqlite = url.startswith("sqlite")
    engine = create_engine(url, poolclass=pool.NullPool)
    with engine.connect() as connection:
        if is_sqlite:
            # SQLite batch migrations rebuild tables (drop + recreate). With foreign
            # keys on, dropping a parent table would cascade-delete child rows.
            # The pragma only works outside a transaction, so set it first.
            connection.execute(text("PRAGMA foreign_keys=OFF"))
            connection.commit()
            if connection.execute(text("PRAGMA foreign_keys")).scalar() != 0:
                raise RuntimeError("Could not disable SQLite foreign keys for the migration; aborting.")
        context.configure(
            connection=connection,
            target_metadata=target_metadata,
            render_as_batch=is_sqlite,
            compare_type=True,
        )
        with context.begin_transaction():
            context.run_migrations()
        # SQLite runs DDL outside a transaction, so commit what is left (the version row).
        connection.commit()
    engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
