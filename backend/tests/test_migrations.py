# ======================================================================
# OWNER:  Person 4
# PART:   Phase 0 security fixes - tests
# STATUS: DONE
# ======================================================================

"""Alembic migration tests. Every test uses its own SQLite file under tmp_path."""

import importlib.util
import os
import secrets
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.runtime.migration import MigrationContext
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import make_url

import app.models  # noqa: F401
from app.core.database import Base
from app.models.enums import PlaceCategory, TransportMode, TripStatus
from app.core.migrations import (
    alembic_config,
    check_database_is_current,
    current_revision,
    head_revision,
    is_in_memory_sqlite,
    mask_url,
)

TABLES = ["users", "places", "trips", "trip_stops", "bookmarks", "reviews"]


@pytest.fixture()
def url(tmp_path):
    return f"sqlite:///{(tmp_path / 'test.db').as_posix()}"


@pytest.fixture()
def engine(url):
    engine = create_engine(url)
    yield engine
    engine.dispose()


def counts(engine):
    with engine.connect() as conn:
        return {t: conn.execute(text(f"SELECT COUNT(*) FROM {t}")).scalar() for t in TABLES}


def insert_sample_rows(engine):
    with engine.begin() as conn:
        conn.execute(text(
            "INSERT INTO users (id, username, email, hashed_password, created_at) "
            "VALUES (1, 'u1', 'u1@example.com', 'x', '2026-01-01 00:00:00')"
        ))
        conn.execute(text(
            "INSERT INTO places (id, name, category, city, estimated_cost, created_at) "
            "VALUES (1, 'Park', 'park', 'San Diego', 0, '2026-01-01 00:00:00')"
        ))
        conn.execute(text(
            "INSERT INTO trips (id, user_id, name, transport_mode, status, created_at, updated_at) "
            "VALUES (1, 1, 'Trip', 'walking', 'planned', '2026-01-01 00:00:00', '2026-01-01 00:00:00')"
        ))
        conn.execute(text("INSERT INTO trip_stops (id, trip_id, place_id, position) VALUES (1, 1, 1, 1)"))
        conn.execute(text(
            "INSERT INTO bookmarks (id, user_id, place_id, created_at) VALUES (1, 1, 1, '2026-01-01 00:00:00')"
        ))
        conn.execute(text(
            "INSERT INTO reviews (id, user_id, place_id, trip_id, rating, created_at) "
            "VALUES (1, 1, 1, 1, 5, '2026-01-01 00:00:00')"
        ))


def test_upgrade_empty_database_matches_models(url, engine):
    command.upgrade(alembic_config(url), "head")
    inspector = inspect(engine)
    assert set(TABLES) | {"alembic_version"} <= set(inspector.get_table_names())
    column = next(c for c in inspector.get_columns("users") if c["name"] == "is_admin")
    assert column["nullable"] is False
    with engine.connect() as conn:
        diffs = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
    assert diffs == []


def test_upgrade_downgrade_keeps_data(url, engine):
    config = alembic_config(url)
    command.upgrade(config, "0001_baseline")
    insert_sample_rows(engine)
    expected = counts(engine)
    assert all(n == 1 for n in expected.values())

    command.upgrade(config, "head")
    assert counts(engine) == expected
    with engine.connect() as conn:
        assert conn.execute(text("SELECT is_admin FROM users WHERE id = 1")).scalar() == 0

    command.downgrade(config, "0001_baseline")
    assert counts(engine) == expected
    assert "is_admin" not in {c["name"] for c in inspect(engine).get_columns("users")}

    command.upgrade(config, "head")
    assert counts(engine) == expected


def test_pre_alembic_database_can_be_stamped_then_upgraded(url, engine):
    config = alembic_config(url)
    command.upgrade(config, "0001_baseline")
    insert_sample_rows(engine)
    expected = counts(engine)
    with engine.begin() as conn:
        conn.execute(text("DROP TABLE alembic_version"))  # now looks like an old create_all database

    command.stamp(config, "0001_baseline")
    command.upgrade(config, "head")
    assert "is_admin" in {c["name"] for c in inspect(engine).get_columns("users")}
    assert counts(engine) == expected


def test_downgrade_to_base_removes_application_tables(url, engine):
    config = alembic_config(url)
    command.upgrade(config, "head")
    command.downgrade(config, "base")
    assert not set(TABLES) & set(inspect(engine).get_table_names())


def test_check_database_is_current(url, engine):
    config = alembic_config(url)
    command.upgrade(config, "0001_baseline")
    with pytest.raises(RuntimeError, match="alembic upgrade head"):
        check_database_is_current(engine)
    command.upgrade(config, "head")
    check_database_is_current(engine)
    assert current_revision(engine) == head_revision() == "0003_google_source_transport"


def test_url_helpers():
    assert is_in_memory_sqlite("sqlite://")
    assert is_in_memory_sqlite("sqlite:///:memory:")
    assert not is_in_memory_sqlite("sqlite:///./larp.db")
    assert "secret" not in mask_url("postgresql+psycopg://larp:secret@db:5432/larp")


def _load_migrate_script():
    path = Path(__file__).resolve().parents[1] / "scripts" / "migrate.py"
    spec = importlib.util.spec_from_file_location("script_migrate", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_migrate_script_upgrades_fresh_database(url, engine):
    assert _load_migrate_script().migrate(url) == 0
    assert current_revision(engine) == head_revision()
    # Running it again is harmless.
    assert _load_migrate_script().migrate(url) == 0


def test_migrate_script_refuses_pre_alembic_database(url, engine, capsys):
    Base.metadata.create_all(bind=engine)  # what the old init_db() did
    assert _load_migrate_script().migrate(url) == 1
    assert "alembic stamp 0001_baseline" in capsys.readouterr().out
    assert "alembic_version" not in inspect(engine).get_table_names()


# --- PostgreSQL -----------------------------------------------------------------
# Runs only when LARP_TEST_POSTGRES_URL points at a PostgreSQL *server*
# (e.g. postgresql+psycopg://larp:pw@db:5432/larp). The database named in that URL
# is never migrated: a scratch database is created, used, and dropped.

POSTGRES_URL = os.environ.get("LARP_TEST_POSTGRES_URL")


@pytest.fixture()
def pg_url():
    base = make_url(POSTGRES_URL)
    name = f"larp_migtest_{secrets.token_hex(6)}"
    admin = create_engine(base, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    try:
        yield base.set(database=name).render_as_string(hide_password=False)
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def _pg_enum_labels(conn):
    rows = conn.execute(text(
        "SELECT t.typname, e.enumlabel FROM pg_type t JOIN pg_enum e ON e.enumtypid = t.oid "
        "ORDER BY t.typname, e.enumsortorder"
    )).all()
    result = {}
    for typname, label in rows:
        result.setdefault(typname, []).append(label)
    return result


@pytest.mark.skipif(not POSTGRES_URL, reason="LARP_TEST_POSTGRES_URL is not set")
def test_postgres_migrations_upgrade_downgrade_upgrade(pg_url):
    config = alembic_config(pg_url)
    engine = create_engine(pg_url)
    try:
        command.upgrade(config, "head")
        assert current_revision(engine) == head_revision()

        with engine.connect() as conn:
            diffs = compare_metadata(MigrationContext.configure(conn, opts={"compare_type": True}), Base.metadata)
            assert diffs == []

            names = {
                row[0]
                for row in conn.execute(
                    text("SELECT conname FROM pg_constraint WHERE conrelid = 'places'::regclass")
                )
            }
            assert {
                "uq_places_google_place_id", "ck_places_source", "ck_places_local_has_name",
                "ck_places_google_has_id", "ck_places_google_no_content",
            } <= names
            assert conn.execute(
                text("SELECT is_nullable FROM information_schema.columns WHERE table_name = 'trips' AND column_name = 'transport_cost'")
            ).scalar() == "YES"
            labels = _pg_enum_labels(conn)
            assert labels["placecategory"] == [m.value for m in PlaceCategory]
            assert labels["transportmode"] == [m.value for m in TransportMode]
            assert labels["tripstatus"] == [m.value for m in TripStatus]

            nullable, default = conn.execute(text(
                "SELECT is_nullable, column_default FROM information_schema.columns "
                "WHERE table_name = 'users' AND column_name = 'is_admin'"
            )).one()
            assert nullable == "NO"
            assert default is not None and "false" in default.lower()

        with engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO users (id, username, email, hashed_password, created_at) "
                "VALUES (1, 'u1', 'u1@example.com', 'x', now())"
            ))
        with engine.connect() as conn:
            assert conn.execute(text("SELECT is_admin FROM users WHERE id = 1")).scalar() is False

        command.downgrade(config, "base")
        with engine.connect() as conn:
            assert _pg_enum_labels(conn) == {}
        assert set(inspect(engine).get_table_names()) <= {"alembic_version"}

        command.upgrade(config, "head")
        assert current_revision(engine) == head_revision()
    finally:
        engine.dispose()


GOOGLE_ROW = (
    "INSERT INTO places (category, estimated_cost, created_at, source, google_place_id, latitude, longitude) "
    "VALUES ('other', 0, '2026-01-01 00:00:00', 'google', 'g-123', 1.0, 2.0)"
)


def test_0003_upgrade_keeps_existing_rows_as_local(url, engine):
    config = alembic_config(url)
    command.upgrade(config, "0002_user_is_admin")
    insert_sample_rows(engine)
    expected = counts(engine)

    command.upgrade(config, "0003_google_source_transport")
    assert counts(engine) == expected
    with engine.connect() as conn:
        assert conn.execute(text("SELECT source, google_place_id, name, city FROM places")).one() == (
            "local", None, "Park", "San Diego",
        )
        assert conn.execute(text("SELECT transport_cost FROM trips")).scalar() is None
        assert conn.execute(text("SELECT COUNT(*) FROM trip_stops WHERE place_id = 1")).scalar() == 1
        assert conn.execute(text("SELECT COUNT(*) FROM bookmarks")).scalar() == 1
        assert conn.execute(text("SELECT COUNT(*) FROM reviews")).scalar() == 1


def test_0003_check_constraints_reject_bad_rows(url, engine):
    command.upgrade(alembic_config(url), "head")
    bad_rows = [
        # a google row carrying content
        GOOGLE_ROW.replace("source, google_place_id", "name, source, google_place_id").replace(
            "VALUES ('other'", "VALUES ('Name', 'other'"
        ).replace("'google', 'g-123'", "'google', 'g-123'"),
        GOOGLE_ROW.replace("source, google_place_id", "address, source, google_place_id").replace(
            "VALUES ('other'", "VALUES ('1 Main', 'other'"
        ),
        # a google row without an id
        GOOGLE_ROW.replace("'g-123'", "NULL"),
        # a local row without a name
        "INSERT INTO places (category, city, estimated_cost, created_at) "
        "VALUES ('park', 'San Diego', 0, '2026-01-01 00:00:00')",
        # an unknown source
        "INSERT INTO places (name, category, city, estimated_cost, created_at, source) "
        "VALUES ('N', 'park', 'C', 0, '2026-01-01 00:00:00', 'bing')",
    ]
    for sql in bad_rows:
        with pytest.raises(Exception, match="(?i)constraint"):
            with engine.begin() as conn:
                conn.execute(text(sql))
    with engine.begin() as conn:
        conn.execute(text(GOOGLE_ROW))  # the valid form is accepted
    with pytest.raises(Exception, match="(?i)unique|constraint"):
        with engine.begin() as conn:
            conn.execute(text(GOOGLE_ROW))  # duplicate google_place_id


def test_0003_downgrade_with_a_google_row_then_upgrade_again(url, engine):
    config = alembic_config(url)
    command.upgrade(config, "head")
    insert_sample_rows(engine)
    with engine.begin() as conn:
        conn.execute(text(GOOGLE_ROW))
        conn.execute(text("INSERT INTO trip_stops (id, trip_id, place_id, position) VALUES (2, 1, 2, 2)"))

    command.downgrade(config, "0002_user_is_admin")
    columns = {c["name"] for c in inspect(engine).get_columns("places")}
    assert not columns & {"source", "google_place_id", "provider_refreshed_at"}
    assert "transport_cost" not in {c["name"] for c in inspect(engine).get_columns("trips")}
    with engine.connect() as conn:
        assert conn.execute(text("SELECT name, city FROM places WHERE id = 2")).one() == ("Google place", "Unknown")
        assert conn.execute(text("SELECT COUNT(*) FROM trip_stops")).scalar() == 2
    assert next(c for c in inspect(engine).get_columns("places") if c["name"] == "name")["nullable"] is False

    command.upgrade(config, "head")
    assert current_revision(engine) == head_revision()
    with engine.connect() as conn:
        assert conn.execute(text("SELECT COUNT(*) FROM places WHERE source = 'local'")).scalar() == 2
