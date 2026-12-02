"""Transient Google data shapes. Nothing here is stored (see the Google data rule)."""

from pydantic import BaseModel

from app.models.enums import PlaceCategory


class GooglePlaceResult(BaseModel):
    """One search result, shown live and never persisted."""

    google_place_id: str
    name: str | None = None
    address: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    primary_type: str | None = None
    primary_type_display: str | None = None
    rating: float | None = None
    rating_count: int | None = None
    price_level: str | None = None
    business_status: str | None = None
    open_now: bool | None = None
    category: PlaceCategory = PlaceCategory.OTHER  # our label
    maps_url: str
    estimated_cost: float = 0.0  # our default for the category, not Google's price
    cost_is_estimate: bool = True


class GooglePhotoAttribution(BaseModel):
    display_name: str | None = None
    uri: str | None = None


class GooglePhoto(BaseModel):
    uri: str
    width: int | None = None
    height: int | None = None
    attributions: list[GooglePhotoAttribution] = []


class GooglePlaceDetails(BaseModel):
    """GET /places/google/{id}: live details, or a minimal "unavailable" answer."""

    google_place_id: str
    available: bool
    name: str
    maps_url: str
    category: PlaceCategory = PlaceCategory.OTHER
    estimated_cost: float = 0.0
    cost_is_estimate: bool = True
    local_place_id: int | None = None
    # Live, transient coordinates (from the details response); never stored.
    latitude: float | None = None
    longitude: float | None = None
    address: str | None = None
    primary_type_display: str | None = None
    rating: float | None = None
    rating_count: int | None = None
    price_level: str | None = None
    business_status: str | None = None
    weekday_descriptions: list[str] = []
    website_uri: str | None = None
    photo: GooglePhoto | None = None
    attribution: str = "Google Maps"
