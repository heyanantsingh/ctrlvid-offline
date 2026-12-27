import re
from dataclasses import dataclass
from typing import Literal
from urllib.parse import parse_qs, unquote, urlparse


VIDEO_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")
CHANNEL_ID_PATTERN = re.compile(r"UC[A-Za-z0-9_-]{22}")
# Handles may use non-Latin letters, so only rule out separators.
CHANNEL_NAME_PATTERN = re.compile(r"[^\s/?#&@,]{1,100}")

YOUTUBE_HOSTS = {
    "youtube.com",
    "www.youtube.com",
    "m.youtube.com",
    "music.youtube.com",
}

SHORT_HOSTS = {
    "youtu.be",
    "www.youtu.be",
}


def extract_video_id(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("Video URL or ID must be a string.")

    value = value.strip()

    if not value:
        raise ValueError("Video URL or ID cannot be empty.")

    if VIDEO_ID_PATTERN.fullmatch(value):
        return value

    if any(char.isspace() for char in value):
        raise ValueError("Invalid YouTube URL.")

    parsed = urlparse(value if "://" in value else f"https://{value}")

    if parsed.scheme not in {"http", "https"}:
        raise ValueError("Only HTTP and HTTPS URLs are supported.")

    host = (parsed.hostname or "").lower()

    if host in SHORT_HOSTS:
        video_id = parsed.path.strip("/").split("/")[0]

    elif host in YOUTUBE_HOSTS:
        if parsed.path == "/watch":
            video_id = parse_qs(parsed.query).get("v", [""])[0]

        elif parsed.path.startswith(("/shorts/", "/embed/", "/live/")):
            video_id = parsed.path.split("/")[2]

        else:
            raise ValueError("Unsupported YouTube URL format.")

    else:
        raise ValueError("URL is not from a supported YouTube domain.")

    if not VIDEO_ID_PATTERN.fullmatch(video_id):
        raise ValueError("Invalid YouTube video ID.")

    return video_id


def extract_unique_video_ids(values: list[str]) -> list[str]:
    unique_ids = []
    seen = set()

    for value in values:
        video_id = extract_video_id(value)

        if video_id not in seen:
            seen.add(video_id)
            unique_ids.append(video_id)

    return unique_ids


def split_valid_video_ids(values: list[str]) -> tuple[list[str], list[str]]:
    """Return the unique video IDs, and the inputs that are not videos."""
    valid = []
    invalid = []

    for value in values:
        try:
            valid.append(extract_video_id(value))
        except ValueError:
            invalid.append(value)

    return list(dict.fromkeys(valid)), invalid


@dataclass(frozen=True, slots=True)
class ChannelRef:
    """A channel, and the channels.list parameter that looks it up."""

    lookup: Literal["id", "forHandle", "forUsername"]
    value: str


def parse_channel_ref(value: str) -> ChannelRef:
    """Read a channel link, @handle or UC... ID.

    Old /c/name links have no lookup of their own, so they are tried as
    handles, which is what YouTube turned most of them into.
    """
    value = value.strip()

    if CHANNEL_ID_PATTERN.fullmatch(value):
        return ChannelRef("id", value)

    if value.startswith("@"):
        return _named_channel("forHandle", value[1:])

    parsed = urlparse(value if "://" in value else f"https://{value}")

    if (
        parsed.scheme not in {"http", "https"}
        or (parsed.hostname or "").lower() not in YOUTUBE_HOSTS
    ):
        raise ValueError("Not a YouTube channel link.")

    parts = [unquote(part) for part in parsed.path.split("/") if part]

    if parts and parts[0].startswith("@"):
        return _named_channel("forHandle", parts[0][1:])

    if len(parts) >= 2:
        kind, name = parts[:2]

        if kind == "channel" and CHANNEL_ID_PATTERN.fullmatch(name):
            return ChannelRef("id", name)
        if kind == "user":
            return _named_channel("forUsername", name)
        if kind == "c":
            return _named_channel("forHandle", name)

    raise ValueError("Not a YouTube channel link.")


def _named_channel(
    lookup: Literal["forHandle", "forUsername"],
    name: str,
) -> ChannelRef:
    if not CHANNEL_NAME_PATTERN.fullmatch(name):
        raise ValueError("Not a YouTube channel link.")

    return ChannelRef(lookup, name)
