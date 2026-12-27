"""Keeps what's known about videos and channels up to date.

YouTube wants its details to be at most 30 days old. This also completes
videos that were saved without a key, once there is one.
"""

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, exists, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import Channel, Video
from app.services.catalog import (
    mark_unavailable,
    upsert_channels,
    upsert_videos,
)
from app.services.youtube_api import (
    MAX_IDS_PER_REQUEST,
    YouTubeAPIClient,
    YouTubeAPIError,
)


logger = logging.getLogger(__name__)

SessionFactory = Callable[[], AsyncSession]

REFRESH_AFTER = timedelta(days=25)
POLL_SECONDS = 60
# After a problem, such as a used-up quota.
PAUSE_SECONDS = 60 * 60


async def run_details_worker(sessions: SessionFactory) -> None:
    """Refresh what's old until cancelled."""
    while True:
        delay = POLL_SECONDS

        if settings.youtube_api_key:
            try:
                async with YouTubeAPIClient() as client:
                    while await refresh_batch(sessions, client):
                        pass
            except YouTubeAPIError as error:
                logger.warning("Could not refresh details: %s", error)
                delay = PAUSE_SECONDS
            except Exception:
                logger.exception("Details worker error")
                delay = PAUSE_SECONDS

        await asyncio.sleep(delay)


async def refresh_batch(
    sessions: SessionFactory, client: YouTubeAPIClient
) -> bool:
    """Refresh up to 50 videos or channels. False if nothing was old."""
    old = datetime.now(UTC) - REFRESH_AFTER

    async with sessions() as session:
        video_ids = list(
            await session.scalars(
                select(Video.youtube_video_id)
                .where(
                    or_(
                        Video.title_only,
                        Video.metadata_updated_at.is_(None),
                        Video.metadata_updated_at < old,
                    )
                )
                .order_by(Video.title_only.desc(), Video.id)
                .limit(MAX_IDS_PER_REQUEST)
            )
        )
        channel_ids = list(
            await session.scalars(
                select(Channel.youtube_channel_id)
                .where(
                    Channel.updated_at < old,
                    # These have only an @name, and get replaced instead.
                    ~Channel.youtube_channel_id.startswith("@"),
                )
                .order_by(Channel.id)
                .limit(MAX_IDS_PER_REQUEST)
            )
        )

    if not (video_ids or channel_ids):
        return False

    # Network calls happen with no transaction open.
    videos = await client.fetch_videos(video_ids)
    wanted = {item["snippet"]["channelId"] for item in videos.items}
    channels = await client.fetch_channels(sorted(wanted | set(channel_ids)))
    now = datetime.now(UTC)

    async with sessions() as session:
        # Channels are locked before videos everywhere, to avoid deadlocks.
        keys = await upsert_channels(session, channels.items)

        if channels.missing_ids:
            # Gone, or hidden. Look again after as long as with the others.
            await session.execute(
                update(Channel)
                .where(Channel.youtube_channel_id.in_(channels.missing_ids))
                .values(updated_at=now)
                .execution_options(synchronize_session=False)
            )
            known = await session.execute(
                select(Channel.youtube_channel_id, Channel.id).where(
                    Channel.youtube_channel_id.in_(channels.missing_ids)
                )
            )
            keys.update((row[0], row[1]) for row in known)

        resolved = [
            (item, keys[item["snippet"]["channelId"]])
            for item in videos.items
            if item["snippet"]["channelId"] in keys
        ]
        await upsert_videos(session, resolved, now)
        done = {item["id"] for item, _ in resolved}
        await mark_unavailable(
            session, [id for id in video_ids if id not in done], now
        )
        await drop_unused_names(session)
        await session.commit()

    return True


async def drop_unused_names(session: AsyncSession) -> None:
    """Delete channels known only by @name that no video needs any more."""
    await session.execute(
        delete(Channel)
        .where(
            Channel.youtube_channel_id.startswith("@"),
            ~exists().where(Video.channel_id == Channel.id),
        )
        .execution_options(synchronize_session=False)
    )
