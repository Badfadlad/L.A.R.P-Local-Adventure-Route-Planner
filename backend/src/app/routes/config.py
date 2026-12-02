"""Public, non-secret configuration for the frontend."""

from fastapi import APIRouter, Response
from pydantic import BaseModel

from app.core.settings import settings

router = APIRouter(prefix="/config", tags=["config"])


class PublicConfig(BaseModel):
    maps_browser_key: str | None = None


@router.get("/public", response_model=PublicConfig)
def public_config(response: Response):
    """The Google Maps browser key (public, referrer-restricted), or null when there is none
    or external APIs are switched off (EXTERNAL_APIS_ENABLED=false)."""
    response.headers["Cache-Control"] = "no-store"
    key = settings.GOOGLE_MAPS_BROWSER_KEY if settings.EXTERNAL_APIS_ENABLED else None
    return PublicConfig(maps_browser_key=key or None)
