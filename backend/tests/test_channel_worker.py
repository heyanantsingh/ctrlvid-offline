import asyncio
from datetime import UTC, datetime, timedelta

import pytest
import pytest_asyncio
from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from app.core.config import settings
from app.models import (
    Channel,
    ImportJob,
    SyncLog,
    User,
    UserChannel,
    Video,
)
from app.services.channel_library import add_channels
from app.services.import_jobs import (
    MAX_ATTEMPTS,
    claim_next_job,
    enqueue_due_channels,
    enqueue_import,
    next_sync_at,
)
from app.workers import channel_worker
from app.workers.channel_worker import next_quota_reset, run_next_job
from conftest import TEST_URL
from fakes import CHANNEL


@pytest_asyncio.fixture
async def user_id(session):
    user = User(email="one@example.com", password_hash="x")
    session.add(user)
    await session.commit()
    return user.id


@pytest_asyncio.fixture
async def channel_id(session, client, user_id):
    """A saved channel with its first import queued."""
    await add_channels(session, client, user_id, [CHANNEL])
    await session.commit()
    return await session.scalar(select(Channel.id))


async def latest_job(sessions):
    async with sessions() as session:
        return await session.scalar(
            select(ImportJob).order_by(ImportJob.id.desc()).limit(1)
        )


async def count_videos(sessions):
    async with sessions() as session:
        return await session.scalar(select(func.count()).select_from(Video))


async def change_job(sessions, **values):
    async with sessions() as session:
        await session.execute(update(ImportJob).values(**values))
        await session.commit()


def playlist_calls(youtube):
    return [
        params.get("pageToken")
        for resource, params in youtube.requests
        if resource == "playlistItems"
    ]


@pytest.mark.asyncio
async def test_imports_only_the_latest_videos(
    sessions, client, youtube, channel_id
):
    youtube.add_uploads(260)

    assert await run_next_job(sessions, client)

    job = await latest_job(sessions)
    assert (job.status, job.processed) == ("completed", 200)
    assert job.quota_used == 8
    assert await count_videos(sessions) == 200
    assert not await run_next_job(sessions, client)


@pytest.mark.asyncio
async def test_limit_can_fall_inside_a_page(
    sessions, client, youtube, channel_id, monkeypatch
):
    monkeypatch.setattr(settings, "videos_per_channel", 60)
    youtube.add_uploads(260)

    await run_next_job(sessions, client)

    assert await count_videos(sessions) == 60


@pytest.mark.asyncio
async def test_channel_without_uploads_completes(
    sessions, client, channel_id
):
    await run_next_job(sessions, client)

    assert (await latest_job(sessions)).status == "completed"


@pytest.mark.asyncio
async def test_crashed_import_resumes_from_its_cursor(
    sessions, client, youtube, channel_id, monkeypatch
):
    youtube.add_uploads(120)
    real_import_page = channel_worker._import_page
    pages = 0

    async def die_on_second_page(*args):
        nonlocal pages
        pages += 1
        if pages == 2:
            raise SystemExit  # Skips all of the worker's error handling.
        return await real_import_page(*args)

    monkeypatch.setattr(channel_worker, "_import_page", die_on_second_page)
    with pytest.raises(SystemExit):
        await run_next_job(sessions, client)
    monkeypatch.undo()

    job = await latest_job(sessions)
    assert (job.status, job.processed) == ("running", 50)
    # The lease still protects the job until it runs out.
    assert not await run_next_job(sessions, client)

    await change_job(
        sessions, lease_until=datetime.now(UTC) - timedelta(seconds=1)
    )
    assert await run_next_job(sessions, client)

    job = await latest_job(sessions)
    assert (job.status, job.processed) == ("completed", 120)
    assert await count_videos(sessions) == 120
    assert playlist_calls(youtube) == [None, "50", "100"]


@pytest.mark.asyncio
async def test_shutdown_hands_the_job_back(
    sessions, client, channel_id, monkeypatch
):
    async def interrupted(*args):
        raise asyncio.CancelledError

    monkeypatch.setattr(channel_worker, "_import_page", interrupted)
    with pytest.raises(asyncio.CancelledError):
        await run_next_job(sessions, client)
    monkeypatch.undo()

    assert (await latest_job(sessions)).status == "queued"
    assert await run_next_job(sessions, client)


@pytest.mark.asyncio
async def test_worker_that_lost_its_claim_cannot_write(
    sessions, client, youtube, channel_id, monkeypatch
):
    youtube.add_uploads(10)
    real_fetch = client.fetch_videos

    async def lose_claim_while_fetching(ids):
        await change_job(sessions, claim_token="someone-else")
        return await real_fetch(ids)

    monkeypatch.setattr(client, "fetch_videos", lose_claim_while_fetching)

    await run_next_job(sessions, client)

    job = await latest_job(sessions)
    assert (job.claim_token, job.processed) == ("someone-else", 0)
    assert await count_videos(sessions) == 0


@pytest.mark.asyncio
async def test_job_that_keeps_crashing_is_given_up_on(
    sessions, client, channel_id
):
    await change_job(
        sessions,
        status="running",
        claim_token="dead",
        lease_until=datetime.now(UTC) - timedelta(seconds=1),
        attempt_count=MAX_ATTEMPTS,
    )

    assert await run_next_job(sessions, client)

    assert (await latest_job(sessions)).status == "failed"


@pytest.mark.asyncio
async def test_quota_pauses_until_reset_then_continues(
    sessions, client, youtube, channel_id
):
    youtube.add_uploads(5)
    youtube.quota_exceeded = True

    await run_next_job(sessions, client)

    job = await latest_job(sessions)
    assert job.status == "paused"
    assert job.next_resume_at == next_quota_reset(datetime.now(UTC))
    assert "midnight Pacific" in job.last_error
    assert not await run_next_job(sessions, client)

    youtube.quota_exceeded = False
    await change_job(sessions, next_resume_at=datetime.now(UTC))
    assert await run_next_job(sessions, client)

    job = await latest_job(sessions)
    assert (job.status, job.last_error) == ("completed", None)
    assert await count_videos(sessions) == 5


@pytest.mark.asyncio
async def test_outage_retries_with_delay_then_fails(
    sessions, client, youtube, channel_id
):
    youtube.failing = "playlistItems"
    delays = []

    for _ in range(MAX_ATTEMPTS):
        before = datetime.now(UTC)
        assert await run_next_job(sessions, client)
        job = await latest_job(sessions)
        assert job.status == "queued"
        delays.append(round((job.next_resume_at - before).total_seconds()))
        await change_job(sessions, next_resume_at=None)

    assert await run_next_job(sessions, client)

    assert delays == [2, 4, 8, 16, 32]
    assert (await latest_job(sessions)).status == "failed"


@pytest.mark.asyncio
async def test_expired_page_token_starts_over(
    sessions, client, youtube, channel_id
):
    youtube.add_uploads(60)
    await change_job(sessions, cursor="expired", processed=50)

    await run_next_job(sessions, client)
    await change_job(sessions, next_resume_at=None)
    await run_next_job(sessions, client)

    job = await latest_job(sessions)
    assert (job.status, job.processed) == ("completed", 60)


@pytest.mark.asyncio
async def test_unexpected_error_fails_the_job(
    sessions, client, channel_id, monkeypatch
):
    async def broken(*args):
        raise RuntimeError("secret detail")

    monkeypatch.setattr(channel_worker, "_import_page", broken)

    await run_next_job(sessions, client)

    job = await latest_job(sessions)
    assert job.status == "failed"
    assert "secret detail" not in job.last_error
    async with sessions() as session:
        assert "secret detail" in await session.scalar(select(SyncLog.message))


@pytest.mark.asyncio
async def test_later_sync_fetches_only_new_videos(
    sessions, session, client, youtube, channel_id, user_id
):
    youtube.add_uploads(150)
    await run_next_job(sessions, client)
    youtube.requests.clear()
    youtube.add_video("newestvideo")
    youtube.uploads.insert(0, ("newestvideo", "2099-01-01T00:00:00Z"))

    await enqueue_import(session, channel_id, user_id)
    await session.commit()
    await run_next_job(sessions, client)

    assert playlist_calls(youtube) == [None]
    assert await count_videos(sessions) == 151


@pytest.mark.asyncio
async def test_only_one_active_import_per_channel(
    sessions, session, client, channel_id, user_id
):
    other = User(email="two@example.com", password_hash="x")
    session.add(other)
    await session.flush()
    result = await add_channels(session, client, other.id, ["@achannel"])
    await enqueue_import(session, channel_id, user_id)
    await session.commit()

    assert result.added == ["A channel"]
    async with sessions() as check:
        jobs = await check.scalar(select(func.count()).select_from(ImportJob))
        members = await check.scalar(
            select(func.count()).select_from(UserChannel)
        )
    assert (jobs, members) == (1, 2)


async def queue_due(sessions):
    async with sessions() as session:
        count = await enqueue_due_channels(session)
        await session.commit()
        return count


def hours_ago(hours):
    return datetime.now(UTC) - timedelta(hours=hours)


@pytest.mark.asyncio
async def test_channels_are_checked_daily(
    sessions, client, youtube, channel_id
):
    youtube.add_uploads(3)
    assert await queue_due(sessions) == 0  # The first import is waiting.
    await run_next_job(sessions, client)
    assert await queue_due(sessions) == 0

    await change_job(sessions, completed_at=hours_ago(23.9))
    assert await queue_due(sessions) == 0

    await change_job(sessions, completed_at=hours_ago(24.1))
    youtube.add_video("newestvideo")
    youtube.uploads.insert(0, ("newestvideo", "2099-01-01T00:00:00Z"))
    assert await queue_due(sessions) == 1
    assert await queue_due(sessions) == 0
    await run_next_job(sessions, client)

    assert await count_videos(sessions) == 4
    assert await queue_due(sessions) == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "completed", "expected"),
    [
        ("completed", hours_ago(2), 0),
        # Failures are tried again sooner.
        ("failed", hours_ago(0.9), 0),
        ("failed", hours_ago(1.1), 1),
        # Still waiting for quota, however long that takes.
        ("paused", None, 0),
        ("running", None, 0),
        # Cancelled jobs never get a completion time.
        ("cancelled", None, 1),
    ],
)
async def test_what_counts_as_a_recent_check(
    sessions, channel_id, status, completed, expected
):
    await change_job(
        sessions,
        status=status,
        completed_at=completed,
        created_at=hours_ago(100),
    )
    due_at = next_sync_at(await latest_job(sessions))
    assert await queue_due(sessions) == expected
    # The time shown to people agrees with what really happens.
    assert (due_at is not None and due_at <= datetime.now(UTC)) == expected


@pytest.mark.asyncio
async def test_only_the_latest_import_counts(sessions, session, channel_id):
    """A failure is tried again soon, even if a check worked before it."""
    await change_job(sessions, status="completed", completed_at=hours_ago(5))
    session.add(
        ImportJob(
            channel_id=channel_id, status="failed", completed_at=hours_ago(2)
        )
    )
    await session.commit()

    assert await queue_due(sessions) == 1


@pytest.mark.asyncio
async def test_unsaved_channels_are_not_checked(
    sessions, session, channel_id
):
    await change_job(sessions, status="completed", completed_at=hours_ago(30))
    await session.execute(delete(UserChannel))
    await session.commit()

    assert await queue_due(sessions) == 0


@pytest.mark.asyncio
async def test_daily_checks_can_be_turned_off(
    sessions, channel_id, monkeypatch
):
    await change_job(sessions, status="completed", completed_at=hours_ago(30))
    monkeypatch.setattr(settings, "sync_interval_hours", 0)

    assert await queue_due(sessions) == 0


@pytest.mark.asyncio
async def test_requested_imports_go_before_daily_checks(
    sessions, session, channel_id, user_id
):
    await change_job(sessions, status="completed", completed_at=hours_ago(30))
    assert await queue_due(sessions) == 1
    asked = Channel(youtube_channel_id="asked", title="Asked")
    session.add(asked)
    await session.flush()
    await enqueue_import(session, asked.id, user_id)
    await session.commit()

    job = await claim_next_job(session)

    assert job.channel_id == asked.id


@pytest.mark.asyncio
async def test_worker_queues_and_runs_daily_checks(
    sessions, client, youtube, channel_id, monkeypatch
):
    """The whole loop, from an overdue channel to its new video."""
    await change_job(sessions, status="completed", completed_at=hours_ago(30))
    youtube.add_uploads(1)
    monkeypatch.setattr(channel_worker, "YouTubeAPIClient", lambda key: client)
    monkeypatch.setattr(settings, "youtube_api_key", "key")
    worker = asyncio.create_task(channel_worker.run_worker(sessions))

    try:
        async with asyncio.timeout(5):
            while not playlist_calls(youtube):
                await asyncio.sleep(0.02)
            await asyncio.sleep(0.2)
    finally:
        worker.cancel()
        await asyncio.gather(worker, return_exceptions=True)

    job = await latest_job(sessions)
    assert (job.status, job.requested_by_user_id) == ("completed", None)
    assert await count_videos(sessions) == 1


@pytest.mark.asyncio
async def test_two_workers_never_claim_the_same_job(test_database):
    """Needs real concurrent connections, so it commits and cleans up."""
    engine = create_async_engine(TEST_URL)

    try:
        async with AsyncSession(engine) as setup:
            channel = Channel(youtube_channel_id="race", title="Race")
            setup.add(channel)
            await setup.flush()
            setup.add(ImportJob(channel_id=channel.id))
            await setup.commit()

        async with AsyncSession(engine) as one, AsyncSession(engine) as two:
            first = await claim_next_job(one)
            # The first claim isn't committed; the second must skip, not wait.
            second = await asyncio.wait_for(claim_next_job(two), timeout=5)

        assert first is not None
        assert second is None
    finally:
        async with AsyncSession(engine) as cleanup:
            await cleanup.execute(
                delete(Channel).where(Channel.youtube_channel_id == "race")
            )
            await cleanup.commit()
        await engine.dispose()


@pytest.mark.parametrize(
    ("now", "expected"),
    [
        ("2026-01-15T07:59:00+00:00", "2026-01-15T08:00:00+00:00"),
        ("2026-01-15T08:00:00+00:00", "2026-01-16T08:00:00+00:00"),
        ("2026-07-15T12:00:00+00:00", "2026-07-16T07:00:00+00:00"),
        # Clocks go forward on 8 March, so that day has only 23 hours.
        ("2026-03-08T09:00:00+00:00", "2026-03-09T07:00:00+00:00"),
    ],
)
def test_next_quota_reset(now, expected):
    result = next_quota_reset(datetime.fromisoformat(now))
    assert result == datetime.fromisoformat(expected)
