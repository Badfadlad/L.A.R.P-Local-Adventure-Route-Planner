"""Legs for a trip: real Google routes when we can, our own estimate for anything else."""

import logging
from dataclasses import dataclass

from app.core.settings import settings
from app.integrations.deadline import Deadline
from app.integrations.registry import google_maps_available
from app.integrations.routes_estimate import Leg, Point, estimate_leg
from app.integrations.routes_google import ROUTE_DEADLINE_SECONDS, GoogleRoutesProvider

logger = logging.getLogger("app.integrations")

LABEL_GOOGLE = "Real routes from Google Maps"
LABEL_MIXED = "Partly estimated — some legs use our estimate"
LABEL_ESTIMATE = "Estimated"
TRANSIT_NOTE = "Based on current transit schedules"


def make_routes_provider() -> GoogleRoutesProvider:
    """Overridden in tests (to use a mock transport)."""
    return GoogleRoutesProvider()


@dataclass
class RoutedLegs:
    legs: list[Leg]
    route_source: str  # "google" | "mixed" | "estimate"
    route_label: str
    transit_note: str | None


def _summarize(legs: list[Leg], mode: str) -> RoutedLegs:
    google = sum(1 for leg in legs if leg.source == "google")
    if legs and google == len(legs):
        source, label = "google", LABEL_GOOGLE
    elif google:
        source, label = "mixed", LABEL_MIXED
    else:
        source, label = "estimate", LABEL_ESTIMATE
    return RoutedLegs(legs, source, label, TRANSIT_NOTE if mode == "transit" and google else None)


def estimated_legs(points: list[Point], mode: str, reason: str | None = None) -> RoutedLegs:
    """Our estimate only: no provider calls at all."""
    legs = [estimate_leg(points[i], points[i + 1], mode) for i in range(len(points) - 1)]
    for leg in legs:
        leg.fallback_reason = reason or ("missing_coordinates" if leg.missing_coordinates else None)
    return _summarize(legs, mode)


def route_legs(points: list[Point], mode: str) -> RoutedLegs:
    """Google where available, per-leg fallback to our estimate; never an error for the caller."""
    if len(points) < 2:
        return estimated_legs(points, mode)
    if not google_maps_available():
        return estimated_legs(points, mode, "missing_key" if settings.EXTERNAL_APIS_ENABLED else "disabled")
    try:
        legs = make_routes_provider().compute_legs(points, mode, Deadline(ROUTE_DEADLINE_SECONDS))
    except Exception:  # noqa: BLE001 - a routing bug must not break saving a trip
        logger.warning("google routes failed unexpectedly; using our estimate")
        return estimated_legs(points, mode, "error")
    return _summarize(legs, mode)
