
import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Sequence

import httpx

from app.core.config import settings
from app.services.youtube_urls import ChannelRef


YOUTUBE_API_BASE_URL = "https://www.googleapis.com/youtube/v3"
VIDEO_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{11}$")
MAX_IDS_PER_REQUEST = 50
CHANNEL_PARTS = "snippet,contentDetails,statistics"
MAX_CHANNELS_FOUND = 10


class YouTubeAPIError(Exception):
    def __init__(
        self,
        message: str,
        *,
        reason: str | None = None,
        status_code: int | None = None,
        retryable: bool = False,
    ) -> None:
        super().__init__(message)
        self.reason = reason
        self.status_code = status_code
        self.retryable = retryable

    @property
    def quota_exhausted(self) -> bool:
        return self.reason == "quotaExceeded"

    @property
    def user_message(self) -> str:
        """An explanation that is safe to show, without YouTube's text."""
        if self.quota_exhausted:
            return (
                "Today's YouTube quota is used up. "
                "It resets at midnight Pacific Time."
            )
        if self.reason == "searchQuotaExceeded":
            return (
                "The YouTube key's 100 name searches for today are used up. "
                "Paste the channel's link or @name instead."
            )
        if self.reason == "missing_api_key":
            return "Add a YouTube key on the Settings page first."
        if self.reason == "bad_api_key":
            return (
                "YouTube didn't accept the key. "
                "Add it again on the Settings page."
            )
        if self.retryable:
            return "YouTube is not responding right now. Please try again."
        return "YouTube rejected the request. Check the server log."


@dataclass(slots=True)
class UploadsPage:
    video_ids: list[str]
    next_page_token: str | None = None
    # When the last (oldest) video on the page was published, if known.
    oldest_published_at: datetime | None = None


@dataclass(slots=True)
class YouTubeBatchResult:
    items: list[dict[str, Any]]
    missing_ids: list[str]


class YouTubeAPIClient:
    def __init__(
        self,
        api_key: str | None = None,
        http_client: httpx.AsyncClient | None = None,
        timeout: float = 20.0,
    ) -> None:
        self.api_key = api_key or settings.youtube_api_key

        if not self.api_key:
            raise YouTubeAPIError(
                "YouTube API key is not configured.",
                reason="missing_api_key",
            )

        self._owns_client = http_client is None
        self._http = http_client or httpx.AsyncClient(timeout=timeout)

    async def __aenter__(self) -> "YouTubeAPIClient":
        return self

    async def __aexit__(self, exc_type, exc_value, traceback) -> None:
        await self.aclose()

    async def aclose(self) -> None:
        if self._owns_client and not self._http.is_closed:
            await self._http.aclose()

    async def fetch_videos(
        self,
        video_ids: Sequence[str],
    ) -> YouTubeBatchResult:
        ids = self._validate_video_ids(video_ids)

        return await self._fetch_resources(
            resource="videos",
            resource_ids=ids,
            parts="snippet,contentDetails,statistics",
        )

    async def fetch_channels(
        self,
        channel_ids: Sequence[str],
    ) -> YouTubeBatchResult:
        ids = self._validate_resource_ids(channel_ids, "channel")

        return await self._fetch_resources(
            resource="channels",
            resource_ids=ids,
            parts=CHANNEL_PARTS,
        )

    async def find_channel(
        self,
        ref: ChannelRef,
    ) -> dict[str, Any] | None:
        """Look up one channel for 1 quota unit; None if it doesn't exist."""
        data = await self._get(
            "channels",
            {"part": CHANNEL_PARTS, ref.lookup: ref.value},
        )
        items = data.get("items") or []
        return items[0] if items else None

    async def search_channels(self, words: str) -> list[dict[str, Any]]:
        """Find channels by name, the best matches first.

        A free key can do this 100 times a day. Looking one up by its link or
        @name doesn't count toward that.
        """
        try:
            data = await self._get(
                "search",
                {
                    "part": "id",
                    "type": "channel",
                    "q": words,
                    "maxResults": MAX_CHANNELS_FOUND,
                },
            )
        except YouTubeAPIError as error:
            if error.quota_exhausted:
                raise YouTubeAPIError(
                    str(error),
                    reason="searchQuotaExceeded",
                    status_code=error.status_code,
                ) from error
            raise

        ids = [item["id"]["channelId"] for item in data.get("items") or []]
        return (await self.fetch_channels(ids)).items

    async def fetch_uploads_page(
        self,
        playlist_id: str,
        page_token: str | None = None,
    ) -> UploadsPage:
        """Fetch up to 50 of a channel's uploads, newest first."""
        params = {
            "part": "contentDetails",
            "playlistId": playlist_id,
            "maxResults": MAX_IDS_PER_REQUEST,
        }

        if page_token:
            params["pageToken"] = page_token

        try:
            data = await self._get("playlistItems", params)
        except YouTubeAPIError as error:
            # Channels that never uploaded have no uploads playlist.
            if error.reason == "playlistNotFound":
                return UploadsPage(video_ids=[])
            raise

        details = [
            item["contentDetails"] for item in data.get("items") or []
        ]
        published = [
            item["videoPublishedAt"]
            for item in details
            if item.get("videoPublishedAt")
        ]

        return UploadsPage(
            video_ids=[item["videoId"] for item in details],
            next_page_token=data.get("nextPageToken"),
            oldest_published_at=(
                datetime.fromisoformat(published[-1]) if published else None
            ),
        )

    async def _fetch_resources(
        self,
        resource: str,
        resource_ids: list[str],
        parts: str,
    ) -> YouTubeBatchResult:
        if not resource_ids:
            return YouTubeBatchResult(items=[], missing_ids=[])

        all_items: dict[str, dict[str, Any]] = {}

        for start in range(0, len(resource_ids), MAX_IDS_PER_REQUEST):
            batch = resource_ids[start : start + MAX_IDS_PER_REQUEST]

            params: dict[str, Any] = {"part": parts, "id": ",".join(batch)}

            # videos.list does not support maxResults together with id.
            if resource == "channels":
                params["maxResults"] = MAX_IDS_PER_REQUEST

            data = await self._get(resource, params)

            # YouTube omits "items" entirely when nothing matches.
            items = data.get("items", [])

            if not isinstance(items, list):
                raise YouTubeAPIError(
                    "YouTube returned an unexpected response.",
                    reason="invalid_response",
                )

            for item in items:
                if isinstance(item, dict) and isinstance(item.get("id"), str):
                    all_items[item["id"]] = item

        ordered_items = [
            all_items[resource_id]
            for resource_id in resource_ids
            if resource_id in all_items
        ]

        missing_ids = [
            resource_id
            for resource_id in resource_ids
            if resource_id not in all_items
        ]

        return YouTubeBatchResult(
            items=ordered_items,
            missing_ids=missing_ids,
        )

    async def _get(
        self,
        endpoint: str,
        params: dict[str, Any],
    ) -> dict[str, Any]:
        try:
            response = await self._http.get(
                f"{YOUTUBE_API_BASE_URL}/{endpoint}",
                params=params,
                # A header keeps the key out of logged URLs.
                headers={"X-Goog-Api-Key": self.api_key},
            )
        except httpx.TimeoutException as exc:
            raise YouTubeAPIError(
                "The YouTube API request timed out.",
                reason="timeout",
                retryable=True,
            ) from exc
        except httpx.RequestError as exc:
            raise YouTubeAPIError(
                "Could not connect to the YouTube API.",
                reason="network_error",
                retryable=True,
            ) from exc

        temporary = response.status_code == 429 or response.status_code >= 500

        try:
            data = response.json()
        except ValueError as exc:
            raise YouTubeAPIError(
                "YouTube returned an invalid JSON response.",
                reason="invalid_response",
                status_code=response.status_code,
                # Outages are often answered with an HTML page.
                retryable=temporary,
            ) from exc

        if not isinstance(data, dict):
            raise YouTubeAPIError(
                "YouTube returned an unexpected response.",
                reason="invalid_response",
                status_code=response.status_code,
                retryable=temporary,
            )

        if not response.is_success:
            error_data = data.get("error", {})
            errors = error_data.get("errors", []) if isinstance(error_data, dict) else []

            reason = None
            if errors and isinstance(errors[0], dict):
                reason = errors[0].get("reason")

            status_code = response.status_code

            retryable_reasons = {
                "rateLimitExceeded",
                "userRateLimitExceeded",
                "backendError",
                "internalError",
            }

            retryable = temporary or reason in retryable_reasons

            message = (
                error_data.get("message", "YouTube API request failed.")
                if isinstance(error_data, dict)
                else "YouTube API request failed."
            )

            # YouTube only calls this a bad request.
            if status_code == 400 and "API key" in message:
                reason = "bad_api_key"

            raise YouTubeAPIError(
                message,
                reason=reason,
                status_code=status_code,
                retryable=retryable,
            )

        return data

    @staticmethod
    def _validate_video_ids(video_ids: Sequence[str]) -> list[str]:
        ids = YouTubeAPIClient._validate_resource_ids(
            video_ids,
            "video",
        )

        for video_id in ids:
            if not VIDEO_ID_PATTERN.fullmatch(video_id):
                raise ValueError(f"Invalid YouTube video ID: {video_id}")

        return ids

    @staticmethod
    def _validate_resource_ids(
        resource_ids: Sequence[str],
        resource_name: str,
    ) -> list[str]:
        if isinstance(resource_ids, (str, bytes)):
            raise ValueError(
                f"{resource_name.capitalize()} IDs must be provided as a sequence."
            )

        unique_ids = []
        seen = set()

        for resource_id in resource_ids:
            if not isinstance(resource_id, str) or not resource_id.strip():
                raise ValueError(
                    f"Every {resource_name} ID must be a non-empty string."
                )

            resource_id = resource_id.strip()

            if any(char.isspace() for char in resource_id):
                raise ValueError(
                    f"Invalid {resource_name} ID."
                )

            if resource_id not in seen:
                seen.add(resource_id)
                unique_ids.append(resource_id)

        return unique_ids
