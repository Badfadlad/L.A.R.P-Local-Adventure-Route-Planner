"""Google Places search, details, saving and live names. Everything runs against a mock transport."""

import json
import logging
import time
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from pydantic import SecretStr
from sqlalchemy import text

from app.core.settings import settings
from app.integrations import places_google
from app.integrations.google_data import CATEGORY_COST, CATEGORY_DURATION, map_category, maps_link
from app.integrations.places_google import (
    DETAILS_MASK,
    ENRICH_MASK,
    MATERIALIZE_MASK,
    SEARCH_MASK,
    GooglePlacesProvider,
    SearchQuery,
    build_queries,
    parse_place,
)
from app.models import Bookmark, Place, PlaceCategory, Review
from app.schemas.intent import PlanIntent
from app.services import enrich as enrich_service
from app.services import google_places as google_service
from app.services import recommend as recommend_service

KEY = "test-google-server-key"
URL = "/api/v1/recommendations"
PID = "ChIJmuseum_AAAA1111"
PID2 = "ChIJtacos__BBBB2222"
PID3 = "ChIJbeach__CCCC3333"
PROMPT = "romantic dinner and a museum in north park under $70"


def gplace(pid=PID, name="Museum of Art", **extra):
    raw = {
        "id": pid,
        "displayName": {"text": name, "languageCode": "en"},
        "formattedAddress": "1450 El Prado, North Park, San Diego, CA 92101",
        "location": {"latitude": 32.73, "longitude": -117.15},
        "primaryType": "museum",
        "primaryTypeDisplayName": {"text": "Museum", "languageCode": "en"},
        "rating": 4.6,
        "userRatingCount": 1203,
        "priceLevel": "PRICE_LEVEL_MODERATE",
        "businessStatus": "OPERATIONAL",
    }
    raw.update(extra)
    return raw


class FakeGoogle:
    """A mock Google Places server that records every request."""

    def __init__(self):
        self.requests = []
        self.handlers = {}
        self.transport = httpx.MockTransport(self._handle)

    def on(self, kind, response):
        """`response` is a dict (200 JSON), an httpx.Response, an exception, or a callable(request, body)."""
        self.handlers[kind] = response

    def calls(self, kind):
        return [r for r in self.requests if self._kind(r) == kind]

    @staticmethod
    def _kind(request):
        if request.url.path.endswith(":searchText"):
            return "search"
        if request.url.path.endswith("/media"):
            return "media"
        return {DETAILS_MASK: "details", MATERIALIZE_MASK: "materialize", ENRICH_MASK: "enrich"}.get(
            request.headers.get("x-goog-fieldmask"), "other"
        )

    def _handle(self, request):
        self.requests.append(request)
        handler = self.handlers.get(self._kind(request))
        body = json.loads(request.content) if request.content else None
        if callable(handler):
            handler = handler(request, body)
        if isinstance(handler, Exception):
            raise handler
        if isinstance(handler, httpx.Response):
            return handler
        if handler is None:
            return httpx.Response(404, json={"error": {"message": "not found"}})
        return httpx.Response(200, json=handler)


@pytest.fixture()
def google(monkeypatch):
    fake = FakeGoogle()
    monkeypatch.setattr(settings, "GOOGLE_MAPS_SERVER_KEY", SecretStr(KEY))
    monkeypatch.setattr(google_service, "make_provider", lambda: GooglePlacesProvider(transport=fake.transport))
    return fake


def search_reply(*places):
    return {"places": list(places)}


def post(client, prompt=PROMPT, headers=None):
    return client.post(URL, json={"prompt": prompt}, headers=headers)


# --- query building -------------------------------------------------------------------


def test_queries_for_one_category_one_search_with_san_diego_suffix():
    intent = PlanIntent(area="North Park", categories=["food"], meal="dinner", vibe=["romantic"])
    queries = build_queries(intent)
    assert [q.text for q in queries] == ["romantic dinner restaurant in North Park, San Diego, CA"]
    assert queries[0].category == PlaceCategory.FOOD


@pytest.mark.parametrize(
    ("intent", "text"),
    [
        (PlanIntent(categories=["museum"]), "museum in San Diego, CA"),
        (PlanIntent(categories=["cafe"]), "coffee shop in San Diego, CA"),
        (PlanIntent(area="La Jolla", categories=["beach"]), "beach in La Jolla, San Diego, CA"),
        (PlanIntent(categories=["food"], keywords=["tacos"]), "tacos restaurant in San Diego, CA"),
        (PlanIntent(categories=["museum"], vibe=["romantic"]), "museum in San Diego, CA"),
        (PlanIntent(), "things to do in San Diego, CA"),
        (PlanIntent(keywords=["kayaking"]), "kayaking in San Diego, CA"),
    ],
)
def test_query_text(intent, text):
    assert build_queries(intent)[0].text == text


def test_at_most_two_searches_for_many_categories():
    assert len(build_queries(PlanIntent(categories=["food", "museum", "park", "beach"]))) == 2
    assert [q.category.value for q in build_queries(PlanIntent(categories=["food", "museum", "park"]))] == ["food", "museum"]


# --- the search request ------------------------------------------------------------------


def test_search_sends_the_exact_request(google, client, auth_headers):
    google.on("search", search_reply(gplace()))
    post(client, "a museum in north park", headers=auth_headers)
    (request,) = google.calls("search")
    assert request.method == "POST"
    assert str(request.url) == "https://places.googleapis.com/v1/places:searchText"
    assert request.headers["x-goog-api-key"] == KEY
    assert request.headers["x-goog-fieldmask"] == SEARCH_MASK == (
        "places.id,places.displayName,places.formattedAddress,places.location,places.primaryType,"
        "places.primaryTypeDisplayName,places.rating,places.userRatingCount,places.priceLevel,places.businessStatus"
    )
    assert "*" not in request.headers["x-goog-fieldmask"]
    assert request.headers["content-type"] == "application/json"
    assert json.loads(request.content) == {
        "textQuery": "museum in North Park, San Diego, CA",
        "locationBias": {"circle": {"center": {"latitude": 32.7157, "longitude": -117.1611}, "radius": 30000.0}},
        "pageSize": 10,
        "languageCode": "en",
        "regionCode": "US",
    }


def test_open_now_adds_the_body_field_and_the_mask_only_when_asked(google, client, auth_headers):
    google.on("search", search_reply(gplace(currentOpeningHours={"openNow": True})))
    post(client, "a museum open now", headers=auth_headers)
    (request,) = google.calls("search")
    assert json.loads(request.content)["openNow"] is True
    assert request.headers["x-goog-fieldmask"] == SEARCH_MASK + ",places.currentOpeningHours.openNow"
    google.requests.clear()
    post(client, "a museum", headers=auth_headers)
    assert "openNow" not in json.loads(google.requests[0].content)
    assert "currentOpeningHours" not in google.requests[0].headers["x-goog-fieldmask"]


def test_single_category_is_one_search_and_two_categories_are_two(google, client, auth_headers):
    google.on("search", search_reply(gplace()))
    post(client, "a museum", headers=auth_headers)
    assert len(google.calls("search")) == 1
    google.requests.clear()
    post(client, "a museum, a park and a beach", headers=auth_headers)
    assert len(google.calls("search")) == 2


def test_results_are_google_places_with_our_labels(google, client, auth_headers):
    google.on("search", search_reply(gplace(currentOpeningHours={"openNow": True})))
    body = post(client, "a museum in north park", headers=auth_headers).json()
    assert (body["results_source"], body["places_fallback_reason"]) == ("google", None)
    item = body["results"][0]
    assert item["kind"] == "google" and "place" not in item
    g = item["google"]
    assert g["google_place_id"] == PID and g["name"] == "Museum of Art"
    assert g["category"] == "museum"
    assert g["estimated_cost"] == CATEGORY_COST[PlaceCategory.MUSEUM] and g["cost_is_estimate"] is True
    assert g["maps_url"] == maps_link(PID)
    assert g["open_now"] is True and g["rating"] == 4.6 and g["rating_count"] == 1203
    assert {"Matches museum", "Rated 4.6 (1,203)", "In North Park"} <= set(item["reasons"])


def test_two_searches_merge_dedupe_and_interleave(google, client, auth_headers):
    def reply(request, body):
        if "museum" in body["textQuery"]:
            return search_reply(gplace(PID), gplace("ChIJmuseum2_AAAA4444", "Second Museum"), gplace(PID2, "Shared"))
        return search_reply(
            gplace(PID2, "Shared", primaryType="restaurant"), gplace("ChIJfood2___BBBB5555", "Second Diner", primaryType="restaurant")
        )

    google.on("search", reply)
    body = post(client, "dinner and a museum", headers=auth_headers).json()
    ids = [r["google"]["google_place_id"] for r in body["results"]]
    assert len(ids) == len(set(ids)) == 4  # the shared place appears once
    kinds = [r["google"]["category"] for r in body["results"][:2]]
    assert set(kinds) == {"museum", "food"}  # both searched categories near the top


def test_one_search_failing_still_uses_the_other(google, client, auth_headers):
    def reply(request, body):
        return httpx.Response(500) if "museum" in body["textQuery"] else search_reply(gplace(PID2, "Diner", primaryType="restaurant"))

    google.on("search", reply)
    body = post(client, "dinner and a museum", headers=auth_headers).json()
    assert body["results_source"] == "google"
    assert [r["google"]["name"] for r in body["results"]] == ["Diner"]


def test_closed_places_are_dropped_and_missing_status_is_kept(google, client, auth_headers):
    google.on(
        "search",
        search_reply(
            gplace(PID, "Open", businessStatus="OPERATIONAL"),
            gplace(PID2, "Gone", businessStatus="CLOSED_PERMANENTLY"),
            gplace(PID3, "Paused", businessStatus="CLOSED_TEMPORARILY"),
            gplace("ChIJsoon____DDDD4444", "Soon", businessStatus="FUTURE_OPENING"),
            {"id": "ChIJnostatus_EEEE5555", "displayName": {"text": "No status"}},
        ),
    )
    names = [r["google"]["name"] for r in post(client, "a museum", headers=auth_headers).json()["results"]]
    assert sorted(names) == ["No status", "Open"]


def test_missing_optional_fields_do_not_break_parsing():
    place = parse_place({"id": "ChIJminimal_AAAA1111"}, PlaceCategory.PARK)
    assert place.name is None and place.address is None and place.rating is None and place.open_now is None
    assert place.category == PlaceCategory.PARK and place.maps_url == maps_link("ChIJminimal_AAAA1111")
    assert parse_place({"displayName": {"text": "no id"}}) is None
    assert parse_place("garbage") is None


def test_ranking_prefers_rating_popularity_and_budget(google, client, auth_headers):
    google.on(
        "search",
        search_reply(
            gplace(PID, "Meh", rating=3.1, userRatingCount=5, priceLevel="PRICE_LEVEL_VERY_EXPENSIVE"),
            gplace(PID2, "Great", rating=4.8, userRatingCount=3000, priceLevel="PRICE_LEVEL_INEXPENSIVE"),
        ),
    )
    results = post(client, "a museum under $50", headers=auth_headers).json()["results"]
    assert [r["google"]["name"] for r in results] == ["Great", "Meh"]
    assert "Fits your $50 budget" in results[0]["reasons"]


def test_google_order_breaks_ties(google, client, auth_headers):
    same = dict(rating=4.0, userRatingCount=100)
    google.on("search", search_reply(gplace(PID, "First", **same), gplace(PID2, "Second", **same)))
    names = [r["google"]["name"] for r in post(client, "a museum", headers=auth_headers).json()["results"]]
    assert names == ["First", "Second"]


# --- fallbacks to curated ------------------------------------------------------------------


@pytest.fixture()
def curated(db):
    db.add(Place(name="Art Museum", category=PlaceCategory.MUSEUM, city="San Diego", neighborhood="North Park", estimated_cost=20))
    db.commit()


def test_anonymous_never_calls_google(google, client, curated):
    body = post(client).json()
    assert (body["results_source"], body["places_fallback_reason"]) == ("curated", "anonymous")
    assert google.requests == []
    assert body["results"][0]["kind"] == "local" and body["results"][0]["place"]["name"] == "Art Museum"


def test_no_key_and_disabled_use_curated(client, auth_headers, curated, monkeypatch):
    body = post(client, headers=auth_headers).json()
    assert (body["results_source"], body["places_fallback_reason"]) == ("curated", "missing_key")
    monkeypatch.setattr(settings, "GOOGLE_MAPS_SERVER_KEY", SecretStr(KEY))
    monkeypatch.setattr(settings, "EXTERNAL_APIS_ENABLED", False)
    assert post(client, headers=auth_headers).json()["places_fallback_reason"] == "disabled"


@pytest.mark.parametrize(
    ("answer", "reason"),
    [
        (httpx.ReadTimeout("slow"), "timeout"),
        (httpx.Response(403, text="denied"), "forbidden"),
        (httpx.Response(429), "rate_limited"),
        (httpx.Response(503), "server"),
        (httpx.Response(200, content=b"not json"), "invalid_response"),
        (httpx.Response(200, json={"places": "nope"}), "invalid_response"),
        ({"places": []}, "empty"),
        ({}, "empty"),
    ],
)
def test_provider_problems_fall_back_to_curated(google, client, auth_headers, curated, answer, reason):
    google.on("search", answer)
    body = post(client, headers=auth_headers).json()
    assert (body["results_source"], body["places_fallback_reason"]) == ("curated", reason)
    assert body["results"][0]["kind"] == "local"


def test_daily_cap_zero_falls_back_with_quota(google, client, auth_headers, curated, monkeypatch):
    monkeypatch.setattr(settings, "EXTERNAL_DAILY_CALL_CAP", 0)
    body = post(client, headers=auth_headers).json()
    assert body["places_fallback_reason"] == "quota"
    assert google.requests == []


def test_empty_google_result_keeps_the_llm_intent(google, client, auth_headers, curated, monkeypatch):
    from app.schemas.intent import PlanIntent as Intent

    class Parser:
        def parse(self, prompt, timeout=None):
            return Intent(area="North Park", categories=["museum"])

    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", SecretStr("anthropic-key-for-tests"))
    monkeypatch.setattr(recommend_service, "make_anthropic_parser", lambda: Parser())
    google.on("search", {"places": []})
    body = post(client, "something fancy", headers=auth_headers).json()
    assert (body["intent_source"], body["results_source"], body["places_fallback_reason"]) == ("anthropic", "curated", "empty")
    assert body["intent"]["area"] == "North Park"
    assert body["results"][0]["place"]["name"] == "Art Museum"  # ranked with the LLM's intent


def test_overall_deadline_returns_curated_quickly(google, client, auth_headers, curated, monkeypatch):
    def slow(request, body):
        time.sleep(1.5)
        return search_reply(gplace())

    google.on("search", slow)
    monkeypatch.setattr(recommend_service, "RECOMMENDATION_DEADLINE_SECONDS", 0.2)
    started = time.monotonic()
    body = post(client, headers=auth_headers).json()
    assert time.monotonic() - started < 1.2
    assert (body["results_source"], body["places_fallback_reason"]) == ("curated", "deadline")


# --- counting and secrecy ---------------------------------------------------------------------


def test_every_http_request_counts_once_against_the_cap(google, client, auth_headers, curated, monkeypatch):
    monkeypatch.setattr(settings, "EXTERNAL_DAILY_CALL_CAP", 3)
    google.on("search", search_reply(gplace()))
    post(client, "a museum, a park and a beach", headers=auth_headers)  # two searches
    assert len(google.calls("search")) == 2
    post(client, "a museum", headers=auth_headers)  # the third request
    post(client, "a museum", headers=auth_headers)  # over the cap: curated, no request
    assert len(google.calls("search")) == 3


def test_the_key_is_never_in_urls_logs_errors_or_responses(google, client, auth_headers, curated, caplog):
    caplog.set_level(logging.DEBUG)
    google.on("search", search_reply(gplace()))
    google.on("details", {**gplace(), "photos": [{"name": f"places/{PID}/photos/PHOTOREF123", "widthPx": 800, "heightPx": 600}]})
    google.on("media", {"name": "x", "photoUri": "https://lh3.example.test/photo"})
    responses = [
        post(client, headers=auth_headers),
        client.get(f"/api/v1/places/google/{PID}", headers=auth_headers),
    ]
    google.on("search", httpx.Response(403, text=f"bad key {KEY}"))
    responses.append(post(client, headers=auth_headers))
    for request in google.requests:
        assert KEY not in str(request.url) and not request.url.query.decode().lower().count("key")
        assert request.headers["x-goog-api-key"] == KEY
    assert all(KEY not in r.text for r in responses)
    assert KEY not in caplog.text


def test_config_public_still_has_only_the_browser_key(client, monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_MAPS_SERVER_KEY", SecretStr(KEY))
    monkeypatch.setattr(settings, "GOOGLE_MAPS_BROWSER_KEY", "browser-key")
    response = client.get("/api/v1/config/public")
    assert response.json() == {"maps_browser_key": "browser-key"} and KEY not in response.text


# --- details -----------------------------------------------------------------------------------

DETAILS = {
    **gplace(),
    "googleMapsUri": "https://maps.google.com/?cid=123",
    "websiteUri": "https://museum.example.test/",
    "regularOpeningHours": {"weekdayDescriptions": ["Monday: 9 AM - 5 PM", "Tuesday: Closed"]},
    "photos": [
        {
            "name": f"places/{PID}/photos/PHOTOREF123",
            "widthPx": 4000,
            "heightPx": 3000,
            "authorAttributions": [{"displayName": "Sam P", "uri": "https://maps.google.com/contrib/1", "photoUri": "https://x.test/a"}],
        }
    ],
}


def test_details_require_login_and_a_valid_id(google, client, auth_headers):
    assert client.get(f"/api/v1/places/google/{PID}").status_code == 401
    assert client.post(f"/api/v1/places/google/{PID}").status_code == 401
    for bad in ("short", "has space in id", "bad$id__________", "x" * 300):
        assert client.get(f"/api/v1/places/google/{bad}", headers=auth_headers).status_code == 422
        assert client.post(f"/api/v1/places/google/{bad}", headers=auth_headers).status_code == 422
    assert google.requests == []


def test_details_with_photo_attribution_and_the_exact_requests(google, client, auth_headers):
    google.on("details", DETAILS)
    google.on("media", {"name": "x/media", "photoUri": "https://lh3.example.test/photo.jpg"})
    body = client.get(f"/api/v1/places/google/{PID}", headers=auth_headers).json()
    assert body["available"] is True and body["name"] == "Museum of Art"
    assert body["address"].startswith("1450 El Prado")
    assert (body["rating"], body["rating_count"], body["price_level"]) == (4.6, 1203, "PRICE_LEVEL_MODERATE")
    assert body["primary_type_display"] == "Museum" and body["category"] == "museum"
    assert body["weekday_descriptions"] == ["Monday: 9 AM - 5 PM", "Tuesday: Closed"]
    assert body["website_uri"] == "https://museum.example.test/"
    assert body["maps_url"] == "https://maps.google.com/?cid=123"  # Google's own link, passed through
    assert body["estimated_cost"] == 20.0 and body["cost_is_estimate"] is True
    assert body["photo"] == {
        "uri": "https://lh3.example.test/photo.jpg",
        "width": 4000,
        "height": 3000,
        "attributions": [{"display_name": "Sam P", "uri": "https://maps.google.com/contrib/1"}],
    }
    details, media = google.calls("details")[0], google.calls("media")[0]
    assert str(details.url) == f"https://places.googleapis.com/v1/places/{PID}" and details.method == "GET"
    assert details.headers["x-goog-fieldmask"] == (
        "id,displayName,formattedAddress,location,primaryType,primaryTypeDisplayName,rating,userRatingCount,"
        "priceLevel,businessStatus,regularOpeningHours.weekdayDescriptions,websiteUri,googleMapsUri,photos"
    )
    assert media.url.path == f"/v1/places/{PID}/photos/PHOTOREF123/media"
    assert dict(media.url.params) == {"maxWidthPx": "800", "skipHttpRedirect": "true"}
    assert media.headers["x-goog-api-key"] == KEY and KEY not in str(media.url)


def test_details_without_a_photo_or_optional_fields(google, client, auth_headers):
    google.on("details", {"id": PID})
    body = client.get(f"/api/v1/places/google/{PID}", headers=auth_headers).json()
    assert body["available"] is True and body["name"] == "Google place"
    assert body["photo"] is None and body["weekday_descriptions"] == [] and body["website_uri"] is None
    assert body["maps_url"] == maps_link(PID)
    assert google.calls("media") == []


@pytest.mark.parametrize("media", [httpx.Response(500), httpx.ReadTimeout("slow"), {"photoUri": "http://insecure.test/x"}, {}])
def test_a_photo_failure_keeps_the_details(google, client, auth_headers, media):
    google.on("details", DETAILS)
    google.on("media", media)
    body = client.get(f"/api/v1/places/google/{PID}", headers=auth_headers).json()
    assert body["available"] is True and body["name"] == "Museum of Art" and body["photo"] is None


def test_a_photo_without_author_attribution_is_still_returned(google, client, auth_headers):
    google.on("details", {**DETAILS, "photos": [{"name": f"places/{PID}/photos/REF1"}]})
    google.on("media", {"photoUri": "https://lh3.example.test/p"})
    photo = client.get(f"/api/v1/places/google/{PID}", headers=auth_headers).json()["photo"]
    assert photo == {"uri": "https://lh3.example.test/p", "width": None, "height": None, "attributions": []}


def test_a_suspicious_photo_name_is_ignored(google, client, auth_headers):
    google.on("details", {**DETAILS, "photos": [{"name": "../../v1/places/x/photos/y"}]})
    assert client.get(f"/api/v1/places/google/{PID}", headers=auth_headers).json()["photo"] is None
    assert google.calls("media") == []


@pytest.mark.parametrize(
    "answer", [httpx.Response(403), httpx.Response(429), httpx.Response(500), httpx.ReadTimeout("slow"), httpx.Response(200, content=b"x"), None]
)
def test_unavailable_details_are_a_200_with_a_built_link(google, client, auth_headers, answer):
    google.on("details", answer)
    response = client.get(f"/api/v1/places/google/{PID}", headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert (body["available"], body["name"], body["maps_url"]) == (False, "Google place", maps_link(PID))
    assert body["google_place_id"] == PID and body["photo"] is None


def test_details_without_a_key_or_when_disabled_make_no_call(client, auth_headers, monkeypatch):
    body = client.get(f"/api/v1/places/google/{PID}", headers=auth_headers).json()
    assert body["available"] is False and body["maps_url"] == maps_link(PID)
    monkeypatch.setattr(settings, "GOOGLE_MAPS_SERVER_KEY", SecretStr(KEY))
    monkeypatch.setattr(settings, "EXTERNAL_APIS_ENABLED", False)
    assert client.get(f"/api/v1/places/google/{PID}", headers=auth_headers).json()["available"] is False


def test_details_count_each_request_and_survive_a_cap(google, client, auth_headers, monkeypatch):
    monkeypatch.setattr(settings, "EXTERNAL_DAILY_CALL_CAP", 1)
    google.on("details", DETAILS)
    google.on("media", {"photoUri": "https://lh3.example.test/p"})
    body = client.get(f"/api/v1/places/google/{PID}", headers=auth_headers).json()
    assert body["available"] is True and body["photo"] is None  # details used the one call; the photo hit the cap
    assert len(google.requests) == 1
    assert client.get(f"/api/v1/places/google/{PID2}", headers=auth_headers).json()["available"] is False


def test_details_know_the_local_row(google, client, auth_headers, db):
    row = Place(source="google", google_place_id=PID, category=PlaceCategory.MUSEUM, estimated_cost=20)
    db.add(row)
    db.commit()
    google.on("details", DETAILS)
    assert client.get(f"/api/v1/places/google/{PID}", headers=auth_headers).json()["local_place_id"] == row.id


# --- saving (materialize) -------------------------------------------------------------------------


def info(**extra):
    return {"id": PID, "location": {"latitude": 32.73, "longitude": -117.15}, "primaryType": "museum", "businessStatus": "OPERATIONAL", **extra}


def test_saving_creates_a_minimal_row(google, client, auth_headers, db):
    google.on("materialize", info())
    google.on("enrich", {"id": PID, "displayName": {"text": "Museum of Art"}, "googleMapsUri": "https://maps.google.com/?cid=1"})
    response = client.post(f"/api/v1/places/google/{PID}", headers=auth_headers)
    assert response.status_code == 201
    body = response.json()
    assert body["source"] == "google" and body["google_place_id"] == PID and body["category"] == "museum"
    assert body["display_name"] == "Museum of Art" and body["maps_url"] == "https://maps.google.com/?cid=1"
    assert body["attribution"] == "Google Maps" and body["cost_is_estimate"] is True
    row = db.query(Place).one()
    assert (row.name, row.address, row.description, row.image_url, row.neighborhood, row.city) == (None,) * 6
    assert row.subcategory is None
    assert (row.latitude, row.longitude) == (32.73, -117.15)
    assert row.estimated_cost == CATEGORY_COST[PlaceCategory.MUSEUM] == 20.0
    assert row.typical_duration_minutes == CATEGORY_DURATION[PlaceCategory.MUSEUM] == 90
    assert row.provider_refreshed_at is not None
    materialize = google.calls("materialize")[0]
    assert materialize.headers["x-goog-fieldmask"] == "id,location,primaryType,businessStatus"
    assert "name" not in body["display_name"].lower() or body["display_name"] == "Museum of Art"


def test_saving_twice_returns_the_same_row_without_another_call(google, client, auth_headers, db):
    google.on("materialize", info())
    first = client.post(f"/api/v1/places/google/{PID}", headers=auth_headers)
    second = client.post(f"/api/v1/places/google/{PID}", headers=auth_headers)
    assert (first.status_code, second.status_code) == (201, 200)
    assert first.json()["id"] == second.json()["id"]
    assert db.query(Place).count() == 1
    assert len(google.calls("materialize")) == 1


def test_a_closed_place_is_not_saved(google, client, auth_headers, db):
    google.on("materialize", info(businessStatus="CLOSED_PERMANENTLY"))
    response = client.post(f"/api/v1/places/google/{PID}", headers=auth_headers)
    assert (response.status_code, response.json()["detail"]) == (409, "This place is closed")
    assert db.query(Place).count() == 0


@pytest.mark.parametrize("answer", [httpx.Response(403), httpx.ReadTimeout("slow"), httpx.Response(500), None])
def test_saving_with_an_unavailable_provider_is_a_503(google, client, auth_headers, db, answer):
    google.on("materialize", answer)
    response = client.post(f"/api/v1/places/google/{PID}", headers=auth_headers)
    assert (response.status_code, response.json()["detail"]) == (503, "Couldn't save this Google place right now")
    assert db.query(Place).count() == 0


def test_saving_without_a_key_is_a_503(client, auth_headers):
    assert client.post(f"/api/v1/places/google/{PID}", headers=auth_headers).status_code == 503


def test_an_unknown_type_is_saved_as_other(google, client, auth_headers):
    google.on("materialize", info(primaryType="florist"))
    body = client.post(f"/api/v1/places/google/{PID}", headers=auth_headers).json()
    assert body["category"] == "other" and body["estimated_cost"] == 15.0


def test_saving_a_place_that_was_saved_at_the_same_moment_returns_the_winner(google, client, auth_headers, db):
    def racing(request, body):
        db.execute(
            text(
                "INSERT INTO places (category, estimated_cost, created_at, source, google_place_id) "
                "VALUES ('museum', 20, '2026-01-01 00:00:00', 'google', :pid)"
            ),
            {"pid": PID},
        )
        db.commit()
        return info()

    google.on("materialize", racing)
    response = client.post(f"/api/v1/places/google/{PID}", headers=auth_headers)
    assert response.status_code == 200
    assert db.query(Place).count() == 1


def test_old_coordinates_are_refreshed_and_fresh_ones_are_not(google, client, auth_headers, db):
    old = datetime.now(timezone.utc) - timedelta(days=40)
    row = Place(source="google", google_place_id=PID, category=PlaceCategory.MUSEUM, estimated_cost=20,
                latitude=1.0, longitude=2.0, provider_refreshed_at=old)
    db.add(row)
    db.commit()
    google.on("materialize", info())
    client.post(f"/api/v1/places/google/{PID}", headers=auth_headers)
    assert len(google.calls("materialize")) == 1
    db.refresh(row)
    assert (row.latitude, row.longitude) == (32.73, -117.15)
    client.post(f"/api/v1/places/google/{PID}", headers=auth_headers)
    assert len(google.calls("materialize")) == 1  # refreshed just now


def test_a_failed_refresh_keeps_the_row(google, client, auth_headers, db):
    row = Place(source="google", google_place_id=PID, category=PlaceCategory.MUSEUM, estimated_cost=20,
                latitude=1.0, longitude=2.0, provider_refreshed_at=datetime.now(timezone.utc) - timedelta(days=40))
    db.add(row)
    db.commit()
    google.on("materialize", httpx.Response(500))
    assert client.post(f"/api/v1/places/google/{PID}", headers=auth_headers).status_code == 200
    db.refresh(row)
    assert (row.latitude, row.longitude) == (1.0, 2.0)


def test_an_old_row_is_not_refreshed_without_a_provider(client, auth_headers, db):
    db.add(Place(source="google", google_place_id=PID, category=PlaceCategory.MUSEUM, estimated_cost=20,
                 provider_refreshed_at=datetime.now(timezone.utc) - timedelta(days=40)))
    db.commit()
    assert client.post(f"/api/v1/places/google/{PID}", headers=auth_headers).status_code == 200


# --- live names for saved places --------------------------------------------------------------------


@pytest.fixture()
def saved(db, user):
    """Two reviews of the same Google place, one bookmark of another, and a trip with both."""
    a = Place(source="google", google_place_id=PID, category=PlaceCategory.MUSEUM, estimated_cost=20, latitude=32.7, longitude=-117.1)
    b = Place(source="google", google_place_id=PID2, category=PlaceCategory.FOOD, estimated_cost=25, latitude=32.71, longitude=-117.12)
    db.add_all([a, b])
    db.commit()
    db.add_all([Review(user_id=user.id, place_id=a.id, rating=5), Bookmark(user_id=user.id, place_id=a.id), Bookmark(user_id=user.id, place_id=b.id)])
    db.commit()
    return a, b


def live(google):
    names = {PID: "Museum of Art", PID2: "Taco Stand"}

    def reply(request, body):
        pid = request.url.path.rsplit("/", 1)[-1]
        return {"id": pid, "displayName": {"text": names[pid]}, "googleMapsUri": f"https://maps.google.com/?cid={pid}"}

    google.on("enrich", reply)


def test_saved_places_show_live_names_in_bookmarks_trips_and_reviews(google, client, auth_headers, db, user, saved):
    from app.schemas.trip import TripCreate, TripStopCreate
    from app.services import trip as trip_service

    a, b = saved
    trip = trip_service.create_trip(db, user.id, TripCreate(name="T", stops=[TripStopCreate(place_id=a.id), TripStopCreate(place_id=b.id)]))
    live(google)
    bookmarks = client.get("/api/v1/bookmarks", headers=auth_headers).json()
    assert {b_["place"]["display_name"] for b_ in bookmarks} == {"Museum of Art", "Taco Stand"}
    assert all(b_["place"]["attribution"] == "Google Maps" and b_["place"]["name"] is None for b_ in bookmarks)
    stops = client.get(f"/api/v1/trips/{trip.id}", headers=auth_headers).json()["stops"]
    assert [s["place"]["display_name"] for s in stops] == ["Museum of Art", "Taco Stand"]
    assert stops[0]["place"]["maps_url"] == f"https://maps.google.com/?cid={PID}"
    reviews = client.get("/api/v1/reviews/mine", headers=auth_headers).json()
    assert reviews[0]["place"]["display_name"] == "Museum of Art"
    first = google.calls("enrich")[0]
    assert first.headers["x-goog-fieldmask"] == "id,displayName,googleMapsUri" == ENRICH_MASK
    assert first.url.path == f"/v1/places/{first.url.path.rsplit('/', 1)[-1]}"


def test_one_enrich_call_per_distinct_place_per_request(google, client, auth_headers, db, user, saved):
    a, _ = saved
    db.add(Review(user_id=user.id, place_id=a.id, rating=4))  # a second review of the same place
    db.commit()
    live(google)
    reviews = client.get("/api/v1/reviews/mine", headers=auth_headers).json()
    assert len(reviews) == 2
    assert len(google.calls("enrich")) == 1


def test_enrichment_failure_shows_google_place_with_a_built_link(google, client, auth_headers, saved):
    google.on("enrich", httpx.Response(500))
    bookmarks = client.get("/api/v1/bookmarks", headers=auth_headers).json()
    assert {b_["place"]["display_name"] for b_ in bookmarks} == {"Google place"}
    assert {b_["place"]["maps_url"] for b_ in bookmarks} == {maps_link(PID), maps_link(PID2)}


def test_no_key_means_no_enrichment_calls(client, auth_headers, saved):
    names = {b["place"]["display_name"] for b in client.get("/api/v1/bookmarks", headers=auth_headers).json()}
    assert names == {"Google place"}


def test_anonymous_place_page_makes_no_google_call(google, client, saved):
    a, _ = saved
    live(google)
    body = client.get(f"/api/v1/places/{a.id}").json()
    assert body["display_name"] == "Google place" and body["maps_url"] == maps_link(PID)
    assert google.requests == []


def test_a_signed_in_place_page_shows_the_live_name(google, client, auth_headers, saved):
    a, _ = saved
    live(google)
    assert client.get(f"/api/v1/places/{a.id}", headers=auth_headers).json()["display_name"] == "Museum of Art"


def test_local_places_are_unchanged_and_the_public_list_excludes_google_rows(google, client, db, saved):
    db.add(Place(name="Local Park", category=PlaceCategory.PARK, city="San Diego", estimated_cost=0))
    db.commit()
    listed = client.get("/api/v1/places").json()
    assert [p["name"] for p in listed] == ["Local Park"]
    assert listed[0]["display_name"] == "Local Park" and listed[0]["attribution"] is None and listed[0]["maps_url"] is None
    assert listed[0]["cost_is_estimate"] is False
    assert google.requests == []


def test_enrichment_is_bounded(google, monkeypatch, db):
    rows = [Place(source="google", google_place_id=f"ChIJmany_{i:02d}_ZZZZ", category=PlaceCategory.OTHER, estimated_cost=15) for i in range(9)]
    db.add_all(rows)
    db.commit()
    active, peak = {"now": 0, "peak": 0}, None

    def reply(request, body):
        active["now"] += 1
        active["peak"] = max(active["peak"], active["now"])
        time.sleep(0.05)
        active["now"] -= 1
        return {"displayName": {"text": "Name"}}

    google.on("enrich", reply)
    enrich_service.enrich_places(rows)
    assert len(google.calls("enrich")) == 9
    assert active["peak"] <= 6


def test_category_mapping():
    assert map_category("italian_restaurant") == PlaceCategory.FOOD
    assert map_category("coffee_shop") == PlaceCategory.CAFE
    assert map_category("art_gallery") == PlaceCategory.MUSEUM
    assert map_category("night_club") == PlaceCategory.NIGHTLIFE
    assert map_category("zoo") == PlaceCategory.ACTIVITY
    assert map_category("tourist_attraction") == PlaceCategory.VIEWPOINT
    assert map_category("florist") == PlaceCategory.OTHER
    assert map_category("florist", PlaceCategory.PARK) == PlaceCategory.PARK
    assert map_category(None) == PlaceCategory.OTHER


def test_search_query_dataclass_is_plain():
    assert SearchQuery("x", None).category is None and places_google.PAGE_SIZE == 10


def test_a_saved_place_page_load_makes_only_the_details_and_photo_calls(google, client, auth_headers, db, user):
    """The page asks for details (+ one photo), then checks bookmarks WITHOUT live-name lookups."""
    place = Place(source="google", google_place_id=PID, category=PlaceCategory.MUSEUM, estimated_cost=20)
    db.add(place)
    db.commit()
    db.add(Bookmark(user_id=user.id, place_id=place.id))
    db.commit()
    google.on("details", DETAILS)
    google.on("media", {"photoUri": "https://lh3.example.test/p"})
    google.on("enrich", {"displayName": {"text": "Museum of Art"}})
    details = client.get(f"/api/v1/places/google/{PID}", headers=auth_headers).json()
    assert details["local_place_id"] == place.id
    bookmarks = client.get("/api/v1/bookmarks?live_names=false", headers=auth_headers).json()
    assert [b["place_id"] for b in bookmarks] == [place.id]
    assert bookmarks[0]["place"]["display_name"] == "Google place"  # no lookup was made
    assert len(google.requests) == 2 and google.calls("enrich") == []
    # The default (the Profile page) still shows the live name.
    assert client.get("/api/v1/bookmarks", headers=auth_headers).json()[0]["place"]["display_name"] == "Museum of Art"
    assert len(google.calls("enrich")) == 1


def test_details_carry_live_coordinates_that_are_never_stored(google, client, auth_headers, db):
    google.on("details", DETAILS)
    body = client.get(f"/api/v1/places/google/{PID}", headers=auth_headers).json()
    assert (body["latitude"], body["longitude"]) == (32.73, -117.15)
    assert db.query(Place).count() == 0  # nothing was saved by looking


@pytest.mark.parametrize(
    "location", [None, {}, "x", {"latitude": 123, "longitude": -117.1}, {"latitude": 32.7, "longitude": 900}, {"latitude": "32.7", "longitude": "-117.1"}]
)
def test_missing_or_invalid_details_coordinates_are_null(google, client, auth_headers, location):
    data = {**DETAILS}
    if location is None:
        data.pop("location")
    else:
        data["location"] = location
    google.on("details", data)
    body = client.get(f"/api/v1/places/google/{PID}", headers=auth_headers).json()
    assert body["available"] is True and body["latitude"] is None and body["longitude"] is None  # both or neither


def test_unavailable_details_have_no_coordinates(client, auth_headers):
    body = client.get(f"/api/v1/places/google/{PID}", headers=auth_headers).json()
    assert body["available"] is False and body["latitude"] is None and body["longitude"] is None
