"""Google-backed features: search for the home page, live place details, and saving ("materializing")
a Google place as a minimal row of our own.

Only the Google place id, our category, temporary coordinates and our own defaults are stored.
"""

import logging
import threading
import time
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.logging_setup import console_logger
from app.core.settings import settings
from app.integrations.base import ProviderError
from app.integrations.deadline import Deadline, DeadlineExceeded, run_many, run_within
from app.integrations.google_data import CATEGORY_COST, CATEGORY_DURATION, GOOGLE_PLACE_LABEL, map_category, maps_link
from app.integrations.places_google import GooglePlacesProvider, build_queries, rank
from app.integrations.registry import google_maps_available
from app.models import Place
from app.schemas.google import GooglePlaceDetails, GooglePlaceResult
from app.schemas.intent import PlanIntent

logger = console_logger("app.google")

MAX_RESULTS = 10
DETAILS_DEADLINE_SECONDS = 15.0
COORDINATE_MAX_AGE = timedelta(days=30)


def make_provider() -> GooglePlacesProvider:
    """Overridden in tests (to use a mock transport)."""
    return GooglePlacesProvider()


def reason_for(error: BaseException) -> str:
    if isinstance(error, DeadlineExceeded):
        return "deadline"
    if isinstance(error, ProviderError):
        return error.kind
    return "error"


def unavailable_reason() -> str | None:
    """Why Google can't be used right now, or None."""
    if google_maps_available():
        return None
    return "missing_key" if settings.EXTERNAL_APIS_ENABLED else "disabled"


# --- search (home page) ----------------------------------------------------------


def search_for_intent(
    intent: PlanIntent, deadline: Deadline
) -> tuple[list[tuple[float, GooglePlaceResult, list[str]]], str | None]:
    """(ranked results, fallback reason). An empty list always comes with a reason."""
    queries = build_queries(intent)
    provider = make_provider()
    provider.client  # build the HTTP client before the worker threads share it
    outcomes = run_many(
        {i: (lambda q=q: provider.search(q, intent)) for i, q in enumerate(queries)},
        deadline,
        cap=settings.EXTERNAL_TIMEOUT_SECONDS,
        max_in_flight=2,
    )
    ranked_lists, first_error = [], None
    for i, query in enumerate(queries):
        ok, value = outcomes[i]
        if not ok:
            first_error = first_error or value
            logger.warning("google search failed (%s)", reason_for(value))
            continue
        ranked = rank([(place, query) for place in value], intent)
        if ranked:
            ranked_lists.append(ranked)

    merged, seen = [], set()
    cursor = 0
    while len(merged) < MAX_RESULTS and any(cursor < len(r) for r in ranked_lists):
        for ranked in ranked_lists:  # interleave, so every searched category shows near the top
            if cursor < len(ranked) and len(merged) < MAX_RESULTS:
                score, place, reasons = ranked[cursor]
                if place.google_place_id not in seen:
                    seen.add(place.google_place_id)
                    merged.append((score, place, reasons))
        cursor += 1
    remember_results([place for _, place, _ in merged])
    if merged:
        return merged, None
    return [], reason_for(first_error) if first_error else "empty"


# --- details -----------------------------------------------------------------------


def _local_row(db: Session, place_id: str) -> Place | None:
    return db.scalar(select(Place).where(Place.google_place_id == place_id))


def _unavailable(place_id: str, local: Place | None) -> GooglePlaceDetails:
    return GooglePlaceDetails(
        google_place_id=place_id,
        available=False,
        name=GOOGLE_PLACE_LABEL,
        maps_url=maps_link(place_id),
        local_place_id=local.id if local else None,
        category=local.category if local else map_category(None),
        estimated_cost=local.estimated_cost if local else CATEGORY_COST[map_category(None)],
    )


def get_details(db: Session, place_id: str) -> GooglePlaceDetails:
    """Live details for the page. Any problem gives the minimal "unavailable" answer, never an error."""
    local = _local_row(db, place_id)
    fallback = _unavailable(place_id, local)
    if not google_maps_available():
        return fallback

    def job():
        provider = make_provider()
        data = provider.details(place_id)
        try:
            photo = provider.photo(data)
        except Exception as error:  # noqa: BLE001 - the page works without a photo
            logger.warning("google photo failed (%s)", reason_for(error))
            photo = None
        return data, photo

    try:
        data, photo = run_within(job, Deadline(DETAILS_DEADLINE_SECONDS))
    except Exception as error:  # noqa: BLE001 - never a 5xx for an unavailable provider
        logger.warning("google details failed (%s)", reason_for(error))
        return fallback

    category = map_category(data.get("primaryType"), local.category if local else None)
    uri = data.get("googleMapsUri")
    display = data.get("displayName")
    name = display.get("text") if isinstance(display, dict) else None
    type_display = data.get("primaryTypeDisplayName")
    hours = (data.get("regularOpeningHours") or {}).get("weekdayDescriptions")
    website = data.get("websiteUri")
    rating, count = data.get("rating"), data.get("userRatingCount")
    location = data.get("location") if isinstance(data.get("location"), dict) else {}
    lat, lng = location.get("latitude"), location.get("longitude")
    # Both or neither: half a coordinate is no use.
    coordinates_ok = (
        all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in (lat, lng))
        and -90 <= lat <= 90
        and -180 <= lng <= 180
    )
    return GooglePlaceDetails(
        google_place_id=place_id,
        available=True,
        name=name or GOOGLE_PLACE_LABEL,
        maps_url=uri if isinstance(uri, str) and uri.startswith("https://") else maps_link(place_id),
        category=category,
        estimated_cost=CATEGORY_COST[category],
        local_place_id=local.id if local else None,
        latitude=lat if coordinates_ok else None,
        longitude=lng if coordinates_ok else None,
        address=data.get("formattedAddress") if isinstance(data.get("formattedAddress"), str) else None,
        primary_type_display=type_display.get("text") if isinstance(type_display, dict) else None,
        rating=float(rating) if isinstance(rating, (int, float)) else None,
        rating_count=int(count) if isinstance(count, (int, float)) else None,
        price_level=data.get("priceLevel") if isinstance(data.get("priceLevel"), str) else None,
        business_status=data.get("businessStatus") if isinstance(data.get("businessStatus"), str) else None,
        weekday_descriptions=[d for d in hours if isinstance(d, str)] if isinstance(hours, list) else [],
        website_uri=website if isinstance(website, str) and website.startswith(("https://", "http://")) else None,
        photo=photo,
    )


# --- materialize ---------------------------------------------------------------------


def _aware(value: datetime | None) -> datetime | None:
    if value is not None and value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def _apply_location(place: Place, info: dict, now: datetime) -> None:
    location = info.get("location") if isinstance(info.get("location"), dict) else {}
    place.latitude = location.get("latitude")
    place.longitude = location.get("longitude")
    place.provider_refreshed_at = now


# Search results we may reuse when the user saves one of them a moment later, so saving
# needs no extra Google call. Only what we are allowed to store anyway: coordinates, the
# primary type (for our category) and the business status. Never names or other content.
RECENT_TTL_SECONDS = 30 * 60
RECENT_MAX = 1000
_recent: dict[str, tuple[float, dict]] = {}
_recent_lock = threading.Lock()


def remember_results(places) -> None:
    now = time.monotonic()
    with _recent_lock:
        for p in places:
            if p.latitude is None or p.longitude is None:
                continue
            _recent[p.google_place_id] = (now, {
                "location": {"latitude": p.latitude, "longitude": p.longitude},
                "primaryType": p.primary_type,
                "businessStatus": p.business_status,
            })
        if len(_recent) > RECENT_MAX:  # drop the oldest
            for key, _ in sorted(_recent.items(), key=lambda kv: kv[1][0])[: len(_recent) - RECENT_MAX]:
                _recent.pop(key, None)


def recent_info(place_id: str) -> dict | None:
    with _recent_lock:
        entry = _recent.get(place_id)
        if entry is None:
            return None
        if time.monotonic() - entry[0] > RECENT_TTL_SECONDS:
            _recent.pop(place_id, None)
            return None
        return entry[1]


def forget_recent() -> None:
    """For tests."""
    with _recent_lock:
        _recent.clear()


def _materialize_info(place_id: str) -> dict:
    return recent_info(place_id) or run_within(
        lambda: make_provider().materialize_info(place_id), Deadline(DETAILS_DEADLINE_SECONDS)
    )


def materialize(db: Session, place_id: str, *, commit: bool = True) -> tuple[Place, bool]:
    """(row, created). Saves only the id, our category, coordinates and our defaults.
    With commit=False the row is only flushed, so the caller's transaction decides."""
    save = db.commit if commit else db.flush
    now = datetime.now(timezone.utc)
    existing = _local_row(db, place_id)
    if existing is not None:
        refreshed = _aware(existing.provider_refreshed_at)
        if google_maps_available() and (refreshed is None or now - refreshed > COORDINATE_MAX_AGE):
            try:
                _apply_location(existing, _materialize_info(place_id), now)
                save()
            except Exception as error:  # noqa: BLE001 - stale coordinates are fine
                if commit:
                    db.rollback()
                logger.warning("google refresh failed (%s)", reason_for(error))
        return existing, False

    failure = HTTPException(status_code=503, detail="Couldn't save this Google place right now")
    if not google_maps_available():
        raise failure
    try:
        info = _materialize_info(place_id)
    except Exception as error:  # noqa: BLE001
        logger.warning("google materialize failed (%s)", reason_for(error))
        raise failure from None
    status = info.get("businessStatus")
    if status is not None and status not in ("OPERATIONAL", "BUSINESS_STATUS_UNSPECIFIED"):
        raise HTTPException(status_code=409, detail="This place is closed")

    category = map_category(info.get("primaryType"))
    place = Place(
        source="google",
        google_place_id=place_id,
        category=category,
        estimated_cost=CATEGORY_COST[category],
        typical_duration_minutes=CATEGORY_DURATION[category],
    )
    _apply_location(place, info, now)
    db.add(place)
    if not commit:
        db.flush()
        return place, True
    try:
        db.commit()
    except IntegrityError:  # two requests saved the same place at once
        db.rollback()
        winner = _local_row(db, place_id)
        if winner is None:
            raise failure from None
        return winner, False
    db.refresh(place)
    return place, True
