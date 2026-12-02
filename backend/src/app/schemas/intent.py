"""What the user wants for their day (the parsed home-page prompt) and the recommendation API shapes."""

from datetime import date as Date
from datetime import time as Time
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, field_validator

from app.models.enums import PlaceCategory, TransportMode
from app.schemas.google import GooglePlaceResult
from app.schemas.place import PlaceRead

Keyword = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=40)]
Meal = Literal["breakfast", "brunch", "lunch", "dinner", "dessert", "drinks"]
Vibe = Literal["romantic", "family", "outdoors", "quiet", "lively", "budget", "scenic"]


class PlanIntent(BaseModel):
    """Structured version of "romantic dinner and a museum in North Park under $70"."""

    model_config = ConfigDict(extra="forbid")

    city: str = Field(default="San Diego", min_length=1, max_length=60)
    area: str | None = Field(default=None, max_length=60)
    categories: list[PlaceCategory] = Field(default_factory=list, max_length=4)
    keywords: list[Keyword] = Field(default_factory=list, max_length=4)
    meal: Meal | None = None
    vibe: list[Vibe] = Field(default_factory=list, max_length=3)
    budget_total: float | None = Field(default=None, ge=0, le=10000)
    party_size: int = Field(default=1, ge=1, le=20)
    date: Date | None = None
    start_time: Time | None = None
    end_time: Time | None = None
    transport_mode: TransportMode | None = None
    open_now: bool = False

    @field_validator("categories", "vibe", "keywords")
    @classmethod
    def _dedupe(cls, values):
        seen = []
        for value in values:
            if value not in seen:
                seen.append(value)
        return seen


class RecommendationRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=300)

    @field_validator("prompt", mode="before")
    @classmethod
    def _strip(cls, value):
        return value.strip() if isinstance(value, str) else value


class RecommendedPlace(BaseModel):
    """One of our curated places."""

    kind: Literal["local"] = "local"
    place: PlaceRead
    score: float
    reasons: list[str]


class RecommendedGooglePlace(BaseModel):
    """A live Google search result (transient; shown, never stored)."""

    kind: Literal["google"] = "google"
    google: GooglePlaceResult
    score: float
    reasons: list[str]


RecommendationItem = Annotated[RecommendedPlace | RecommendedGooglePlace, Field(discriminator="kind")]


class RecommendationResponse(BaseModel):
    intent: PlanIntent
    intent_source: Literal["anthropic", "rules"]
    intent_fallback_reason: str | None = None
    results: list[RecommendationItem]
    results_source: Literal["google", "curated"] = "curated"
    places_fallback_reason: str | None = None
