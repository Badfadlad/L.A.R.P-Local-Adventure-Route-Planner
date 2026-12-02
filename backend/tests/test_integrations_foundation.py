"""Foundation for optional external services: settings, public config, HTTP helper,
daily cap and fallback. No real network (see the guard in conftest.py)."""

import logging
import traceback
from datetime import date

import httpx
import pytest
from pydantic import SecretStr, ValidationError

from app.core.settings import Settings, settings
from app.integrations import usage
from app.integrations.base import ProviderError
from app.integrations.http import make_client, redact, request_json
from app.integrations.registry import anthropic_available, call_with_fallback, google_maps_available
from app.integrations.usage import DailyCallCounter

SECRET = "test-google-maps-key-value"
URL = "https://maps.example.test/v1/things"
KEY_NAMES = ("GOOGLE_MAPS_SERVER_KEY", "GOOGLE_MAPS_BROWSER_KEY", "ANTHROPIC_API_KEY")


def make_settings(**values):
    return Settings(_env_file=None, SECRET_KEY="x" * 40, **values)


# --- settings --------------------------------------------------------------


def test_settings_defaults(monkeypatch):
    for name in (*KEY_NAMES, "EXTERNAL_TIMEOUT_SECONDS", "EXTERNAL_DAILY_CALL_CAP", "EXTERNAL_APIS_ENABLED", "LLM_MODEL"):
        monkeypatch.delenv(name, raising=False)
    s = make_settings()
    assert s.GOOGLE_MAPS_SERVER_KEY is None
    assert s.GOOGLE_MAPS_BROWSER_KEY is None
    assert s.ANTHROPIC_API_KEY is None
    assert s.LLM_MODEL == "claude-haiku-5-5"
    assert s.EXTERNAL_TIMEOUT_SECONDS == 10.0
    assert s.EXTERNAL_DAILY_CALL_CAP == 3000
    assert s.EXTERNAL_APIS_ENABLED is True


@pytest.mark.parametrize("blank", ["", "   ", "\t\n"])
def test_blank_keys_become_none(blank):
    s = make_settings(GOOGLE_MAPS_SERVER_KEY=blank, GOOGLE_MAPS_BROWSER_KEY=blank, ANTHROPIC_API_KEY=blank)
    assert s.GOOGLE_MAPS_SERVER_KEY is None
    assert s.GOOGLE_MAPS_BROWSER_KEY is None
    assert s.ANTHROPIC_API_KEY is None


def test_keys_are_trimmed_and_placeholders_are_accepted():
    s = make_settings(GOOGLE_MAPS_BROWSER_KEY="  change-me  ", ANTHROPIC_API_KEY="your-key-here")
    assert s.GOOGLE_MAPS_BROWSER_KEY == "change-me"
    assert s.ANTHROPIC_API_KEY.get_secret_value() == "your-key-here"


def test_secret_keys_do_not_reveal_themselves():
    s = make_settings(GOOGLE_MAPS_SERVER_KEY=SECRET, ANTHROPIC_API_KEY=SECRET)
    assert isinstance(s.GOOGLE_MAPS_SERVER_KEY, SecretStr)
    for text in (str(s.GOOGLE_MAPS_SERVER_KEY), repr(s.GOOGLE_MAPS_SERVER_KEY), repr(s), str(s)):
        assert SECRET not in text
    assert s.GOOGLE_MAPS_SERVER_KEY.get_secret_value() == SECRET


@pytest.mark.parametrize("value", [0.5, 31, 0])
def test_timeout_bounds(value):
    with pytest.raises(ValidationError):
        make_settings(EXTERNAL_TIMEOUT_SECONDS=value)


def test_timeout_and_cap_valid_values():
    assert make_settings(EXTERNAL_TIMEOUT_SECONDS=1).EXTERNAL_TIMEOUT_SECONDS == 1
    assert make_settings(EXTERNAL_TIMEOUT_SECONDS=30).EXTERNAL_TIMEOUT_SECONDS == 30
    assert make_settings(EXTERNAL_DAILY_CALL_CAP=0).EXTERNAL_DAILY_CALL_CAP == 0
    with pytest.raises(ValidationError):
        make_settings(EXTERNAL_DAILY_CALL_CAP=-1)


def test_secret_key_validation_is_unchanged():
    with pytest.raises(ValidationError):
        Settings(_env_file=None, SECRET_KEY="change-me")


# --- public config endpoint ------------------------------------------------


def test_public_config_is_null_without_a_key(client):
    response = client.get("/api/v1/config/public")
    assert response.status_code == 200
    assert response.json() == {"maps_browser_key": None}
    assert response.headers["cache-control"] == "no-store"


def test_public_config_only_exposes_the_browser_key(client, monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_MAPS_BROWSER_KEY", "browser-key-123")
    monkeypatch.setattr(settings, "GOOGLE_MAPS_SERVER_KEY", SecretStr("server-key-SECRET"))
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", SecretStr("anthropic-key-SECRET"))
    response = client.get("/api/v1/config/public")
    assert response.json() == {"maps_browser_key": "browser-key-123"}
    assert "server-key-SECRET" not in response.text
    assert "anthropic-key-SECRET" not in response.text
    assert response.headers["cache-control"] == "no-store"


def test_public_config_hides_the_key_when_external_apis_are_off(client, monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_MAPS_BROWSER_KEY", "browser-key-123")
    monkeypatch.setattr(settings, "EXTERNAL_APIS_ENABLED", False)
    response = client.get("/api/v1/config/public")
    assert response.json() == {"maps_browser_key": None}
    assert "browser-key-123" not in response.text


# --- request_json ----------------------------------------------------------


def client_for(handler):
    return make_client("test", transport=httpx.MockTransport(handler))


def call(handler, **kwargs):
    return request_json(client_for(handler), "GET", f"{URL}?key={SECRET}", provider="test", **kwargs)


def test_request_json_success_and_client_settings(monkeypatch):
    seen = {}

    def handler(request):
        seen["ua"] = request.headers["user-agent"]
        seen["params"] = dict(request.url.params)
        return httpx.Response(200, json={"ok": True})

    assert request_json(client_for(handler), "GET", URL, provider="test", params={"q": "tacos"}) == {"ok": True}
    assert seen == {"ua": "larp-backend", "params": {"q": "tacos"}}
    client = make_client("test")
    assert client.follow_redirects is False
    assert client.timeout.read == settings.EXTERNAL_TIMEOUT_SECONDS


def test_request_json_does_not_follow_redirects():
    def handler(request):
        return httpx.Response(302, headers={"location": "https://evil.example.test/"})

    with pytest.raises(ProviderError) as info:
        call(handler)
    assert info.value.kind == "http"
    assert info.value.status == 302


@pytest.mark.parametrize(
    ("status", "kind"),
    [(403, "forbidden"), (429, "rate_limited"), (500, "server"), (503, "server"), (404, "http"), (400, "http")],
)
def test_request_json_maps_statuses(status, kind):
    with pytest.raises(ProviderError) as info:
        call(lambda request: httpx.Response(status, text="body with details"))
    assert (info.value.provider, info.value.kind, info.value.status) == ("test", kind, status)


def test_request_json_maps_timeout():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(ProviderError) as info:
        call(handler)
    assert info.value.kind == "timeout"
    assert info.value.status is None


def test_request_json_maps_connection_errors():
    def handler(request):
        raise httpx.ConnectError("refused", request=request)

    with pytest.raises(ProviderError) as info:
        call(handler)
    assert info.value.kind == "http"


@pytest.mark.parametrize("content", [b"not json", b"[1, 2]"])
def test_request_json_invalid_response(content):
    with pytest.raises(ProviderError) as info:
        call(lambda request: httpx.Response(200, content=content))
    assert info.value.kind == "invalid_response"


def test_errors_and_logs_never_contain_the_key(caplog):
    caplog.set_level(logging.DEBUG)

    def timeout(request):
        raise httpx.ReadTimeout(f"timed out for {request.url}", request=request)

    cases = [timeout, lambda r: httpx.Response(403, text=SECRET), lambda r: httpx.Response(200, json={"k": 1})]
    for handler in cases:
        try:
            call(handler, headers={"x-goog-api-key": SECRET})
        except ProviderError as error:
            assert SECRET not in str(error)
            assert SECRET not in repr(error)
            assert SECRET not in "".join(traceback.format_exception(error))
    assert SECRET not in caplog.text
    assert "key=" not in caplog.text
    assert "maps.example.test/v1/things" in caplog.text  # host + path only
    assert caplog.text.count("test GET") == 3  # one line per call


def test_provider_error_str_is_short():
    assert str(ProviderError("google", "forbidden", 403)) == "google: forbidden (status 403)"
    assert str(ProviderError("google", "timeout")) == "google: timeout"


def test_redact_hides_configured_secrets(monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_MAPS_SERVER_KEY", SecretStr(SECRET))
    monkeypatch.setattr(settings, "GOOGLE_MAPS_BROWSER_KEY", "browser-key-123")
    text = redact(f"url?key={SECRET}&b=browser-key-123")
    assert SECRET not in text
    assert "browser-key-123" not in text
    assert redact("nothing here") == "nothing here"


# --- daily cap -------------------------------------------------------------


def test_counter_respects_cap(monkeypatch):
    monkeypatch.setattr(settings, "EXTERNAL_DAILY_CALL_CAP", 2)
    counter = DailyCallCounter(today=lambda: date(2026, 1, 1))
    assert [counter.try_acquire() for _ in range(4)] == [True, True, False, False]
    counter.reset()
    assert counter.try_acquire() is True


def test_counter_cap_zero_allows_nothing(monkeypatch):
    monkeypatch.setattr(settings, "EXTERNAL_DAILY_CALL_CAP", 0)
    assert DailyCallCounter(today=lambda: date(2026, 1, 1)).try_acquire() is False


def test_counter_rolls_over_at_the_utc_day(monkeypatch):
    monkeypatch.setattr(settings, "EXTERNAL_DAILY_CALL_CAP", 1)
    today = {"value": date(2026, 1, 1)}
    counter = DailyCallCounter(today=lambda: today["value"])
    assert counter.try_acquire() is True
    assert counter.try_acquire() is False
    today["value"] = date(2026, 1, 2)
    assert counter.try_acquire() is True


# --- registry --------------------------------------------------------------


def enable_keys(monkeypatch):
    monkeypatch.setattr(settings, "GOOGLE_MAPS_SERVER_KEY", SecretStr("g"))
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", SecretStr("a"))


def test_availability(monkeypatch):
    assert not google_maps_available()
    assert not anthropic_available()
    enable_keys(monkeypatch)
    assert google_maps_available()
    assert anthropic_available()
    monkeypatch.setattr(settings, "EXTERNAL_APIS_ENABLED", False)
    assert not google_maps_available()
    assert not anthropic_available()


def never():
    raise AssertionError("primary must not run")


def test_fallback_when_key_missing():
    result = call_with_fallback(never, lambda: "local", provider="google", available=google_maps_available())
    assert (result.value, result.source, result.fallback_reason) == ("local", "fallback", "missing_key")


def test_fallback_when_disabled(monkeypatch):
    enable_keys(monkeypatch)
    monkeypatch.setattr(settings, "EXTERNAL_APIS_ENABLED", False)
    result = call_with_fallback(never, lambda: "local", provider="google", available=google_maps_available())
    assert result.fallback_reason == "disabled"


def test_fallback_when_cap_reached(monkeypatch):
    enable_keys(monkeypatch)
    monkeypatch.setattr(settings, "EXTERNAL_DAILY_CALL_CAP", 1)
    first = call_with_fallback(lambda: "remote", lambda: "local", provider="google", available=True)
    second = call_with_fallback(never, lambda: "local", provider="google", available=True)
    assert (first.value, first.source, first.fallback_reason) == ("remote", "google", None)
    assert (second.value, second.source, second.fallback_reason) == ("local", "fallback", "quota")


def test_fallback_on_provider_error(caplog):
    def primary():
        raise ProviderError("google", "rate_limited", 429)

    result = call_with_fallback(primary, lambda: "local", provider="google", available=True)
    assert (result.value, result.source, result.fallback_reason) == ("local", "fallback", "rate_limited")
    assert "google call failed (rate_limited)" in caplog.text


def test_fallback_on_unexpected_error(caplog):
    def primary():
        raise ValueError(f"boom with {SECRET}")

    result = call_with_fallback(primary, lambda: "local", provider="google", available=True)
    assert (result.source, result.fallback_reason) == ("fallback", "error")
    assert SECRET not in caplog.text


def test_fallback_errors_propagate():
    def broken():
        raise KeyError("fallback is broken")

    with pytest.raises(KeyError):
        call_with_fallback(never, broken, provider="google", available=False)


def test_usage_module_functions(monkeypatch):
    monkeypatch.setattr(settings, "EXTERNAL_DAILY_CALL_CAP", 1)
    assert usage.try_acquire() is True
    assert usage.try_acquire() is False
    usage.reset()
    assert usage.try_acquire() is True


# --- the test network guard ------------------------------------------------


def test_real_http_is_blocked():
    with pytest.raises(RuntimeError, match="real network call blocked in tests"):
        httpx.Client().get("https://example.invalid/")


def test_real_sockets_are_blocked():
    import socket

    with socket.socket() as sock, pytest.raises(RuntimeError, match="real network call blocked in tests"):
        sock.connect(("93.184.216.34", 80))


def test_mock_transport_still_works():
    with httpx.Client(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={"a": 1}))) as c:
        assert c.get("https://example.invalid/").json() == {"a": 1}


# --- console logging of provider calls ------------------------------------------------


def test_one_metadata_line_per_provider_call_without_the_query_string(caplog):
    caplog.set_level(logging.INFO)
    secret_url = f"{URL}?key={SECRET}&q=private+words"
    request_json(
        client_for(lambda request: httpx.Response(200, json={"ok": True})),
        "POST", secret_url, provider="google", headers={"X-Goog-Api-Key": SECRET}, json={"textQuery": "private words"},
    )
    lines = [r.getMessage() for r in caplog.records if r.name == "app.integrations"]
    assert len(lines) == 1
    line = lines[0]
    assert line.startswith("google POST maps.example.test/v1/things -> 200 (")
    assert "?" not in line and "key=" not in line and SECRET not in line and "private" not in line


def test_provider_loggers_print_to_the_console_once_and_do_not_double_print():
    from app.core.logging_setup import console_logger

    for name in ("app.integrations", "app.recommendations", "app.google"):
        logger = console_logger(name)
        console_logger(name)  # importing again must not add a second handler
        assert len([h for h in logger.handlers if type(h) is logging.StreamHandler]) == 1
        assert logger.level == logging.INFO
