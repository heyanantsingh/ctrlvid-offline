"""Talks to the online AI service that writes answers.

Works with any service that offers OpenAI's chat completions format: Groq,
Gemini, OpenAI, or Ollama on this computer. Which one is a setting. If that one
has reached its limit, Gemini takes over if there's a key for it.

Gemini can take in hours of transcripts at once, and Groq's free plan can't. So
with a key for Gemini, that reads the long texts, and Groq only steps in.
"""

import logging
import re
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlsplit

import httpx

from app.core.config import settings


logger = logging.getLogger(__name__)

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/openai"
# Someone is waiting, and there may be another service to ask.
TIMEOUT = 25.0
# Long texts take longer to go through.
READ_TIMEOUT = 60.0
SERVICE_NAMES = {
    "api.groq.com": "Groq",
    "generativelanguage.googleapis.com": "Google Gemini",
}

# Some models write down their thoughts before the answer.
THOUGHTS = re.compile(r"<think>.*?(?:</think>|\Z)", re.DOTALL)


class AIError(Exception):
    def __init__(
        self,
        message: str,
        *,
        reason: str,
        retry_after: float | None = None,
        service: str = "The AI service",
    ) -> None:
        super().__init__(message)
        self.reason = reason
        self.retry_after = retry_after
        self.service = service

    @property
    def user_message(self) -> str:
        """An explanation that is safe to show, without the service's text."""
        if self.reason == "missing_api_key":
            return "Add a key for an AI service on the Settings page first."
        if self.reason == "bad_api_key":
            return (
                f"{self.service} didn't accept its key. "
                "Add it again on the Settings page."
            )
        if self.reason == "limit":
            return "The AI service's limit is used up. " + self._when()
        if self.reason == "unavailable":
            return "The AI service is not responding. Please try again."
        return "The AI service rejected the request. Check the server log."

    def _when(self) -> str:
        if self.retry_after is None:
            return "Try again later."

        minutes = round(self.retry_after / 60)

        if minutes < 1:
            return "Try again in a minute."
        if minutes < 60:
            return f"Try again in about {minutes + 1} minutes."
        return f"Try again in about {round(minutes / 60) + 1} hours."


@dataclass(frozen=True, slots=True)
class Service:
    base_url: str
    api_key: str
    model: str
    # Empty for models without the option.
    reasoning_effort: str

    @property
    def name(self) -> str:
        return service_name(self.base_url)


def service_name(base_url: str) -> str:
    host = urlsplit(base_url).hostname or ""
    return SERVICE_NAMES.get(host, host)


def configured_services() -> list[Service]:
    """The services for short texts, the preferred one first."""
    services = []

    if settings.ai_api_key:
        services.append(
            Service(
                settings.ai_base_url.rstrip("/"),
                settings.ai_api_key,
                settings.ai_model,
                settings.ai_reasoning_effort,
            )
        )
    return services + _gemini()


def reading_services() -> list[Service]:
    """The services for very long texts, if any.

    None if another service than Groq was chosen: whoever does that, maybe to
    keep things on this computer, doesn't expect Google to get everything.
    """
    chosen = service_name(settings.ai_base_url)

    if settings.ai_api_key and chosen != SERVICE_NAMES["api.groq.com"]:
        return []
    return _gemini()


def _gemini() -> list[Service]:
    if not settings.gemini_api_key:
        return []
    return [
        Service(GEMINI_URL, settings.gemini_api_key, model, "low")
        for model in (settings.gemini_model, settings.gemini_backup_model)
        if model
    ]


class AIClient:
    def __init__(
        self,
        services: list[Service] | None = None,
        http_client: httpx.AsyncClient | None = None,
        readers: list[Service] | None = None,
    ) -> None:
        self._services = services or configured_services()
        self._readers = readers or ([] if services else reading_services())

        if not self._services:
            raise AIError("No AI key is configured.", reason="missing_api_key")

        self._owns_client = http_client is None
        self._http = http_client or httpx.AsyncClient()

    async def __aenter__(self) -> "AIClient":
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        if self._owns_client:
            await self._http.aclose()

    @property
    def can_read(self) -> bool:
        return bool(self._readers)

    @property
    def has_other(self) -> bool:
        """Whether another service can step in when the reader is down."""
        readers = {service.base_url for service in self._readers}
        return any(one.base_url not in readers for one in self._services)

    async def write(
        self, instructions: str, message: str, *, max_tokens: int
    ) -> str:
        """For short texts, which every service has room for."""
        return await self._ask_first(
            self._services, TIMEOUT, instructions, message, max_tokens
        )

    async def read(
        self, instructions: str, message: str, *, max_tokens: int
    ) -> str:
        """For very long texts. Only if `can_read`."""
        return await self._ask_first(
            self._readers, READ_TIMEOUT, instructions, message, max_tokens
        )

    async def _ask_first(
        self,
        services: list[Service],
        timeout: float,
        instructions: str,
        message: str,
        max_tokens: int,
    ) -> str:
        """Ask the first service, or the next if it has no room for us."""
        first_error = None

        for service in services:
            try:
                return await self._write(
                    service, timeout, instructions, message, max_tokens
                )
            except AIError as error:
                first_error = first_error or error

                if error.reason not in {"limit", "unavailable"}:
                    break
                logger.warning("%s (%s): %s", service.name, error.reason, error)

        assert first_error
        raise first_error

    async def _write(
        self,
        service: Service,
        timeout: float,
        instructions: str,
        message: str,
        max_tokens: int,
    ) -> str:
        body: dict[str, Any] = {
            "model": service.model,
            "messages": [
                {"role": "system", "content": instructions},
                {"role": "user", "content": message},
            ],
            # Stay close to the sources rather than being inventive.
            "temperature": 0.2,
            "max_completion_tokens": max_tokens,
        }

        # Not every model has this, so it can be turned off.
        if service.reasoning_effort:
            body["reasoning_effort"] = service.reasoning_effort

        try:
            response = await self._http.post(
                f"{service.base_url}/chat/completions",
                headers={"Authorization": f"Bearer {service.api_key}"},
                json=body,
                timeout=timeout,
            )
        except httpx.HTTPError as error:
            raise AIError(
                f"Could not reach the AI service: {type(error).__name__}",
                reason="unavailable",
            ) from error

        if not response.is_success:
            raise _refusal(response, service)

        try:
            text = response.json()["choices"][0]["message"]["content"]
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise AIError(
                "The AI service sent something unreadable.",
                reason="unavailable",
            ) from error

        return THOUGHTS.sub("", text or "").strip()


def _refusal(response: httpx.Response, service: Service) -> AIError:
    status = response.status_code
    message = f"HTTP {status}: {response.text[:500]}"

    # Google sends 400 for a wrong key.
    if status in {401, 403} or (status == 400 and "API key" in response.text):
        return AIError(
            message, reason="bad_api_key", service=service.name
        )
    if status == 429:
        return AIError(
            message,
            reason="limit",
            retry_after=_seconds(response.headers.get("retry-after")),
        )
    if status >= 500:
        return AIError(message, reason="unavailable")
    return AIError(message, reason="rejected")


def _seconds(value: str | None) -> float | None:
    try:
        return max(0.0, float(value or ""))
    except ValueError:
        return None
