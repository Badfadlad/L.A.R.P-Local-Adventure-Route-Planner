"""Shared types for external providers."""

from dataclasses import dataclass
from typing import Generic, Literal, Protocol, TypeVar

T = TypeVar("T")

ErrorKind = Literal[
    "timeout",
    "http",
    "rate_limited",
    "forbidden",
    "server",
    "invalid_response",
    "disabled",
    "missing_key",
    "quota",
]


class ProviderError(Exception):
    """A provider call failed.

    The message is short and safe to log: it never contains URLs, headers,
    response bodies or keys.
    """

    def __init__(self, provider: str, kind: ErrorKind, status: int | None = None):
        self.provider = provider
        self.kind = kind
        self.status = status
        super().__init__(provider, kind, status)

    def __str__(self) -> str:
        text = f"{self.provider}: {self.kind}"
        return f"{text} (status {self.status})" if self.status is not None else text


@dataclass
class ProviderResult(Generic[T]):
    value: T
    source: str  # e.g. "google", "anthropic", "fallback"
    fallback_reason: str | None = None  # ProviderError.kind (or "error") when a fallback was used


class IntentParser(Protocol):
    def parse(self, prompt: str):
        """Turn a free-text trip request into structured search intent."""


class PlacesProvider(Protocol):
    def search(self, *args, **kwargs):
        """Find places matching a query."""

    def details(self, place_id: str):
        """Return details for one place."""


class RoutesProvider(Protocol):
    def compute_legs(self, *args, **kwargs):
        """Compute travel time and distance between consecutive stops."""
