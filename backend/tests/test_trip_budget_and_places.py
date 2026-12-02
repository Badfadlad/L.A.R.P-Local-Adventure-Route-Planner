"""Backend-authoritative budget, estimated routes, duplicate stops and the Google data rule."""

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import HTTPException
from sqlalchemy.exc import IntegrityError

from app.integrations.routes_estimate import (
    EstimateRoutesProvider,
    Point,
    estimate_leg,
    haversine_miles,
    transport_cost,
)
from app.models import Place, PlaceCategory
from app.schemas.trip import TripCreate, TripStopCreate, TripStopUpdate
from app.services import place as place_service
from app.services import trip as trip_service

# Real San Diego coordinates (same as the seed data / the old frontend tests).
COFFEE = (32.748, -117.2181)
BALBOA = (32.7341, -117.1446)
PRADO = (32.7314, -117.1505)


def add_place(db, name, coords, cost=0.0):
    place = Place(
        name=name, category=PlaceCategory.OTHER, city="San Diego", estimated_cost=cost,
        latitude=coords[0], longitude=coords[1],
    )
    db.add(place)
    db.commit()
    return place


@pytest.fixture()
def three(db):
    return [add_place(db, "Coffee", COFFEE, 12), add_place(db, "Balboa", BALBOA, 0), add_place(db, "Prado", PRADO, 32)]


def make_trip(db, user, places, mode="walking", budget=100):
    data = TripCreate(
        name="T", transport_mode=mode, budget=budget, stops=[TripStopCreate(place_id=p.id) for p in places]
    )
    return trip_service.create_trip(db, user.id, data)


# --- estimate provider (port of the old frontend numbers) --------------------


def test_haversine_and_leg_numbers_match_the_old_frontend():
    a, b = Point(1, *COFFEE), Point(2, *BALBOA)
    assert haversine_miles(*COFFEE, *BALBOA) == pytest.approx(4.4, abs=0.2)
    walk = estimate_leg(a, b, "walking")
    assert (walk.miles, walk.minutes, walk.cost) == (5.7, 114, 0.0)
    assert not walk.missing_coordinates and walk.source == "estimate"
    assert (estimate_leg(a, b, "biking").minutes, estimate_leg(a, b, "driving").minutes) == (34, 16)
    drive = estimate_leg(a, b, "driving")
    assert drive.cost == round(5.7 * 0.2 + 2.5, 2)
    transit = estimate_leg(a, b, "transit")
    assert transit.minutes == round(5.7 / 12 * 60) + 6
    assert transit.cost == 2.5


def test_zero_distance_leg_and_missing_coordinates():
    here = Point(1, *COFFEE)
    same = estimate_leg(here, Point(2, *COFFEE), "walking")
    assert (same.miles, same.minutes, same.cost) == (0.0, 0, 0.0)
    assert estimate_leg(here, Point(2, *COFFEE), "driving").cost == 0.0  # no travel, no parking
    assert estimate_leg(here, Point(2, *COFFEE), "transit").cost == 0.0
    missing = estimate_leg(here, Point(2, None, None), "driving")
    assert missing.missing_coordinates is True
    assert (missing.miles, missing.minutes, missing.cost) == (0.0, 0, 0.0)


def test_transit_total_is_capped_at_the_day_pass():
    points = [Point(i, *COFFEE) if i % 2 else Point(i, *BALBOA) for i in range(6)]
    legs = EstimateRoutesProvider().compute_legs(points, "transit")
    assert len(legs) == 5
    assert sum(leg.cost for leg in legs) == 12.5
    assert transport_cost(legs, "transit") == 6
    assert transport_cost(legs, "walking") == 12.5  # cap only applies to transit


# --- trip totals -------------------------------------------------------------


def test_walking_trip_total_is_stops_only(db, user, three):
    trip = make_trip(db, user, three)
    assert (trip.stops_total, trip.estimated_transport_cost, trip.estimated_total) == (44, 0, 44)
    assert trip.remaining_budget == 56
    assert trip.transport_estimated is True


def test_driving_trip_total_includes_transport(db, user, three):
    trip = make_trip(db, user, three, mode="driving")
    legs, cost = trip.compute_legs()
    assert len(legs) == 2
    assert cost == pytest.approx(sum(leg.cost for leg in legs))
    assert trip.estimated_total == round(44 + cost, 2)
    assert trip.remaining_budget == round(100 - trip.estimated_total, 2)


def test_no_budget_means_no_remaining(db, user, three):
    assert make_trip(db, user, three, budget=None).remaining_budget is None


def test_same_numbers_everywhere(db, user, auth_headers, client, three):
    trip = make_trip(db, user, three, mode="driving")
    route = client.post(f"/api/v1/trips/{trip.id}/route", headers=auth_headers)
    assert route.status_code == 200
    body = route.json()
    detail = client.get(f"/api/v1/trips/{trip.id}", headers=auth_headers).json()
    listed = next(t for t in client.get("/api/v1/trips", headers=auth_headers).json() if t["id"] == trip.id)
    for view in (detail, listed):
        assert view["estimated_total"] == body["estimated_total"]
        assert view["remaining_budget"] == body["remaining_budget"]
        assert view["transport_cost"] == body["transport_cost"]
        assert view["stops_total"] == body["stops_total"] == 44
        assert view["transport_estimated"] is True
    assert body["estimated_total"] == round(body["stops_total"] + body["transport_cost"], 2)


def test_route_endpoint_shape_and_storage(db, user, auth_headers, client, three):
    trip = make_trip(db, user, three, mode="driving")
    assert trip.transport_cost is None
    body = client.post(f"/api/v1/trips/{trip.id}/route", headers=auth_headers).json()
    assert body["source"] == "estimate" and body["estimated"] is True
    assert len(body["legs"]) == 2
    leg = body["legs"][0]
    assert set(leg) == {
        "from_stop_id", "to_stop_id", "mode", "miles", "minutes", "cost", "missing_coordinates", "source",
        "encoded_polyline", "fallback_reason",
    }
    assert (leg["from_stop_id"], leg["to_stop_id"]) == (trip.stops[0].id, trip.stops[1].id)
    assert leg["mode"] == "driving" and leg["source"] == "estimate"
    assert body["total_miles"] == pytest.approx(sum(item["miles"] for item in body["legs"]), abs=0.05)
    assert body["total_minutes"] == sum(item["minutes"] for item in body["legs"])
    db.refresh(trip)
    assert trip.transport_cost == body["transport_cost"]


def test_route_endpoint_is_owner_only(db, user, auth_headers, client, three):
    from app.core.auth import create_access_token, hash_password
    from app.models import User

    other = User(username="other", email="other@example.com", hashed_password=hash_password("password123"))
    db.add(other)
    db.commit()
    trip = make_trip(db, user, three)
    headers = {"Authorization": f"Bearer {create_access_token({'sub': str(other.id)})}"}
    assert client.post(f"/api/v1/trips/{trip.id}/route", headers=headers).status_code == 404
    assert client.post(f"/api/v1/trips/{trip.id}/route").status_code == 401


def test_trip_without_stops_has_an_empty_route(db, user, auth_headers, client):
    trip = make_trip(db, user, [])
    body = client.post(f"/api/v1/trips/{trip.id}/route", headers=auth_headers).json()
    assert body["legs"] == [] and body["total_minutes"] == 0 and body["estimated_total"] == 0


def test_missing_coordinates_are_flagged_in_the_route(db, user, auth_headers, client):
    a = add_place(db, "A", COFFEE)
    b = Place(name="B", category=PlaceCategory.OTHER, city="San Diego")
    db.add(b)
    db.commit()
    trip = make_trip(db, user, [a, b], mode="driving")
    leg = client.post(f"/api/v1/trips/{trip.id}/route", headers=auth_headers).json()["legs"][0]
    assert leg["missing_coordinates"] is True
    assert (leg["miles"], leg["minutes"], leg["cost"]) == (0, 0, 0)


# --- invalidation ------------------------------------------------------------


def stored(db, trip):
    db.refresh(trip)
    return trip.transport_cost


def computed(db, user, three, mode="driving"):
    trip = make_trip(db, user, three, mode=mode)
    trip_service.compute_route(db, trip.id, user.id)
    assert stored(db, trip) is not None
    return trip


def test_add_remove_reorder_and_move_invalidate(db, user, three):
    spare = add_place(db, "Spare", (32.75, -117.2))
    trip = computed(db, user, three)
    trip_service.add_stop(db, trip.id, user.id, TripStopCreate(place_id=spare.id))
    assert stored(db, trip) is None

    trip_service.compute_route(db, trip.id, user.id)
    last = trip_service.get_trip(db, trip.id, user.id).stops[-1]
    trip_service.delete_stop(db, trip.id, last.id, user.id)
    assert stored(db, trip) is None

    trip_service.compute_route(db, trip.id, user.id)
    ids = [s.id for s in trip_service.get_trip(db, trip.id, user.id).stops]
    from app.schemas.trip import TripStopReorder

    trip_service.reorder_stops(db, trip.id, user.id, TripStopReorder(stop_ids=list(reversed(ids))))
    assert stored(db, trip) is None

    trip_service.compute_route(db, trip.id, user.id)
    trip_service.update_stop(db, trip.id, ids[0], user.id, TripStopUpdate(position=2))
    assert stored(db, trip) is None

    trip_service.compute_route(db, trip.id, user.id)
    trip_service.update_stop(db, trip.id, ids[0], user.id, TripStopUpdate(place_id=spare.id))
    assert stored(db, trip) is None


def test_mode_change_invalidates_but_other_edits_do_not(db, user, three):
    from app.schemas.trip import TripUpdate

    trip = computed(db, user, three)
    value = stored(db, trip)
    trip_service.update_trip(db, trip.id, user.id, TripUpdate(name="Renamed", budget=500))
    assert stored(db, trip) == value
    trip_service.update_trip(db, trip.id, user.id, TripUpdate(transport_mode="driving"))  # same mode
    assert stored(db, trip) == value
    trip_service.update_trip(db, trip.id, user.id, TripUpdate(transport_mode="walking"))
    assert stored(db, trip) is None


def test_stale_stored_cost_is_not_used_after_invalidation(db, user, three):
    trip = computed(db, user, three)
    assert trip.estimated_total > 44
    from app.schemas.trip import TripUpdate

    trip_service.update_trip(db, trip.id, user.id, TripUpdate(transport_mode="walking"))
    assert trip_service.get_trip(db, trip.id, user.id).estimated_total == 44


# --- duplicate stops -> 409 --------------------------------------------------


def test_add_duplicate_stop_is_409(db, user, three):
    trip = make_trip(db, user, three[:2])
    with pytest.raises(HTTPException) as info:
        trip_service.add_stop(db, trip.id, user.id, TripStopCreate(place_id=three[0].id))
    assert (info.value.status_code, info.value.detail) == (409, "Already in your trip")
    assert len(trip_service.get_trip(db, trip.id, user.id).stops) == 2


def test_create_trip_with_duplicate_places_is_409(db, user, three):
    data = TripCreate(name="T", stops=[TripStopCreate(place_id=three[0].id), TripStopCreate(place_id=three[0].id)])
    with pytest.raises(HTTPException) as info:
        trip_service.create_trip(db, user.id, data)
    assert (info.value.status_code, info.value.detail) == (409, "Already in your trip")


def test_update_stop_to_a_place_already_in_the_trip_is_409(db, user, three):
    trip = make_trip(db, user, three[:2])
    first, second = trip.stops
    with pytest.raises(HTTPException) as info:
        trip_service.update_stop(db, trip.id, first.id, user.id, TripStopUpdate(place_id=second.place_id))
    assert info.value.status_code == 409
    # Keeping its own place is fine.
    trip_service.update_stop(db, trip.id, first.id, user.id, TripStopUpdate(place_id=first.place_id))


def test_duplicate_stop_over_http(db, user, auth_headers, client, three):
    trip = make_trip(db, user, [])
    url = f"/api/v1/trips/{trip.id}/stops"
    assert client.post(url, json={"place_id": three[0].id}, headers=auth_headers).status_code == 201
    again = client.post(url, json={"place_id": three[0].id}, headers=auth_headers)
    assert again.status_code == 409
    assert again.json()["detail"] == "Already in your trip"


# --- Google data rule --------------------------------------------------------


def google_row(**values):
    base = dict(source="google", google_place_id="g-1", category=PlaceCategory.OTHER)
    base.update(values)
    return Place(**base)


def test_valid_google_row_has_only_allowed_fields(db):
    now = datetime.now(timezone.utc)
    db.add(google_row(latitude=1.0, longitude=2.0, provider_refreshed_at=now))
    db.commit()
    place = db.query(Place).one()
    assert place.name is None and place.city is None and place.source == "google"


@pytest.mark.parametrize(
    "content",
    [{"name": "X"}, {"address": "1 Main"}, {"description": "d"}, {"image_url": "http://x"}, {"neighborhood": "n"}],
)
def test_database_refuses_google_content(db, content):
    db.add(google_row(**content))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_database_requires_google_place_id_and_local_name(db):
    db.add(google_row(google_place_id=None))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    db.add(Place(category=PlaceCategory.OTHER, city="San Diego"))  # local without name
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    db.add(Place(name="N", category=PlaceCategory.OTHER))  # local without city
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_google_place_id_is_unique_and_source_is_checked(db):
    db.add(google_row())
    db.add(google_row())
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()
    db.add(Place(name="N", city="C", category=PlaceCategory.OTHER, source="bing"))
    with pytest.raises(IntegrityError):
        db.commit()
    db.rollback()


def test_admin_cannot_set_source_or_google_id(client, admin_headers):
    body = {"name": "Admin place", "category": "park", "city": "San Diego", "source": "google", "google_place_id": "x"}
    response = client.post("/api/v1/places", json=body, headers=admin_headers)
    assert response.status_code == 201
    assert response.json()["source"] == "local"
    assert response.json()["google_place_id"] is None
    patch = client.patch(f"/api/v1/places/{response.json()['id']}", json={"source": "google"}, headers=admin_headers)
    assert patch.json()["source"] == "local"


def test_google_places_cannot_be_edited_through_the_api(db, client, admin_headers):
    db.add(google_row())
    db.commit()
    place = db.query(Place).one()
    response = client.patch(f"/api/v1/places/{place.id}", json={"name": "Hacked"}, headers=admin_headers)
    assert response.status_code == 409


def test_stop_summary_exposes_coordinates_and_source(db, user, auth_headers, client, three):
    trip = make_trip(db, user, three[:1])
    place = client.get(f"/api/v1/trips/{trip.id}", headers=auth_headers).json()["stops"][0]["place"]
    assert place["latitude"] == COFFEE[0] and place["longitude"] == COFFEE[1]
    assert place["source"] == "local" and place["google_place_id"] is None and "address" in place


def test_google_stop_summary_has_no_content(db, user, auth_headers, client):
    now = datetime.now(timezone.utc)
    db.add(google_row(latitude=1.0, longitude=2.0, provider_refreshed_at=now))
    db.commit()
    place = db.query(Place).one()
    trip = make_trip(db, user, [place])
    summary = client.get(f"/api/v1/trips/{trip.id}", headers=auth_headers).json()["stops"][0]["place"]
    assert summary["name"] is None and summary["address"] is None and summary["city"] is None
    assert summary["source"] == "google" and summary["google_place_id"] == "g-1"


# --- expiring Google coordinates --------------------------------------------


def test_clear_expired_google_coordinates(db):
    now = datetime(2026, 12, 2, tzinfo=timezone.utc)
    fresh = google_row(google_place_id="fresh", latitude=1.0, longitude=2.0, provider_refreshed_at=now - timedelta(days=29))
    old = google_row(google_place_id="old", latitude=1.0, longitude=2.0, provider_refreshed_at=now - timedelta(days=31))
    unknown = google_row(google_place_id="unknown", latitude=1.0, longitude=2.0)
    local = add_place(db, "Local", COFFEE)
    db.add_all([fresh, old, unknown])
    db.commit()

    assert place_service.clear_expired_google_coordinates(db, now) == 2
    db.expire_all()
    by_id = {p.google_place_id: p for p in db.query(Place).filter(Place.source == "google")}
    assert by_id["fresh"].latitude == 1.0
    assert by_id["old"].latitude is None and by_id["old"].longitude is None
    assert by_id["unknown"].latitude is None
    assert by_id["old"].google_place_id == "old"  # the id and the row stay
    assert db.get(Place, local.id).latitude == COFFEE[0]  # local places are never touched
    assert place_service.clear_expired_google_coordinates(db, now) == 0


# --- completed trips are history ---------------------------------------------


def db_cost(db, trip):
    db.expire_all()
    return db.get(type(trip), trip.id).transport_cost


def complete(db, user, trip):
    trip_service.complete_trip(db, trip.id, user.id)


def test_normal_driving_leg_cost_is_unchanged():
    leg = estimate_leg(Point(1, *COFFEE), Point(2, *BALBOA), "driving")
    assert leg.cost == round(leg.miles * 0.2 + 2.5, 2) == 3.64


def test_completed_trip_with_stored_cost_is_returned_unchanged(db, user, auth_headers, client, three):
    trip = make_trip(db, user, three, mode="driving")
    trip_service.compute_route(db, trip.id, user.id)
    stored_value = db_cost(db, trip)
    complete(db, user, trip)
    # Even if the stops' coordinates would now give a different estimate, the stored value wins.
    three[0].latitude = 33.5
    db.commit()
    body = client.post(f"/api/v1/trips/{trip.id}/route", headers=auth_headers).json()
    assert body["transport_cost"] == stored_value
    assert body["estimated"] is True and body["source"] == "estimate"
    assert len(body["legs"]) == 2
    assert body["estimated_total"] == round(body["stops_total"] + stored_value, 2)
    assert db_cost(db, trip) == stored_value


def test_completed_trip_with_null_cost_gets_an_unsaved_estimate(db, user, auth_headers, client, three):
    trip = make_trip(db, user, three, mode="driving")
    complete(db, user, trip)
    assert db_cost(db, trip) is None
    body = client.post(f"/api/v1/trips/{trip.id}/route", headers=auth_headers).json()
    assert body["transport_cost"] > 0 and body["estimated"] is True
    assert db_cost(db, trip) is None
    detail = client.get(f"/api/v1/trips/{trip.id}", headers=auth_headers).json()
    assert detail["estimated_total"] == body["estimated_total"]


def test_viewing_a_completed_trip_never_writes(db, user, auth_headers, client, three):
    trip = make_trip(db, user, three, mode="driving")
    complete(db, user, trip)
    client.get(f"/api/v1/trips/{trip.id}", headers=auth_headers)
    client.get("/api/v1/trips", headers=auth_headers)
    assert db_cost(db, trip) is None


def test_completed_route_is_still_owner_only(db, user, client, three):
    from app.core.auth import create_access_token, hash_password
    from app.models import User

    other = User(username="o2", email="o2@example.com", hashed_password=hash_password("password123"))
    db.add(other)
    db.commit()
    trip = make_trip(db, user, three)
    complete(db, user, trip)
    headers = {"Authorization": f"Bearer {create_access_token({'sub': str(other.id)})}"}
    assert client.post(f"/api/v1/trips/{trip.id}/route", headers=headers).status_code == 404


def test_planned_trip_route_still_persists(db, user, auth_headers, client, three):
    trip = make_trip(db, user, three, mode="driving")
    body = client.post(f"/api/v1/trips/{trip.id}/route", headers=auth_headers).json()
    assert db_cost(db, trip) == body["transport_cost"] > 0


def test_trip_detail_has_display_legs_but_summary_does_not(db, user, auth_headers, client, three):
    trip = make_trip(db, user, three, mode="driving")
    detail = client.get(f"/api/v1/trips/{trip.id}", headers=auth_headers).json()
    route = client.post(f"/api/v1/trips/{trip.id}/route", headers=auth_headers).json()
    strip = lambda legs: [{k: v for k, v in leg.items() if k != "fallback_reason"} for leg in legs]
    assert strip(detail["legs"]) == strip(route["legs"])  # the POST only adds why a leg is an estimate
    assert db_cost(db, trip) == route["transport_cost"]  # the POST stored it; the GET alone never did
    listed = client.get("/api/v1/trips", headers=auth_headers).json()[0]
    assert "legs" not in listed


def test_get_detail_does_not_store_transport(db, user, auth_headers, client, three):
    trip = make_trip(db, user, three, mode="driving")
    client.get(f"/api/v1/trips/{trip.id}", headers=auth_headers)
    assert db_cost(db, trip) is None
