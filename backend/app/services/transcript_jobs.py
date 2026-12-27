"""The list of videos waiting for a transcript written by AI.

A worker takes the video with the least left to do and writes down one part
of it at a time, so short videos are ready soon and nothing done is lost.
"""

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import (
    ColumnElement,
    and_,
    case,
    delete,
    exists,
    func,
    literal,
    or_,
    select,
    update,
)
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Transcript, TranscriptJob, Video, VideoLibrary


# Comfortably longer than the slowest part may take.
LEASE = timedelta(minutes=5)

_READY = and_(
    ~TranscriptJob.failed,
    or_(
        TranscriptJob.resume_at.is_(None),
        TranscriptJob.resume_at <= func.now(),
    ),
    or_(
        TranscriptJob.claim_token.is_(None),
        TranscriptJob.lease_until < func.now(),
    ),
)
# Without a length it's live, unless the length just isn't known yet.
CAN_TRANSCRIBE = and_(
    or_(Video.duration_seconds > 0, Video.title_only),
    Video.availability_status == "available",
)
# For putting videos of unknown length in order.
USUAL_SECONDS = 900


@dataclass(frozen=True, slots=True)
class Overview:
    # Saved videos that could get a transcript.
    missing: int
    # Videos in the list, not counting those given up on.
    waiting: int
    # Set if all of those are held up.
    resume_at: datetime | None
    problem: str | None


def job_column(user_id: int) -> ColumnElement[Any]:
    """A user's job for a Video, as the fields of TranscriptJobStatus."""
    state = case(
        (TranscriptJob.failed, "failed"),
        (
            and_(
                TranscriptJob.claim_token.is_not(None),
                TranscriptJob.lease_until > func.now(),
            ),
            "working",
        ),
        (TranscriptJob.resume_at > func.now(), "paused"),
        else_="waiting",
    )
    return (
        select(
            func.jsonb_build_object(
                "state",
                state,
                "done_seconds",
                TranscriptJob.done_seconds,
                "resume_at",
                TranscriptJob.resume_at,
                "problem",
                TranscriptJob.last_error,
            )
        )
        .where(
            TranscriptJob.video_id == Video.id,
            TranscriptJob.user_id == user_id,
        )
        .correlate(Video)
        .scalar_subquery()
    )


async def request_transcript(
    session: AsyncSession, user_id: int, video_id: int
) -> None:
    """Add a video to the list, or give one that's stuck another try."""
    await session.execute(
        insert(TranscriptJob)
        .values(user_id=user_id, video_id=video_id)
        .on_conflict_do_update(
            index_elements=["user_id", "video_id"],
            set_={
                "failed": False,
                "attempt_count": 0,
                "resume_at": None,
                "last_error": None,
            },
        )
    )


def _missing(user_id: int) -> list[ColumnElement[bool]]:
    return [
        VideoLibrary.user_id == user_id,
        CAN_TRANSCRIBE,
        ~exists().where(
            Transcript.video_id == Video.id, Transcript.user_id == user_id
        ),
        ~exists().where(
            TranscriptJob.video_id == Video.id,
            TranscriptJob.user_id == user_id,
        ),
    ]


async def missing_videos(session: AsyncSession, user_id: int) -> list[str]:
    """The YouTube IDs of saved videos that could get a transcript."""
    rows = await session.scalars(
        select(Video.youtube_video_id)
        .join(VideoLibrary, VideoLibrary.video_id == Video.id)
        .where(*_missing(user_id))
    )
    return list(rows)


async def request_all(
    session: AsyncSession, user_id: int, music: set[str]
) -> None:
    """Add every saved video without a transcript, and stop waiting.

    Music is marked as left out: lyrics are of little use for searching and
    asking, and would use up the limit.

    Leaves out videos that are only here through a channel, which can be
    hundreds, and those given up on or left out before.
    """
    await session.execute(
        update(TranscriptJob)
        .where(TranscriptJob.user_id == user_id, ~TranscriptJob.failed)
        .values(resume_at=None, last_error=None)
        .execution_options(synchronize_session=False)
    )
    is_music = Video.youtube_video_id.in_(music)
    await session.execute(
        insert(TranscriptJob)
        .from_select(
            ["user_id", "video_id", "failed", "last_error"],
            select(
                literal(user_id),
                Video.id,
                is_music,
                case((is_music, "Left out, as it's music.")),
            )
            .join(VideoLibrary, VideoLibrary.video_id == Video.id)
            .where(*_missing(user_id))
            .order_by(Video.id),
        )
        .on_conflict_do_nothing(index_elements=["user_id", "video_id"])
    )


async def cancel(
    session: AsyncSession, user_id: int, video_id: int | None = None
) -> None:
    """Take one video off the list, or all that aren't given up on."""
    await session.execute(
        delete(TranscriptJob)
        .where(
            TranscriptJob.user_id == user_id,
            ~TranscriptJob.failed
            if video_id is None
            else TranscriptJob.video_id == video_id,
        )
        .execution_options(synchronize_session=False)
    )


async def get_overview(session: AsyncSession, user_id: int) -> Overview:
    missing = await session.scalar(
        select(func.count())
        .select_from(Video)
        .join(VideoLibrary, VideoLibrary.video_id == Video.id)
        .where(*_missing(user_id))
    )
    held_up = TranscriptJob.resume_at > func.now()
    waiting, paused, resume_at, problem = (
        await session.execute(
            select(
                func.count(),
                func.count().filter(held_up),
                func.min(TranscriptJob.resume_at).filter(held_up),
                func.min(TranscriptJob.last_error).filter(held_up),
            )
            .join(Video, Video.id == TranscriptJob.video_id)
            .where(
                TranscriptJob.user_id == user_id,
                ~TranscriptJob.failed,
                _in_library(),
            )
        )
    ).one()
    stuck = waiting > 0 and waiting == paused
    return Overview(
        missing or 0,
        waiting,
        resume_at if stuck else None,
        problem if stuck else None,
    )


def _in_library() -> ColumnElement[bool]:
    # Imported here, as the search needs the catalog, which needs this.
    from app.services.search import in_library

    return in_library(TranscriptJob.user_id, "all")


async def claim_next(
    session: AsyncSession,
) -> tuple[TranscriptJob, Video] | None:
    """Take the video with the least left to do. The caller commits.

    Videos no longer in the library stay on the list, but aren't done.
    """
    row = (
        await session.execute(
            select(TranscriptJob, Video)
            .join(Video, Video.id == TranscriptJob.video_id)
            .where(_READY, _in_library())
            .order_by(
                func.coalesce(Video.duration_seconds, USUAL_SECONDS)
                - TranscriptJob.done_seconds,
                TranscriptJob.id,
            )
            .limit(1)
            .with_for_update(of=TranscriptJob, skip_locked=True)
            .execution_options(populate_existing=True)
        )
    ).one_or_none()

    if row is None:
        return None

    job, video = row
    job.claim_token = uuid.uuid4().hex
    job.lease_until = datetime.now(UTC) + LEASE
    job.resume_at = None
    return job, video


async def lock_claimed(
    session: AsyncSession, job_id: int, token: str
) -> TranscriptJob | None:
    """Lock a job for writing, or None if it was cancelled or taken over."""
    return await session.scalar(
        select(TranscriptJob)
        .where(TranscriptJob.id == job_id, TranscriptJob.claim_token == token)
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def release(job: TranscriptJob, resume_at: datetime | None = None) -> None:
    job.claim_token = None
    job.lease_until = None
    job.resume_at = resume_at


async def resume_all(session: AsyncSession) -> None:
    """Let every job that's held up go on, as there's a new key."""
    await session.execute(
        update(TranscriptJob)
        .where(~TranscriptJob.failed, TranscriptJob.resume_at.is_not(None))
        .values(resume_at=None, last_error=None)
        .execution_options(synchronize_session=False)
    )


async def pause_all(
    session: AsyncSession, until: datetime, problem: str
) -> None:
    """Hold up every job, as they all share one key and its limit."""
    await session.execute(
        update(TranscriptJob)
        .where(~TranscriptJob.failed, TranscriptJob.claim_token.is_(None))
        .values(resume_at=until, last_error=problem)
        .execution_options(synchronize_session=False)
    )
