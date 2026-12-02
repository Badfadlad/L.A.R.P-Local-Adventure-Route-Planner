"""Which providers are usable, and the "try the provider, else fall back" helper."""

import logging
from typing import Callable, TypeVar

from app.core.settings import settings
from app.integrations import usage
from app.integrations.deadline import Deadline, DeadlineExceeded, run_within
from app.integrations.base import ProviderError, ProviderResult

logger = logging.getLogger("app.integrations")

T = TypeVar("T")


def google_maps_available() -> bool:
    return bool(settings.EXTERNAL_APIS_ENABLED and settings.GOOGLE_MAPS_SERVER_KEY)


def anthropic_available() -> bool:
    return bool(settings.EXTERNAL_APIS_ENABLED and settings.ANTHROPIC_API_KEY)


def call_with_fallback(
    primary: Callable[[], T],
    fallback: Callable[[], T],
    *,
    provider: str,
    available: bool,
    deadline: Deadline | None = None,
    count_call: bool = True,
) -> ProviderResult[T]:
    """Run `primary` if the provider is usable and under the daily cap.

    Otherwise, or if it fails, run `fallback`. Exceptions from `fallback` propagate.
    `count_call=False` skips the daily-cap count for providers that count each HTTP request themselves.
    With a `deadline`, `primary` gets at most min(EXTERNAL_TIMEOUT_SECONDS, time left);
    running out of time falls back with the reason "deadline".
    """

    def use_fallback(reason: str) -> ProviderResult[T]:
        return ProviderResult(value=fallback(), source="fallback", fallback_reason=reason)

    if not available:
        return use_fallback("missing_key" if settings.EXTERNAL_APIS_ENABLED else "disabled")
    if count_call and not usage.try_acquire():
        return use_fallback("quota")
    try:
        if deadline is None:
            value = primary()
        else:
            value = run_within(primary, deadline, cap=settings.EXTERNAL_TIMEOUT_SECONDS)
        return ProviderResult(value=value, source=provider)
    except DeadlineExceeded:
        logger.warning("%s call ran out of time; using fallback", provider)
        return use_fallback("deadline")
    except ProviderError as error:
        logger.warning("%s call failed (%s); using fallback", error.provider, error.kind)
        return use_fallback(error.kind)
    except Exception:  # noqa: BLE001 - a provider bug must not break the request
        logger.warning("%s call failed unexpectedly; using fallback", provider)
        return use_fallback("error")
