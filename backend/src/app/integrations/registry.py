"""Which providers are usable, and the "try the provider, else fall back" helper."""

import logging
from typing import Callable, TypeVar

from app.core.settings import settings
from app.integrations import usage
from app.integrations.base import ProviderError, ProviderResult

logger = logging.getLogger("app.integrations")

T = TypeVar("T")


def google_maps_available() -> bool:
    return bool(settings.EXTERNAL_APIS_ENABLED and settings.GOOGLE_MAPS_SERVER_KEY)


def anthropic_available() -> bool:
    return bool(settings.EXTERNAL_APIS_ENABLED and settings.ANTHROPIC_API_KEY)


def call_with_fallback(
    primary: Callable[[], T], fallback: Callable[[], T], *, provider: str, available: bool
) -> ProviderResult[T]:
    """Run `primary` if the provider is usable and under the daily cap.

    Otherwise, or if it fails, run `fallback`. Exceptions from `fallback` propagate.
    """

    def use_fallback(reason: str) -> ProviderResult[T]:
        return ProviderResult(value=fallback(), source="fallback", fallback_reason=reason)

    if not available:
        return use_fallback("missing_key" if settings.EXTERNAL_APIS_ENABLED else "disabled")
    if not usage.try_acquire():
        return use_fallback("quota")
    try:
        return ProviderResult(value=primary(), source=provider)
    except ProviderError as error:
        logger.warning("%s call failed (%s); using fallback", error.provider, error.kind)
        return use_fallback(error.kind)
    except Exception:  # noqa: BLE001 - a provider bug must not break the request
        logger.warning("%s call failed unexpectedly; using fallback", provider)
        return use_fallback("error")
