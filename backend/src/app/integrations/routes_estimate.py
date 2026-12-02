"""Estimated travel legs, miles/minutes/cost, with no external calls.

A port of the original frontend estimate (frontend/src/lib/route.js) so the numbers
stay the same. The backend is now the single source of truth for these figures.
"""

from dataclasses import dataclass
from math import asin, cos, radians, sin, sqrt
from typing import Sequence

MODE_SPEED_MPH = {"walking": 3, "biking": 10, "driving": 22, "transit": 12}
TRANSIT_WAIT_MIN = 6
ROAD_FACTOR = 1.3  # streets are longer than the straight line
TRANSIT_FARE = 2.5  # per leg
TRANSIT_DAY_PASS = 6  # cap on the transit total
FUEL_PER_MILE = 0.2
PARKING = 2.5  # per stop driven to
EARTH_RADIUS_MILES = 3958.8


@dataclass(frozen=True)
class Point:
    """A stop's position. `key` identifies the stop (its trip_stop id)."""

    key: int
    latitude: float | None
    longitude: float | None


@dataclass
class Leg:
    from_stop_id: int
    to_stop_id: int
    mode: str
    miles: float
    minutes: int
    cost: float
    missing_coordinates: bool = False
    source: str = "estimate"  # "estimate" (ours) or "google" (a real route)
    encoded_polyline: str | None = None  # Google legs only; shown, never stored
    fallback_reason: str | None = None  # why an estimate was used instead of Google


def haversine_miles(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    d_lat = radians(lat2 - lat1)
    d_lon = radians(lon2 - lon1)
    a = sin(d_lat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(d_lon / 2) ** 2
    return 2 * EARTH_RADIUS_MILES * asin(sqrt(a))


def _round_half_up(value: float, digits: int = 0) -> float:
    # JavaScript's Math.round rounds halves up; Python's round() rounds to even.
    factor = 10**digits
    return int(value * factor + 0.5) / factor


def fare_for(mode: str, miles: float) -> float:
    """Our fare model for one leg of `miles` (shared by estimated and Google legs; never a Google fare)."""
    if miles <= 0:
        return 0.0  # same spot: no fuel, no parking, no fare
    if mode == "driving":
        return round(miles * FUEL_PER_MILE + PARKING, 2)
    if mode == "transit":
        return TRANSIT_FARE
    return 0.0


def estimate_leg(a: Point, b: Point, mode: str) -> Leg:
    if None in (a.latitude, a.longitude, b.latitude, b.longitude):
        return Leg(a.key, b.key, mode, 0.0, 0, 0.0, missing_coordinates=True)
    miles = _round_half_up(haversine_miles(a.latitude, a.longitude, b.latitude, b.longitude) * ROAD_FACTOR, 1)
    if miles == 0:
        # Same spot: no travel, so no cost (no fuel, no parking, no fare).
        return Leg(a.key, b.key, mode, 0.0, 0, 0.0)
    minutes = max(1, int(_round_half_up(miles / MODE_SPEED_MPH[mode] * 60)))
    if mode == "transit":
        minutes += TRANSIT_WAIT_MIN
    return Leg(a.key, b.key, mode, miles, minutes, fare_for(mode, miles))


def transport_cost(legs: Sequence[Leg], mode: str) -> float:
    total = sum(leg.cost for leg in legs)
    if mode == "transit":
        total = min(total, TRANSIT_DAY_PASS)
    return round(total, 2)


class EstimateRoutesProvider:
    """RoutesProvider implementation that estimates from straight-line distance."""

    def compute_legs(self, points: Sequence[Point], mode: str) -> list[Leg]:
        return [estimate_leg(points[i], points[i + 1], mode) for i in range(len(points) - 1)]
