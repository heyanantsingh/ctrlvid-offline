from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Channel, VideoLibrary
from app.services.catalog import (
    mark_unavailable,
    upsert_channels,
    upsert_videos,
)
from app.services.youtube_api import YouTubeAPIClient
from app.services.youtube_urls import extract_unique_video_ids


@dataclass(slots=True)
class VideoImportResult:
    """Every field holds YouTube video IDs, in the order they were submitted."""

    added_ids: list[str] = field(default_factory=list)
    already_saved_ids: list[str] = field(default_factory=list)
    unavailable_ids: list[str] = field(default_factory=list)
    channel_unresolved_ids: list[str] = field(default_factory=list)


async def import_videos(
    session: AsyncSession,
    client: YouTubeAPIClient,
    user_id: int,
    urls_or_ids: Sequence[str],
) -> VideoImportResult:
    """Save individual videos to a user's video library.

    Does not subscribe the user to the videos' channels or start a channel
    import. The caller owns the transaction: nothing is committed here.

    Raises ValueError if any input is not a YouTube video URL or ID, and
    YouTubeAPIError if a request fails; both happen before any write.
    """
    video_ids = extract_unique_video_ids(list(urls_or_ids))
    result = VideoImportResult()

    if not video_ids:
        return result

    # All network calls come first, so no row locks are held during them.
    videos = await client.fetch_videos(video_ids)
    channels = await client.fetch_channels(
        [item["snippet"]["channelId"] for item in videos.items]
    )

    result.unavailable_ids = videos.missing_ids
    now = datetime.now(UTC)

    # Channels are locked before videos everywhere, to avoid deadlocks.
    channel_pks = await upsert_channels(session, channels.items)
    await mark_unavailable(session, videos.missing_ids, now)

    if channels.missing_ids:
        # YouTube omitted the channel, but we may know it from earlier.
        known = await session.execute(
            select(Channel.youtube_channel_id, Channel.id).where(
                Channel.youtube_channel_id.in_(channels.missing_ids)
            )
        )
        channel_pks.update((row[0], row[1]) for row in known)

    resolved = []

    for item in videos.items:
        channel_pk = channel_pks.get(item["snippet"]["channelId"])

        if channel_pk is None:
            result.channel_unresolved_ids.append(item["id"])
        else:
            resolved.append((item, channel_pk))

    video_pks = await upsert_videos(session, resolved, now)

    if not video_pks:
        return result

    library = VideoLibrary.__table__
    inserted = await session.execute(
        insert(library)
        .on_conflict_do_nothing(index_elements=["user_id", "video_id"])
        .returning(library.c.video_id),
        [{"user_id": user_id, "video_id": pk} for pk in video_pks.values()],
    )
    new_pks = set(inserted.scalars())

    for video_id in video_ids:
        if video_id in video_pks:
            is_new = video_pks[video_id] in new_pks
            target = result.added_ids if is_new else result.already_saved_ids
            target.append(video_id)

    return result
