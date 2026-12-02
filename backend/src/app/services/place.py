# ======================================================================
# OWNER:  Arjay Lagera
# PART:   Part 3 - Business logic for Places
# STATUS: FINISHED
# ======================================================================

from fastapi import HTTPException, status
from sqlalchemy import exists, or_, select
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
