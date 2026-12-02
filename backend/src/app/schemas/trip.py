# ======================================================================
# OWNER:  Person 1 (Anay)
# PART:   Part 2 - Schemas
# STATUS: DONE
# ======================================================================

from datetime import date, datetime, time

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.models.enums import TransportMode, TripStatus
from app.schemas.intent import PlanIntent
from app.schemas.place import PlaceSummary

# ---------------------------------------------------------------- Trip stops


class TripStopBase(BaseModel):
    place_id: int
    arrival_time: time | None = Field(default=None, examples=["09:00"])
    duration_minutes: int | None = Field(default=None, gt=0, examples=[45])
    estimated_cost: float | None = Field(
        default=None, ge=0, description="Override the place's cost for this stop. Leave empty to use the place's estimate."
    )
    notes: str | None = Field(default=None, max_length=500)


class TripStopCreate(TripStopBase):
    # Optional: if omitted, the service should append the stop to the end.
    position: int | None = Field(default=None, ge=1)


class TripStopUpdate(BaseModel):
    place_id: int | None = None
    position: int | None = Field(default=None, ge=1)
    arrival_time: time | None = None
    duration_minutes: int | None = Field(default=None, gt=0)
    estimated_cost: float | None = Field(default=None, ge=0)
    notes: str | None = Field(default=None, max_length=500)


class TripStopRead(TripStopBase):
    model_config = ConfigDict(from_attributes=True)

    id: int
    trip_id: int
    position: int
    cost: float  # the cost actually used for the budget (override or place estimate)
    place: PlaceSummary


class TripStopReorder(BaseModel):
    """'Drag to reorder your day': the stop ids in their new order."""

    stop_ids: list[int] = Field(min_length=1)


class RouteLeg(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    from_stop_id: int
    to_stop_id: int
    mode: TransportMode
    miles: float
    minutes: int
    cost: float
    missing_coordinates: bool = False
    source: str = "estimate"
    encoded_polyline: str | None = None  # Google legs only; shown for this response, never stored
    fallback_reason: str | None = None  # why this leg is an estimate


class RouteRead(BaseModel):
    """POST /trips/{id}/route: legs and the budget numbers (all estimates)."""

    legs: list[RouteLeg]
    total_miles: float
    total_minutes: int
    transport_cost: float
    stops_total: float
    estimated_total: float
    remaining_budget: float | None = None
    source: str = "estimate"  # same as route_source
    estimated: bool = True  # the cost is always our own fare model
    route_source: str = "estimate"  # "google" | "mixed" | "estimate"
    route_label: str = "Estimated"
    transit_note: str | None = None


# ---------------------------------------------------------------- Trips


class TripBase(BaseModel):
    name: str = Field(min_length=1, max_length=150, examples=["San Diego Saturday"])
    description: str | None = None
    destination: str | None = Field(default=None, max_length=150, examples=["San Diego, CA"])
    trip_date: date | None = Field(default=None, examples=["2026-10-17"])
    start_time: time | None = Field(default=None, examples=["09:00"])
    transport_mode: TransportMode = TransportMode.WALKING
    budget: float | None = Field(default=None, ge=0, examples=[100])


class TripCreate(TripBase):
    # Optionally create the trip with its stops in one request.
    stops: list[TripStopCreate] = Field(default_factory=list)


class TripUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=150)
    description: str | None = None
    destination: str | None = Field(default=None, max_length=150)
    trip_date: date | None = None
    start_time: time | None = None
    transport_mode: TransportMode | None = None
    budget: float | None = Field(default=None, ge=0)
    status: TripStatus | None = None


class TripSummary(TripBase):
    """Card on the profile page: 'San Diego Saturday · Oct 17 · 4 Stops · $60 Estimated'."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    status: TripStatus
    stop_count: int
    # estimated_total = stops_total + transport_cost (the single source of truth)
    stops_total: float
    transport_cost: float = Field(validation_alias="estimated_transport_cost")
    transport_estimated: bool = True  # transport is always an estimate
    transport_cost_saved: bool = False  # a stored transport cost exists (no POST /route needed)
    estimated_total: float
    remaining_budget: float | None = None
    created_at: datetime
    updated_at: datetime
    completed_at: datetime | None = None


class TripRead(TripSummary):
    """Full itinerary overview: stops in order, cost estimate, budget and rating."""

    stops: list[TripStopRead] = Field(default_factory=list)
    # Display-only estimate (not stored): lets the page render without a POST /route.
    legs: list[RouteLeg] = Field(default_factory=list, validation_alias="route_legs")
    overall_rating: float | None = None


# ---------------------------------------------------------------- Plan my day


class PlanCandidate(BaseModel):
    """One result from POST /recommendations, by reference: ours by id, or Google's by place id."""

    place_id: int | None = None
    google_place_id: str | None = Field(default=None, max_length=300)

    @model_validator(mode="after")
    def _exactly_one(self):
        if (self.place_id is None) == (self.google_place_id is None):
            raise ValueError("Give either place_id or google_place_id")
        return self


class PlanTripRequest(BaseModel):
    """POST /trips/plan: the prompt, what we understood from it, and its results in ranked order.
    Nothing is searched again; the trip is built from these results."""

    prompt: str = Field(min_length=1, max_length=300)
    intent: PlanIntent
    candidates: list[PlanCandidate] = Field(min_length=1, max_length=20)
