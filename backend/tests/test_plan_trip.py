"""POST /trips/plan: a trip from a home-page prompt and the results it already returned."""

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import func, select

from app.core.settings import settings
from app.integrations.places_google import GooglePlacesProvider
from app.models import Place, PlaceCategory, Trip
from app.repository import trip as trip_repo
from app.schemas.google import GooglePlaceResult
from app.schemas.intent import PlanIntent
from app.services import google_places as google_service
from app.services import plan as plan_service

URL = "/api/v1/trips/plan"
BAR_CRAWL = "a dinner plus a bar crawl under 100 dollars"


class Recorder:
    """A mock Google transport: records every request and answers 404."""

    def __init__(self):
        self.requests = []
        self.transport = httpx.MockTransport(self._handle)

    def _handle(self, request):
        self.requests.append(request)
        return httpx.Response(404, json={"error": {"message": "not found"}})


@pytest.fixture()
def google(monkeypatch):
    fake = Recorder()
    monkeypatch.setattr(settings, "GOOGLE_MAPS_SERVER_KEY", SecretStr("test-google-server-key"))
    monkeypatch.setattr(google_service, "make_provider", lambda: GooglePlacesProvider(transport=fake.transport))
    return fake


def gresult(pid, primary_type, lat=32.75, lng=-117.13, name="Secret Name"):
    return GooglePlaceResult(
        google_place_id=pid, name=name, address="1 Main St", latitude=lat, longitude=lng,
        primary_type=primary_type, business_status="OPERATIONAL", maps_url="https://maps.google.com/?cid=1",
    )


def searched(*results):
    """Pretend these came back from a search a moment ago."""
    google_service.remember_results(list(results))
    return [{"google_place_id": r.google_place_id} for r in results]


def local(db, name, category, cost, lat=32.73, lng=-117.15):
    place = Place(name=name, city="San Diego", category=category, estimated_cost=cost, latitude=lat, longitude=lng)
    db.add(place)
    db.commit()
    return place


def plan(client, headers, prompt, intent, candidates):
    return client.post(URL, json={"prompt": prompt, "intent": intent, "candidates": candidates}, headers=headers)


def gid(n):
    return f"ChIJplace_{n:04d}_XXXXXXXX"


def bar_crawl_results():
    # One restaurant then bars, interleaved like the search does; bars at different distances.
    return searched(
        gresult(gid(1), "restaurant", 32.750, -117.130),
        gresult(gid(2), "bar", 32.800, -117.200),  # far
        gresult(gid(3), "bar", 32.751, -117.131),  # nearest to the restaurant
        gresult(gid(4), "restaurant", 32.700, -117.100),
        gresult(gid(5), "bar", 32.760, -117.140),
        gresult(gid(6), "bar", 32.900, -117.300),
    )


def test_bar_crawl_plans_one_dinner_then_three_bars_without_new_searches(google, client, auth_headers, db):
    intent = {"meal": "dinner", "categories": ["nightlife"], "budget_total": 100}
    response = plan(client, auth_headers, BAR_CRAWL, intent, bar_crawl_results())
    assert response.status_code == 201, response.text
    trip = response.json()
    places = [s["place"] for s in trip["stops"]]
    assert [p["google_place_id"] for p in places] == [gid(1), gid(3), gid(5), gid(2)]  # dinner, then nearest-next bars
    assert [p["category"] for p in places] == ["food", "nightlife", "nightlife", "nightlife"]
    assert trip["name"] == "A dinner plus a bar crawl under 100 dollars"
    assert trip["budget"] == 100
    assert trip["stops_total"] == 85  # 25 + 3 x 20: within the budget
    assert google.requests == []  # no search, no details: the results were already there


def test_google_rows_store_no_display_content(google, client, auth_headers, db):
    plan(client, auth_headers, BAR_CRAWL, {"meal": "dinner", "categories": ["nightlife"]}, bar_crawl_results())
    rows = db.scalars(select(Place).where(Place.source == "google")).all()
    assert len(rows) == 4
    for row in rows:
        assert row.name is None and row.address is None and row.description is None
        assert row.google_place_id and row.latitude is not None and row.provider_refreshed_at is not None


def test_budget_drops_the_lowest_ranked_extras_first(google, client, auth_headers, db):
    intent = {"meal": "dinner", "categories": ["nightlife"], "budget_total": 70}
    trip = plan(client, auth_headers, BAR_CRAWL, intent, bar_crawl_results()).json()
    # 25 + 20 + 20 = 65 fits; the third bar (lowest ranked) is dropped, the dinner stays.
    assert [s["place"]["google_place_id"] for s in trip["stops"]] == [gid(1), gid(3), gid(2)]
    assert trip["stops_total"] <= 70


def test_never_more_than_five_stops(google, client, auth_headers, db):
    results = searched(*[gresult(gid(n), "bar", 32.7 + n / 100) for n in range(1, 4)])
    for i, category in enumerate(["museum", "park", "cafe", "beach"]):
        results.append({"place_id": local(db, f"Place {i}", category, 0).id})
    intent = {"categories": ["nightlife", "museum", "park", "cafe", "beach"][:4]}
    trip = plan(client, auth_headers, "bar hop, museum, park, coffee and the beach", intent, results).json()
    assert len(trip["stops"]) == 5


def test_one_per_category_and_prompt_order(client, auth_headers, db):
    museum = local(db, "Museum", "museum", 20)
    park = local(db, "Park", "park", 0)
    park2 = local(db, "Park 2", "park", 0)
    intent = {"categories": ["museum", "park"]}
    trip = plan(client, auth_headers, "a park and then a museum", intent,
                [{"place_id": museum.id}, {"place_id": park.id}, {"place_id": park2.id}]).json()
    assert [s["place"]["name"] for s in trip["stops"]] == ["Park", "Museum"]


def test_curated_results_work_without_google(client, auth_headers, db):
    cafe = local(db, "Better Buzz", "cafe", 8)
    trip = plan(client, auth_headers, "coffee", {"categories": ["cafe"]}, [{"place_id": cafe.id}])
    assert trip.status_code == 201
    assert trip.json()["destination"] == "San Diego"


def test_trip_fields_come_from_the_intent(client, auth_headers, db):
    cafe = local(db, "Better Buzz", "cafe", 8)
    intent = {"categories": ["cafe"], "date": "2026-12-05", "start_time": "10:00", "transport_mode": "walking", "area": "North Park"}
    trip = plan(client, auth_headers, "coffee saturday", intent, [{"place_id": cafe.id}]).json()
    assert (trip["trip_date"], trip["start_time"][:5], trip["transport_mode"], trip["destination"]) == ("2026-12-05", "10:00", "walking", "North Park")


def test_a_failure_leaves_no_trip_and_no_google_rows(google, client, auth_headers, db, monkeypatch):
    def broken(*args, **kwargs):
        raise RuntimeError("database went away")

    monkeypatch.setattr(trip_repo, "create", broken)
    with pytest.raises(RuntimeError):
        plan(client, auth_headers, BAR_CRAWL, {"meal": "dinner", "categories": ["nightlife"]}, bar_crawl_results())
    assert db.scalar(select(func.count()).select_from(Trip)) == 0
    assert db.scalar(select(func.count()).select_from(Place).where(Place.source == "google")) == 0


def test_an_unknown_place_fails_without_creating_anything(client, auth_headers, db):
    response = plan(client, auth_headers, "coffee", {"categories": ["cafe"]}, [{"place_id": 999}])
    assert response.status_code == 404
    assert db.scalar(select(func.count()).select_from(Trip)) == 0


def test_results_not_from_a_recent_search_are_skipped(google, client, auth_headers, db):
    response = plan(client, auth_headers, "tacos", {"categories": ["food"]}, [{"google_place_id": gid(9)}])
    assert response.status_code == 422
    assert google.requests == []


def test_login_and_valid_references_are_required(client, auth_headers):
    body = {"prompt": "coffee", "intent": {}, "candidates": [{"place_id": 1}]}
    assert client.post(URL, json=body).status_code == 401
    bad = {**body, "candidates": [{"place_id": 1, "google_place_id": gid(1)}]}
    assert client.post(URL, json=bad, headers=auth_headers).status_code == 422
    bad_id = {**body, "candidates": [{"google_place_id": "../etc"}]}
    assert client.post(URL, json=bad_id, headers=auth_headers).status_code == 422


# --- selection helpers ---------------------------------------------------------------


def test_prompt_order_meals_and_crawls():
    intent = PlanIntent(categories=["nightlife"], meal="dinner")
    assert plan_service.wanted_categories("dinner then a bar crawl", intent) == [PlaceCategory.FOOD, PlaceCategory.NIGHTLIFE]
    assert plan_service.wanted_categories("bars first, then dinner", intent) == [PlaceCategory.NIGHTLIFE, PlaceCategory.FOOD]
    assert plan_service.crawl_categories("a pub crawl and a coffee hop") == {PlaceCategory.NIGHTLIFE, PlaceCategory.CAFE}
    assert plan_service.crawl_categories("dinner and a walk") == set()


def test_trip_name_is_short():
    assert plan_service.trip_name("  sunset   tacos ") == "Sunset tacos"
    assert len(plan_service.trip_name("word " * 40)) <= plan_service.NAME_LENGTH


def test_nothing_specific_takes_top_places_of_different_kinds():
    C = plan_service.Candidate
    picks = plan_service.select(
        [C(0, PlaceCategory.PARK, 0, None, None), C(1, PlaceCategory.PARK, 0, None, None), C(2, PlaceCategory.CAFE, 8, None, None)],
        [], set(), None,
    )
    assert [(p.rank, p.category) for p in picks] == [(0, PlaceCategory.PARK), (2, PlaceCategory.CAFE)]


def test_remembered_results_expire(monkeypatch):
    google_service.remember_results([gresult(gid(1), "bar")])
    assert google_service.recent_info(gid(1))["location"] == {"latitude": 32.75, "longitude": -117.13}
    assert "name" not in str(google_service.recent_info(gid(1)))  # only what we may store
    monkeypatch.setattr(google_service, "RECENT_TTL_SECONDS", -1)
    assert google_service.recent_info(gid(1)) is None
