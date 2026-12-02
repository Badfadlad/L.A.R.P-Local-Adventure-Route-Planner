"""Google Routes (computeRoutes): real distance, time and a line to draw, one request per leg.

Rules this module keeps:
- The server key travels only in the X-Goog-Api-Key header, never in a URL, log or error.
- The field mask is explicit: distance, duration and the encoded polyline, nothing else.
- Travel-time estimates only: TRAFFIC_UNAWARE for driving, and never a departure or arrival time.
- Every upstream HTTP request counts once against the daily cap.
- COST stays ours: Google gives distance and time, and our own fare model prices the leg.
- Distance, time and the polyline are shown for one response and never stored.
"""

import logging
import math
import re
from typing import Sequence

import httpx

from app.core.settings import settings
from app.integrations import usage
from app.integrations.base import ProviderError
from app.integrations.deadline import Deadline, DeadlineExceeded, run_many
from app.integrations.http import make_client, request_json
from app.integrations.routes_estimate import Leg, Point, estimate_leg, fare_for

logger = logging.getLogger("app.integrations")

PROVIDER = "google-routes"
ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
ROUTES_MASK = "routes.distanceMeters,routes.duration,routes.polyline.encodedPolyline"
ROUTE_DEADLINE_SECONDS = 10.0
MAX_IN_FLIGHT = 4
METERS_PER_MILE = 1609.344

TRAVEL_MODE = {"driving": "DRIVE", "walking": "WALK", "biking": "BICYCLE", "transit": "TRANSIT"}
_DURATION = re.compile(r"^(\d+(?:\.\d+)?)s$")


def _waypoint(point: Point) -> dict:
    return {"location": {"latLng": {"latitude": point.latitude, "longitude": point.longitude}}}


def route_body(a: Point, b: Point, mode: str) -> dict:
    """The request body for one leg."""
    body = {
        "origin": _waypoint(a),
        "destination": _waypoint(b),
        "travelMode": TRAVEL_MODE[mode],
        "computeAlternativeRoutes": False,
        "languageCode": "en-US",
        "units": "IMPERIAL",
    }
    if mode == "driving":
        body["routingPreference"] = "TRAFFIC_UNAWARE"  # no live traffic, no departure time
    return body


def has_coordinates(point: Point) -> bool:
    return all(isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) for v in (point.latitude, point.longitude))


def _round_half_up(value: float) -> int:
    return int(value + 0.5)


def parse_route(data: dict) -> tuple[float, int, str | None]:
    """(miles, minutes, encoded polyline) from a computeRoutes response, or ProviderError."""
    routes = data.get("routes") if isinstance(data, dict) else None
    if not isinstance(routes, list) or not routes or not isinstance(routes[0], dict):
        raise ProviderError(PROVIDER, "invalid_response")  # no route (e.g. no transit between the stops)
    route = routes[0]
    meters = route.get("distanceMeters")
    duration = route.get("duration")
    match = _DURATION.match(duration) if isinstance(duration, str) else None
    if isinstance(meters, bool) or not isinstance(meters, (int, float)) or meters < 0 or not math.isfinite(meters) or not match:
        raise ProviderError(PROVIDER, "invalid_response")
    miles = round(meters / METERS_PER_MILE, 1)
    minutes = 0 if meters == 0 else max(1, _round_half_up(float(match.group(1)) / 60))
    polyline = route.get("polyline")
    encoded = polyline.get("encodedPolyline") if isinstance(polyline, dict) else None
    return miles, minutes, encoded if isinstance(encoded, str) and encoded else None


def reason_for(error: BaseException) -> str:
    if isinstance(error, DeadlineExceeded):
        return "deadline"
    if isinstance(error, ProviderError):
        return error.kind
    return "error"


class GoogleRoutesProvider:
    """RoutesProvider backed by Google Routes. `transport` is injectable for tests."""

    def __init__(self, transport: httpx.BaseTransport | None = None):
        self._transport = transport
        self._client = None

    @property
    def client(self) -> httpx.Client:
        if self._client is None:
            self._client = make_client(PROVIDER, self._transport)
        return self._client

    def fetch_leg(self, a: Point, b: Point, mode: str) -> tuple[float, int, str | None]:
        """One upstream request: counted once against the daily cap."""
        secret = settings.GOOGLE_MAPS_SERVER_KEY
        if secret is None:
            raise ProviderError(PROVIDER, "missing_key")
        if not usage.try_acquire():
            raise ProviderError(PROVIDER, "quota")
        headers = {
            "Content-Type": "application/json",
            "X-Goog-Api-Key": secret.get_secret_value(),
            "X-Goog-FieldMask": ROUTES_MASK,
        }
        data = request_json(self.client, "POST", ROUTES_URL, provider=PROVIDER, headers=headers, json=route_body(a, b, mode))
        return parse_route(data)

    def compute_legs(self, points: Sequence[Point], mode: str, deadline: Deadline | None = None) -> list[Leg]:
        """Real legs where Google answers; our estimate (with the reason) for any leg it can't."""
        deadline = deadline or Deadline(ROUTE_DEADLINE_SECONDS)
        pairs = list(zip(points, points[1:]))
        self.client  # build the HTTP client before the worker threads share it
        # Legs without usable coordinates make no request.
        calls = {i: (lambda a=a, b=b: self.fetch_leg(a, b, mode)) for i, (a, b) in enumerate(pairs) if has_coordinates(a) and has_coordinates(b)}
        outcomes = run_many(calls, deadline, cap=settings.EXTERNAL_TIMEOUT_SECONDS, max_in_flight=MAX_IN_FLIGHT)
        legs: list[Leg] = []
        for i, (a, b) in enumerate(pairs):
            if i not in outcomes:
                legs.append(estimate_leg(a, b, mode))  # missing_coordinates is set by the estimate
                legs[-1].fallback_reason = "missing_coordinates"
                continue
            ok, value = outcomes[i]
            if not ok:
                logger.warning("google routes leg failed (%s); using our estimate", reason_for(value))
                leg = estimate_leg(a, b, mode)
                leg.fallback_reason = reason_for(value)
                legs.append(leg)
                continue
            miles, minutes, polyline = value
            legs.append(
                Leg(a.key, b.key, mode, miles, minutes, fare_for(mode, miles), source="google", encoded_polyline=polyline)
            )
        return legs
