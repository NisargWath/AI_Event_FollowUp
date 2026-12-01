"""Thin wrapper around the google-genai SDK: JSON output with safe retries.

Retries cover rate limits (429), server errors (5xx) and timeouts. When Gemini says how long
to wait, that delay is honoured; otherwise exponential backoff with jitter is used. A daily
quota, or a requested wait longer than the allowed maximum, fails fast instead of waiting.
Optional pacing (min_interval_seconds) keeps a batch under a per-minute limit.
Auth/model errors (4xx) fail immediately.
"""
import logging
import random
import re
import time

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}
BACKOFF_BASE_SECONDS = 2.0
BACKOFF_MAX_SECONDS = 20.0
_DELAY_PATTERNS = (
    re.compile(r"retryDelay['\"]?\s*:\s*['\"]?(\d+(?:\.\d+)?)s", re.IGNORECASE),
    re.compile(r"retry in (\d+(?:\.\d+)?)\s*s", re.IGNORECASE),
)


class GeminiError(Exception):
    """Base class for Gemini problems."""


class GeminiNotConfiguredError(GeminiError):
    """No API key is configured."""


class GeminiTransientError(GeminiError):
    """Rate limit, server error or timeout persisted after all retries."""


class GeminiQuotaError(GeminiTransientError):
    """The quota is used up (daily), or Gemini asked for a wait that is too long.

    A subclass of GeminiTransientError, so batches stop early exactly as for a rate limit.
    """


class GeminiRequestError(GeminiError):
    """Gemini rejected the request (bad key, unknown model, bad request)."""


class GeminiResponseError(GeminiError):
    """Gemini answered, but the response was empty or blocked."""


def _describe(exc: Exception) -> str:
    return f"{type(exc).__name__}: {str(exc)[:300]}"


def _is_retryable(exc: Exception) -> bool:
    code = getattr(exc, "code", None)
    if isinstance(code, int):
        return code in RETRYABLE_STATUS_CODES
    name = type(exc).__name__.lower()
    return isinstance(exc, (TimeoutError, ConnectionError)) or "timeout" in name or "connect" in name


def _is_daily_quota(exc: Exception) -> bool:
    text = f"{getattr(exc, 'details', '')} {exc}"
    return "PerDay" in text or "per day" in text.lower()


def _retry_after_seconds(exc: Exception):
    """The delay Gemini asked for (from the error details or message), or None."""
    for text in (str(getattr(exc, "details", "")), str(exc)):
        for pattern in _DELAY_PATTERNS:
            match = pattern.search(text)
            if match:
                return float(match.group(1))
    return None


def _backoff_seconds(attempt: int) -> float:
    delay = min(BACKOFF_MAX_SECONDS, BACKOFF_BASE_SECONDS * 2 ** (attempt - 1))
    return delay * (0.5 + random.random() / 2)


class GeminiClient:
    def __init__(self, api_key, model, timeout_seconds=60, max_attempts=3, temperature=None,
                 client=None, sleep=time.sleep, min_interval_seconds=0.0,
                 max_retry_wait_seconds=70.0, clock=time.monotonic):
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.max_attempts = max(1, int(max_attempts))
        self.temperature = temperature
        self.min_interval_seconds = max(0.0, float(min_interval_seconds or 0))
        self.max_retry_wait_seconds = float(max_retry_wait_seconds)
        self._client = client
        self._sleep = sleep
        self._clock = clock
        self._last_call = None

    def _get_client(self):
        if self._client is None:
            if not self.api_key:
                raise GeminiNotConfiguredError(
                    "GEMINI_API_KEY is not set. Add it to your local .env file."
                )
            from google import genai
            from google.genai import types

            self._client = genai.Client(
                api_key=self.api_key,
                http_options=types.HttpOptions(timeout=int(self.timeout_seconds * 1000)),
            )
        return self._client

    def _pace(self) -> None:
        """Keep at least min_interval_seconds between two requests."""
        if self.min_interval_seconds <= 0:
            return
        now = self._clock()
        if self._last_call is not None:
            remaining = self.min_interval_seconds - (now - self._last_call)
            if remaining > 0:
                self._sleep(remaining)
                now = self._last_call + self.min_interval_seconds
        self._last_call = now

    def _wait_before_retry(self, exc: Exception, attempt: int) -> None:
        asked = _retry_after_seconds(exc)
        if asked is None:
            self._sleep(_backoff_seconds(attempt))
            return
        if asked > self.max_retry_wait_seconds:
            raise GeminiQuotaError(
                f"Gemini asked to wait {asked:.0f}s, longer than the {self.max_retry_wait_seconds:.0f}s "
                f"this app waits ({_describe(exc)})."
            ) from exc
        self._sleep(asked + 1.0)

    def generate_json(self, system_instruction: str, user_prompt: str, schema) -> str:
        """Return the model's JSON text. Raises a GeminiError subclass on failure."""
        from google.genai import types

        client = self._get_client()
        config_args = {
            "system_instruction": system_instruction,
            "response_mime_type": "application/json",
            "response_schema": schema,
        }
        if self.temperature is not None:
            config_args["temperature"] = self.temperature
        config = types.GenerateContentConfig(**config_args)

        last_error = None
        for attempt in range(1, self.max_attempts + 1):
            self._pace()
            try:
                response = client.models.generate_content(
                    model=self.model, contents=user_prompt, config=config
                )
            except Exception as exc:
                if not _is_retryable(exc):
                    raise GeminiRequestError(_describe(exc)) from exc
                if _is_daily_quota(exc):
                    raise GeminiQuotaError(
                        f"The daily Gemini quota is used up; try again after it resets ({_describe(exc)})."
                    ) from exc
                last_error = exc
                logger.warning(
                    "Gemini call failed (attempt %d/%d): %s", attempt, self.max_attempts, _describe(exc)
                )
                if attempt < self.max_attempts:
                    self._wait_before_retry(exc, attempt)
                continue

            text = getattr(response, "text", None)
            if not text or not text.strip():
                raise GeminiResponseError("Gemini returned an empty or blocked response.")
            return text

        raise GeminiTransientError(
            f"Gemini is unavailable after {self.max_attempts} attempts ({_describe(last_error)})."
        )