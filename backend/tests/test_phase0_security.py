# ======================================================================
# OWNER:  Person 4
# PART:   Phase 0 security fixes - tests
# STATUS: DONE
# ======================================================================

"""Admin-only place writes, private emails, current-password checks and SECRET_KEY validation."""

import importlib.util
import traceback
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.core.settings import Settings, get_settings
from app.models import Bookmark, Place, PlaceCategory, Review, Trip, TripStop, User

PLACES = "/api/v1/places"
USERS = "/api/v1/users"
AUTH = "/api/v1/auth"
NEW_PLACE = {"name": "Sunset Cliffs", "category": "viewpoint", "city": "San Diego"}


def load_script(name: str):
    """Import backend/scripts/<name>.py (the folder is not a package)."""
    path = Path(__file__).resolve().parents[1] / "scripts" / f"{name}.py"
    spec = importlib.util.spec_from_file_location(f"script_{name}", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.fixture()
def place(db):
    place = Place(name="Balboa Park", category=PlaceCategory.PARK, city="San Diego", estimated_cost=0)
    db.add(place)
    db.commit()
    return place


# --- C5: admin-only place writes ------------------------------------------


def test_place_writes_without_token_are_401(client, place):
    assert client.post(PLACES, json=NEW_PLACE).status_code == 401
    assert client.patch(f"{PLACES}/{place.id}", json={"estimated_cost": 5}).status_code == 401
    assert client.delete(f"{PLACES}/{place.id}").status_code == 401


def test_place_writes_by_normal_user_are_403(client, auth_headers, place):
    assert client.post(PLACES, headers=auth_headers, json=NEW_PLACE).status_code == 403
    assert client.patch(f"{PLACES}/{place.id}", headers=auth_headers, json={"estimated_cost": 5}).status_code == 403
    assert client.delete(f"{PLACES}/{place.id}", headers=auth_headers).status_code == 403


def test_place_writes_by_admin_succeed(client, admin_headers, place):
    assert client.post(PLACES, headers=admin_headers, json=NEW_PLACE).status_code == 201
    assert client.patch(f"{PLACES}/{place.id}", headers=admin_headers, json={"estimated_cost": 5}).status_code == 200
    assert client.delete(f"{PLACES}/{place.id}", headers=admin_headers).status_code == 204


def test_reading_places_stays_public(client, place):
    assert client.get(PLACES).status_code == 200
    assert client.get(f"{PLACES}/{place.id}").status_code == 200


def test_revoking_admin_takes_effect_on_next_request(client, db, admin_user, admin_headers):
    assert client.post(PLACES, headers=admin_headers, json=NEW_PLACE).status_code == 201
    admin_user.is_admin = False
    db.commit()
    assert client.post(PLACES, headers=admin_headers, json=NEW_PLACE).status_code == 403


def test_delete_place_used_by_trip_stop_is_409(client, db, admin_headers, user, place):
    trip = Trip(user_id=user.id, name="Day")
    trip.stops.append(TripStop(place_id=place.id, position=1))
    db.add(trip)
    db.commit()
    assert client.delete(f"{PLACES}/{place.id}", headers=admin_headers).status_code == 409
    assert db.query(TripStop).count() == 1
    assert db.query(Place).count() == 1


def test_delete_place_used_by_bookmark_is_409(client, db, admin_headers, user, place):
    db.add(Bookmark(user_id=user.id, place_id=place.id))
    db.commit()
    assert client.delete(f"{PLACES}/{place.id}", headers=admin_headers).status_code == 409
    assert db.query(Bookmark).count() == 1


def test_delete_place_used_by_review_is_409(client, db, admin_headers, user, place):
    db.add(Review(user_id=user.id, place_id=place.id, rating=4))
    db.commit()
    assert client.delete(f"{PLACES}/{place.id}", headers=admin_headers).status_code == 409
    assert db.query(Review).count() == 1


def test_is_admin_is_never_in_responses(client, auth_headers, user):
    for response in (
        client.get(f"{AUTH}/me", headers=auth_headers),
        client.get(f"{USERS}/me", headers=auth_headers),
        client.get(f"{USERS}/{user.id}"),
    ):
        assert response.status_code == 200
        assert "is_admin" not in response.json()


def test_make_admin_script_promotes_and_revokes(db, user):
    make_admin = load_script("make_admin")
    assert make_admin.set_admin(db, "nutsa") is True
    db.refresh(user)
    assert user.is_admin is True
    assert make_admin.set_admin(db, "nutsa", admin=False) is True
    db.refresh(user)
    assert user.is_admin is False
    assert make_admin.set_admin(db, "nobody") is False


# --- H6: private email ------------------------------------------------------


def test_public_user_has_no_email(client, user):
    body = client.get(f"{USERS}/{user.id}").json()
    assert "email" not in body
    assert body["username"] == "nutsa"


def test_own_profile_still_has_email(client, auth_headers):
    assert client.get(f"{AUTH}/me", headers=auth_headers).json()["email"] == "nutsa@example.com"
    assert client.get(f"{USERS}/me", headers=auth_headers).json()["email"] == "nutsa@example.com"


# --- H7: current password ---------------------------------------------------


def _patch(client, headers, body):
    return client.patch(f"{USERS}/me", headers=headers, json=body)


def test_email_change_needs_current_password(client, auth_headers):
    missing = _patch(client, auth_headers, {"email": "new@example.com"})
    wrong = _patch(client, auth_headers, {"email": "new@example.com", "current_password": "not-the-password"})
    assert missing.status_code == 400
    assert wrong.status_code == 400
    assert missing.json() == wrong.json()


def test_password_change_needs_current_password(client, auth_headers):
    assert _patch(client, auth_headers, {"password": "brand-new-pass"}).status_code == 400
    wrong = _patch(client, auth_headers, {"password": "brand-new-pass", "current_password": "nope-nope"})
    assert wrong.status_code == 400


def test_password_change_with_correct_current_password(client, auth_headers):
    response = _patch(client, auth_headers, {"password": "brand-new-pass", "current_password": "password123"})
    assert response.status_code == 200
    assert "current_password" not in response.json()
    login = client.post(f"{AUTH}/login", data={"username": "nutsa", "password": "brand-new-pass"})
    assert login.status_code == 200
    old = client.post(f"{AUTH}/login", data={"username": "nutsa", "password": "password123"})
    assert old.status_code == 401


def test_email_change_with_correct_current_password(client, auth_headers):
    response = _patch(client, auth_headers, {"email": "new@example.com", "current_password": "password123"})
    assert response.status_code == 200
    assert response.json()["email"] == "new@example.com"


def test_unchanged_email_needs_no_password(client, auth_headers):
    assert _patch(client, auth_headers, {"email": "nutsa@example.com"}).status_code == 200


def test_profile_text_edits_need_no_password(client, auth_headers):
    body = {"display_name": "Nutsa", "bio": "Hiker", "home_city": "San Diego"}
    response = _patch(client, auth_headers, body)
    assert response.status_code == 200
    assert response.json()["bio"] == "Hiker"


def test_email_taken_with_correct_password_is_409(client, db, auth_headers):
    db.add(User(username="other", email="other@example.com", hashed_password="x"))
    db.commit()
    response = _patch(client, auth_headers, {"email": "other@example.com", "current_password": "password123"})
    assert response.status_code == 409


def test_email_taken_with_wrong_password_is_400_not_409(client, db, auth_headers):
    db.add(User(username="other", email="other@example.com", hashed_password="x"))
    db.commit()
    assert _patch(client, auth_headers, {"email": "other@example.com"}).status_code == 400


# --- C6: SECRET_KEY ---------------------------------------------------------

GOOD_KEY = "k" * 48


def _settings(key):
    return Settings(_env_file=None, SECRET_KEY=key)


def test_good_secret_key_is_accepted():
    assert _settings(GOOD_KEY).SECRET_KEY == GOOD_KEY


@pytest.mark.parametrize(
    "bad",
    [
        "",
        "   ",
        "short-but-unique-value",
        "x" * 31,
        "CHANGE-ME",
        "dev-only-secret-change-me",
        "replace-with-a-long-random-string",
        "Replace-With-A-Long-Random-String",
    ],
)
def test_bad_secret_keys_are_rejected_without_echoing_them(bad):
    with pytest.raises(ValidationError) as error:
        _settings(bad)
    message = str(error.value)
    assert "secrets.token_urlsafe(48)" in message
    if bad.strip():
        assert bad not in message


def test_secret_key_is_required(monkeypatch):
    monkeypatch.delenv("SECRET_KEY", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


@pytest.mark.parametrize("fake", ["REJECTED-fake-value-abc123", "changeme"])
def test_rejected_secret_key_never_appears_in_startup_error(monkeypatch, fake):
    monkeypatch.setenv("SECRET_KEY", fake)
    monkeypatch.setitem(Settings.model_config, "env_file", None)  # never read backend/.env
    get_settings.cache_clear()
    try:
        with pytest.raises(RuntimeError) as info:
            get_settings()
        exc = info.value
        assert "secrets.token_urlsafe(48)" in str(exc)
        assert exc.__cause__ is None
        assert exc.__context__ is None
        for text in (str(exc), repr(exc), "".join(traceback.format_exception(exc))):
            if fake != "changeme":  # the placeholder name appears in the generic help text
                assert fake not in text
    finally:
        get_settings.cache_clear()
