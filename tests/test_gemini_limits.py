"""Rate-limit behaviour of GeminiClient: server retry delays, daily quota, pacing."""
from types import SimpleNamespace

import pytest

from backend.services.draft_schema import DraftBody
from backend.services.gemini_client import (
    GeminiClient,
    GeminiQuotaError,
    GeminiTransientError,
)


class FakeApiError(Exception):
    def __init__(self, code, message="error", details=None):
        super().__init__(message)
        self.code = code
        self.details = details


class FakeSDK:
    def __init__(self, outcomes):
        self.outcomes = list(outcomes)
        self.calls = 0
        self.models = self

    def generate_content(self, model, contents, config):
        self.calls += 1
        outcome = self.outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return SimpleNamespace(text=outcome)


def make(outcomes, **kwargs):
    sdk = FakeSDK(outcomes)
    sleeps = []
    client = GeminiClient(api_key="k", model="m", client=sdk, sleep=sleeps.append, **kwargs)
    return client, sdk, sleeps


def call(client):
    return client.generate_json("sys", "user", DraftBody)


def quota_error(delay="37s"):
    details = {"error": {"code": 429, "details": [
        {"@type": "type.googleapis.com/google.rpc.RetryInfo", "retryDelay": delay}]}}
    return FakeApiError(429, "429 RESOURCE_EXHAUSTED. You exceeded your current quota.", details)


def test_the_delay_gemini_asks_for_is_honoured():
    client, sdk, sleeps = make([quota_error("37s"), "ok"])
    assert call(client) == "ok"
    assert sleeps == [38.0] and sdk.calls == 2


def test_a_fractional_delay_in_the_message_is_understood():
    error = FakeApiError(429, "429 RESOURCE_EXHAUSTED. Please retry in 12.5s.")
    client, _, sleeps = make([error, "ok"])
    call(client)
    assert sleeps == [13.5]


def test_without_a_stated_delay_the_exponential_backoff_is_used():
    client, _, sleeps = make([FakeApiError(429, "429 RESOURCE_EXHAUSTED"), "ok"])
    call(client)
    assert len(sleeps) == 1 and 0 < sleeps[0] <= 20


def test_a_requested_wait_longer_than_the_maximum_fails_fast():
    client, sdk, sleeps = make([quota_error("300s"), "ok"], max_retry_wait_seconds=70)
    with pytest.raises(GeminiQuotaError) as exc:
        call(client)
    assert "300" in str(exc.value)
    assert sdk.calls == 1 and sleeps == []


def test_a_daily_quota_fails_fast_without_waiting():
    error = FakeApiError(429, "429 RESOURCE_EXHAUSTED. Quota exceeded for GenerateRequestsPerDayPerProjectPerModel-FreeTier")
    client, sdk, sleeps = make([error, "ok"])
    with pytest.raises(GeminiQuotaError) as exc:
        call(client)
    assert "daily" in str(exc.value)
    assert sdk.calls == 1 and sleeps == []


def test_a_quota_error_is_a_transient_error_so_batches_stop_early():
    assert issubclass(GeminiQuotaError, GeminiTransientError)


def test_persistent_rate_limits_still_end_in_a_transient_error():
    client, sdk, sleeps = make([quota_error("5s")] * 3, max_attempts=3)
    with pytest.raises(GeminiTransientError):
        call(client)
    assert sdk.calls == 3 and sleeps == [6.0, 6.0]


def test_pacing_spaces_two_requests_by_the_minimum_interval():
    times = iter([100.0, 101.0, 110.0])
    client, _, sleeps = make(["a", "b", "c"], min_interval_seconds=4.0, clock=lambda: next(times))
    call(client)  # first request: no wait
    call(client)  # one second later: waits for the remaining three
    call(client)  # long after: no wait
    assert sleeps == [3.0]


def test_pacing_is_off_by_default():
    client, _, sleeps = make(["a", "b"])
    call(client)
    call(client)
    assert sleeps == []


def test_pacing_also_applies_to_retries():
    times = iter([0.0, 1.0])
    client, sdk, sleeps = make([FakeApiError(503, "unavailable"), "ok"], min_interval_seconds=4.0,
                               clock=lambda: next(times))
    call(client)
    assert sdk.calls == 2
    assert 3.0 in sleeps  # paced before the retry, in addition to the backoff