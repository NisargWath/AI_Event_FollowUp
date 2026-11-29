from types import SimpleNamespace

import pytest

from backend.services.extraction_schema import NoteExtraction
from backend.services.gemini_client import (
    BACKOFF_MAX_SECONDS,
    GeminiClient,
    GeminiNotConfiguredError,
    GeminiRequestError,
    GeminiResponseError,
    GeminiTransientError,
)


class FakeApiError(Exception):
    def __init__(self, code, message="error"):
        super().__init__(message)
        self.code = code


class FakeSDK:
    """Mimics client.models.generate_content(...)."""

    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = []
        self.models = self

    def generate_content(self, model, contents, config):
        self.calls.append(SimpleNamespace(model=model, contents=contents, config=config))
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return SimpleNamespace(text=outcome)


def make_client(outcomes, **kwargs):
    sdk = FakeSDK(outcomes)
    sleeps = []
    client = GeminiClient(
        api_key="test-key", model="m", client=sdk, sleep=sleeps.append, **kwargs
    )
    return client, sdk, sleeps


def call(client):
    return client.generate_json("sys", "user", NoteExtraction)


def test_returns_text_on_success():
    client, sdk, _ = make_client(['{"ok": true}'])
    assert call(client) == '{"ok": true}'
    assert sdk.calls[0].model == "m"
    assert sdk.calls[0].contents == "user"


def test_requests_json_output_with_system_instruction():
    client, sdk, _ = make_client(["{}"])
    call(client)
    config = sdk.calls[0].config
    assert config.response_mime_type == "application/json"
    assert "sys" in str(config.system_instruction)


def test_temperature_only_sent_when_configured():
    client, sdk, _ = make_client(["{}"])
    call(client)
    assert sdk.calls[0].config.temperature is None

    client, sdk, _ = make_client(["{}"], temperature=0.2)
    call(client)
    assert sdk.calls[0].config.temperature == 0.2


def test_retries_rate_limit_then_succeeds():
    client, sdk, sleeps = make_client([FakeApiError(429), "ok"])
    assert call(client) == "ok"
    assert len(sdk.calls) == 2 and len(sleeps) == 1


def test_retries_server_unavailable_then_succeeds():
    client, sdk, _ = make_client([FakeApiError(503), "ok"])
    assert call(client) == "ok"
    assert len(sdk.calls) == 2


def test_timeout_is_retried():
    client, sdk, _ = make_client([TimeoutError("timed out"), "ok"])
    assert call(client) == "ok"
    assert len(sdk.calls) == 2


def test_retries_exhausted_raises_transient_error():
    client, sdk, sleeps = make_client([FakeApiError(429)] * 3, max_attempts=3)
    with pytest.raises(GeminiTransientError):
        call(client)
    assert len(sdk.calls) == 3
    assert len(sleeps) == 2


def test_backoff_delays_are_positive_and_capped():
    client, _, sleeps = make_client([FakeApiError(503)] * 5, max_attempts=5)
    with pytest.raises(GeminiTransientError):
        call(client)
    assert len(sleeps) == 4
    assert all(0 < s <= BACKOFF_MAX_SECONDS for s in sleeps)


def test_non_retryable_error_fails_immediately():
    client, sdk, sleeps = make_client([FakeApiError(404, "model not found")])
    with pytest.raises(GeminiRequestError):
        call(client)
    assert len(sdk.calls) == 1 and sleeps == []


@pytest.mark.parametrize("text", ["", "   "])
def test_empty_text_raises_response_error(text):
    client, _, _ = make_client([text])
    with pytest.raises(GeminiResponseError):
        call(client)


def test_missing_text_raises_response_error():
    client, _, _ = make_client([None])
    with pytest.raises(GeminiResponseError):
        call(client)


def test_not_configured_without_api_key():
    client = GeminiClient(api_key="", model="m")
    with pytest.raises(GeminiNotConfiguredError):
        call(client)