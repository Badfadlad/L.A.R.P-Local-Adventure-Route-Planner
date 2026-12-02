# ======================================================================
# OWNER:  Arjay Lagera
# PART:   Part 4 - API endpoints for Places
# STATUS: FINISHED
# ======================================================================

from fastapi import APIRouter, Depends, HTTPException, Response, status
from sqlalchemy.orm import Session

from app.core.dependencies import get_current_admin, get_current_user, get_db, get_optional_user
from app.integrations.google_data import is_valid_place_id
from app.models import User
from app.schemas.google import GooglePlaceDetails
from app.schemas.place import PlaceCreate, PlaceRead, PlaceSearchParams, PlaceUpdate
from app.services import enrich
from app.services import google_places
from app.services import place as place_service

router = APIRouter(prefix="/places", tags=["places"])


@router.get("", response_model=list[PlaceRead])
def list_places(params: PlaceSearchParams = Depends(), db: Session = Depends(get_db)):
    return place_service.list_places(db, params)


def _valid_google_id(place_id: str) -> str:
    if not is_valid_place_id(place_id):
        raise HTTPException(status_code=422, detail="Invalid Google place id")
    return place_id


@router.get("/google/{place_id}", response_model=GooglePlaceDetails)
def google_place_details(
    place_id: str, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Live Google details for the place page. Login required; never a 5xx for an unavailable provider."""
    return google_places.get_details(db, _valid_google_id(place_id))


@router.post("/google/{place_id}", response_model=PlaceRead)
def save_google_place(
    place_id: str, response: Response, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    """Save a Google place as a minimal row (id, our category, coordinates, our defaults) so it can be
    added to trips and bookmarks. Returns the row, with its live name for display."""
    place, created = google_places.materialize(db, _valid_google_id(place_id))
    response.status_code = status.HTTP_201_CREATED if created else status.HTTP_200_OK
    enrich.enrich_places([place])
    return place


@router.get("/{place_id}", response_model=PlaceRead)
def get_place(place_id: int, user: User | None = Depends(get_optional_user), db: Session = Depends(get_db)):
    place = place_service.get_place(db, place_id)
    enrich.enrich_places([place], allow_calls=user is not None)  # anonymous visitors never trigger Google calls
    return place


@router.post("", response_model=PlaceRead, status_code=status.HTTP_201_CREATED)
def create_place(
    data: PlaceCreate, db: Session = Depends(get_db), admin: User = Depends(get_current_admin)
):
    return place_service.create_place(db, data)


@router.patch("/{place_id}", response_model=PlaceRead)
def update_place(
    place_id: int, data: PlaceUpdate, db: Session = Depends(get_db), admin: User = Depends(get_current_admin)
):
    return place_service.update_place(db, place_id, data)


@router.delete("/{place_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_place(place_id: int, db: Session = Depends(get_db), admin: User = Depends(get_current_admin)):
    place_service.delete_place(db, place_id)
    return Response(status_code=status.HTTP_204_NO_CONTENT)
