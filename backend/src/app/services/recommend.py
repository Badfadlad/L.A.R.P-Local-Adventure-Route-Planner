"""POST /recommendations: understand the prompt (Claude if allowed, else rules), then rank curated places."""

import logging
import threading
import time
from collections import defaultdict, deque
from typing import Callable

from sqlalchemy.orm import Session

from app.core.settings import settings
from app.integrations import intent_rules, places_db
from app.integrations.deadline import Deadline
from app.integrations.intent_llm import AnthropicIntentParser
from app.integrations.registry import anthropic_available, call_with_fallback
from app.models import User
from app.schemas.intent import PlanIntent, RecommendationResponse, RecommendedPlace

logger = logging.getLogger("app.recommendations")

USER_LIMIT = 10  # requests per minute per user that may use the LLM parser
USER_WINDOW_SECONDS = 60.0
RECOMMENDATION_DEADLINE_SECONDS = 15.0  # the whole request; the curated ranking always runs after it


class UserRateLimiter:
    """In-memory sliding window per user id (resets on restart)."""

    def __init__(self, limit: int = USER_LIMIT, window: float = USER_WINDOW_SECONDS, clock: Callable[[], float] = time.monotonic):
        self._limit, self._window, self._clock = limit, window, clock
        self._hits: dict[int, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def allow(self, user_id: int) -> bool:
        now = self._clock()
        with self._lock:
            hits = self._hits[user_id]
            while hits and now - hits[0] >= self._window:
                hits.popleft()
            if len(hits) >= self._limit:
                return False
            hits.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._hits.clear()


limiter = UserRateLimiter()


def make_anthropic_parser() -> AnthropicIntentParser:
    """Overridden in tests; builds the real client only when called."""
    return AnthropicIntentParser()


def understand(
    prompt: str, user: User | None, deadline: Deadline | None = None
) -> tuple[PlanIntent, str, str | None]:
    """(intent, source, fallback_reason). Anonymous visitors never reach the LLM."""
    if user is None:
        return intent_rules.parse_intent(prompt), "rules", "anonymous"
    if not limiter.allow(user.id):
        return intent_rules.parse_intent(prompt), "rules", "user_rate_limited"
    deadline = deadline or Deadline(RECOMMENDATION_DEADLINE_SECONDS)

    def ask_claude() -> PlanIntent:
        # The request itself is also told how long it may take (the smaller of the two limits).
        budget = deadline.budget(settings.EXTERNAL_TIMEOUT_SECONDS)
        return make_anthropic_parser().parse(prompt, timeout=budget)

    result = call_with_fallback(
        ask_claude,
        lambda: intent_rules.parse_intent(prompt),
        provider="anthropic",
        available=anthropic_available(),
        deadline=deadline,
    )
    return result.value, ("anthropic" if result.source == "anthropic" else "rules"), result.fallback_reason


def recommend(
    db: Session, prompt: str, user: User | None, deadline_seconds: float | None = None
) -> RecommendationResponse:
    start = time.perf_counter()
    deadline = Deadline(RECOMMENDATION_DEADLINE_SECONDS if deadline_seconds is None else deadline_seconds)
    intent, source, reason = understand(prompt, user, deadline)
    scored = places_db.search(db, intent)
    # Metadata only: never the prompt or the parsed intent.
    logger.info(
        "recommendations user=%s prompt_chars=%d intent_source=%s reason=%s results=%d (%.0f ms)",
        user.id if user else "anon", len(prompt), source, reason, len(scored), (time.perf_counter() - start) * 1000,
    )
    return RecommendationResponse(
        intent=intent,
        intent_source=source,
        intent_fallback_reason=reason,
        results=[RecommendedPlace(place=s.place, score=s.score, reasons=s.reasons) for s in scored],
    )
