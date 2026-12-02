"""Google Places (New) provider: text search, place details, a minimal "materialize" lookup,
a name-only lookup for display, and one photo.

Rules this module keeps:
- The server key travels only in the X-Goog-Api-Key header, never in a URL, log or error.
- Every field mask is explicit (never "*").
- Every upstream HTTP request counts once against the daily cap.
- Results are transient. Photo names expire, so they are never stored.
"""

import logging
import math
from dataclasses import dataclass

import httpx

from app.core.settings import settings
from app.integrations import usage
from app.integrations.base import ProviderError
from app.integrations.google_data import (
    CATEGORY_COST,
    PHOTO_NAME_RE,
    map_category,
    maps_link,
)
from app.integrations.http import make_client, request_json
from app.models.enums import PlaceCategory
from app.schemas.google import GooglePhoto, GooglePhotoAttribution, GooglePlaceResult
from app.schemas.intent import PlanIntent

logger = logging.getLogger("app.integrations")

PROVIDER = "google"
BASE_URL = "https://places.googleapis.com/v1"
SEARCH_URL = f"{BASE_URL}/places:searchText"

SEARCH_MASK = (
    "places.id,places.displayName,places.formattedAddress,places.location,places.primaryType,"
    "places.primaryTypeDisplayName,places.rating,places.userRatingCount,places.priceLevel,"
    "places.businessStatus"
)
OPEN_NOW_MASK = "places.currentOpeningHours.openNow"
DETAILS_MASK = (
    "id,displayName,formattedAddress,location,primaryType,primaryTypeDisplayName,rating,userRatingCount,"
    "priceLevel,businessStatus,regularOpeningHours.weekdayDescriptions,websiteUri,googleMapsUri,photos"
)
MATERIALIZE_MASK = "id,location,primaryType,businessStatus"
ENRICH_MASK = "id,displayName,googleMapsUri"

SAN_DIEGO = {"latitude": 32.7157, "longitude": -117.1611}
BIAS_RADIUS_METERS = 30000.0
PAGE_SIZE = 10
PHOTO_WIDTH_PX = 800

# Rough per-person dollars for a Google price level. Used only to rank, in memory, for one request.
_PRICE_LEVEL_DOLLARS = {
    "PRICE_LEVEL_FREE": 0.0,
    "PRICE_LEVEL_INEXPENSIVE": 15.0,
    "PRICE_LEVEL_MODERATE": 35.0,
    "PRICE_LEVEL_EXPENSIVE": 70.0,
    "PRICE_LEVEL_VERY_EXPENSIVE": 120.0,
}

_BASE_TERM = {
    PlaceCategory.FOOD: "restaurant",
    PlaceCategory.CAFE: "coffee shop",
    PlaceCategory.PARK: "park",
    PlaceCategory.MUSEUM: "museum",
    PlaceCategory.BEACH: "beach",
    PlaceCategory.VIEWPOINT: "scenic viewpoint",
    PlaceCategory.NIGHTLIFE: "bar",
    PlaceCategory.SHOP: "shopping",
    PlaceCategory.ACTIVITY: "things to do",
    PlaceCategory.OTHER: "things to do",
}
_VIBE_WORDS = {
    "romantic": "romantic",
    "family": "family friendly",
    "quiet": "quiet",
    "scenic": "scenic",
    "lively": "lively",
    "budget": "cheap",
}
_VIBE_CATEGORIES = {PlaceCategory.FOOD, PlaceCategory.CAFE, PlaceCategory.NIGHTLIFE, PlaceCategory.VIEWPOINT}
_MEAL_WORDS = {"breakfast", "brunch", "lunch", "dinner", "dessert"}


@dataclass
class SearchQuery:
    text: str
    category: PlaceCategory | None


def build_queries(intent: PlanIntent) -> list[SearchQuery]:
    """One search for a single category, at most two for several, one for none."""
    where = f" in {intent.area}, San Diego, CA" if intent.area else " in San Diego, CA"
    queries: list[SearchQuery] = []
    for category in intent.categories[:2]:
        words: list[str] = []
        if category in _VIBE_CATEGORIES:
            words += [_VIBE_WORDS[v] for v in intent.vibe[:2] if v in _VIBE_WORDS]
        if category == PlaceCategory.FOOD and intent.meal in _MEAL_WORDS:
            words.append(intent.meal)
        words += [k for k in intent.keywords if k.lower() not in " ".join(words).lower()][:2]
        base = _BASE_TERM[category]
        if base.lower() not in " ".join(words).lower():
            words.append(base)
        queries.append(SearchQuery(" ".join(words) + where, category))
    if not queries:
        words = list(intent.keywords) or (["things to do"])
        queries.append(SearchQuery(" ".join(words) + where, None))
    return queries


def search_body(query: SearchQuery, intent: PlanIntent) -> dict:
    body = {
        "textQuery": query.text,
        "locationBias": {"circle": {"center": dict(SAN_DIEGO), "radius": BIAS_RADIUS_METERS}},
        "pageSize": PAGE_SIZE,
        "languageCode": "en",
        "regionCode": "US",
    }
    if intent.open_now:
        body["openNow"] = True
    return body


def search_mask(intent: PlanIntent) -> str:
    return f"{SEARCH_MASK},{OPEN_NOW_MASK}" if intent.open_now else SEARCH_MASK


def _text(value) -> str | None:
    """Google LocalizedText {text, languageCode} -> the text."""
    if isinstance(value, dict):
        value = value.get("text")
    return value if isinstance(value, str) and value else None


def parse_place(raw: dict, hint: PlaceCategory | None = None) -> GooglePlaceResult | None:
    """A search result as our transient model, or None if unusable or not operating."""
    if not isinstance(raw, dict):
        return None
    place_id = raw.get("id")
    if not isinstance(place_id, str) or not place_id:
        return None
    status = raw.get("businessStatus")
    if status is not None and status != "BUSINESS_STATUS_UNSPECIFIED" and status != "OPERATIONAL":
        return None  # closed temporarily or permanently, or not open yet
    location = raw.get("location") if isinstance(raw.get("location"), dict) else {}
    category = map_category(raw.get("primaryType"), hint)
    opening = raw.get("currentOpeningHours")
    open_now = opening.get("openNow") if isinstance(opening, dict) and isinstance(opening.get("openNow"), bool) else None
    rating = raw.get("rating")
    count = raw.get("userRatingCount")
    return GooglePlaceResult(
        google_place_id=place_id,
        name=_text(raw.get("displayName")),
        address=raw.get("formattedAddress") if isinstance(raw.get("formattedAddress"), str) else None,
        latitude=location.get("latitude"),
        longitude=location.get("longitude"),
        primary_type=raw.get("primaryType") if isinstance(raw.get("primaryType"), str) else None,
        primary_type_display=_text(raw.get("primaryTypeDisplayName")),
        rating=float(rating) if isinstance(rating, (int, float)) else None,
        rating_count=int(count) if isinstance(count, (int, float)) else None,
        price_level=raw.get("priceLevel") if isinstance(raw.get("priceLevel"), str) else None,
        business_status=status if isinstance(status, str) else None,
        open_now=open_now,
        category=category,
        maps_url=maps_link(place_id),
        estimated_cost=CATEGORY_COST[category],
    )


def rank(results: list[tuple[GooglePlaceResult, SearchQuery]], intent: PlanIntent) -> list[tuple[float, GooglePlaceResult, list[str]]]:
    """Score one query's results (ours: category, rating, popularity, budget, open now, area)."""
    scored = []
    per_person = None if intent.budget_total is None else intent.budget_total / intent.party_size
    for order, (place, query) in enumerate(results):
        score, reasons = 0.0, []
        if query.category is None:
            wanted = intent.categories
        else:
            wanted = [query.category]
        if place.category in wanted:
            score += 3
            reasons.append(f"Matches {place.category.value}")
        if place.rating is not None:
            score += max(0.0, min(2.0, place.rating - 3.0))
            if place.rating_count:
                reasons.append(f"Rated {place.rating:.1f} ({place.rating_count:,})")
        if place.rating_count:
            score += 0.3 * math.log(place.rating_count + 1)
        if per_person is not None and place.price_level in _PRICE_LEVEL_DOLLARS:
            if _PRICE_LEVEL_DOLLARS[place.price_level] <= per_person:
                score += 1
                reasons.append(f"Fits your ${intent.budget_total:g} budget")
            else:
                score -= 1.5
        if intent.open_now and place.open_now:
            score += 1
            reasons.append("Open now")
        if intent.area and place.address and intent.area.lower() in place.address.lower():
            score += 1
            reasons.append(f"In {intent.area}")
        scored.append((score - order * 0.01, place, reasons))
    scored.sort(key=lambda item: -item[0])
    return scored


class GooglePlacesProvider:
    """PlacesProvider backed by Google Places (New). `transport` is injectable for tests."""

    def __init__(self, transport: httpx.BaseTransport | None = None):
        self._transport = transport
        self._client = None

    @property
    def client(self) -> httpx.Client:
        if self._client is None:
            self._client = make_client(PROVIDER, self._transport)
        return self._client

    def _headers(self, mask: str | None) -> dict:
        secret = settings.GOOGLE_MAPS_SERVER_KEY
        if secret is None:
            raise ProviderError(PROVIDER, "missing_key")
        headers = {"X-Goog-Api-Key": secret.get_secret_value()}
        if mask is not None:
            headers["X-Goog-FieldMask"] = mask
        return headers

    def _call(self, method: str, url: str, *, mask: str | None, json=None, params=None) -> dict:
        """One upstream HTTP request: counted once against the daily cap."""
        headers = self._headers(mask)
        if not usage.try_acquire():
            raise ProviderError(PROVIDER, "quota")
        if json is not None:
            headers["Content-Type"] = "application/json"
        return request_json(self.client, method, url, provider=PROVIDER, headers=headers, json=json, params=params)

    # --- PlacesProvider ---------------------------------------------------------

    def search(self, query: SearchQuery, intent: PlanIntent) -> list[GooglePlaceResult]:
        data = self._call("POST", SEARCH_URL, mask=search_mask(intent), json=search_body(query, intent))
        places = data.get("places") or []
        if not isinstance(places, list):
            raise ProviderError(PROVIDER, "invalid_response")
        parsed = (parse_place(raw, query.category) for raw in places)
        return [p for p in parsed if p is not None]

    def details(self, place_id: str) -> dict:
        return self._call("GET", f"{BASE_URL}/places/{place_id}", mask=DETAILS_MASK)

    def materialize_info(self, place_id: str) -> dict:
        return self._call("GET", f"{BASE_URL}/places/{place_id}", mask=MATERIALIZE_MASK)

    def enrich(self, place_id: str) -> tuple[str | None, str | None]:
        """(live name, live Google Maps link) for display only."""
        data = self._call("GET", f"{BASE_URL}/places/{place_id}", mask=ENRICH_MASK)
        uri = data.get("googleMapsUri")
        return _text(data.get("displayName")), uri if isinstance(uri, str) and uri.startswith("https://") else None

    def photo(self, details: dict) -> GooglePhoto | None:
        """The first photo of a place (one media request), or None. Photo names are never stored."""
        photos = details.get("photos")
        if not isinstance(photos, list) or not photos or not isinstance(photos[0], dict):
            return None
        first = photos[0]
        name = first.get("name")
        if not isinstance(name, str) or not PHOTO_NAME_RE.match(name):
            return None
        media = self._call(
            "GET",
            f"{BASE_URL}/{name}/media",
            mask=None,
            params={"maxWidthPx": PHOTO_WIDTH_PX, "skipHttpRedirect": "true"},
        )
        uri = media.get("photoUri")
        if not isinstance(uri, str) or not uri.startswith("https://"):
            return None
        attributions = []
        for item in first.get("authorAttributions") or []:
            if not isinstance(item, dict):
                continue
            link = item.get("uri")
            attributions.append(
                GooglePhotoAttribution(
                    display_name=item.get("displayName") if isinstance(item.get("displayName"), str) else None,
                    uri=link if isinstance(link, str) and link.startswith(("https://", "http://")) else None,
                )
            )
        width, height = first.get("widthPx"), first.get("heightPx")
        return GooglePhoto(
            uri=uri,
            width=width if isinstance(width, int) else None,
            height=height if isinstance(height, int) else None,
            attributions=attributions,
        )
