"""Imports queued channels, one page of up to 50 videos at a time.

Each page's videos and the cursor to the next page are committed together,
so an import interrupted at any point resumes without gaps or duplicates.
"""

import asyncio
import logging
import time as clock
from collections.abc import Callable
from datetime import UTC, datetime, time, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import Channel, ImportJob
from app.services.catalog import mark_unavailable, upsert_videos
from app.services.import_jobs import (
    MAX_ATTEMPTS,
    add_log,
    claim_next_job,
    enqueue_due_channels,
    finish,
    lock_claimed_job,
    release,
    renew_lease,
)
from app.services.youtube_api import (
    UploadsPage,
    YouTubeAPIClient,
    YouTubeAPIError,
)


logger = logging.getLogger(__name__)

SessionFactory = Callable[[], AsyncSession]

POLL_SECONDS = 2
SCHEDULE_SECONDS = 60
ERROR_PAUSE_SECONDS = 15
MAX_BACKOFF_SECONDS = 60
# YouTube resets quotas at midnight here, daylight saving included.
QUOTA_TIMEZONE = ZoneInfo("America/Los_Angeles")


async def run_worker(sessions: SessionFactory) -> None:
    """Queue daily checks and process jobs until cancelled."""
    while True:
        key = settings.youtube_api_key

        if not key:
            await asyncio.sleep(POLL_SECONDS)
            continue

        next_schedule = 0.0

        async with YouTubeAPIClient(key) as client:
            # Until it's removed, or another one is added.
            while settings.youtube_api_key == key:
                try:
                    if clock.monotonic() >= next_schedule:
                        await schedule_checks(sessions)
                        next_schedule = clock.monotonic() + SCHEDULE_SECONDS

                    busy = await run_next_job(sessions, client)
                    delay = 0 if busy else POLL_SECONDS
                except Exception:
                    logger.exception("Channel worker error")
                    delay = ERROR_PAUSE_SECONDS

                await asyncio.sleep(delay)


async def schedule_checks(sessions: SessionFactory) -> None:
    async with sessions() as session:
        count = await enqueue_due_channels(session)
        await session.commit()

    if count:
        logger.info("Checking %s channels for new videos", count)


async def run_next_job(
    sessions: SessionFactory, client: YouTubeAPIClient
) -> bool:
    """Claim and run one job. Returns False if none was ready."""
    async with sessions() as session:
        job = await claim_next_job(session)
        await session.commit()

    if job is None:
        return False

    token = job.claim_token

    if token is None:  # Given up on while claiming.
        return True

    try:
        while await _import_page(sessions, client, job.id, token):
            pass
    except asyncio.CancelledError:
        # Shutting down: hand the job back now, not when the lease ends.
        await asyncio.shield(_hand_back(sessions, job.id, token))
        raise
    except Exception as error:
        await _record_failure(sessions, job.id, token, error)

    return True


async def _import_page(
    sessions: SessionFactory,
    client: YouTubeAPIClient,
    job_id: int,
    token: str,
) -> bool:
    """Import one page. Returns True if there is more to do."""
    async with sessions() as session:
        job = await session.get(ImportJob, job_id)

        if job is None or job.claim_token != token:
            return False

        channel = await session.get_one(Channel, job.channel_id)

    # Network calls happen with no transaction open.
    page = UploadsPage(video_ids=[])

    if channel.uploads_playlist_id:
        page = await client.fetch_uploads_page(
            channel.uploads_playlist_id, job.cursor
        )

    remaining = max(0, settings.videos_per_channel - job.processed)
    wanted = page.video_ids[:remaining]
    videos = await client.fetch_videos(wanted)

    async with sessions() as session:
        # Same lock order as adding a channel (channel, job, videos), so the
        # two can't deadlock.
        stored = await session.get_one(
            Channel, channel.id, with_for_update={"key_share": True}
        )
        locked = await lock_claimed_job(session, job_id, token)

        if locked is None:
            logger.info("Import job %s was taken over or cancelled", job_id)
            return False

        now = datetime.now(UTC)
        locked.processed += len(wanted)
        locked.quota_used += 2 if wanted else 1
        locked.cursor = page.next_page_token
        locked.attempt_count = 0
        locked.last_error = None

        # Everything published before the previous sync is already saved.
        caught_up = (
            channel.last_synced_at is not None
            and page.oldest_published_at is not None
            and page.oldest_published_at < channel.last_synced_at
        )
        done = (
            not page.next_page_token
            or caught_up
            or locked.processed >= settings.videos_per_channel
        )

        if done:
            finish(locked, "completed", now)
            add_log(
                session,
                locked,
                "info",
                "completed",
                f"Checked {locked.processed} videos.",
            )
            # The start time, so uploads made during the import aren't missed.
            stored.last_synced_at = locked.started_at
        else:
            renew_lease(locked, now)

        await mark_unavailable(session, videos.missing_ids, now)
        await upsert_videos(
            session, [(item, channel.id) for item in videos.items], now
        )
        await session.commit()

    return not done


async def _hand_back(
    sessions: SessionFactory, job_id: int, token: str
) -> None:
    async with sessions() as session:
        job = await lock_claimed_job(session, job_id, token)

        if job:
            release(job, "queued", None)
            await session.commit()


async def _record_failure(
    sessions: SessionFactory, job_id: int, token: str, error: Exception
) -> None:
    """Decide whether a job waits for quota, retries soon, or fails."""
    async with sessions() as session:
        job = await lock_claimed_job(session, job_id, token)

        if job is None:
            return

        now = datetime.now(UTC)

        if not isinstance(error, YouTubeAPIError):
            logger.error("Import job %s failed", job_id, exc_info=error)
            finish(job, "failed", now)
            job.last_error = "Something went wrong. Check the server log."
            add_log(session, job, "error", "failed", repr(error)[:2000])
            await session.commit()
            return

        job.last_error = error.user_message
        stale_cursor = error.reason == "invalidPageToken"

        if stale_cursor:
            # Page tokens can expire. Starting over is safe: saves are upserts.
            job.cursor = None
            job.processed = 0

        if error.quota_exhausted:
            release(job, "paused", next_quota_reset(now))
            event = "paused"
        elif (
            error.retryable or stale_cursor
        ) and job.attempt_count < MAX_ATTEMPTS:
            job.attempt_count += 1
            seconds = min(2**job.attempt_count, MAX_BACKOFF_SECONDS)
            release(job, "queued", now + timedelta(seconds=seconds))
            event = "retrying"
        else:
            finish(job, "failed", now)
            event = "failed"

        level = "error" if event == "failed" else "warning"
        add_log(session, job, level, event, f"{error.reason}: {error}"[:2000])
        await session.commit()


def next_quota_reset(now: datetime) -> datetime:
    """The next midnight Pacific Time, in UTC."""
    tomorrow = now.astimezone(QUOTA_TIMEZONE).date() + timedelta(days=1)
    return datetime.combine(tomorrow, time(), QUOTA_TIMEZONE).astimezone(UTC)
