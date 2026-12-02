# ======================================================================
# OWNER:  Person 1 (Anay) + Person 4
# PART:   Part 6 - Testing
# STATUS: Test DB fixture DONE by Person 1 / API test setup DONE by Person 4
# ======================================================================

"""Shared pytest fixtures.

`db`           a fresh, empty in-memory SQLite database for each test
`client`       a TestClient for calling the API; it uses `db`
`user`         a saved user (username "nutsa", password "password123")
`auth_headers` an `Authorization: Bearer <token>` header for `user`
`admin_user`   a saved user with is_admin set ("admin", password "password123")
`admin_headers` an `Authorization: Bearer <token>` header for `admin_user`
"""

import ipaddress
import logging
import os
import secrets
import socket

# Must run before any `app` import: settings are read once at import time.
# Never use the developer's real .env values or database in tests.
os.environ["SECRET_KEY"] = secrets.token_urlsafe(48)
os.environ["DATABASE_URL"] = "sqlite://"
# Real external-service keys (shell or backend/.env) must never reach the tests.
for _name in ("GOOGLE_MAPS_SERVER_KEY", "GOOGLE_MAPS_BROWSER_KEY", "ANTHROPIC_API_KEY"):
    os.environ[_name] = ""
os.environ["EXTERNAL_APIS_ENABLED"] = "true"

import httpx  # noqa: E402
import httpx2  # noqa: E402  (the Anthropic SDK's HTTP library)
import pytest  # noqa: E402
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

import app.models  # noqa: F401  (registers all tables)
from app.core.auth import create_access_token, hash_password
from app.core.database import Base, get_db
from app.core.settings import settings
from app.integrations import usage
from app.services import recommend as recommend_service
from app.services import google_places as google_places_service
from app.main import app
from app.models import User


@pytest.fixture()
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    TestingSession = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    session = TestingSession()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(bind=engine)
        engine.dispose()


# --- API test setup (Person 4) ------------------------------------------


@pytest.fixture()
def client(db):
    """A TestClient whose requests use the test `db` instead of the real larp.db."""
    app.dependency_overrides[get_db] = lambda: db
    # Not used as `with TestClient(...)`, so the startup event only runs
    # the migration-version check, which is skipped for in-memory SQLite anyway.
    yield TestClient(app)
    app.dependency_overrides.clear()


@pytest.fixture()
def user(db):
    """A saved user whose password is `password123`."""
    user = User(username="nutsa", email="nutsa@example.com", hashed_password=hash_password("password123"))
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


@pytest.fixture()
def auth_headers(user):
    """Headers that make a request look like it comes from `user`."""
    token = create_access_token({"sub": str(user.id)})
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def admin_user(db):
    """A saved admin (can create, edit and delete places)."""
    admin = User(
        username="admin", email="admin@example.com", hashed_password=hash_password("password123"), is_admin=True
    )
    db.add(admin)
    db.commit()
    db.refresh(admin)
    return admin


@pytest.fixture()
def admin_headers(admin_user):
    token = create_access_token({"sub": str(admin_user.id)})
    return {"Authorization": f"Bearer {token}"}


# --- External services: no keys, no real network ---------------------------


@pytest.fixture(autouse=True)
def _no_external_services(monkeypatch):
    """Every test starts with no keys configured and a fresh daily call counter."""
    monkeypatch.setattr(settings, "GOOGLE_MAPS_SERVER_KEY", None)
    monkeypatch.setattr(settings, "GOOGLE_MAPS_BROWSER_KEY", None)
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", None)
    monkeypatch.setattr(settings, "EXTERNAL_APIS_ENABLED", True)
    monkeypatch.setattr(settings, "EXTERNAL_DAILY_CALL_CAP", 500)
    # Our console loggers do not propagate in production; let pytest's caplog see them.
    for name in ("app.integrations", "app.recommendations", "app.google"):
        monkeypatch.setattr(logging.getLogger(name), "propagate", True)
    usage.reset()
    recommend_service.limiter.reset()
    google_places_service.forget_recent()
    yield
    usage.reset()
    recommend_service.limiter.reset()
    google_places_service.forget_recent()


def _blocked(*args, **kwargs):
    raise RuntimeError("real network call blocked in tests")


@pytest.fixture(autouse=True)
def _network_guard(monkeypatch):
    """Block real outbound HTTP and non-loopback sockets (httpx.MockTransport still works)."""
    monkeypatch.setattr(httpx.HTTPTransport, "handle_request", _blocked)
    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", _blocked)
    monkeypatch.setattr(httpx2.HTTPTransport, "handle_request", _blocked)
    monkeypatch.setattr(httpx2.AsyncHTTPTransport, "handle_async_request", _blocked)
    real_connect = socket.socket.connect

    def guarded_connect(self, address):
        if isinstance(address, tuple):
            host = address[0]
            try:
                loopback = host == "localhost" or ipaddress.ip_address(host).is_loopback
            except ValueError:
                loopback = False
            if not loopback:
                raise RuntimeError("real network call blocked in tests")
        return real_connect(self, address)

    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
