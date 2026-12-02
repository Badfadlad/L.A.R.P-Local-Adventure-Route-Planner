# ======================================================================
# OWNER:  Arjay Lagera
# PART:   Part 3 - Business logic for Trips
# STATUS: FINISHED
# ======================================================================

from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.models import Trip, TripStatus, TripStop
from app.repository import trip as trip_repo
from app.services import routing
from app.integrations.routes_estimate import Point, transport_cost
from app.schemas.trip import (
    RouteLeg, RouteRead, TripCreate, TripStopCreate, TripStopReorder, TripStopUpdate, TripUpdate,
)

ALREADY_IN_TRIP = "Already in your trip"


def _owned_trip(db: Session, trip_id: int, user_id: int) -> Trip:
    trip = trip_repo.get_by_id(db, trip_id, user_id)
    if trip is None:
        raise HTTPException(status_code=404, detail="Trip not found")
    return trip


def list_trips(db: Session, user_id: int, status: TripStatus | None = None):
    return trip_repo.list_by_user(db, user_id, status)


def get_trip(db: Session, trip_id: int, user_id: int):
    return _owned_trip(db, trip_id, user_id)


def create_trip(db: Session, user_id: int, data: TripCreate):
    place_ids = [stop.place_id for stop in data.stops]
    if len(set(place_ids)) != len(place_ids):
        raise HTTPException(status_code=409, detail=ALREADY_IN_TRIP)
    trip = Trip(user_id=user_id, **data.model_dump(exclude={"stops"}))
    for index, stop_data in enumerate(data.stops, start=1):
        place = trip_repo.get_place(db, stop_data.place_id)
        if place is None:
            raise HTTPException(status_code=404, detail=f"Place {stop_data.place_id} not found")
        values = stop_data.model_dump(exclude={"place_id", "position"})
        trip.stops.append(TripStop(place=place, position=stop_data.position or index, **values))
    return trip_repo.create(db, trip)


def update_trip(db: Session, trip_id: int, user_id: int, data: TripUpdate):
    trip = _owned_trip(db, trip_id, user_id)
    values = data.model_dump(exclude_unset=True)
    if "transport_mode" in values and values["transport_mode"] != trip.transport_mode:
        trip.transport_cost = None  # the stored estimate was for the old mode
    if values.get("status") == TripStatus.COMPLETED and trip.status != TripStatus.COMPLETED:
        trip.completed_at = datetime.now(timezone.utc)
    return trip_repo.update(db, trip, values)


def delete_trip(db: Session, trip_id: int, user_id: int):
    trip = _owned_trip(db, trip_id, user_id)
    trip_repo.delete(db, trip)


def complete_trip(db: Session, trip_id: int, user_id: int):
    trip = _owned_trip(db, trip_id, user_id)
    trip.status = TripStatus.COMPLETED
    trip.completed_at = datetime.now(timezone.utc)
    return trip_repo.update(db, trip, {})


def add_stop(db: Session, trip_id: int, user_id: int, data: TripStopCreate):
    trip = _owned_trip(db, trip_id, user_id)
    place = trip_repo.get_place(db, data.place_id)
    if place is None:
        raise HTTPException(status_code=404, detail="Place not found")
    if any(stop.place_id == place.id for stop in trip.stops):
        raise HTTPException(status_code=409, detail=ALREADY_IN_TRIP)
    trip.transport_cost = None
    next_position = max((stop.position for stop in trip.stops), default=0) + 1
    position = data.position or next_position
    for stop in trip.stops:
        if stop.position >= position:
            stop.position += 1
    values = data.model_dump(exclude={"place_id", "position"})
    stop = TripStop(trip_id=trip.id, place_id=place.id, position=position, **values)
    return trip_repo.add_stop(db, stop)


def update_stop(db: Session, trip_id: int, stop_id: int, user_id: int, data: TripStopUpdate):
    trip = _owned_trip(db, trip_id, user_id)
    stop = trip_repo.get_stop(db, trip.id, stop_id)
    if stop is None:
        raise HTTPException(status_code=404, detail="Trip stop not found")
    values = data.model_dump(exclude_unset=True)
    new_position = values.pop("position", None)
    new_place_id = values.pop("place_id", None)
    if new_place_id is not None and new_place_id != stop.place_id:
        if trip_repo.get_place(db, new_place_id) is None:
            raise HTTPException(status_code=404, detail="Place not found")
        if any(other.place_id == new_place_id for other in trip.stops if other.id != stop.id):
            raise HTTPException(status_code=409, detail=ALREADY_IN_TRIP)
        stop.place_id = new_place_id
        trip.transport_cost = None
    for field, value in values.items():
        setattr(stop, field, value)
    if new_position is not None and new_position != stop.position:
        trip.transport_cost = None
        ordered = sorted(trip.stops, key=lambda item: item.position)
        ordered.remove(stop)
        ordered.insert(min(new_position, len(ordered) + 1) - 1, stop)
        for index, item in enumerate(ordered, start=1):
            item.position = index
    trip_repo.save(db)
    return trip_repo.get_stop(db, trip.id, stop.id)


def delete_stop(db: Session, trip_id: int, stop_id: int, user_id: int):
    trip = _owned_trip(db, trip_id, user_id)
    stop = trip_repo.get_stop(db, trip.id, stop_id)
    if stop is None:
        raise HTTPException(status_code=404, detail="Trip stop not found")
    trip.transport_cost = None
    trip_repo.delete_stop(db, stop)


def reorder_stops(db: Session, trip_id: int, user_id: int, data: TripStopReorder):
    trip = _owned_trip(db, trip_id, user_id)
    stops = {stop.id: stop for stop in trip.stops}
    if set(data.stop_ids) != set(stops) or len(data.stop_ids) != len(stops):
        raise HTTPException(status_code=400, detail="stop_ids must contain every stop exactly once")
    for position, stop_id in enumerate(data.stop_ids, start=1):
        stops[stop_id].position = position
    trip.transport_cost = None
    trip_repo.save(db)
    return trip_repo.get_by_id(db, trip.id, user_id)


def compute_route(db: Session, trip_id: int, user_id: int) -> RouteRead:
    """Estimate every leg and return the numbers.

    A planned trip also stores the transport cost. A completed trip is history: nothing
    is ever written, and a stored cost is returned unchanged.
    """
    trip = _owned_trip(db, trip_id, user_id)
    mode = trip.transport_mode.value
    points = [Point(s.id, s.place.latitude, s.place.longitude) for s in trip.stops]
    if trip.status == TripStatus.COMPLETED:
        routed = routing.estimated_legs(points, mode)  # history: no provider calls, nothing written
    else:
        routed = routing.route_legs(points, mode)
        trip.transport_cost = transport_cost(routed.legs, mode)  # only our own number is stored
        trip_repo.save(db)
        trip = _owned_trip(db, trip_id, user_id)
    legs = routed.legs
    return RouteRead(
        legs=[RouteLeg(**vars(leg)) for leg in legs],
        total_miles=round(sum(leg.miles for leg in legs), 1),
        total_minutes=sum(leg.minutes for leg in legs),
        transport_cost=trip.estimated_transport_cost,
        stops_total=trip.stops_total,
        estimated_total=trip.estimated_total,
        remaining_budget=trip.remaining_budget,
        source=routed.route_source,
        route_source=routed.route_source,
        route_label=routed.route_label,
        transit_note=routed.transit_note,
    )
