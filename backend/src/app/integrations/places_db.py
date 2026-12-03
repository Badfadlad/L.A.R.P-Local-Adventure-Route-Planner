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

    # Being where the user asked counts for more than a word match (e.g. "coffee" in a diner's name).
    if intent.area and place.neighborhood and intent.area.lower() == place.neighborhood.lower():
        score += 3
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
    def rank(s: ScoredPlace):
        return (-s.score, (s.place.name or "").lower())

    scored = sorted((_score(p, intent) for p in places), key=rank)
    matches = [s for s in scored if s.score > 0]
    if matches:
        # Keep the best place of every category the prompt asked for, so one busy category
        # (e.g. the many museums in Balboa Park) can't push lunch out of the results.
        picked = []
        for category in intent.categories:
            best = next((s for s in matches if s.place.category == category), None)
            if best is not None and best not in picked:
                picked.append(best)
        for s in matches:
            if len(picked) >= limit:
                break
            if s not in picked:
                picked.append(s)
        return sorted(picked[:limit], key=rank)
    # Nothing matched: still show some of our places rather than an empty page.
    for item in scored[:limit]:
        item.reasons = item.reasons or ["Part of our curated San Diego list"]
    return scored[:limit]
