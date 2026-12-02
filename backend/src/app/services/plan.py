"""POST /trips/plan: turn a home-page prompt and its results into a planned trip, in one step.

Nothing is searched again: the stops are chosen from the results the user already has.
  - a meal or food: 1 place; "<thing> crawl" / "<thing> hop": 3 places of that category;
    any other category: 1 place. At most 5 stops.
  - over the budget (our own cost estimates)? Drop the lowest-ranked extras first.
  - order: the activities in the order the prompt mentions them; within a category, nearest next.
The trip, its stops and any Google rows are saved in one transaction: all or nothing.
"""

import math
import re

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.integrations.google_data import CATEGORY_COST, is_valid_place_id, map_category
from app.models import Place, Trip, TripStop
from app.models.enums import PlaceCategory as C
from app.repository import trip as trip_repo
from app.schemas.intent import PlanIntent
from app.schemas.trip import PlanTripRequest
from app.services import google_places

MAX_STOPS = 5
CRAWL_SIZE = 3
NAME_LENGTH = 60

# Words that name each category in a prompt (to follow the prompt's order and spot crawls).
CATEGORY_WORDS = {
    C.FOOD: ("dinner", "lunch", "breakfast", "brunch", "food", "eat", "restaurant", "restaurants", "taco", "tacos", "pizza", "sushi", "burger", "burgers", "meal"),
    C.CAFE: ("coffee", "cafe", "cafes", "café", "espresso", "tea"),
    C.NIGHTLIFE: ("bar", "bars", "pub", "pubs", "brewery", "breweries", "beer", "drinks", "cocktail", "cocktails", "club", "clubs", "wine", "nightlife"),
    C.MUSEUM: ("museum", "museums", "gallery", "galleries", "art"),
    C.PARK: ("park", "parks", "garden", "gardens", "hike", "walk"),
    C.BEACH: ("beach", "beaches", "surf"),
    C.VIEWPOINT: ("view", "views", "viewpoint", "sunset", "lookout"),
    C.SHOP: ("shop", "shops", "shopping", "market", "boutique"),
    C.ACTIVITY: ("activity", "activities", "zoo", "aquarium", "tour", "game", "games"),
}
MEAL_CATEGORY = {"drinks": C.NIGHTLIFE}  # every other meal is food
CRAWL = re.compile(r"\b([a-zé]+)[\s-]+(?:crawl|hop|hopping)\b")


def _words(prompt: str) -> list[str]:
    return re.findall(r"[a-zé]+", prompt.lower())


def _category_of_word(word: str) -> C | None:
    for category, words in CATEGORY_WORDS.items():
        if word in words:
            return category
    return None


def wanted_categories(prompt: str, intent: PlanIntent) -> list[C]:
    """Categories in the order the prompt mentions them (then any others the intent has)."""
    found = list(intent.categories)
    if intent.meal:
        meal = MEAL_CATEGORY.get(intent.meal, C.FOOD)
        if meal not in found:
            found.append(meal)
    for match in CRAWL.finditer(prompt.lower()):
        category = _category_of_word(match.group(1))
        if category and category not in found:
            found.append(category)
    position = {}
    for index, word in enumerate(_words(prompt)):
        category = _category_of_word(word)
        if category is not None and category not in position:
            position[category] = index
    return sorted(found, key=lambda c: (position.get(c, 10_000), found.index(c)))


def crawl_categories(prompt: str) -> set[C]:
    return {c for m in CRAWL.finditer(prompt.lower()) if (c := _category_of_word(m.group(1)))}


def trip_name(prompt: str) -> str:
    text = " ".join(prompt.split())
    if len(text) > NAME_LENGTH:
        text = text[: NAME_LENGTH - 1].rsplit(" ", 1)[0] + "…"
    return text[:1].upper() + text[1:]


class Candidate:
    """A result we may use: its rank, our category and cost, and where it is (if known)."""

    def __init__(self, rank: int, category: C, cost: float, lat, lng, place: Place | None = None, google_id: str | None = None):
        self.rank, self.category, self.cost = rank, category, cost
        self.lat, self.lng = lat, lng
        self.place, self.google_id = place, google_id


def _distance(a: Candidate, b: Candidate) -> float:
    if None in (a.lat, a.lng, b.lat, b.lng):
        return math.inf
    return math.hypot(a.lat - b.lat, (a.lng - b.lng) * math.cos(math.radians(a.lat)))


def select(candidates: list[Candidate], categories: list[C], crawls: set[C], budget: float | None) -> list[Candidate]:
    """Pick and order the stops (see the module docstring)."""
    if not categories:  # nothing specific asked for: the top places of different kinds
        categories = list(dict.fromkeys(c.category for c in candidates))[:3]
    groups = []
    for category in categories:
        size = CRAWL_SIZE if category in crawls else 1
        picks = [c for c in candidates if c.category == category][:size]
        if picks:
            groups.append(picks)

    chosen = [c for group in groups for c in group]
    firsts = {id(group[0]) for group in groups}
    # Too many, or over budget: drop the lowest-ranked extras first, then the lowest-ranked of the rest.
    removal_order = sorted(chosen, key=lambda c: (id(c) in firsts, -c.rank))

    def over() -> bool:
        return len(chosen) > MAX_STOPS or (budget is not None and len(chosen) > 1 and sum(c.cost for c in chosen) > budget)

    while over() and removal_order:
        chosen.remove(removal_order.pop(0))

    ordered, previous = [], None
    for group in groups:
        remaining = [c for c in group if c in chosen]
        while remaining:
            nxt = remaining[0] if previous is None else min(remaining, key=lambda c: (_distance(previous, c), c.rank))
            remaining.remove(nxt)
            ordered.append(nxt)
            previous = nxt
    return ordered


def _candidates(db: Session, data: PlanTripRequest) -> list[Candidate]:
    out = []
    for rank, ref in enumerate(data.candidates):
        if ref.place_id is not None:
            place = trip_repo.get_place(db, ref.place_id)
            if place is None:
                raise HTTPException(status_code=404, detail=f"Place {ref.place_id} not found")
            out.append(Candidate(rank, C(place.category), float(place.estimated_cost or 0), place.latitude, place.longitude, place=place))
            continue
        if not is_valid_place_id(ref.google_place_id):
            raise HTTPException(status_code=422, detail="Invalid Google place id")
        info = google_places.recent_info(ref.google_place_id)
        if info is None:
            continue  # not from a recent search: skip it rather than call Google again
        category = map_category(info.get("primaryType"))
        location = info["location"]
        out.append(Candidate(rank, category, CATEGORY_COST[category], location["latitude"], location["longitude"], google_id=ref.google_place_id))
    return out


def plan_trip(db: Session, user_id: int, data: PlanTripRequest) -> Trip:
    intent = data.intent
    chosen = select(_candidates(db, data), wanted_categories(data.prompt, intent), crawl_categories(data.prompt), intent.budget_total)
    if not chosen:
        raise HTTPException(status_code=422, detail="We couldn't build a trip from these results. Please search again.")
    try:
        trip = Trip(
            user_id=user_id,
            name=trip_name(data.prompt),
            destination=intent.area or intent.city,
            trip_date=intent.date,
            start_time=intent.start_time,
            budget=intent.budget_total,
            **({"transport_mode": intent.transport_mode} if intent.transport_mode else {}),
        )
        db.add(trip)
        for position, candidate in enumerate(chosen, start=1):
            place = candidate.place
            if place is None:
                place, _ = google_places.materialize(db, candidate.google_id, commit=False)
            trip.stops.append(TripStop(place=place, position=position))
        return trip_repo.create(db, trip)  # the only commit
    except Exception:
        db.rollback()  # no half-made trip and no stray Google rows
        raise
