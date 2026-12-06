"""Refresh token cookie: login sets it, /auth/refresh swaps it once, logout deletes it."""

import pytest

from app.models import RefreshToken

LOGIN, REFRESH, LOGOUT = "/api/v1/auth/login", "/api/v1/auth/refresh", "/api/v1/auth/logout"


@pytest.fixture(autouse=True)
def https(client):
    client.base_url = "https://testserver"  # the cookie is Secure, so it is only sent over https


def log_in(client):
    return client.post(LOGIN, data={"username": "nutsa", "password": "password123"})


def test_login_sets_httponly_secure_cookie_and_keeps_token_out_of_body(client, user):
    response = log_in(client)
    cookie = next(h for h in response.headers.get_list("set-cookie") if h.startswith("larp_refresh")).lower()
    assert "httponly" in cookie and "secure" in cookie and "samesite=strict" in cookie
    assert set(response.json()) == {"access_token", "token_type"}


def test_token_is_stored_hashed(client, db, user):
    log_in(client)
    assert db.query(RefreshToken).one().token_hash != client.cookies.get("larp_refresh")


def test_refresh_gives_new_access_token_and_new_cookie(client, user):
    log_in(client)
    old = client.cookies.get("larp_refresh")
    response = client.post(REFRESH)
    assert response.status_code == 200 and response.json()["access_token"]
    assert client.cookies.get("larp_refresh") != old


def test_old_cookie_cannot_be_reused(client, user):
    log_in(client)
    old = client.cookies.get("larp_refresh")
    client.post(REFRESH)
    assert client.post(REFRESH, headers={"Cookie": f"larp_refresh={old}"}).status_code == 401


def test_refresh_without_or_with_bad_cookie_is_401(client):
    assert client.post(REFRESH).status_code == 401
    assert client.post(REFRESH, headers={"Cookie": "larp_refresh=nope"}).status_code == 401


def test_logout_deletes_session(client, db, user):
    log_in(client)
    old = client.cookies.get("larp_refresh")
    assert client.post(LOGOUT).status_code == 204
    assert db.query(RefreshToken).count() == 0
    assert client.post(REFRESH, headers={"Cookie": f"larp_refresh={old}"}).status_code == 401
