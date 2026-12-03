"""Deterministic prompt parser: the always-available fallback for the LLM parser.

It never raises and never calls anything external. Known San Diego areas are found
first and removed from the text, so "north park" never means a park and
"pacific beach" never means a beach.
"""

import re
from datetime import date, time, timedelta

from app.models.enums import PlaceCategory, TransportMode
from app.schemas.intent import PlanIntent

AREAS = {
    "north park": "North Park",
    "south park": "South Park",
    "hillcrest": "Hillcrest",
    "little italy": "Little Italy",
    "gaslamp quarter": "Gaslamp Quarter",
    "gaslamp": "Gaslamp Quarter",
    "east village": "East Village",
    "downtown": "Downtown",
    "old town": "Old Town",
    "la jolla": "La Jolla",
    "pacific beach": "Pacific Beach",
    "ocean beach": "Ocean Beach",
    "mission beach": "Mission Beach",
    "mission valley": "Mission Valley",
    "point loma": "Point Loma",
    "coronado": "Coronado",
    "balboa park": "Balboa Park",
    "seaport village": "Seaport Village",
    "embarcadero": "Embarcadero",
    "liberty station": "Liberty Station",
    "normal heights": "Normal Heights",
    "kensington": "Kensington",
    "barrio logan": "Barrio Logan",
    "sunset cliffs": "Sunset Cliffs",
    "mission hills": "Mission Hills",
    "golden hill": "Golden Hill",
    "university heights": "University Heights",
    "city heights": "City Heights",
    "kearny mesa": "Kearny Mesa",
    "convoy": "Kearny Mesa",
    "mission bay": "Mission Bay",
    "bay park": "Bay Park",
    "harbor island": "Harbor Island",
    "torrey pines": "Torrey Pines",
    "university city": "University City",
    "utc": "University City",
    "san carlos": "San Carlos",
    "rancho penasquitos": "Rancho Peñasquitos",
    "rancho peñasquitos": "Rancho Peñasquitos",
    "san ysidro": "San Ysidro",
    "chula vista": "Chula Vista",
    "imperial beach": "Imperial Beach",
    "del mar": "Del Mar",
    "encinitas": "Encinitas",
    "carlsbad": "Carlsbad",
    "escondido": "Escondido",
    "poway": "Poway",
}
_AREA_RES = [
    (re.compile(r"\b" + r"\s+".join(map(re.escape, name.split())) + r"\b", re.I), canonical)
    for name, canonical in sorted(AREAS.items(), key=lambda item: -len(item[0]))
]

_CATEGORY_WORDS = {
    PlaceCategory.FOOD: (
        r"dinner|lunch|brunch|breakfast|restaurants?|eat|eating|food|tacos?|pizza|sushi|burgers?|ramen|seafood|dessert|bbq"
    ),
    PlaceCategory.CAFE: r"coffee|cafes?|café|espresso|latte",
    PlaceCategory.PARK: r"parks?|gardens?|hike|hiking|trails?|picnic",
    PlaceCategory.MUSEUM: r"museums?|galler(?:y|ies)|art",
    PlaceCategory.BEACH: r"beach(?:es)?|surf|sand",
    PlaceCategory.VIEWPOINT: r"views?|sunsets?|lookouts?|overlooks?",
    PlaceCategory.NIGHTLIFE: r"bars?|drinks|cocktails?|clubs?|nightlife|brewery|breweries",
    PlaceCategory.SHOP: r"shop|shops|shopping|market|markets|stores?",
    PlaceCategory.ACTIVITY: r"zoo|kayak(?:ing)?|activity|activities|aquarium|tour|tours",
}
_CATEGORY_RES = [(cat, re.compile(r"\b(?:" + words + r")\b", re.I)) for cat, words in _CATEGORY_WORDS.items()]

_KEYWORD_RE = re.compile(
    r"\b(tacos?|pizza|sushi|burgers?|ramen|seafood|vegan|vegetarian|bbq|coffee|zoo|kayak(?:ing)?|aquarium|brewery)\b",
    re.I,
)

_MEALS = [
    ("breakfast", r"breakfast"),
    ("brunch", r"brunch"),
    ("lunch", r"lunch"),
    ("dinner", r"dinner|supper"),
    ("dessert", r"dessert|ice cream"),
    ("drinks", r"drinks|cocktails?"),
]
_VIBES = [
    ("romantic", r"romantic|date night|date|anniversary"),
    ("family", r"family|kids?|children"),
    ("outdoors", r"outdoors?|outside"),
    ("quiet", r"quiet|peaceful|calm|relax(?:ed|ing)"),
    ("lively", r"lively|energetic|vibrant"),
    ("budget", r"cheap|inexpensive|affordable|budget friendly|on a budget"),
    ("scenic", r"scenic|views?|sunsets?"),
]
_TRANSPORT = [
    (TransportMode.WALKING, r"walk|walking|on foot"),
    (TransportMode.BIKING, r"bike|biking|cycle|cycling"),
    (TransportMode.DRIVING, r"drive|driving|car"),
    (TransportMode.TRANSIT, r"transit|bus|trolley|train|public transport(?:ation)?"),
]
_NUMBER_WORDS = {
    "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
}
_NUM = r"(\d{1,2}|" + "|".join(_NUMBER_WORDS) + r")"
_MONEY_PATTERNS = [
    re.compile(r"\$\s?(\d{1,5}(?:\.\d{1,2})?)"),
    re.compile(r"\b(\d{1,5}(?:\.\d{1,2})?)\s?(?:dollars|usd|bucks)\b", re.I),
    re.compile(r"\b(?:under|below|less than|max(?:imum)?|up to|within|budget (?:of|is))\s+(\d{1,5})\b", re.I),
]
_PARTY_PATTERNS = [
    re.compile(r"\bfor\s+" + _NUM + r"\b(?!\s?(?:am|pm|dollars|usd|bucks))", re.I),
    re.compile(r"\b" + _NUM + r"\s+(?:people|persons|guests|adults|of us)\b", re.I),
    re.compile(r"\bparty of\s+" + _NUM + r"\b", re.I),
]
_TIME_RE = re.compile(
    r"(?:\b(until|till|to|by|before)\s+|\b(?:at|from|around|starting)\s+)?"
    r"\b(\d{1,2})(?::(\d{2}))?\s?(am|pm)\b",
    re.I,
)
_TIME24_RE = re.compile(r"\b(?:at|from)\s+([01]?\d|2[0-3]):([0-5]\d)\b", re.I)


def _has(pattern: str, text: str) -> bool:
    return re.search(r"\b(?:" + pattern + r")\b", text, re.I) is not None


def _number(token: str) -> int:
    return _NUMBER_WORDS.get(token.lower()) or int(token)


def _clock(hour: int, minute: int, meridiem: str) -> time | None:
    if not 1 <= hour <= 12 or minute > 59:
        return None
    hour = hour % 12 + (12 if meridiem.lower() == "pm" else 0)
    return time(hour, minute)


def _budget(text: str) -> float | None:
    for pattern in _MONEY_PATTERNS:
        match = pattern.search(text)
        if match:
            return min(float(match.group(1)), 10000.0)
    if _has("free", text):
        return 0.0
    return None


def _party(text: str) -> int:
    for pattern in _PARTY_PATTERNS:
        match = pattern.search(text)
        if match:
            size = _number(match.group(1))
            if 1 <= size <= 20:
                return size
    return 1


def parse_intent(prompt: str, today: date | None = None) -> PlanIntent:
    """Parse a prompt into a PlanIntent. Never raises; unknown input gives the default intent."""
    try:
        return _parse(prompt or "", today or date.today())
    except Exception:  # noqa: BLE001 - this is the safety net, it must always answer
        return PlanIntent()


def _parse(prompt: str, today: date) -> PlanIntent:
    text = prompt.strip()[:300]

    area = None
    for pattern, canonical in _AREA_RES:
        if pattern.search(text):
            area = area or canonical
            text = pattern.sub(" ", text)
    text = re.sub(r"\s+", " ", text)

    categories = [cat for cat, pattern in _CATEGORY_RES if pattern.search(text)]
    keywords = []
    for match in _KEYWORD_RE.finditer(text):
        word = match.group(1).lower()
        if word not in keywords:
            keywords.append(word)

    meal = next((name for name, words in _MEALS if _has(words, text)), None)
    vibe = [name for name, words in _VIBES if _has(words, text)]
    transport = next((mode for mode, words in _TRANSPORT if _has(words, text)), None)

    start = end = None
    for match in _TIME_RE.finditer(text):
        clock = _clock(int(match.group(2)), int(match.group(3) or 0), match.group(4))
        if clock is None:
            continue
        if match.group(1):
            end = end or clock
        else:
            start = start or clock
    if start is None:
        match = _TIME24_RE.search(text)
        if match:
            start = time(int(match.group(1)), int(match.group(2)))

    day = None
    if _has("today|tonight", text):
        day = today
    elif _has("tomorrow", text):
        day = today + timedelta(days=1)

    return PlanIntent(
        area=area,
        categories=categories[:4],
        keywords=keywords[:4],
        meal=meal,
        vibe=vibe[:3],
        budget_total=_budget(text),
        party_size=_party(text),
        date=day,
        start_time=start,
        end_time=end,
        transport_mode=transport,
        open_now=bool(re.search(r"\bopen now\b", text, re.I)),
    )
