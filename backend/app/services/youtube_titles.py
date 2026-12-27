"""Looks videos up without a key.

YouTube tells any website a video's title, channel and picture, so that it can
be shown there. Everything else takes a key, and is added once there is one.
"""

import asyncio
import re
from collections.abc import Sequence
from dataclasses import dataclass
from urllib.parse import unquote, urlsplit

import httpx

from app.services.youtube_api import YouTubeAPIError
from app.services.youtube_urls import CHANNEL_ID_PATTERN


URL = "https://www.youtube.com/oembed"
AT_ONCE = 6
# What YouTube names the channels of record labels and artists.
_MUSIC = re.compile(r"VEVO$| - Topic$")


@dataclass(frozen=True, slots=True)
class VideoTitle:
    youtube_video_id: str
    title: str
    channel_title: str
    # The channel's ID, or its @name if that's all there is.
    channel_ref: str
    thumbnail_url: str | None


def _channel_ref(path: str) -> str:
    name = unquote(path).rstrip("/").rsplit("/", 1)[-1]

    if CHANNEL_ID_PATTERN.fullmatch(name) or name.startswith("@"):
        return name[:64]
    return f"@{name}"[:64]


def is_music_channel(title: str) -> bool:
    return bool(_MUSIC.search(title))


class YouTubeTitles:
    def __init__(self, http_client: httpx.AsyncClient) -> None:
        self._http = http_client

    async def fetch(self, video_ids: Sequence[str]) -> dict[str, VideoTitle]:
        """Private, deleted, and videos other sites can't show are missing."""
        turns = asyncio.Semaphore(AT_ONCE)

        async def one(video_id: str) -> VideoTitle | None:
            async with turns:
                return await self._fetch_one(video_id)

        found = await asyncio.gather(*(one(id) for id in video_ids))
        return {video.youtube_video_id: video for video in found if video}

    async def _fetch_one(self, video_id: str) -> VideoTitle | None:
        try:
            response = await self._http.get(
                URL,
                params={
                    "format": "json",
                    "url": f"https://www.youtube.com/watch?v={video_id}",
                },
            )
            if response.status_code in {400, 401, 403, 404}:
                return None

            response.raise_for_status()
            body = response.json()
            channel_url = urlsplit(str(body["author_url"]))
            return VideoTitle(
                youtube_video_id=video_id,
                title=str(body["title"])[:500],
                channel_title=str(body["author_name"])[:255],
                # "/@name" or "/channel/UC..."
                channel_ref=_channel_ref(channel_url.path),
                thumbnail_url=body.get("thumbnail_url"),
            )
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as error:
            raise YouTubeAPIError(
                "Could not look up a title.",
                reason="network_error",
                retryable=True,
            ) from error
