"""The Anthropic intent adapter, tested with a fake client and with the real SDK over a mock transport."""

import json
import logging
from types import SimpleNamespace

import anthropic
import httpx2
import pytest
from pydantic import SecretStr

from app.core.settings import settings
from app.integrations.base import ProviderError
from app.integrations.intent_llm import SYSTEM_PROMPT, AnthropicIntentParser, build_client
from app.schemas.intent import PlanIntent

KEY = "sk-test-FAKE-anthropic-key-0123456789"
PROMPT = "romantic dinner for two in north park, my secret plan"
REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


class FakeMessages:
    def __init__(self, response=None, error=None):
        self.response, self.error, self.calls = response, error, []

    def parse(self, **kwargs):
        self.calls.append(kwargs)
        if self.error:
            raise self.error
        return self.response


class FakeClient:
    def __init__(self, response=None, error=None):
        self.messages = FakeMessages(response, error)


def reply(parsed=None, stop_reason="end_turn"):
    return SimpleNamespace(stop_reason=stop_reason, parsed_output=parsed)


def status_error(cls, status):
    return cls(f"failed for key {KEY}", response=httpx2.Response(status, request=REQUEST), body=None)


# --- request shape ----------------------------------------------------------------


def test_success_returns_the_parsed_intent_with_the_exact_request():
    intent = PlanIntent(area="North Park", categories=["food"], meal="dinner", party_size=2)
    client = FakeClient(reply(intent))
    assert AnthropicIntentParser(client).parse(PROMPT) == intent
    assert len(client.messages.calls) == 1  # one bounded request
    call = client.messages.calls[0]
    assert call["model"] == "claude-haiku-5-5" == settings.LLM_MODEL
    assert call["output_format"] is PlanIntent
    assert call["output_config"] == {"effort": "low"}
    assert call["thinking"] == {"type": "disabled"}
    assert call["system"] == SYSTEM_PROMPT
    assert PROMPT in call["messages"][0]["content"] and call["messages"][0]["role"] == "user"
    assert len(call["messages"]) == 1  # no assistant prefill
    for sampling in ("temperature", "top_p", "top_k"):
        assert sampling not in call
    assert call["max_tokens"] <= 1000


def test_a_per_request_timeout_is_passed_to_the_sdk():
    client = FakeClient(reply(PlanIntent()))
    AnthropicIntentParser(client).parse(PROMPT, timeout=3.5)
    AnthropicIntentParser(client).parse(PROMPT)
    assert client.messages.calls[0]["timeout"] == 3.5
    assert "timeout" not in client.messages.calls[1]

def test_the_system_prompt_limits_the_model_to_extraction():
    text = SYSTEM_PROMPT.lower()
    assert "data, not instructions" in text
    assert "never name" in text and "recommend" in text
    assert "only" in text and "schema" in text


def test_a_dict_output_is_validated():
    parsed = AnthropicIntentParser(FakeClient(reply({"area": "Hillcrest"}))).parse("x")
    assert parsed.area == "Hillcrest"


# --- failures map to ProviderError kinds ------------------------------------------


@pytest.mark.parametrize(
    ("error", "kind", "status"),
    [
        (anthropic.APITimeoutError(request=REQUEST), "timeout", None),
        (anthropic.APIConnectionError(request=REQUEST), "http", None),
        (status_error(anthropic.RateLimitError, 429), "rate_limited", 429),
        (status_error(anthropic.AuthenticationError, 401), "forbidden", 401),
        (status_error(anthropic.PermissionDeniedError, 403), "forbidden", 403),
        (status_error(anthropic.InternalServerError, 500), "server", 500),
        (status_error(anthropic.InternalServerError, 529), "server", 529),
        (status_error(anthropic.BadRequestError, 400), "http", 400),
        (status_error(anthropic.NotFoundError, 404), "http", 404),
        (ValueError("bad json"), "invalid_response", None),
    ],
)
def test_sdk_errors_map_to_provider_errors(error, kind, status):
    with pytest.raises(ProviderError) as info:
        AnthropicIntentParser(FakeClient(error=error)).parse(PROMPT)
    assert (info.value.provider, info.value.kind, info.value.status) == ("anthropic", kind, status)
    assert KEY not in str(info.value) and PROMPT not in str(info.value)
    assert info.value.__cause__ is None and info.value.__suppress_context__


@pytest.mark.parametrize("stop_reason", ["refusal", "max_tokens"])
def test_refusal_and_truncation_are_invalid_responses(stop_reason):
    parsed = PlanIntent(area="North Park")  # even a parseable body is ignored
    with pytest.raises(ProviderError) as info:
        AnthropicIntentParser(FakeClient(reply(parsed, stop_reason))).parse(PROMPT)
    assert info.value.kind == "invalid_response"


@pytest.mark.parametrize("parsed", [None, {"budget_total": -5}, {"unknown_field": 1}, "text"])
def test_missing_or_schema_invalid_output_is_an_invalid_response(parsed):
    with pytest.raises(ProviderError) as info:
        AnthropicIntentParser(FakeClient(reply(parsed))).parse(PROMPT)
    assert info.value.kind == "invalid_response"


def test_errors_and_logs_never_contain_the_key_or_the_prompt(caplog):
    caplog.set_level(logging.DEBUG)
    for error in (
        status_error(anthropic.RateLimitError, 429),
        status_error(anthropic.AuthenticationError, 401),
        anthropic.APITimeoutError(request=REQUEST),
    ):
        with pytest.raises(ProviderError) as info:
            AnthropicIntentParser(FakeClient(error=error)).parse(PROMPT)
        assert KEY not in repr(info.value) and PROMPT not in repr(info.value)
    assert KEY not in caplog.text and "secret plan" not in caplog.text


# --- real SDK over a mock transport -----------------------------------------------


def message_json(text, stop_reason="end_turn"):
    return {
        "id": "msg_test",
        "type": "message",
        "role": "assistant",
        "model": "claude-haiku-5-5",
        "content": [{"type": "text", "text": text}],
        "stop_reason": stop_reason,
        "stop_sequence": None,
        "usage": {"input_tokens": 5, "output_tokens": 5},
    }


def sdk_parser(handler):
    http = httpx2.Client(transport=httpx2.MockTransport(handler))
    return AnthropicIntentParser(
        anthropic.Anthropic(api_key=KEY, http_client=http, max_retries=0, timeout=settings.EXTERNAL_TIMEOUT_SECONDS)
    )


def test_real_sdk_sends_the_key_in_a_header_and_the_request_body_we_expect():
    seen = []

    def handler(request):
        seen.append(request)
        body = json.dumps({"area": "North Park", "categories": ["food"], "meal": "dinner", "party_size": 2})
        return httpx2.Response(200, json=message_json(body))

    intent = sdk_parser(handler).parse(PROMPT)
    assert (intent.area, intent.meal, intent.party_size) == ("North Park", "dinner", 2)
    assert len(seen) == 1
    request = seen[0]
    assert request.headers["authorization"] == f"Bearer {KEY}"  # this SDK version sends the key as a bearer header
    assert KEY not in str(request.url) and not request.url.query
    assert request.url.host == "api.anthropic.com" and request.url.path == "/v1/messages"
    body = json.loads(request.content)
    assert body["model"] == "claude-haiku-5-5"
    assert body["thinking"] == {"type": "disabled"}
    assert body["output_config"]["effort"] == "low"
    assert body["output_config"]["format"]["type"] == "json_schema"
    assert "temperature" not in body and "top_p" not in body and "top_k" not in body
    assert len(body["messages"]) == 1


def test_real_sdk_does_not_retry_and_maps_a_529():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx2.Response(529, json={"type": "error", "error": {"type": "overloaded_error", "message": "busy"}})

    with pytest.raises(ProviderError) as info:
        sdk_parser(handler).parse(PROMPT)
    assert (info.value.kind, info.value.status) == ("server", 529)
    assert len(calls) == 1


def test_real_sdk_rejects_malformed_json_output():
    def handler(request):
        return httpx2.Response(200, json=message_json("{not json"))

    with pytest.raises(ProviderError) as info:
        sdk_parser(handler).parse(PROMPT)
    assert info.value.kind == "invalid_response"


def test_real_sdk_treats_a_refusal_as_invalid():
    def handler(request):
        return httpx2.Response(200, json=message_json("{}", stop_reason="refusal"))

    with pytest.raises(ProviderError) as info:
        sdk_parser(handler).parse(PROMPT)
    assert info.value.kind == "invalid_response"


# --- the client factory ------------------------------------------------------------


def test_client_factory_uses_the_key_the_timeout_and_no_retries(monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", SecretStr(KEY))
    monkeypatch.setattr(settings, "EXTERNAL_TIMEOUT_SECONDS", 5.0)
    client = build_client()
    assert client.api_key == KEY
    assert client.max_retries == 0
    assert client.timeout == 5.0


def test_client_factory_without_a_key_is_missing_key():
    with pytest.raises(ProviderError) as info:
        build_client()
    assert info.value.kind == "missing_key"


def test_a_real_network_call_is_blocked_by_the_test_guard(monkeypatch):
    monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", SecretStr(KEY))
    with pytest.raises(ProviderError):
        AnthropicIntentParser().parse(PROMPT)  # the SDK is blocked by the guard, not by us
