"""Our own small tables and helpers around Google places: no network, no settings.

LARP-owned numbers (cost and visit length per category) are ours, not Google's.
A Google place is stored only as its id; this module builds a link from that id.
"""

import re
from urllib.parse import quote

from app.models.enums import PlaceCategory

PLACE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{10,256}$")
PHOTO_NAME_RE = re.compile(r"^places/[A-Za-z0-9_-]{10,256}/photos/[A-Za-z0-9_-]{1,512}$")
GOOGLE_PLACE_LABEL = "Google place"  # shown when we hold no live name
GOOGLE_ATTRIBUTION = "Google Maps"

CATEGORY_COST = {
    PlaceCategory.FOOD: 25.0,
    PlaceCategory.CAFE: 8.0,
    PlaceCategory.MUSEUM: 20.0,
    PlaceCategory.PARK: 0.0,
    PlaceCategory.BEACH: 0.0,
    PlaceCategory.VIEWPOINT: 0.0,
    PlaceCategory.NIGHTLIFE: 20.0,
    PlaceCategory.SHOP: 25.0,
    PlaceCategory.ACTIVITY: 30.0,
    PlaceCategory.OTHER: 15.0,
}
CATEGORY_DURATION = {
    PlaceCategory.FOOD: 75,
    PlaceCategory.CAFE: 45,
    PlaceCategory.MUSEUM: 90,
    PlaceCategory.PARK: 60,
    PlaceCategory.BEACH: 90,
    PlaceCategory.VIEWPOINT: 30,
    PlaceCategory.NIGHTLIFE: 90,
    PlaceCategory.SHOP: 60,
    PlaceCategory.ACTIVITY: 120,
    PlaceCategory.OTHER: 60,
}

_TYPE_CATEGORY = {
    "meal_takeaway": PlaceCategory.FOOD,
    "food": PlaceCategory.FOOD,
    "cafe": PlaceCategory.CAFE,
    "coffee_shop": PlaceCategory.CAFE,
    "bakery": PlaceCategory.CAFE,
    "tea_house": PlaceCategory.CAFE,
    "museum": PlaceCategory.MUSEUM,
    "art_gallery": PlaceCategory.MUSEUM,
    "park": PlaceCategory.PARK,
    "garden": PlaceCategory.PARK,
    "national_park": PlaceCategory.PARK,
    "hiking_area": PlaceCategory.PARK,
    "beach": PlaceCategory.BEACH,
    "bar": PlaceCategory.NIGHTLIFE,
    "night_club": PlaceCategory.NIGHTLIFE,
    "pub": PlaceCategory.NIGHTLIFE,
    "wine_bar": PlaceCategory.NIGHTLIFE,
    "tourist_attraction": PlaceCategory.VIEWPOINT,
    "observation_deck": PlaceCategory.VIEWPOINT,
    "scenic_spot": PlaceCategory.VIEWPOINT,
    "shopping_mall": PlaceCategory.SHOP,
    "store": PlaceCategory.SHOP,
    "market": PlaceCategory.SHOP,
    "zoo": PlaceCategory.ACTIVITY,
    "aquarium": PlaceCategory.ACTIVITY,
    "amusement_park": PlaceCategory.ACTIVITY,
    "bowling_alley": PlaceCategory.ACTIVITY,
}


def map_category(primary_type: str | None, hint: PlaceCategory | None = None) -> PlaceCategory:
    """Our category for a Google type; else the category of the query that found it; else other."""
    if primary_type:
        if primary_type in _TYPE_CATEGORY:
            return _TYPE_CATEGORY[primary_type]
        if primary_type == "restaurant" or primary_type.endswith("_restaurant"):
            return PlaceCategory.FOOD
    return hint or PlaceCategory.OTHER


def is_valid_place_id(place_id: str) -> bool:
    return bool(PLACE_ID_RE.match(place_id or ""))


def maps_link(place_id: str) -> str:
    """A Google Maps link built from the id alone (no stored Google data)."""
    return f"https://www.google.com/maps/search/?api=1&query=Google&query_place_id={quote(place_id, safe='')}"
