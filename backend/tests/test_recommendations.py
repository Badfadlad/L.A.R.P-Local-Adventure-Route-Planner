"""Prompt rules, the PlanIntent schema, curated ranking, POST /recommendations and .env layering."""

import time
from datetime import date
from datetime import time as clock_time

import pytest
from pydantic import SecretStr, ValidationError

from app.core.settings import Settings, settings
from app.integrations import intent_rules, places_db
from app.integrations.base import ProviderError
from app.models import Place, PlaceCategory, Review
from app.schemas.intent import PlanIntent, RecommendationRequest
from app.services import recommend as recommend_service

TODAY = date(2026, 12, 2)


def parse(prompt):
    return intent_rules.parse_intent(prompt, today=TODAY)


# --- rules parser -------------------------------------------------------------


def test_north_park_is_an_area_not_a_park():
    intent = parse("romantic dinner and a museum in north park under $70")
    assert intent.area == "North Park"
    assert set(intent.categories) == {PlaceCategory.FOOD, PlaceCategory.MUSEUM}
    assert PlaceCategory.PARK not in intent.categories
    assert intent.meal == "dinner"
    assert intent.vibe == ["romantic"]
    assert intent.budget_total == 70


def test_pacific_beach_is_an_area_not_a_beach():
    intent = parse("Coffee in Pacific Beach")
    assert intent.area == "Pacific Beach"
    assert intent.categories == [PlaceCategory.CAFE]


def test_area_names_are_case_insensitive_and_real_parks_still_match():
    intent = parse("PARKS and lunch in BALBOA PARK")
    assert intent.area == "Balboa Park"
    assert set(intent.categories) == {PlaceCategory.PARK, PlaceCategory.FOOD}
    assert parse("a hike at Sunset Cliffs").area == "Sunset Cliffs"


@pytest.mark.parametrize(
    ("prompt", "budget"),
    [
        ("dinner for $70", 70),
        ("dinner $ 70", 70),
        ("70 dollars for dinner", 70),
        ("70 bucks", 70),
        ("under 80", 80),
        ("a budget of 55", 55),
        ("less than 40 please", 40),
        ("spend $12.50", 12.5),
        ("free beach day", 0),
        ("coffee", None),
    ],
)
def test_budget_forms(prompt, budget):
    assert parse(prompt).budget_total == budget


def test_multiple_categories_and_keywords():
    intent = parse("tacos, a museum, the zoo and a beach")
    assert set(intent.categories) == {
        PlaceCategory.FOOD, PlaceCategory.MUSEUM, PlaceCategory.ACTIVITY, PlaceCategory.BEACH,
    }
    assert intent.keywords == ["tacos", "zoo"]


def test_at_most_four_categories():
    intent = parse("coffee, park, museum, beach, bar, shopping, zoo")
    assert len(intent.categories) == 4


@pytest.mark.parametrize(
    ("prompt", "size"),
    [("dinner for two", 2), ("lunch for 4", 4), ("a table for 6 people", 6), ("2 people", 2), ("party of 3", 3), ("lunch", 1)],
)
def test_party_size(prompt, size):
    assert parse(prompt).party_size == size


def test_a_clock_time_is_not_a_party_size():
    intent = parse("dinner for 6pm")
    assert intent.party_size == 1


@pytest.mark.parametrize(
    ("prompt", "mode"),
    [
        ("walk around", "walking"),
        ("by bike", "biking"),
        ("I will drive", "driving"),
        ("take the trolley", "transit"),
        ("by bus", "transit"),
        ("lunch", None),
    ],
)
def test_transport(prompt, mode):
    intent = parse(prompt)
    assert (intent.transport_mode.value if intent.transport_mode else None) == mode


def test_times():
    assert parse("dinner at 6pm").start_time == clock_time(18, 0)
    assert parse("drinks at 6:30 pm").start_time == clock_time(18, 30)
    assert parse("brunch at 10 am until 1pm").start_time == clock_time(10, 0)
    assert parse("brunch at 10 am until 1pm").end_time == clock_time(13, 0)
    assert parse("lunch at 13:15").start_time == clock_time(13, 15)
    assert parse("lunch").start_time is None
    assert parse("at 15pm").start_time is None  # not a real time


def test_today_and_tomorrow_are_relative_to_the_injected_date():
    assert parse("lunch today").date == TODAY
    assert parse("lunch tomorrow").date == date(2026, 12, 3)
    assert parse("lunch next year").date is None


def test_open_now_and_vibes_and_meals():
    intent = parse("quiet scenic breakfast, open now")
    assert intent.open_now is True
    assert intent.meal == "breakfast"
    assert {"quiet", "scenic"} <= set(intent.vibe)
    assert parse("family trip").vibe == ["family"]


@pytest.mark.parametrize("prompt", ["", "   ", "asdf qwer zxcv", "!!!???", "\u0000\u0001", "x" * 300, "dinner " * 60])
def test_gibberish_and_long_prompts_never_raise(prompt):
    intent = parse(prompt)
    assert isinstance(intent, PlanIntent)
    if prompt.strip("x\u0000\u0001 !?") in ("", "asdf qwer zxcv"):
        assert intent == PlanIntent()


def test_the_parser_never_raises_even_on_a_bug(monkeypatch):
    monkeypatch.setattr(intent_rules, "_parse", lambda *a, **k: 1 / 0)
    assert intent_rules.parse_intent("anything") == PlanIntent()


# --- PlanIntent schema ----------------------------------------------------------


def test_plan_intent_defaults():
    intent = PlanIntent()
    assert (intent.city, intent.party_size, intent.open_now, intent.categories) == ("San Diego", 1, False, [])


@pytest.mark.parametrize(
    "bad",
    [
        {"surprise": 1},
        {"budget_total": -1},
        {"budget_total": 10001},
        {"party_size": 0},
        {"party_size": 21},
        {"categories": ["food", "cafe", "park", "beach", "museum"]},
        {"categories": ["spaceport"]},
        {"meal": "elevenses"},
        {"vibe": ["romantic", "family", "quiet", "lively"]},
        {"vibe": ["haunted"]},
        {"transport_mode": "teleport"},
        {"keywords": ["a", "b", "c", "d", "e"]},
        {"keywords": [""]},
        {"city": ""},
    ],
)
def test_plan_intent_rejects_bad_values(bad):
    with pytest.raises(ValidationError):
        PlanIntent(**bad)


def test_plan_intent_dedupes_lists():
    intent = PlanIntent(categories=["food", "food", "cafe"], keywords=["tacos", "tacos"], vibe=["quiet", "quiet"])
    assert [c.value for c in intent.categories] == ["food", "cafe"]
    assert intent.keywords == ["tacos"] and intent.vibe == ["quiet"]


def test_request_is_stripped_and_bounded():
    assert RecommendationRequest(prompt="  hi  ").prompt == "hi"
    for bad in ("", "   ", "x" * 301):
        with pytest.raises(ValidationError):
            RecommendationRequest(prompt=bad)


# --- curated ranking ------------------------------------------------------------


def place(db, name, category, neighborhood=None, cost=0.0, sub=None, description=None, **extra):
    row = Place(
        name=name, category=category, city="San Diego", neighborhood=neighborhood, estimated_cost=cost,
        subcategory=sub, description=description, **extra,
    )
    db.add(row)
    db.commit()
    return row


@pytest.fixture()
def catalog(db):
    return {
        "museum": place(db, "Art Museum", PlaceCategory.MUSEUM, "North Park", 20),
        "taco": place(db, "Taco Shop", PlaceCategory.FOOD, "North Park", 12, sub="Tacos"),
        "fancy": place(db, "Fancy Dinner", PlaceCategory.FOOD, "Downtown", 120),
        "park": place(db, "Big Park", PlaceCategory.PARK, "Balboa Park", 0),
        "beach": place(db, "Sandy Beach", PlaceCategory.BEACH, "Pacific Beach", 0),
    }


def names(results):
    return [r.place.name for r in results]


def test_category_area_and_budget_ranking(db, catalog):
    intent = parse("romantic dinner and a museum in north park under $70")
    results = places_db.search(db, intent)
    assert names(results)[:2] == ["Art Museum", "Taco Shop"]
    assert "Fancy Dinner" not in names(results) or names(results).index("Fancy Dinner") > 1
    museum = results[0]
    assert "Matches museum" in museum.reasons
    assert "In North Park" in museum.reasons
    assert "Within your $70 budget" in museum.reasons
    assert all(r.score > 0 for r in results)


def test_keywords_match_name_subcategory_and_description(db, catalog):
    results = places_db.search(db, PlanIntent(keywords=["tacos"]))
    assert names(results) == ["Taco Shop"]
    assert results[0].reasons == ["Mentions tacos"]


def test_budget_is_per_person(db, catalog):
    dinner = {r.place.name: r for r in places_db.search(db, PlanIntent(categories=["food"], budget_total=100, party_size=1))}
    assert "Within your $100 budget" not in dinner["Fancy Dinner"].reasons
    group = {r.place.name: r for r in places_db.search(db, PlanIntent(categories=["food"], budget_total=300, party_size=2))}
    assert "Within your $300 budget" in group["Fancy Dinner"].reasons


def test_rating_gives_a_small_bonus(db, user, catalog):
    db.add(Review(user_id=user.id, place_id=catalog["park"].id, rating=5))
    db.commit()
    results = places_db.search(db, PlanIntent(categories=["park", "beach"]))
    assert names(results) == ["Big Park", "Sandy Beach"]
    assert "Highly rated" in results[0].reasons


def test_nothing_matches_returns_top_places_with_a_reason(db, catalog):
    results = places_db.search(db, PlanIntent(categories=["nightlife"]))
    assert len(results) == 5
    assert all(r.reasons == ["Part of our curated San Diego list"] for r in results)


def test_only_local_places_are_recommended_and_results_are_capped(db):
    for i in range(14):
        place(db, f"Park {i:02d}", PlaceCategory.PARK)
    db.add(Place(source="google", google_place_id="g-1", category=PlaceCategory.PARK))
    db.commit()
    results = places_db.search(db, PlanIntent(categories=["park"]))
    assert len(results) == 10
    assert all(r.place.source == "local" for r in results)


def test_ordering_is_stable_by_score_then_name(db):
    place(db, "B Park", PlaceCategory.PARK)
    place(db, "A Park", PlaceCategory.PARK)
    assert names(places_db.search(db, PlanIntent(categories=["park"]))) == ["A Park", "B Park"]


@pytest.mark.parametrize(
    "prompt, area",
    [
        ("coffee in mission hills", "Mission Hills"),
        ("dumplings on convoy", "Kearny Mesa"),
        ("lunch near utc", "University City"),
        ("tacos in chula vista", "Chula Vista"),
        ("a hike in rancho penasquitos", "Rancho Peñasquitos"),
        ("a beach day in Del Mar", "Del Mar"),
    ],
)
def test_more_neighborhoods_are_recognized(prompt, area):
    assert parse(prompt).area == area


def test_an_area_match_scores_3_and_beats_a_word_match(db):
    place(db, "Coffee Diner", PlaceCategory.FOOD, "Downtown")
    place(db, "Bread Shop", PlaceCategory.CAFE, "Hillcrest")
    results = places_db.search(db, PlanIntent(area="Hillcrest", keywords=["coffee"]))
    assert [(r.place.name, r.score) for r in results] == [("Bread Shop", 3), ("Coffee Diner", 2)]
    assert results[0].reasons == ["In Hillcrest"]


def test_the_best_place_of_each_requested_category_is_kept(db):
    for i in range(12):
        place(db, f"Museum {i:02d}", PlaceCategory.MUSEUM, "Balboa Park")
    place(db, "Lunch Spot", PlaceCategory.FOOD, "Downtown")
    place(db, "Other Lunch", PlaceCategory.FOOD, "Downtown")
    results = places_db.search(db, PlanIntent(area="Balboa Park", categories=["museum", "food"]))
    assert len(results) == 10
    # 12 museums outscore lunch, but lunch still makes the list (last, as it scores lowest).
    assert names(results)[-1] == "Lunch Spot"
    assert names(results)[:9] == [f"Museum {i:02d}" for i in range(9)]


# --- POST /api/v1/recommendations -------------------------------------------------

URL = "/api/v1/recommendations"
PROMPT = "romantic dinner and a museum in north park under $70"


class FakeParser:
    def __init__(self, result=None, error=None, delay=0.0):
        self.result, self.error, self.delay, self.calls, self.timeouts = result, error, delay, [], []

    def parse(self, prompt, timeout=None):
        self.calls.append(prompt)
        self.timeouts.append(timeout)
        if self.delay:
            time.sleep(self.delay)
        if self.error:
            raise self.error
        return self.result


@pytest.fixture()
def parser(monkeypatch):
    fake = FakeParser(PlanIntent(area="North Park", categories=["museum"], meal="dinner", budget_total=70))
    monkeypatch.setattr(recommend_service, "make_anthropic_parser", lambda: fake)
    return fake


def with_key(monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", SecretStr("test-anthropic-key"))


def test_anonymous_uses_rules_and_never_builds_a_client(client, catalog, monkeypatch):
    with_key(monkeypatch)

    def boom():
        raise AssertionError("an Anthropic client must not be created for anonymous visitors")

    monkeypatch.setattr(recommend_service, "make_anthropic_parser", boom)
    response = client.post(URL, json={"prompt": PROMPT})
    assert response.status_code == 200
    body = response.json()
    assert (body["intent_source"], body["intent_fallback_reason"]) == ("rules", "anonymous")
    assert body["intent"]["area"] == "North Park"
    assert body["results_source"] == "curated"
    assert body["results"][0]["place"]["name"] == "Art Museum"
    assert body["results"][0]["reasons"]


def test_authenticated_without_a_key_uses_rules(client, auth_headers, catalog, parser):
    body = client.post(URL, json={"prompt": PROMPT}, headers=auth_headers).json()
    assert (body["intent_source"], body["intent_fallback_reason"]) == ("rules", "missing_key")
    assert parser.calls == []


def test_authenticated_with_apis_disabled_uses_rules(client, auth_headers, catalog, parser, monkeypatch):
    with_key(monkeypatch)
    monkeypatch.setattr(settings, "EXTERNAL_APIS_ENABLED", False)
    body = client.post(URL, json={"prompt": PROMPT}, headers=auth_headers).json()
    assert (body["intent_source"], body["intent_fallback_reason"]) == ("rules", "disabled")
    assert parser.calls == []


def test_daily_cap_zero_uses_rules(client, auth_headers, catalog, parser, monkeypatch):
    with_key(monkeypatch)
    monkeypatch.setattr(settings, "EXTERNAL_DAILY_CALL_CAP", 0)
    body = client.post(URL, json={"prompt": PROMPT}, headers=auth_headers).json()
    assert (body["intent_source"], body["intent_fallback_reason"]) == ("rules", "quota")
    assert parser.calls == []


def test_authenticated_with_a_key_uses_the_llm_intent(client, auth_headers, catalog, parser, monkeypatch):
    with_key(monkeypatch)
    body = client.post(URL, json={"prompt": PROMPT}, headers=auth_headers).json()
    assert (body["intent_source"], body["intent_fallback_reason"]) == ("anthropic", None)
    assert body["intent"]["categories"] == ["museum"]
    assert parser.calls == [PROMPT]
    assert body["results"][0]["place"]["name"] == "Art Museum"


@pytest.mark.parametrize(
    ("error", "reason"),
    [
        (ProviderError("anthropic", "timeout"), "timeout"),
        (ProviderError("anthropic", "rate_limited", 429), "rate_limited"),
        (ProviderError("anthropic", "invalid_response"), "invalid_response"),
        (RuntimeError("bug"), "error"),
    ],
)
def test_provider_failure_falls_back_to_rules(client, auth_headers, catalog, monkeypatch, error, reason):
    with_key(monkeypatch)
    monkeypatch.setattr(recommend_service, "make_anthropic_parser", lambda: FakeParser(error=error))
    response = client.post(URL, json={"prompt": PROMPT}, headers=auth_headers)
    assert response.status_code == 200
    body = response.json()
    assert (body["intent_source"], body["intent_fallback_reason"]) == ("rules", reason)
    assert body["intent"]["area"] == "North Park"


def test_per_user_rate_limit(client, auth_headers, catalog, parser, monkeypatch):
    with_key(monkeypatch)
    sources = [client.post(URL, json={"prompt": PROMPT}, headers=auth_headers).json() for _ in range(11)]
    assert [s["intent_source"] for s in sources[:10]] == ["anthropic"] * 10
    assert (sources[10]["intent_source"], sources[10]["intent_fallback_reason"]) == ("rules", "user_rate_limited")
    assert len(parser.calls) == 10


def test_rate_limit_is_per_user_and_expires():
    clock = {"now": 0.0}
    limiter = recommend_service.UserRateLimiter(limit=2, window=60, clock=lambda: clock["now"])
    assert [limiter.allow(1), limiter.allow(1), limiter.allow(1)] == [True, True, False]
    assert limiter.allow(2) is True
    clock["now"] = 61
    assert limiter.allow(1) is True


def test_invalid_token_is_401_but_no_header_is_fine(client, catalog):
    bad = client.post(URL, json={"prompt": "lunch"}, headers={"Authorization": "Bearer not-a-token"})
    assert bad.status_code == 401
    assert client.post(URL, json={"prompt": "lunch"}).status_code == 200


@pytest.mark.parametrize("prompt", ["x" * 301, "", "   "])
def test_bad_prompts_are_422(client, prompt):
    assert client.post(URL, json={"prompt": prompt}).status_code == 422
    assert client.post(URL, json={}).status_code == 422


def test_300_character_prompt_is_accepted(client, catalog):
    assert client.post(URL, json={"prompt": "dinner " * 42 + "ab"}).status_code == 200


def test_logs_have_metadata_only(client, auth_headers, catalog, caplog):
    caplog.set_level("INFO")
    client.post(URL, json={"prompt": "secret plans for tacos in north park"}, headers=auth_headers)
    line = next(r.getMessage() for r in caplog.records if r.name == "app.recommendations")
    assert "prompt_chars=" in line and "intent_source=rules" in line
    assert "secret plans" not in caplog.text and "tacos" not in caplog.text


def test_google_rows_never_appear(client, db, catalog):
    db.add(Place(source="google", google_place_id="g-9", category=PlaceCategory.MUSEUM))
    db.commit()
    body = client.post(URL, json={"prompt": "a museum"}).json()
    assert all(r["place"]["source"] == "local" for r in body["results"])


# --- .env layering ----------------------------------------------------------------

KEY_NAMES = (
    "GOOGLE_MAPS_SERVER_KEY", "GOOGLE_MAPS_BROWSER_KEY", "ANTHROPIC_API_KEY", "EXTERNAL_APIS_ENABLED", "SECRET_KEY",
)


@pytest.fixture()
def env_files(tmp_path, monkeypatch):
    for name in KEY_NAMES:
        monkeypatch.delenv(name, raising=False)
    root = tmp_path / "root.env"
    root.write_text(
        "GOOGLE_MAPS_BROWSER_KEY=root-browser\nANTHROPIC_API_KEY=root-anthropic\nSECRET_KEY=" + "r" * 40 + "\n"
    )
    backend = tmp_path / "backend.env"
    backend.write_text("SECRET_KEY=" + "b" * 40 + "\nGOOGLE_MAPS_SERVER_KEY=backend-server\n")
    return root, backend


def test_root_env_supplies_external_keys_and_backend_env_wins_on_overlap(env_files):
    s = Settings(_env_file=env_files)
    assert s.GOOGLE_MAPS_BROWSER_KEY == "root-browser"
    assert s.ANTHROPIC_API_KEY.get_secret_value() == "root-anthropic"
    assert s.GOOGLE_MAPS_SERVER_KEY.get_secret_value() == "backend-server"
    assert s.SECRET_KEY == "b" * 40  # the later file (backend/.env) wins


def test_a_missing_root_env_is_harmless(env_files, tmp_path):
    _, backend = env_files
    s = Settings(_env_file=(str(tmp_path / "nope" / ".env"), backend))
    assert s.SECRET_KEY == "b" * 40
    assert s.ANTHROPIC_API_KEY is None


def test_environment_variables_beat_both_files(env_files, monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")
    monkeypatch.setenv("GOOGLE_MAPS_BROWSER_KEY", "")
    monkeypatch.setenv("GOOGLE_MAPS_SERVER_KEY", "env-server")
    monkeypatch.setenv("EXTERNAL_APIS_ENABLED", "false")
    monkeypatch.setenv("SECRET_KEY", "e" * 40)
    s = Settings(_env_file=env_files)
    assert s.ANTHROPIC_API_KEY is None  # blank in the environment switches the key off (what Playwright relies on)
    assert s.GOOGLE_MAPS_BROWSER_KEY is None
    assert s.GOOGLE_MAPS_SERVER_KEY.get_secret_value() == "env-server"
    assert s.EXTERNAL_APIS_ENABLED is False
    assert s.SECRET_KEY == "e" * 40


def test_settings_look_in_the_repo_root_first_then_the_working_directory():
    files = Settings.model_config["env_file"]
    assert len(files) == 2
    assert files[0].endswith(".env") and files[0] != ".env"
    assert files[1] == ".env"


# --- overall deadline --------------------------------------------------------------

from app.integrations.deadline import Deadline, DeadlineExceeded, run_within  # noqa: E402


def test_slow_llm_hits_the_deadline_and_the_rules_answer_quickly(client, auth_headers, catalog, monkeypatch):
    with_key(monkeypatch)
    monkeypatch.setattr(recommend_service, "RECOMMENDATION_DEADLINE_SECONDS", 0.2)
    slow = FakeParser(PlanIntent(categories=["park"]), delay=2.0)
    monkeypatch.setattr(recommend_service, "make_anthropic_parser", lambda: slow)
    started = time.monotonic()
    response = client.post(URL, json={"prompt": PROMPT}, headers=auth_headers)
    elapsed = time.monotonic() - started
    assert response.status_code == 200
    assert elapsed < 1.5  # far less than the fake's 2 s sleep
    body = response.json()
    assert (body["intent_source"], body["intent_fallback_reason"]) == ("rules", "deadline")
    assert body["intent"]["area"] == "North Park"  # the rules parser's reading of the prompt
    assert body["results"][0]["place"]["name"] == "Art Museum"  # curated ranking still ran


def test_the_provider_gets_the_smaller_of_the_timeout_and_the_time_left(client, auth_headers, catalog, parser, monkeypatch):
    with_key(monkeypatch)
    monkeypatch.setattr(settings, "EXTERNAL_TIMEOUT_SECONDS", 10.0)
    monkeypatch.setattr(recommend_service, "RECOMMENDATION_DEADLINE_SECONDS", 15.0)
    client.post(URL, json={"prompt": PROMPT}, headers=auth_headers)
    assert 9.0 < parser.timeouts[0] <= 10.0  # the 10 s per-call limit, since 15 s are left

    monkeypatch.setattr(recommend_service, "RECOMMENDATION_DEADLINE_SECONDS", 4.0)
    client.post(URL, json={"prompt": PROMPT}, headers=auth_headers)
    assert 3.0 < parser.timeouts[1] <= 4.0  # only about 4 s are left


def test_normal_path_is_unchanged_by_the_deadline(client, auth_headers, catalog, parser, monkeypatch):
    with_key(monkeypatch)
    body = client.post(URL, json={"prompt": PROMPT}, headers=auth_headers).json()
    assert (body["intent_source"], body["intent_fallback_reason"]) == ("anthropic", None)


def test_the_default_timeout_is_ten_seconds_and_the_deadline_is_fifteen():
    assert Settings(_env_file=None, SECRET_KEY="x" * 40).EXTERNAL_TIMEOUT_SECONDS == 10.0
    assert recommend_service.RECOMMENDATION_DEADLINE_SECONDS == 15.0
    with pytest.raises(ValidationError):
        Settings(_env_file=None, SECRET_KEY="x" * 40, EXTERNAL_TIMEOUT_SECONDS=31)


def test_deadline_object_counts_down_with_an_injected_clock():
    now = {"t": 100.0}
    deadline = Deadline(15.0, clock=lambda: now["t"])
    assert deadline.remaining() == 15.0 and not deadline.expired()
    assert deadline.budget(10.0) == 10.0 and deadline.budget() == 15.0
    now["t"] = 108.0
    assert deadline.remaining() == 7.0 and deadline.budget(10.0) == 7.0
    now["t"] = 200.0
    assert deadline.remaining() == 0.0 and deadline.expired()


def test_run_within_returns_results_propagates_errors_and_times_out():
    assert run_within(lambda: 41 + 1, Deadline(1.0)) == 42
    with pytest.raises(KeyError):
        run_within(lambda: {}["missing"], Deadline(1.0))
    with pytest.raises(TimeoutError):  # the callable's own TimeoutError is not mistaken for a deadline
        run_within(lambda: (_ for _ in ()).throw(TimeoutError()), Deadline(1.0))
    with pytest.raises(DeadlineExceeded):
        run_within(lambda: time.sleep(1.0), Deadline(0.1))
    with pytest.raises(DeadlineExceeded):
        run_within(lambda: 1, Deadline(0.0))
    with pytest.raises(DeadlineExceeded):
        run_within(lambda: time.sleep(1.0), Deadline(5.0), cap=0.1)


def test_the_deadline_is_logged_by_reason_only(client, auth_headers, catalog, monkeypatch, caplog):
    with_key(monkeypatch)
    caplog.set_level("INFO")
    monkeypatch.setattr(recommend_service, "RECOMMENDATION_DEADLINE_SECONDS", 0.1)
    monkeypatch.setattr(recommend_service, "make_anthropic_parser", lambda: FakeParser(PlanIntent(), delay=1.0))
    client.post(URL, json={"prompt": "secret plan for tacos"}, headers=auth_headers)
    assert "reason=deadline" in caplog.text
    assert "secret plan" not in caplog.text
