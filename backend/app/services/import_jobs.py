"""Queueing and claiming of channel import jobs.

Statuses: queued -> running -> completed | failed | cancelled, with paused
for jobs waiting on tomorrow's quota. A partial unique index allows one
active job per channel, shared by everyone who saved that channel.

A worker owns a job through a claim token and a lease. If it dies, the
lease runs out and the job is claimed again with a new token, so a stalled
worker that wakes up later can no longer write.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import and_, exists, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import aliased

from app.core.config import settings
from app.models import Channel, ImportJob, SyncLog, UserChannel


ACTIVE_STATUSES = ("queued", "running", "paused")
# Comfortably longer than one page takes, including request timeouts.
LEASE = timedelta(minutes=3)
MAX_ATTEMPTS = 5
# A failed import is tried again after this long, not after a whole day: the
# internet may only have been down for a few minutes.
FAILED_RETRY = timedelta(hours=1)


async def enqueue_import(
    session: AsyncSession, channel_id: int, user_id: int
) -> None:
    """Queue an import unless the channel already has an active one."""
    await session.execute(
        insert(ImportJob)
        .values(channel_id=channel_id, requested_by_user_id=user_id)
        .on_conflict_do_nothing(
            index_elements=["channel_id"],
            index_where=text("status IN ('queued', 'running', 'paused')"),
        )
    )


async def enqueue_due_channels(session: AsyncSession) -> int:
    """Queue a check of every saved channel that hasn't had one lately.

    Counts from each channel's last import, whoever asked for it. So checks
    missed while the app was off happen once it's back. Must agree with
    next_sync_at.
    """
    if not settings.sync_interval_hours:
        return 0

    now = datetime.now(UTC)
    ended = func.coalesce(ImportJob.completed_at, ImportJob.created_at)
    newer_job = aliased(ImportJob)
    recent = exists().where(
        ImportJob.channel_id == Channel.id,
        ~exists().where(
            newer_job.channel_id == ImportJob.channel_id,
            newer_job.id > ImportJob.id,
        ),
        or_(
            ImportJob.status.in_(ACTIVE_STATUSES),
            and_(
                ImportJob.status == "failed",
                ended > now - _wait_after("failed"),
            ),
            and_(
                ImportJob.status != "failed",
                ended > now - _wait_after("completed"),
            ),
        ),
    )
    due = select(Channel.id).where(
        exists().where(UserChannel.channel_id == Channel.id), ~recent
    )
    result = await session.execute(
        insert(ImportJob)
        .from_select(["channel_id"], due.order_by(Channel.id))
        .on_conflict_do_nothing(
            index_elements=["channel_id"],
            index_where=text("status IN ('queued', 'running', 'paused')"),
        )
    )
    return result.rowcount


def next_sync_at(job: ImportJob | None) -> datetime | None:
    """When a channel whose latest job this is will be checked again."""
    if (
        job is None
        or job.status in ACTIVE_STATUSES
        or not settings.sync_interval_hours
    ):
        return None

    last = job.completed_at or job.created_at
    return last + _wait_after(job.status)


def _wait_after(status: str) -> timedelta:
    """How long after an import with this outcome the next one is due."""
    interval = timedelta(hours=settings.sync_interval_hours)
    return min(FAILED_RETRY, interval) if status == "failed" else interval


async def cancel_if_unwanted(session: AsyncSession, channel_id: int) -> None:
    """Stop a channel's import once nobody has the channel saved."""
    await session.execute(
        update(ImportJob)
        .where(
            ImportJob.channel_id == channel_id,
            ImportJob.status.in_(ACTIVE_STATUSES),
            ~exists().where(UserChannel.channel_id == channel_id),
        )
        .values(status="cancelled", claim_token=None, lease_until=None)
        .execution_options(synchronize_session=False)
    )


async def resume_paused_imports(session: AsyncSession) -> None:
    """Let imports waiting for tomorrow's quota go on, with a new key."""
    await session.execute(
        update(ImportJob)
        .where(ImportJob.status == "paused")
        .values(status="queued", next_resume_at=None, last_error=None)
        .execution_options(synchronize_session=False)
    )


async def claim_next_job(session: AsyncSession) -> ImportJob | None:
    """Take ownership of the next job that is ready. Caller commits.

    Jobs someone is waiting for go before automatic checks, which have no
    requesting user.
    """
    now = datetime.now(UTC)
    due = or_(ImportJob.next_resume_at.is_(None), ImportJob.next_resume_at <= now)

    job = await session.scalar(
        select(ImportJob)
        .where(
            or_(
                and_(ImportJob.status.in_(("queued", "paused")), due),
                and_(
                    ImportJob.status == "running",
                    ImportJob.lease_until < now,
                ),
            )
        )
        .order_by(ImportJob.requested_by_user_id.is_(None), ImportJob.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )

    if job is None:
        return None

    if job.status == "running":
        # The last worker vanished. Count it, so a job that keeps killing
        # its worker is eventually given up on.
        job.attempt_count += 1
        add_log(session, job, "warning", "reclaimed", "Worker stopped early.")

        if job.attempt_count > MAX_ATTEMPTS:
            finish(job, "failed", now)
            job.last_error = "The import kept stopping unexpectedly."
            add_log(session, job, "error", "failed", job.last_error)
            return job

    job.status = "running"
    job.claim_token = uuid.uuid4().hex
    job.next_resume_at = None
    job.started_at = job.started_at or now
    renew_lease(job, now)
    return job


async def lock_claimed_job(
    session: AsyncSession, job_id: int, claim_token: str
) -> ImportJob | None:
    """Lock a job for writing, or None if this claim no longer holds."""
    return await session.scalar(
        select(ImportJob)
        .where(
            ImportJob.id == job_id,
            ImportJob.claim_token == claim_token,
            ImportJob.lease_until > datetime.now(UTC),
        )
        .with_for_update()
        .execution_options(populate_existing=True)
    )


def renew_lease(job: ImportJob, now: datetime) -> None:
    job.heartbeat_at = now
    job.lease_until = now + LEASE


def release(job: ImportJob, status: str, resume_at: datetime | None) -> None:
    """Hand a job back to be claimed again later."""
    job.status = status
    job.claim_token = None
    job.lease_until = None
    job.next_resume_at = resume_at


def finish(job: ImportJob, status: str, now: datetime) -> None:
    release(job, status, None)
    job.completed_at = now


def add_log(
    session: AsyncSession,
    job: ImportJob,
    level: str,
    event: str,
    message: str,
) -> None:
    session.add(
        SyncLog(
            import_job_id=job.id,
            level=level,
            event=event,
            message=message,
            items_processed=job.processed,
        )
    )
