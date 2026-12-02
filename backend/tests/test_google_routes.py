"""Google Routes for trips: request shape, parsing, our own costs, fallbacks, and what is stored."""

import json
import logging
import threading
import time

import httpx
import pytest
from pydantic import SecretStr

from app.core.settings import settings
from app.integrations.routes_estimate import Point, fare_for, transport_cost
from app.integrations.routes_google import (
    ROUTES_MASK,
    ROUTES_URL,
    GoogleRoutesProvider,
    parse_route,
    route_body,
)
from app.integrations.base import ProviderError
from app.models import Place, PlaceCategory, Trip
from app.schemas.trip import TripCreate, TripStopCreate
from app.services import routing
from app.services import trip as trip_service

KEY = "test-google-routes-key"
COFFEE = (32.748, -117.2181)
BALBOA = (32.7341, -117.1446)
PRADO = (32.7314, -117.1505)


def add_place(db, name, coords, cost=0.0):
    place = Place(
        name=name, category=PlaceCategory.OTHER, city="San Diego", estimated_cost=cost,
        latitude=coords[0] if coords else None, longitude=coords[1] if coords else None,
    )
    db.add(place)
    db.commit()
    return place


def make_trip(db, user, places, mode="driving", budget=100):
    data = TripCreate(name="T", transport_mode=mode, budget=budget, stops=[TripStopCreate(place_id=p.id) for p in places])
    return trip_service.create_trip(db, user.id, data)


@pytest.fixture()
def three(db):
    return [add_place(db, "Coffee", COFFEE, 12), add_place(db, "Balboa", BALBOA, 0), add_place(db, "Prado", PRADO, 32)]


def route_reply(meters=8000, seconds=900, polyline="_p~iF~ps|U_ulLnnqC_mqNvxq`@"):
    return {"routes": [{"distanceMeters": meters, "duration": f"{seconds}s", "polyline": {"encodedPolyline": polyline}}]}


class FakeRoutes:
    """A mock Google Routes server that records every request."""

    def __init__(self, reply=None):
        self.requests = []
        self.reply = reply if reply is not None else route_reply()
        self.transport = httpx.MockTransport(self._handle)
        self._lock = threading.Lock()
        self.active = self.peak = 0
        self.delay = 0.0

    def _handle(self, request):
        body = json.loads(request.content)
        with self._lock:
            self.requests.append(request)
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            if self.delay:
                time.sleep(self.delay)
            reply = self.reply(request, body) if callable(self.reply) else self.reply
        finally:
            with self._lock:
                self.active -= 1
        if isinstance(reply, Exception):
            raise reply
        if isinstance(reply, httpx.Response):
            return reply
        return httpx.Response(200, json=reply)

    def bodies(self):
        return [json.loads(r.content) for r in self.requests]


@pytest.fixture()
def google(monkeypatch):
    fake = FakeRoutes()
    monkeypatch.setattr(settings, "GOOGLE_MAPS_SERVER_KEY", SecretStr(KEY))
    monkeypatch.setattr(routing, "make_routes_provider", lambda: GoogleRoutesProvider(transport=fake.transport))
    return fake


def post_route(client, headers, trip):
    return client.post(f"/api/v1/trips/{trip.id}/route", headers=headers)


# --- the request ----------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("mode", "travel_mode"), [("driving", "DRIVE"), ("walking", "WALK"), ("biking", "BICYCLE"), ("transit", "TRANSIT")]
)
def test_request_body_for_each_mode(mode, travel_mode):
    body = route_body(Point(1, 32.7, -117.1), Point(2, 32.8, -117.2), mode)
    expected = {
        "origin": {"location": {"latLng": {"latitude": 32.7, "longitude": -117.1}}},
        "destination": {"location": {"latLng": {"latitude": 32.8, "longitude": -117.2}}},
        "travelMode": travel_mode,
        "computeAlternativeRoutes": False,
        "languageCode": "en-US",
        "units": "IMPERIAL",
    }
    if mode == "driving":
        expected["routingPreference"] = "TRAFFIC_UNAWARE"
    assert body == expected
    # Never a departure time, arrival time, traffic-aware routing or transit preferences.
    assert not {"departureTime", "arrivalTime", "transitPreferences"} & set(body)
    assert body.get("routingPreference") in (None, "TRAFFIC_UNAWARE")


def test_headers_url_and_one_request_per_leg(google, client, auth_headers, db, user, three):
    trip = make_trip(db, user, three)
    post_route(client, auth_headers, trip)
    assert len(google.requests) == 2  # three stops, two consecutive legs
    for request in google.requests:
        assert request.method == "POST"
        assert str(request.url) == ROUTES_URL == "https://routes.googleapis.com/directions/v2:computeRoutes"
        assert request.headers["x-goog-api-key"] == KEY
        assert request.headers["x-goog-fieldmask"] == ROUTES_MASK == "routes.distanceMeters,routes.duration,routes.polyline.encodedPolyline"
        assert request.headers["content-type"] == "application/json"
        assert not request.url.query and KEY not in str(request.url)
    # Legs run concurrently, so the order the requests arrive in is not fixed.
    bodies = google.bodies()
    first = next(b for b in bodies if b["origin"]["location"]["latLng"] == {"latitude": COFFEE[0], "longitude": COFFEE[1]})
    second = next(b for b in bodies if b["origin"]["location"]["latLng"] == {"latitude": BALBOA[0], "longitude": BALBOA[1]})
    assert first["origin"]["location"]["latLng"] == {"latitude": COFFEE[0], "longitude": COFFEE[1]}
    assert first["destination"]["location"]["latLng"] == {"latitude": BALBOA[0], "longitude": BALBOA[1]}
    assert second["origin"]["location"]["latLng"] == {"latitude": BALBOA[0], "longitude": BALBOA[1]}


@pytest.mark.parametrize(("stops", "calls"), [(0, 0), (1, 0), (2, 1), (3, 2)])
def test_call_count_is_stops_minus_one(google, client, auth_headers, db, user, three, stops, calls):
    trip = make_trip(db, user, three[:stops])
    assert post_route(client, auth_headers, trip).status_code == 200
    assert len(google.requests) == calls


def test_at_most_four_legs_run_at_once(google, client, auth_headers, db, user):
    places = [add_place(db, f"P{i}", (32.7 + i * 0.01, -117.1)) for i in range(8)]  # seven legs
    google.delay = 0.15
    trip = make_trip(db, user, places)
    body = post_route(client, auth_headers, trip).json()
    assert len(google.requests) == 7 and all(leg["source"] == "google" for leg in body["legs"])
    assert 2 <= google.peak <= 4


# --- the answer -----------------------------------------------------------------------------


def test_distance_duration_and_polyline_come_from_google(google, client, auth_headers, db, user, three):
    google.reply = route_reply(meters=8046.72, seconds=905, polyline="abcDEF123")
    body = post_route(client, auth_headers, make_trip(db, user, three)).json()
    leg = body["legs"][0]
    assert (leg["miles"], leg["minutes"], leg["source"], leg["encoded_polyline"]) == (5.0, 15, "google", "abcDEF123")
    assert leg["fallback_reason"] is None
    assert body["total_miles"] == 10.0 and body["total_minutes"] == 30


@pytest.mark.parametrize(
    ("meters", "seconds", "miles", "minutes"),
    [(1609.344, 29, 1.0, 1), (1609.344, 89, 1.0, 1), (1609.344, 91, 1.0, 2), (20, 5, 0.0, 1), (0, 60, 0.0, 0)],
)
def test_rounding_rules(meters, seconds, miles, minutes):
    assert parse_route(route_reply(meters, seconds))[:2] == (miles, minutes)


def test_a_route_without_a_polyline_is_still_a_google_leg(google, client, auth_headers, db, user, three):
    google.reply = {"routes": [{"distanceMeters": 1609, "duration": "60s"}]}
    leg = post_route(client, auth_headers, make_trip(db, user, three[:2])).json()["legs"][0]
    assert (leg["source"], leg["encoded_polyline"]) == ("google", None)


def test_cost_is_our_model_not_googles(google, client, auth_headers, db, user, three):
    google.reply = route_reply(meters=8046.72, seconds=900)  # 5.0 miles
    body = post_route(client, auth_headers, make_trip(db, user, three, mode="driving")).json()
    assert [leg["cost"] for leg in body["legs"]] == [3.5, 3.5]  # 0.2 per mile + 2.50 parking
    assert body["transport_cost"] == 7.0
    assert body["legs"][0]["cost"] == fare_for("driving", 5.0)  # the same function the estimate uses
    for mode, per_leg in (("walking", 0.0), ("biking", 0.0), ("transit", 2.5)):
        again = post_route(client, auth_headers, make_trip(db, user, three, mode=mode)).json()
        assert [leg["cost"] for leg in again["legs"]] == [per_leg, per_leg]


def test_transit_total_keeps_our_day_pass_cap(google, client, auth_headers, db, user):
    places = [add_place(db, f"T{i}", (32.7 + i * 0.01, -117.1)) for i in range(5)]  # four legs of 2.50
    body = post_route(client, auth_headers, make_trip(db, user, places, mode="transit")).json()
    assert [leg["cost"] for leg in body["legs"]] == [2.5] * 4
    assert body["transport_cost"] == 6.0  # capped at our day pass, not 10.0


def test_zero_distance_costs_nothing(google, client, auth_headers, db, user, three):
    google.reply = route_reply(meters=0, seconds=0)
    body = post_route(client, auth_headers, make_trip(db, user, three, mode="driving")).json()
    assert all((leg["miles"], leg["minutes"], leg["cost"]) == (0.0, 0, 0.0) for leg in body["legs"])


def test_google_and_estimate_legs_use_the_same_fare_function():
    assert fare_for("driving", 0) == 0 and fare_for("driving", 5.0) == 3.5
    assert fare_for("transit", 0.1) == 2.5 and fare_for("walking", 9) == 0
    assert transport_cost([], "transit") == 0


# --- labels and mixed results -----------------------------------------------------------------


def test_all_google_labels(google, client, auth_headers, db, user, three):
    body = post_route(client, auth_headers, make_trip(db, user, three)).json()
    assert (body["route_source"], body["source"]) == ("google", "google")
    assert body["route_label"] == "Real routes from Google Maps"
    assert body["transit_note"] is None
    assert body["estimated"] is True  # the cost is always our own model


def test_transit_note_only_for_transit_with_a_google_leg(google, client, auth_headers, db, user, three):
    body = post_route(client, auth_headers, make_trip(db, user, three, mode="transit")).json()
    assert body["transit_note"] == "Based on current transit schedules"
    assert post_route(client, auth_headers, make_trip(db, user, three, mode="walking")).json()["transit_note"] is None


def test_mixed_keeps_the_google_legs_and_never_pretends(google, client, auth_headers, db, user, three):
    calls = {"n": 0}

    def reply(request, body):
        calls["n"] += 1
        return httpx.Response(500) if body["destination"]["location"]["latLng"]["latitude"] == PRADO[0] else route_reply(polyline="keepme")

    google.reply = reply
    body = post_route(client, auth_headers, make_trip(db, user, three)).json()
    first, second = body["legs"]
    assert (first["source"], first["encoded_polyline"]) == ("google", "keepme")
    assert (second["source"], second["encoded_polyline"], second["fallback_reason"]) == ("estimate", None, "server")
    assert body["route_source"] == "mixed" and body["route_label"].startswith("Partly estimated")
    assert body["transport_cost"] == round(first["cost"] + second["cost"], 2)


def test_transit_with_no_route_is_an_estimate(google, client, auth_headers, db, user, three):
    google.reply = {}
    body = post_route(client, auth_headers, make_trip(db, user, three, mode="transit")).json()
    assert body["route_source"] == "estimate" and body["route_label"] == "Estimated" and body["transit_note"] is None
    assert [leg["fallback_reason"] for leg in body["legs"]] == ["invalid_response"] * 2
    assert all(leg["source"] == "estimate" and leg["encoded_polyline"] is None for leg in body["legs"])


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (httpx.ReadTimeout("slow"), "timeout"),
        (httpx.Response(403, text="denied"), "forbidden"),
        (httpx.Response(429), "rate_limited"),
        (httpx.Response(503), "server"),
        (httpx.Response(200, content=b"not json"), "invalid_response"),
        ({"routes": []}, "invalid_response"),
        ({"routes": [{"duration": "60s"}]}, "invalid_response"),
        ({"routes": [{"distanceMeters": "far", "duration": "60s"}]}, "invalid_response"),
        ({"routes": [{"distanceMeters": 1000, "duration": "soon"}]}, "invalid_response"),
        ({"routes": [{"distanceMeters": -5, "duration": "60s"}]}, "invalid_response"),
        ({"routes": ["x"]}, "invalid_response"),
    ],
)
def test_failures_become_estimates_never_errors(google, client, auth_headers, db, user, three, answer, reason):
    google.reply = answer
    response = post_route(client, auth_headers, make_trip(db, user, three))
    assert response.status_code == 200
    body = response.json()
    assert body["route_source"] == "estimate"
    assert [leg["fallback_reason"] for leg in body["legs"]] == [reason, reason]
    assert body["transport_cost"] > 0  # our own estimate still prices it


def test_daily_cap_counts_every_request_and_the_rest_are_estimates(google, client, auth_headers, db, user, three, monkeypatch):
    monkeypatch.setattr(settings, "EXTERNAL_DAILY_CALL_CAP", 1)
    body = post_route(client, auth_headers, make_trip(db, user, three)).json()
    assert len(google.requests) == 1
    assert sorted(leg["source"] for leg in body["legs"]) == ["estimate", "google"]
    assert "quota" in [leg["fallback_reason"] for leg in body["legs"]]
    assert body["route_source"] == "mixed"


def test_overall_deadline_returns_estimates_quickly(google, client, auth_headers, db, user, three, monkeypatch):
    google.delay = 1.5
    monkeypatch.setattr(routing, "ROUTE_DEADLINE_SECONDS", 0.2)
    started = time.monotonic()
    body = post_route(client, auth_headers, make_trip(db, user, three)).json()
    assert time.monotonic() - started < 1.2
    assert body["route_source"] == "estimate"
    assert [leg["fallback_reason"] for leg in body["legs"]] == ["deadline", "deadline"]


def test_a_leg_without_coordinates_makes_no_request(google, client, auth_headers, db, user):
    places = [add_place(db, "A", COFFEE), add_place(db, "Nowhere", None), add_place(db, "C", BALBOA)]
    body = post_route(client, auth_headers, make_trip(db, user, places)).json()
    assert len(google.requests) == 0  # both legs touch the stop without coordinates
    assert all(leg["missing_coordinates"] and leg["source"] == "estimate" for leg in body["legs"])
    assert [leg["fallback_reason"] for leg in body["legs"]] == ["missing_coordinates"] * 2


def test_only_the_leg_with_coordinates_is_requested(google, client, auth_headers, db, user):
    places = [add_place(db, "A", COFFEE), add_place(db, "B", BALBOA), add_place(db, "Nowhere", None)]
    body = post_route(client, auth_headers, make_trip(db, user, places)).json()
    assert len(google.requests) == 1
    assert [leg["source"] for leg in body["legs"]] == ["google", "estimate"]


# --- unavailable provider, completed trips, no extra calls --------------------------------------


def test_disabled_and_missing_key_make_no_calls(client, auth_headers, db, user, three, monkeypatch):
    fake = FakeRoutes()
    monkeypatch.setattr(routing, "make_routes_provider", lambda: GoogleRoutesProvider(transport=fake.transport))
    body = post_route(client, auth_headers, make_trip(db, user, three)).json()  # no key
    assert [leg["fallback_reason"] for leg in body["legs"]] == ["missing_key"] * 2
    monkeypatch.setattr(settings, "GOOGLE_MAPS_SERVER_KEY", SecretStr(KEY))
    monkeypatch.setattr(settings, "EXTERNAL_APIS_ENABLED", False)
    body = post_route(client, auth_headers, make_trip(db, user, three)).json()
    assert [leg["fallback_reason"] for leg in body["legs"]] == ["disabled"] * 2
    assert fake.requests == []
    assert body["route_source"] == "estimate" and body["route_label"] == "Estimated"


def test_completed_trips_never_call_google_and_are_not_changed(google, client, auth_headers, db, user, three):
    stored = make_trip(db, user, three)
    post_route(client, auth_headers, stored)  # planned: computes and stores
    saved = db.get(Trip, stored.id).transport_cost
    calls_before = len(google.requests)
    trip_service.complete_trip(db, stored.id, user.id)
    body = post_route(client, auth_headers, stored).json()
    assert len(google.requests) == calls_before
    assert body["transport_cost"] == saved and body["route_source"] == "estimate"
    assert all(leg["source"] == "estimate" for leg in body["legs"])
    db.expire_all()
    assert db.get(Trip, stored.id).transport_cost == saved

    fresh = make_trip(db, user, three)
    trip_service.complete_trip(db, fresh.id, user.id)
    body = post_route(client, auth_headers, fresh).json()
    assert len(google.requests) == calls_before and body["transport_cost"] > 0
    db.expire_all()
    assert db.get(Trip, fresh.id).transport_cost is None  # nothing was written


def test_viewing_a_trip_makes_no_provider_calls(google, client, auth_headers, db, user, three):
    trip = make_trip(db, user, three)
    post_route(client, auth_headers, trip)
    made = len(google.requests)
    detail = client.get(f"/api/v1/trips/{trip.id}", headers=auth_headers).json()
    client.get("/api/v1/trips", headers=auth_headers)
    client.get("/api/v1/bookmarks", headers=auth_headers)
    assert len(google.requests) == made
    assert all(leg["source"] == "estimate" and leg["encoded_polyline"] is None for leg in detail["legs"])


# --- storage and budget ---------------------------------------------------------------------------


def snapshot(db, trip_id):
    db.expire_all()
    trip = db.get(Trip, trip_id)
    skip = {"transport_cost", "updated_at"}
    trip_values = {c.name: getattr(trip, c.name) for c in Trip.__table__.columns if c.name not in skip}
    places = {p.id: {c.name: getattr(p, c.name) for c in Place.__table__.columns} for p in db.query(Place)}
    stops = [(s.id, s.place_id, s.position, s.duration_minutes, s.estimated_cost, s.notes) for s in trip.stops]
    return trip_values, places, stops


def test_only_transport_cost_is_stored(google, client, auth_headers, db, user, three):
    trip = make_trip(db, user, three)
    before = snapshot(db, trip.id)
    body = post_route(client, auth_headers, trip).json()
    assert snapshot(db, trip.id) == before
    assert db.get(Trip, trip.id).transport_cost == body["transport_cost"]
    # Nothing route-shaped exists anywhere in the schema.
    columns = {c.name for t in (Trip.__table__, Place.__table__) for c in t.columns}
    assert not {"distance", "duration", "polyline", "encoded_polyline", "route"} & columns


def test_budget_numbers_follow_the_same_rules(google, client, auth_headers, db, user, three):
    google.reply = route_reply(meters=8046.72, seconds=900)
    trip = make_trip(db, user, three, mode="driving", budget=100)
    body = post_route(client, auth_headers, trip).json()
    assert body["stops_total"] == 44
    assert body["transport_cost"] == 7.0
    assert body["estimated_total"] == round(body["stops_total"] + body["transport_cost"], 2) == 51.0
    assert body["remaining_budget"] == 49.0
    detail = client.get(f"/api/v1/trips/{trip.id}", headers=auth_headers).json()
    listed = next(t for t in client.get("/api/v1/trips", headers=auth_headers).json() if t["id"] == trip.id)
    for view in (detail, listed):
        assert (view["estimated_total"], view["remaining_budget"], view["transport_cost"]) == (51.0, 49.0, 7.0)
        assert view["transport_cost_saved"] is True


def test_changing_the_stops_clears_the_stored_cost_as_before(google, client, auth_headers, db, user, three):
    trip = make_trip(db, user, three[:2])
    post_route(client, auth_headers, trip)
    assert db.get(Trip, trip.id).transport_cost is not None
    trip_service.add_stop(db, trip.id, user.id, TripStopCreate(place_id=three[2].id))
    db.expire_all()
    assert db.get(Trip, trip.id).transport_cost is None


# --- secrecy ------------------------------------------------------------------------------------------


def test_the_key_never_appears_in_urls_logs_errors_or_responses(google, client, auth_headers, db, user, three, caplog):
    caplog.set_level(logging.DEBUG)
    google.reply = lambda request, body: httpx.Response(403, text=f"bad key {KEY}")
    responses = [post_route(client, auth_headers, make_trip(db, user, three))]
    google.reply = route_reply()
    responses.append(post_route(client, auth_headers, make_trip(db, user, three)))
    assert all(KEY not in r.text for r in responses)
    assert all(KEY not in str(r.url) for r in google.requests)
    assert KEY not in caplog.text


def test_one_metadata_line_per_call_and_no_bodies(google, client, auth_headers, db, user, three, caplog):
    caplog.set_level(logging.INFO)
    post_route(client, auth_headers, make_trip(db, user, three))
    lines = [r.getMessage() for r in caplog.records if r.name == "app.integrations" and r.getMessage().startswith("google-routes")]
    assert len(lines) == 2
    for line in lines:
        assert line.startswith("google-routes POST routes.googleapis.com/directions/v2:computeRoutes -> 200 (")
        assert "latitude" not in line and "polyline" not in line.lower() and "?" not in line and KEY not in line


def test_provider_errors_are_short_and_safe():
    with pytest.raises(ProviderError) as info:
        parse_route({"routes": []})
    assert str(info.value) == "google-routes: invalid_response"
