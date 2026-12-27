from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime

from sqlalchemy import func, or_, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Channel, Video, VideoLibrary
from app.services.automatic import music_among
from app.services.catalog import (
    mark_unavailable,
    upsert_channels,
    upsert_videos,
)
from app.services.youtube_api import YouTubeAPIClient
from app.services.youtube_titles import (
    VideoTitle,
    YouTubeTitles,
    is_music_channel,
)
from app.services.youtube_urls import extract_unique_video_ids


@dataclass(slots=True)
class VideoImportResult:
    """Every field holds YouTube video IDs, in the order they were submitted."""

    added_ids: list[str] = field(default_factory=list)
    already_saved_ids: list[str] = field(default_factory=list)
    unavailable_ids: list[str] = field(default_factory=list)
    channel_unresolved_ids: list[str] = field(default_factory=list)
    # Which of all these are music.
    music_ids: set[str] = field(default_factory=set)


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
    result.music_ids = music_among(videos.items)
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
    await _save(session, user_id, video_ids, video_pks, result)
    return result


async def import_titles(
    session: AsyncSession,
    titles: YouTubeTitles,
    user_id: int,
    urls_or_ids: Sequence[str],
) -> VideoImportResult:
    """Do the same without a key, with only what YouTube tells everyone.

    The rest is added once there's a key (workers/details_worker.py).
    """
    video_ids = extract_unique_video_ids(list(urls_or_ids))
    found = await titles.fetch(video_ids)
    result = VideoImportResult(
        unavailable_ids=[id for id in video_ids if id not in found],
        music_ids={
            id
            for id, video in found.items()
            if is_music_channel(video.channel_title)
        },
    )

    if not found:
        return result

    channel_pks = await _channels_by_ref(session, list(found.values()))
    now = datetime.now(UTC)
    # Never replaces what's known already, which is more than this.
    await session.execute(
        insert(Video).on_conflict_do_nothing(
            index_elements=["youtube_video_id"]
        ),
        [
            {
                "youtube_video_id": video.youtube_video_id,
                "channel_id": channel_pks[video.channel_ref.lower()],
                "title": video.title,
                "thumbnail_url": video.thumbnail_url,
                "title_only": True,
                "metadata_updated_at": now,
            }
            for video in sorted(
                found.values(), key=lambda one: one.youtube_video_id
            )
        ],
    )
    rows = await session.execute(
        select(Video.youtube_video_id, Video.id).where(
            Video.youtube_video_id.in_(found)
        )
    )
    video_pks = {row[0]: row[1] for row in rows}
    await _save(session, user_id, video_ids, video_pks, result)
    return result


async def _channels_by_ref(
    session: AsyncSession, videos: list[VideoTitle]
) -> dict[str, int]:
    """Find or add the channels, by ID or by @name in lower case."""
    refs = {video.channel_ref.lower(): video for video in videos}
    known = await session.execute(
        select(
            Channel.id,
            func.lower(Channel.youtube_channel_id),
            func.lower(Channel.custom_url),
        )
        .where(
            or_(
                func.lower(Channel.youtube_channel_id).in_(refs),
                func.lower(Channel.custom_url).in_(refs),
            )
        )
        # The real one last, so that it's the one used.
        .order_by(Channel.youtube_channel_id.startswith("@").desc())
    )
    keys: dict[str, int] = {}

    for key, *names in known:
        keys.update((name, key) for name in names if name in refs)

    new = [
        {
            "youtube_channel_id": video.channel_ref,
            "title": video.channel_title,
            "custom_url": (
                video.channel_ref if video.channel_ref[0] == "@" else None
            ),
        }
        for ref, video in sorted(refs.items())
        if ref not in keys
    ]

    if new:
        statement = insert(Channel)
        added = await session.execute(
            statement.on_conflict_do_update(
                index_elements=["youtube_channel_id"],
                set_={"title": statement.excluded.title},
            ).returning(func.lower(Channel.youtube_channel_id), Channel.id),
            new,
        )
        keys.update((row[0], row[1]) for row in added)

    return keys


async def _save(
    session: AsyncSession,
    user_id: int,
    video_ids: list[str],
    video_pks: dict[str, int],
    result: VideoImportResult,
) -> None:
    """Put videos in a user's library, and note which weren't there."""
    if not video_pks:
        return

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
