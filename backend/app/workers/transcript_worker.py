"""Gets transcripts for the videos waiting for one, part by part."""

import asyncio
import logging
from collections.abc import Callable
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import User, Video
from app.services.transcriber import Part, Transcriber, TranscriberError
from app.services.transcript_jobs import (
    claim_next,
    lock_claimed,
    pause_all,
    release,
)
from app.services.transcripts import group_lines, save_transcript
from app.workers.channel_worker import next_quota_reset


logger = logging.getLogger(__name__)

SessionFactory = Callable[[], AsyncSession]

# In trials, one in four parts of ten minutes had speech missing deep into long
# videos, and none of five.
PART_SECONDS = 300
# A shorter rest than this is done along with the part before it.
MIN_PART_SECONDS = 60
MAX_ATTEMPTS = 8
# After this many, a transcript that may lack something is better than none.
CAREFUL_ATTEMPTS = 2
MAX_BACKOFF_MINUTES = 30
# How soon to look again whether a limit that isn't the daily one is over.
LIMIT_MINUTES = 15
MIN_LIMIT_MINUTES = 5
BAD_KEY_MINUTES = 60
POLL_SECONDS = 2
ERROR_PAUSE_SECONDS = 30


async def run_transcript_worker(sessions: SessionFactory) -> None:
    """Work through the list until cancelled."""
    while True:
        key = settings.gemini_api_key

        if not key:
            await asyncio.sleep(POLL_SECONDS)
            continue

        async with Transcriber(key) as transcriber:
            # Until it's removed, or another one is added.
            while settings.gemini_api_key == key:
                try:
                    busy = await transcribe_next_part(sessions, transcriber)
                    delay = 0 if busy else POLL_SECONDS
                except Exception:
                    logger.exception("Transcript worker error")
                    delay = ERROR_PAUSE_SECONDS

                await asyncio.sleep(delay)


async def transcribe_next_part(
    sessions: SessionFactory, transcriber: Transcriber
) -> bool:
    """Write down one part of a video. Returns False if none is waiting."""
    async with sessions() as session:
        claimed = await claim_next(session)

        if claimed is None:
            return False

        job, video = claimed
        hindi = await session.scalar(
            select(User.hindi_letters).where(User.id == job.user_id)
        )
        await session.commit()

    token = job.claim_token
    # A live video isn't let in, but one can be updated later.
    length = video.duration_seconds or (None if video.title_only else 0)
    start = job.done_seconds
    # Something that keeps failing may work in smaller pieces.
    end = start + PART_SECONDS // (2 if job.attempt_count else 1)

    if length is not None and end > length - MIN_PART_SECONDS:
        end = length

    try:
        # Slow, so with no transaction open.
        part = (
            await transcriber.transcribe(
                video.youtube_video_id,
                start,
                end,
                accept_doubtful=job.attempt_count >= CAREFUL_ATTEMPTS,
                length_known=length is not None,
                hindi=hindi,
            )
            if end > start
            else Part([])
        )
        done = part.ends_at is not None or (length is not None and end >= length)
        await _save_part(sessions, job.id, token, part, end, done)
    except asyncio.CancelledError:
        # Shutting down: hand the job back now, not when the lease ends.
        await asyncio.shield(_hand_back(sessions, job.id, token))
        raise
    except Exception as error:
        await _record_failure(sessions, job.id, token, error)

    return True


async def _save_part(
    sessions: SessionFactory,
    job_id: int,
    token: str,
    part: Part,
    end: int,
    done: bool,
) -> None:
    async with sessions() as session:
        job = await lock_claimed(session, job_id, token)

        if job is None:
            return

        if part.ends_at is not None:
            await session.execute(
                update(Video)
                .where(Video.id == job.video_id)
                .values(duration_seconds=part.ends_at)
                .execution_options(synchronize_session=False)
            )

        job.lines = [*job.lines, *part.lines]
        job.done_seconds = end
        job.attempt_count = 0
        job.last_error = None
        release(job)

        if done:
            passages = group_lines([tuple(line) for line in job.lines])

            if passages:
                await save_transcript(
                    session, job.user_id, job.video_id, passages, by_ai=True
                )
                await session.delete(job)
            else:
                _give_up(job, "Nobody seems to speak in this video.")

        await session.commit()


def _give_up(job, problem: str) -> None:
    release(job)
    job.failed = True
    job.last_error = problem
    # Trying again starts over.
    job.done_seconds = 0
    job.lines = []


async def _hand_back(
    sessions: SessionFactory, job_id: int, token: str
) -> None:
    async with sessions() as session:
        job = await lock_claimed(session, job_id, token)

        if job:
            release(job)
            await session.commit()


async def _record_failure(
    sessions: SessionFactory, job_id: int, token: str, error: Exception
) -> None:
    """Decide whether everything waits, this job retries, or it's given up."""
    async with sessions() as session:
        job = await lock_claimed(session, job_id, token)

        if job is None:
            return

        now = datetime.now(UTC)

        if not isinstance(error, TranscriberError):
            logger.error("Transcript job %s failed", job_id, exc_info=error)
            _give_up(job, "Something went wrong. Check the server log.")
        else:
            logger.warning("Transcript (%s): %s", error.reason, error)
            until = _limit_ends(error, now)

            if until:
                release(job)
                await session.flush()
                await pause_all(session, until, error.user_message)
            elif error.reason == "doubtful":
                job.attempt_count += 1
                release(job)
            elif (
                error.reason == "unavailable"
                and job.attempt_count < MAX_ATTEMPTS
            ):
                minutes = min(2**job.attempt_count, MAX_BACKOFF_MINUTES)
                job.attempt_count += 1
                job.last_error = error.user_message
                release(job, now + timedelta(minutes=minutes))
            else:
                _give_up(job, error.user_message)

        await session.commit()


def _limit_ends(error: TranscriberError, now: datetime) -> datetime | None:
    """When to go on, if the problem is the same for every video."""
    if error.reason == "day_limit":
        # Google's days all start at midnight Pacific Time.
        return next_quota_reset(now)
    if error.reason == "bad_api_key":
        return now + timedelta(minutes=BAD_KEY_MINUTES)
    if error.reason != "limit":
        return None
    if error.retry_after is None:
        return now + timedelta(minutes=LIMIT_MINUTES)
    return now + max(
        timedelta(seconds=error.retry_after),
        timedelta(minutes=MIN_LIMIT_MINUTES),
    )
