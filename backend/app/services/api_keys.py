"""API keys people add on the Settings page.

They're kept in a file only this app can read, not in the database, so copies
of the database never contain them. They go before keys in .env.
"""

import json
import os
from typing import Literal

import httpx

from app.core import config
from app.core.config import Settings, settings
from app.services.ai_client import service_name
from app.services.youtube_api import YouTubeAPIClient, YouTubeAPIError


KeyName = Literal["youtube", "gemini", "ai"]

FIELDS: dict[KeyName, str] = {
    "youtube": "youtube_api_key",
    "gemini": "gemini_api_key",
    "ai": "ai_api_key",
}
GEMINI_MODELS = "https://generativelanguage.googleapis.com/v1beta/models"
# Any public video. Looking it up costs 1 of the day's 10,000 units.
KNOWN_VIDEO = "jNQXAC9IVRw"

NOT_ACCEPTED = "{} didn't accept this key. Copy the whole key and try again."
NO_REPLY = "Couldn't reach {} to check the key. Try again in a minute."


class KeyProblem(Exception):
    """Why a key can't be used, in words that are safe to show."""


def is_set(name: KeyName) -> bool:
    return bool(getattr(settings, FIELDS[name]))


def is_saved(name: KeyName) -> bool:
    """Whether the key was added on the page, rather than in .env."""
    return bool(_read().get(FIELDS[name]))


def save_key(name: KeyName, key: str) -> None:
    _write({**_read(), FIELDS[name]: key})


def remove_key(name: KeyName) -> None:
    """Forget a saved key. One in .env, if any, is used again."""
    keys = _read()
    keys.pop(FIELDS[name], None)
    _write(keys)


def _read() -> dict[str, str]:
    try:
        return json.loads(config.KEYS_FILE.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return {}


def _write(keys: dict[str, str]) -> None:
    path = config.KEYS_FILE
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    partial = path.with_name(path.name + ".partial")
    # Nobody else on this computer may read it, not even for a moment.
    partial.unlink(missing_ok=True)
    handle = os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)

    with os.fdopen(handle, "w", encoding="utf-8") as file:
        json.dump(keys, file, indent=2)

    partial.replace(path)

    # Everything reads the shared settings, so this takes effect right away.
    fresh = Settings()
    for field in FIELDS.values():
        setattr(settings, field, getattr(fresh, field))


async def check_key(
    name: KeyName, key: str, http: httpx.AsyncClient
) -> None:
    """Try a key out, for free. Raises KeyProblem if it can't be used."""
    if name == "youtube":
        await _check_youtube(key, http)
    elif name == "gemini":
        await _check_models(
            http, "Google", GEMINI_MODELS, {"x-goog-api-key": key}
        )
    else:
        await _check_models(
            http,
            service_name(settings.ai_base_url) or "The AI service",
            settings.ai_base_url.rstrip("/") + "/models",
            {"Authorization": f"Bearer {key}"},
        )


async def _check_youtube(key: str, http: httpx.AsyncClient) -> None:
    try:
        await YouTubeAPIClient(key, http).fetch_videos([KNOWN_VIDEO])
    except YouTubeAPIError as error:
        if error.quota_exhausted:
            return  # The key works, just not until tomorrow.
        if error.retryable:
            raise KeyProblem(NO_REPLY.format("YouTube")) from error
        if error.reason == "accessNotConfigured":
            raise KeyProblem(
                "The key is right, but YouTube isn't turned on for it yet. "
                "Do step 2, wait a minute, and try again."
            ) from error
        if error.status_code == 403:
            raise KeyProblem(
                "This key isn't allowed to use YouTube. In Google Cloud, let "
                "it use the YouTube Data API v3, or create a new key."
            ) from error
        raise KeyProblem(NOT_ACCEPTED.format("YouTube")) from error


async def _check_models(
    http: httpx.AsyncClient, service: str, url: str, headers: dict[str, str]
) -> None:
    """Ask which models there are, which every service answers for free."""
    try:
        response = await http.get(url, headers=headers)
    except httpx.HTTPError as error:
        raise KeyProblem(NO_REPLY.format(service)) from error

    if response.status_code in {400, 401, 403}:
        raise KeyProblem(NOT_ACCEPTED.format(service))
    if response.status_code >= 500:
        raise KeyProblem(NO_REPLY.format(service))
    # Anything else isn't about the key: a limit, or no such list.
