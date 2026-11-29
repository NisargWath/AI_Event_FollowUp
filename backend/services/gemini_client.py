"""Thin wrapper around the google-genai SDK: JSON output with safe retries.

Retries cover rate limits (429), server errors (5xx) and timeouts, with
exponential backoff and jitter. Auth/model errors (4xx) fail immediately.
"""
import logging
import random
import time

logger = logging.getLogger(__name__)

RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}
BACKOFF_BASE_SECONDS = 2.0
BACKOFF_MAX_SECONDS = 20.0


class GeminiError(Exception):
    """Base class for Gemini problems."""


class GeminiNotConfiguredError(GeminiError):
    """No API key is configured."""


class GeminiTransientError(GeminiError):
    """Rate limit, server error or timeout persisted after all retries."""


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


def _backoff_seconds(attempt: int) -> float:
    delay = min(BACKOFF_MAX_SECONDS, BACKOFF_BASE_SECONDS * 2 ** (attempt - 1))
    return delay * (0.5 + random.random() / 2)


class GeminiClient:
    def __init__(self, api_key, model, timeout_seconds=60, max_attempts=3,
                 temperature=None, client=None, sleep=time.sleep):
        self.api_key = api_key
        self.model = model
        self.timeout_seconds = timeout_seconds
        self.max_attempts = max(1, int(max_attempts))
        self.temperature = temperature
        self._client = client
        self._sleep = sleep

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
            try:
                response = client.models.generate_content(
                    model=self.model, contents=user_prompt, config=config
                )
            except Exception as exc:
                if not _is_retryable(exc):
                    raise GeminiRequestError(_describe(exc)) from exc
                last_error = exc
                logger.warning(
                    "Gemini call failed (attempt %d/%d): %s", attempt, self.max_attempts, _describe(exc)
                )
                if attempt < self.max_attempts:
                    self._sleep(_backoff_seconds(attempt))
                continue

            text = getattr(response, "text", None)
            if not text or not text.strip():
                raise GeminiResponseError("Gemini returned an empty or blocked response.")
            return text

        raise GeminiTransientError(
            f"Gemini is unavailable after {self.max_attempts} attempts ({_describe(last_error)})."
        )