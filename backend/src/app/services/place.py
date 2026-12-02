# ======================================================================
# OWNER:  Arjay Lagera
# PART:   Part 3 - Business logic for Places
# STATUS: FINISHED
# ======================================================================

from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import exists, or_, select, update
from sqlalchemy.orm import Session

from app.models import Bookmark, Place, Review, TripStop
from app.repository import place as place_repo
from app.schemas.place import PlaceCreate, PlaceSearchParams, PlaceUpdate


def list_places(db: Session, params: PlaceSearchParams):
    return place_repo.list_places(db, params)


def get_place(db: Session, place_id: int):
    place = place_repo.get_by_id(db, place_id)
    if place is None:
        raise HTTPException(status_code=404, detail="Place not found")
    return place


def create_place(db: Session, data: PlaceCreate):
    place = Place(**data.model_dump())
    return place_repo.create(db, place)


def update_place(db: Session, place_id: int, data: PlaceUpdate):
    place = get_place(db, place_id)
    if place.source != "local":
        raise HTTPException(status_code=409, detail="Only local places can be edited")
    return place_repo.update(db, place, data.model_dump(exclude_unset=True))


def delete_place(db: Session, place_id: int):
    place = get_place(db, place_id)
    in_use = db.scalar(
        select(
            or_(
                exists().where(TripStop.place_id == place_id),
                exists().where(Bookmark.place_id == place_id),
                exists().where(Review.place_id == place_id),
            )
        )
    )
    if in_use:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Place is used by trips, bookmarks or reviews and cannot be deleted",
        )
    place_repo.delete(db, place)


GOOGLE_COORDINATE_MAX_AGE = timedelta(days=30)


def clear_expired_google_coordinates(db: Session, now: datetime | None = None) -> int:
    """Google coordinates are temporary: clear them 30 days after they were fetched
    (or right away if we don't know when). Returns how many places were cleared."""
    now = now or datetime.now(timezone.utc)
    cutoff = now - GOOGLE_COORDINATE_MAX_AGE
    result = db.execute(
        update(Place)
        .where(
            Place.source == "google",
            or_(Place.latitude.is_not(None), Place.longitude.is_not(None)),
            or_(Place.provider_refreshed_at.is_(None), Place.provider_refreshed_at < cutoff),
        )
        .values(latitude=None, longitude=None)
        .execution_options(synchronize_session=False)
    )
    db.commit()
    db.expire_all()
    return result.rowcount
