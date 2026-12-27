import pytest
from sqlalchemy import func, select

from app.models import (
    Channel,
    ImportJob,
    User,
    UserChannel,
    Video,
    VideoLibrary,
)
from app.services.catalog import parse_duration
from app.services.video_importer import import_videos
from app.services.youtube_api import YouTubeAPIError
from fakes import VIDEO_A, VIDEO_B


async def make_user(session, email="one@example.com"):
    user = User(email=email, password_hash="not-a-real-hash")
    session.add(user)
    await session.flush()
    return user.id


async def count(session, model):
    return await session.scalar(select(func.count()).select_from(model))


@pytest.mark.asyncio
async def test_saves_video_and_channel_metadata(session, client):
    user_id = await make_user(session)

    result = await import_videos(
        session, client, user_id, [f"https://youtu.be/{VIDEO_A}"]
    )

    assert result.added_ids == [VIDEO_A]
    video = (await session.scalars(select(Video))).one()
    assert video.title == "A video"
    assert video.duration_seconds == 3723
    assert video.view_count == 5_000_000_000
    assert video.like_count is None
    assert video.thumbnail_url == "large.jpg"
    assert video.published_at.isoformat() == "2024-05-01T10:30:00+00:00"
    channel = (await session.scalars(select(Channel))).one()
    assert video.channel_id == channel.id
    assert channel.uploads_playlist_id == "UU" + "x" * 22


@pytest.mark.asyncio
async def test_does_not_touch_the_channel_library(session, client):
    user_id = await make_user(session)
    await import_videos(session, client, user_id, [VIDEO_A])

    assert await count(session, UserChannel) == 0
    assert await count(session, ImportJob) == 0


@pytest.mark.asyncio
async def test_repeat_import_refreshes_without_duplicates(
    session, client, youtube
):
    user_id = await make_user(session)
    await import_videos(session, client, user_id, [VIDEO_A])
    youtube.add_video(VIDEO_A, title="Renamed")

    result = await import_videos(
        session,
        client,
        user_id,
        [VIDEO_B, VIDEO_A, f"https://www.youtube.com/watch?v={VIDEO_A}"],
    )

    assert result.added_ids == [VIDEO_B]
    assert result.already_saved_ids == [VIDEO_A]
    assert await count(session, Video) == 2
    assert await count(session, Channel) == 1
    assert await count(session, VideoLibrary) == 2
    title = await session.scalar(
        select(Video.title).where(Video.youtube_video_id == VIDEO_A)
    )
    assert title == "Renamed"


@pytest.mark.asyncio
async def test_users_share_metadata_but_not_libraries(session, client):
    first = await make_user(session)
    second = await make_user(session, "two@example.com")
    await import_videos(session, client, first, [VIDEO_A, VIDEO_B])

    result = await import_videos(session, client, second, [VIDEO_A])

    assert result.added_ids == [VIDEO_A]
    assert await count(session, Video) == 2
    owned = await session.scalar(
        select(func.count()).where(VideoLibrary.user_id == second)
    )
    assert owned == 1


@pytest.mark.asyncio
async def test_removed_video_is_marked_unavailable(session, client, youtube):
    user_id = await make_user(session)
    await import_videos(session, client, user_id, [VIDEO_A])
    del youtube.videos[VIDEO_A]

    result = await import_videos(session, client, user_id, [VIDEO_A, VIDEO_B])

    assert result.unavailable_ids == [VIDEO_A]
    assert result.added_ids == [VIDEO_B]
    status = await session.scalar(
        select(Video.availability_status).where(
            Video.youtube_video_id == VIDEO_A
        )
    )
    assert status == "unavailable"
    assert await count(session, VideoLibrary) == 2


@pytest.mark.asyncio
async def test_unresolved_channel_is_reported(session, client, youtube):
    user_id = await make_user(session)
    youtube.add_video(VIDEO_B, channel_id="UC" + "y" * 22)

    result = await import_videos(session, client, user_id, [VIDEO_A, VIDEO_B])

    assert result.added_ids == [VIDEO_A]
    assert result.channel_unresolved_ids == [VIDEO_B]


@pytest.mark.asyncio
async def test_known_channel_is_reused_when_youtube_omits_it(
    session, client, youtube
):
    user_id = await make_user(session)
    await import_videos(session, client, user_id, [VIDEO_A])
    youtube.channels.clear()

    result = await import_videos(session, client, user_id, [VIDEO_B])

    assert result.added_ids == [VIDEO_B]


@pytest.mark.asyncio
@pytest.mark.parametrize("resource", ["videos", "channels"])
async def test_api_failure_writes_nothing(session, client, youtube, resource):
    user_id = await make_user(session)
    youtube.failing = resource

    with pytest.raises(YouTubeAPIError):
        await import_videos(session, client, user_id, [VIDEO_A])

    assert await count(session, Channel) == 0
    assert await count(session, Video) == 0


@pytest.mark.asyncio
async def test_caller_can_roll_back(session, client):
    user_id = await make_user(session)
    await session.commit()
    await import_videos(session, client, user_id, [VIDEO_A])

    await session.rollback()

    assert await count(session, Video) == 0
    assert await count(session, VideoLibrary) == 0


@pytest.mark.asyncio
async def test_large_import_exceeds_one_statement(session, client, youtube):
    # 3,000 rows of 12 columns is more than PostgreSQL's 32,767 parameters.
    user_id = await make_user(session)
    ids = [f"v{number:010d}" for number in range(3000)]
    for video_id in ids:
        youtube.add_video(video_id)

    result = await import_videos(session, client, user_id, ids)

    assert result.added_ids == ids
    assert await count(session, VideoLibrary) == 3000


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("PT45S", 45),
        ("PT1H2M3S", 3723),
        ("P1DT2H", 93600),
        ("P0D", None),
        ("garbage", None),
        (None, None),
    ],
)
def test_parse_duration(value, expected):
    assert parse_duration(value) == expected
