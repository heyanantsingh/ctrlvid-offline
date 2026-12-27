"""Talks to the online AI service that writes answers.

Works with any service that offers OpenAI's chat completions format: Groq,
Gemini, OpenAI, or Ollama on this computer. Which one is a setting. If that one
has reached its limit, Gemini takes over if there's a key for it.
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
    """The services there's a key for, the preferred one first."""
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
    if settings.gemini_api_key:
        services.append(
            Service(
                GEMINI_URL,
                settings.gemini_api_key,
                settings.gemini_model,
                "low",
            )
        )
    return services


class AIClient:
    def __init__(
        self,
        services: list[Service] | None = None,
        http_client: httpx.AsyncClient | None = None,
        timeout: float = 50.0,
    ) -> None:
        self._services = services or configured_services()

        if not self._services:
            raise AIError("No AI key is configured.", reason="missing_api_key")

        self._owns_client = http_client is None
        # Someone is waiting, so the time is for all services together.
        self._http = http_client or httpx.AsyncClient(
            timeout=timeout / len(self._services)
        )

    async def __aenter__(self) -> "AIClient":
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        if self._owns_client:
            await self._http.aclose()

    async def write(
        self, instructions: str, message: str, *, max_tokens: int
    ) -> str:
        """Ask the first service, or the next if it has no room for us."""
        first_error = None

        for service in self._services:
            try:
                return await self._write(
                    service, instructions, message, max_tokens
                )
            except AIError as error:
                first_error = first_error or error

                if error.reason not in {"limit", "unavailable"}:
                    break
                logger.warning("%s (%s): %s", service.name, error.reason, error)

        assert first_error
        raise first_error

    async def _write(
        self, service: Service, instructions: str, message: str, max_tokens: int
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
