"""Live Google names for saved places, fetched per response and never stored.

Google rows hold only an id. To show a name we ask Google (name and link only), once per
distinct place per request, a few at a time, within a short overall deadline. If anything
fails, the place is shown as "Google place" with a link built from its id.
"""

import logging

from app.core.logging_setup import console_logger
from app.core.settings import settings
from app.integrations.deadline import Deadline, run_many
from app.integrations.registry import google_maps_available
from app.services import google_places

logger = console_logger("app.google")

ENRICH_DEADLINE_SECONDS = 6.0
MAX_IN_FLIGHT = 6


def enrich_places(places, *, allow_calls: bool = True) -> None:
    """Set the live name and link on Google rows (in memory only)."""
    google_rows = [p for p in places if p is not None and p.source == "google" and p.google_place_id]
    if not google_rows or not allow_calls or not google_maps_available():
        return
    ids = list(dict.fromkeys(p.google_place_id for p in google_rows))  # one call per distinct place
    provider = google_places.make_provider()
    provider.client  # build the HTTP client before the worker threads share it
    outcomes = run_many(
        {pid: (lambda pid=pid: provider.enrich(pid)) for pid in ids},
        Deadline(ENRICH_DEADLINE_SECONDS),
        cap=settings.EXTERNAL_TIMEOUT_SECONDS,
        max_in_flight=MAX_IN_FLIGHT,
    )
    live = {}
    for pid, (ok, value) in outcomes.items():
        if ok:
            live[pid] = value
        else:
            logger.warning("google enrich failed (%s)", google_places.reason_for(value))
    for place in google_rows:
        if place.google_place_id in live:
            name, url = live[place.google_place_id]
            place._live_name = name
            place._live_maps_url = url


def enrich_trip(trip, *, allow_calls: bool = True):
    enrich_places([stop.place for stop in trip.stops], allow_calls=allow_calls)
    return trip


def enrich_items(items, *, allow_calls: bool = True):
    """Bookmarks or reviews: anything with a `.place`."""
    enrich_places([item.place for item in items], allow_calls=allow_calls)
    return items
