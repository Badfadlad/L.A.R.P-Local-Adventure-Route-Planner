# ======================================================================
# OWNER:  Person 1 (Anay)
# PART:   Part 1 - Project Setup
# STATUS: DONE
# ======================================================================

"""Application settings, loaded from environment variables / a `.env` file.

Anywhere in the app, import the shared instance:

    from app.core.settings import settings
    print(settings.DATABASE_URL)
"""

from functools import lru_cache
from pathlib import Path

from pydantic import Field, SecretStr, ValidationError, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Values that appear in docs/examples and must never be used as a real signing key.
_PLACEHOLDER_SECRETS = {
    "change-me",
    "changeme",
    "dev-only-secret-change-me",
    "replace-with-a-long-random-string",
    "secret",
    "your-secret-key",
}
_MIN_SECRET_LENGTH = 32

# Local runs read the repo-root .env (shared external keys) first, then backend/.env
# (relative to where the server starts); a later file wins on overlap and real
# environment variables beat both. In Docker neither file exists, which is fine.
_ROOT_ENV = Path(__file__).resolve().parents[4] / ".env"
_ENV_FILES = (str(_ROOT_ENV), ".env")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=_ENV_FILES, env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )

    APP_NAME: str = "LARP API"
    DEBUG: bool = False
    API_V1_PREFIX: str = "/api/v1"

    # SQLite by default so nobody has to install a database server.
    DATABASE_URL: str = "sqlite:///./larp.db"

    # Auth (used by Part 5). Required: there is deliberately no default.
    SECRET_KEY: str
    ALGORITHM: str = "HS256"
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 60
    # Refresh token: lives only in an HttpOnly cookie and swaps for a new access token.
    REFRESH_TOKEN_EXPIRE_DAYS: int = 14
    REFRESH_COOKIE_SECURE: bool = True  # HTTPS only; keep True in production
    REFRESH_COOKIE_SAMESITE: str = "strict"  # use "none" only if frontend and API are on different sites

    # CORS (used by Part 5) - comma-separated string in .env
    CORS_ORIGINS: str = "http://localhost:3000,http://localhost:5173"

    # External services (all optional: the app works without any of them).
    # Empty or whitespace-only values count as "not set".
    GOOGLE_MAPS_SERVER_KEY: SecretStr | None = None  # server-side only, never sent to a browser
    GOOGLE_MAPS_BROWSER_KEY: str | None = None  # public by design (referrer-restricted)
    ANTHROPIC_API_KEY: SecretStr | None = None
    LLM_MODEL: str = "claude-haiku-5-5"
    EXTERNAL_TIMEOUT_SECONDS: float = Field(default=10.0, ge=1, le=30)
    EXTERNAL_DAILY_CALL_CAP: int = Field(default=3000, ge=0)  # 0 = no external calls
    EXTERNAL_APIS_ENABLED: bool = True

    @field_validator("GOOGLE_MAPS_SERVER_KEY", "GOOGLE_MAPS_BROWSER_KEY", "ANTHROPIC_API_KEY", mode="before")
    @classmethod
    def _blank_key_is_none(cls, value):
        if value is None:
            return None
        raw = value.get_secret_value() if isinstance(value, SecretStr) else value
        if isinstance(raw, str) and not raw.strip():
            return None
        return value.strip() if isinstance(value, str) else value

    @field_validator("SECRET_KEY")
    @classmethod
    def _check_secret_key(cls, value: str) -> str:
        how = (
            'Generate one with: python -c "import secrets; print(secrets.token_urlsafe(48))" '
            "and put it in backend/.env as SECRET_KEY=..."
        )
        if not value.strip():
            raise ValueError(f"SECRET_KEY must not be empty. {how}")
        if len(value) < _MIN_SECRET_LENGTH:
            raise ValueError(f"SECRET_KEY must be at least {_MIN_SECRET_LENGTH} characters long. {how}")
        if value.strip().lower() in _PLACEHOLDER_SECRETS:
            raise ValueError(f"SECRET_KEY is a known placeholder value and cannot be used. {how}")
        return value

    @property
    def cors_origins_list(self) -> list[str]:
        return [origin.strip() for origin in self.CORS_ORIGINS.split(",") if origin.strip()]


@lru_cache
def get_settings() -> Settings:
    message = None
    try:
        return Settings()
    except ValidationError as error:
        # Keep only the text (it hides the rejected input). ValidationError.errors()
        # and .json() still carry the raw value, so it must not stay attached to
        # the exception we raise below as __cause__ or __context__.
        message = str(error)
    raise RuntimeError(f"Invalid configuration:\n{message}")


settings = get_settings()
