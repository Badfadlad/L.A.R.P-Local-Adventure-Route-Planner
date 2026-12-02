"""Curated places provider: ranks our own (source='local') places for a PlanIntent. No external calls."""

from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.models import Place
from app.schemas.intent import PlanIntent

MAX_RESULTS = 10


@dataclass
class ScoredPlace:
    place: Place
    score: float
    reasons: list[str] = field(default_factory=list)


def _score(place: Place, intent: PlanIntent) -> ScoredPlace:
    score = 0.0
    reasons: list[str] = []

    if place.category in intent.categories:
        score += 3
        reasons.append(f"Matches {place.category.value}")

    haystack = " ".join(filter(None, [place.name, place.subcategory, place.description])).lower()
    for keyword in intent.keywords:
        if keyword.lower() in haystack:
            score += 2
            reasons.append(f"Mentions {keyword}")

    if intent.area and place.neighborhood and intent.area.lower() == place.neighborhood.lower():
        score += 2
        reasons.append(f"In {place.neighborhood}")

    if intent.budget_total is not None:
        per_person = intent.budget_total / intent.party_size
        if place.estimated_cost <= per_person:
            score += 1
            reasons.append(f"Within your ${intent.budget_total:g} budget")
        else:
            score -= 2

    rating = place.average_rating
    if rating is not None and rating >= 4:
        score += 0.5
        reasons.append("Highly rated")

    return ScoredPlace(place, score, reasons)


def search(db: Session, intent: PlanIntent, limit: int = MAX_RESULTS) -> list[ScoredPlace]:
    places = db.scalars(
        select(Place).where(Place.source == "local").options(selectinload(Place.reviews))
    ).all()
    scored = sorted((_score(p, intent) for p in places), key=lambda s: (-s.score, (s.place.name or "").lower()))
    matches = [s for s in scored if s.score > 0]
    if matches:
        return matches[:limit]
    # Nothing matched: still show some of our places rather than an empty page.
    for item in scored[:limit]:
        item.reasons = item.reasons or ["Part of our curated San Diego list"]
    return scored[:limit]
