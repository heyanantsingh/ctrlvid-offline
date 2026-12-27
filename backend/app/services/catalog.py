"""Writes YouTube metadata to the shared channel and video tables."""

import re
from datetime import datetime
from typing import Any

from sqlalchemy import ColumnElement, delete, exists, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    Channel,
    Collection,
    CollectionVideo,
    Transcript,
    Video,
    VideoEmbedding,
    VideoLibrary,
)

from app.services.transcript_jobs import job_column


DURATION_PATTERN = re.compile(
    r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+)S)?)?"
)
THUMBNAIL_SIZES = ("maxres", "standard", "high", "medium", "default")


def video_columns(user_id: int) -> tuple[ColumnElement[Any], ...]:
    """What CatalogVideo needs from a Video joined to its Channel."""
    saved = (
        exists()
        .where(
            VideoLibrary.video_id == Video.id, VideoLibrary.user_id == user_id
        )
        # Only the video comes from the query around this one, even if that
        # query uses video_library too.
        .correlate(Video)
    )
    collection_ids = func.array(
        select(CollectionVideo.collection_id)
        .join(Collection, Collection.id == CollectionVideo.collection_id)
        .where(
            CollectionVideo.video_id == Video.id, Collection.user_id == user_id
        )
        .correlate(Video)
        .scalar_subquery()
    )
    has_transcript = (
        exists()
        .where(Transcript.video_id == Video.id, Transcript.user_id == user_id)
        .correlate(Video)
    )
    return (
        Video.id,
        Video.youtube_video_id,
        Video.title,
        Video.description,
        Video.thumbnail_url,
        Video.published_at,
        Video.duration_seconds,
        Video.view_count,
        Video.availability_status,
        Video.title_only,
        Channel.title.label("channel_title"),
        Channel.youtube_channel_id,
        saved.label("saved"),
        collection_ids.label("collection_ids"),
        has_transcript.label("has_transcript"),
        job_column(user_id).label("transcript_job"),
    )


async def upsert_channels(
    session: AsyncSession,
    items: list[dict[str, Any]],
) -> dict[str, int]:
    """Save channels.list items; return YouTube ID to primary key."""
    rows = [_channel_row(item) for item in items]
    return await _upsert(session, Channel, "youtube_channel_id", rows)


async def upsert_videos(
    session: AsyncSession,
    items: list[tuple[dict[str, Any], int]],
    fetched_at: datetime,
) -> dict[str, int]:
    """Save (videos.list item, channel key) pairs; return ID to key."""
    rows = [_video_row(item, pk, fetched_at) for item, pk in items]
    await _drop_outdated_embeddings(session, rows)
    return await _upsert(session, Video, "youtube_video_id", rows)


async def _drop_outdated_embeddings(
    session: AsyncSession, rows: list[dict[str, Any]]
) -> None:
    """Forget the vectors of videos whose text is about to change.

    The embedding worker then makes new ones.
    """
    new = {
        row["youtube_video_id"]: (row["title"], row["description"])
        for row in rows
    }
    # Locked in the same order as the upsert that follows.
    stored = await session.execute(
        select(
            Video.id, Video.youtube_video_id, Video.title, Video.description
        )
        .where(Video.youtube_video_id.in_(new))
        .order_by(Video.youtube_video_id)
        .with_for_update(key_share=True)
    )
    changed = [
        id for id, key, title, text in stored if new[key] != (title, text)
    ]

    if changed:
        await session.execute(
            delete(VideoEmbedding)
            .where(VideoEmbedding.video_id.in_(changed))
            .execution_options(synchronize_session=False)
        )


async def mark_unavailable(
    session: AsyncSession,
    video_ids: list[str],
    checked_at: datetime,
) -> None:
    """Flag videos YouTube no longer returns, if we have them."""
    if video_ids:
        await session.execute(
            update(Video)
            .where(Video.youtube_video_id.in_(video_ids))
            .values(
                availability_status="unavailable",
                title_only=False,
                metadata_updated_at=checked_at,
            )
            .execution_options(synchronize_session=False)
        )


async def _upsert(
    session: AsyncSession,
    model: type[Channel] | type[Video],
    key: str,
    rows: list[dict[str, Any]],
) -> dict[str, int]:
    """Insert or refresh rows; return a map of YouTube ID to primary key."""
    if not rows:
        return {}

    table = model.__table__
    statement = insert(table)
    changes = {
        name: statement.excluded[name] for name in rows[0] if name != key
    }
    statement = statement.on_conflict_do_update(
        index_elements=[key],
        set_={**changes, "updated_at": func.now()},
    ).returning(table.c[key], table.c.id)

    # A stable lock order prevents deadlocks between overlapping imports.
    returned = await session.execute(
        statement, sorted(rows, key=lambda row: row[key])
    )
    return {row[0]: row[1] for row in returned}


def _channel_row(item: dict[str, Any]) -> dict[str, Any]:
    snippet = item["snippet"]
    playlists = item.get("contentDetails", {}).get("relatedPlaylists", {})

    return {
        "youtube_channel_id": item["id"],
        "title": snippet["title"],
        "description": snippet.get("description"),
        "custom_url": snippet.get("customUrl"),
        "thumbnail_url": best_thumbnail(snippet),
        "uploads_playlist_id": playlists.get("uploads"),
        "published_at": parse_timestamp(snippet.get("publishedAt")),
    }


def _video_row(
    item: dict[str, Any],
    channel_pk: int,
    fetched_at: datetime,
) -> dict[str, Any]:
    snippet = item["snippet"]
    statistics = item.get("statistics", {})

    return {
        "youtube_video_id": item["id"],
        "channel_id": channel_pk,
        "title": snippet["title"],
        "description": snippet.get("description"),
        "thumbnail_url": best_thumbnail(snippet),
        "published_at": parse_timestamp(snippet.get("publishedAt")),
        "duration_seconds": parse_duration(
            item.get("contentDetails", {}).get("duration")
        ),
        "view_count": parse_count(statistics.get("viewCount")),
        "like_count": parse_count(statistics.get("likeCount")),
        "comment_count": parse_count(statistics.get("commentCount")),
        "availability_status": "available",
        "title_only": False,
        "metadata_updated_at": fetched_at,
    }


def parse_timestamp(value: str | None) -> datetime | None:
    return datetime.fromisoformat(value) if value else None


def parse_duration(value: str | None) -> int | None:
    """Convert an ISO 8601 duration to seconds.

    Live and upcoming streams report "P0D", which means "not known yet".
    """
    match = DURATION_PATTERN.fullmatch(value or "")

    if not match:
        return None

    days, hours, minutes, seconds = (int(part or 0) for part in match.groups())
    return ((days * 24 + hours) * 60 + minutes) * 60 + seconds or None


def parse_count(value: str | None) -> int | None:
    # YouTube sends counts as strings and omits the ones an owner has hidden.
    return int(value) if value is not None else None


def best_thumbnail(snippet: dict[str, Any]) -> str | None:
    thumbnails = snippet.get("thumbnails", {})

    for size in THUMBNAIL_SIZES:
        if size in thumbnails:
            return thumbnails[size].get("url")

    return None
