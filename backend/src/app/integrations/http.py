"""HTTP helper for provider calls: timeouts, error mapping and safe logging."""

import logging
import time
from urllib.parse import urlsplit

import httpx

from app.core.logging_setup import console_logger
from app.core.settings import settings
from app.integrations.base import ProviderError

logger = console_logger("app.integrations")  # one metadata line per provider call

# httpx logs every request at INFO with the full URL, including the query string
# (where an API key may be). Keep that out of the logs; we log our own safe line.
def quiet_http_loggers() -> None:
    for name in ("httpx", "httpcore", "httpx2", "httpcore2", "anthropic"):
        logging.getLogger(name).setLevel(logging.WARNING)


quiet_http_loggers()


def make_client(provider: str, transport: httpx.BaseTransport | None = None) -> httpx.Client:
    """A client with the configured timeout.

    Retries connect errors only (once). `transport` can be injected in tests.
    """
    return httpx.Client(
        timeout=settings.EXTERNAL_TIMEOUT_SECONDS,
        transport=transport or httpx.HTTPTransport(retries=1),
        follow_redirects=False,
        headers={"User-Agent": "larp-backend"},
    )


def _secret_values() -> list[str]:
    values = []
    for field in ("GOOGLE_MAPS_SERVER_KEY", "ANTHROPIC_API_KEY"):
        secret = getattr(settings, field)
        if secret is not None:
            values.append(secret.get_secret_value())
    if settings.GOOGLE_MAPS_BROWSER_KEY:
        values.append(settings.GOOGLE_MAPS_BROWSER_KEY)
    return [v for v in values if v]


def redact(text: str) -> str:
    """Replace any configured secret value in `text` with ***."""
    for value in _secret_values():
        text = text.replace(value, "***")
    return text


def request_json(
    client: httpx.Client,
    method: str,
    url: str,
    *,
    provider: str,
    headers: dict | None = None,
    json=None,
    params: dict | None = None,
) -> dict:
    """Send a request and return the decoded JSON body, or raise ProviderError.

    Logs one line per call: provider, method, host, path (no query string),
    status and duration. Never the query, headers, body or keys.
    """
    parts = urlsplit(url)
    start = time.perf_counter()
    status: int | None = None
    try:
        try:
            response = client.request(method, url, headers=headers, json=json, params=params)
        except httpx.TimeoutException:
            raise ProviderError(provider, "timeout") from None
        except httpx.HTTPError:
            raise ProviderError(provider, "http") from None
        status = response.status_code
        if status == 403:
            raise ProviderError(provider, "forbidden", status)
        if status == 429:
            raise ProviderError(provider, "rate_limited", status)
        if status >= 500:
            raise ProviderError(provider, "server", status)
        if not 200 <= status < 300:
            raise ProviderError(provider, "http", status)
        try:
            data = response.json()
        except ValueError:
            raise ProviderError(provider, "invalid_response", status) from None
        if not isinstance(data, dict):
            raise ProviderError(provider, "invalid_response", status)
        return data
    finally:
        logger.info(
            "%s %s %s%s -> %s (%.0f ms)",
            provider,
            method,
            parts.hostname,
            parts.path,
            status if status is not None else "-",
            (time.perf_counter() - start) * 1000,
        )
