"""Saving videos without a key, completing them later, and preferences."""

from datetime import UTC, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import delete, select, update

from app.api.deps import get_optional_youtube_client, get_titles
from app.core.config import settings
from app.main import app
from app.models import Channel, TranscriptJob, UserChannel, Video
from app.services.youtube_api import YouTubeAPIError
from app.services.youtube_titles import YouTubeTitles, is_music_channel
from app.workers.details_worker import refresh_batch
from fakes import CHANNEL, VIDEO_A, VIDEO_B
from test_api import (  # noqa: F401
    VIDEOS,
    api,
    auth_headers,
    create_collection,
    user,
)


PREFERENCES = "/api/v1/setup/preferences"

pytestmark = pytest.mark.asyncio


class FakeTitles:
    """What YouTube tells every website about its videos."""

    def __init__(self):
        self.known = {
            VIDEO_A: ("First", "A channel", "/@AChannel"),
            VIDEO_B: ("Second", "SomebodyVEVO", "/channel/" + CHANNEL),
        }
        self.failing = False

    def __call__(self, request):
        if self.failing:
            return httpx.Response(500)
        video_id = parse_qs(urlsplit(request.url.params["url"]).query)["v"][0]
        if video_id not in self.known:
            return httpx.Response(400, text="Bad Request")
        title, author, path = self.known[video_id]
        return httpx.Response(
            200,
            json={
                "title": title,
                "author_name": author,
                "author_url": f"https://www.youtube.com{path}",
                "thumbnail_url": "https://i.ytimg.com/a.jpg",
            },
        )


@pytest_asyncio.fixture
async def titles(api):  # noqa: F811
    """No YouTube key, so only titles can be had."""
    fake = FakeTitles()
    async with httpx.AsyncClient(transport=httpx.MockTransport(fake)) as http:
        app.dependency_overrides[get_optional_youtube_client] = lambda: None
        app.dependency_overrides[get_titles] = lambda: YouTubeTitles(http)
        yield fake


async def add(api, headers, *urls):  # noqa: F811
    return await api.post(VIDEOS, headers=headers, json={"urls": list(urls)})


async def saved(api, headers):  # noqa: F811
    page = (await api.get(VIDEOS, headers=headers)).json()
    return {item["youtube_video_id"]: item for item in page["items"]}


async def jobs(session):
    rows = await session.scalars(
        select(Video.youtube_video_id).join(
            TranscriptJob, TranscriptJob.video_id == Video.id
        )
    )
    return sorted(rows)


async def test_saving_without_a_key(api, user, titles):  # noqa: F811
    headers = await auth_headers(api)

    added = await add(
        api, headers, VIDEO_A, VIDEO_B, "zzzzzzzzzzz", "nonsense"
    )

    assert added.json() == {
        "added_ids": [VIDEO_A, VIDEO_B],
        "already_saved_ids": [],
        "unavailable_ids": ["zzzzzzzzzzz"],
        "channel_unresolved_ids": [],
        "invalid": ["nonsense"],
    }
    first = (await saved(api, headers))[VIDEO_A]
    assert (first["title"], first["channel_title"]) == ("First", "A channel")
    assert first["duration_seconds"] is None

    again = await add(api, headers, VIDEO_A)
    assert again.json()["already_saved_ids"] == [VIDEO_A]

    titles.failing = True
    assert (await add(api, headers, VIDEO_A)).status_code == 503


async def test_the_rest_comes_with_a_key(
    api, user, titles, session, sessions, client  # noqa: F811
):
    headers = await auth_headers(api)
    await add(api, headers, VIDEO_A, VIDEO_B)
    names = select(Channel.youtube_channel_id).order_by(Channel.id)
    assert "@AChannel" in list(await session.scalars(names))

    assert await refresh_batch(sessions, client)
    assert not await refresh_batch(sessions, client)

    session.expire_all()
    # The one known only by its @name was replaced by the real one.
    assert list(await session.scalars(names)) == [CHANNEL]
    first = (await saved(api, headers))[VIDEO_A]
    assert (first["title"], first["duration_seconds"]) == ("A video", 3723)

    # Saving it again without the key loses nothing.
    await add(api, headers, VIDEO_A)
    assert (await saved(api, headers))[VIDEO_A]["duration_seconds"] == 3723


async def test_a_known_channel_is_used(api, user, titles, session):  # noqa: F811
    channel = Channel(
        youtube_channel_id="UC" + "y" * 22, title="Real", custom_url="@achannel"
    )
    session.add(channel)
    await session.commit()

    await add(api, await auth_headers(api), VIDEO_A)

    video = await session.scalar(select(Video))
    assert video.channel_id == channel.id


async def test_details_are_kept_under_a_month_old(
    session, sessions, client, youtube
):
    now = datetime.now(UTC)
    old, fresh = now - timedelta(days=26), now - timedelta(days=20)
    channel = Channel(
        youtube_channel_id=CHANNEL, title="Old name", updated_at=old
    )
    gone = Channel(
        youtube_channel_id="UC" + "z" * 22, title="Gone", updated_at=old
    )
    session.add_all([channel, gone])
    await session.flush()
    session.add_all(
        Video(
            youtube_video_id=name,
            channel_id=channel.id,
            title="Old",
            metadata_updated_at=when,
        )
        for name, when in (
            (VIDEO_A, old),
            (VIDEO_B, fresh),
            ("ggggggggggg", old),
        )
    )
    await session.commit()

    assert await refresh_batch(sessions, client)
    assert not await refresh_batch(sessions, client)

    session.expire_all()
    rows = await session.execute(
        select(Video.youtube_video_id, Video.title, Video.availability_status)
    )
    assert {row[0]: tuple(row[1:]) for row in rows} == {
        VIDEO_A: ("A video", "available"),
        VIDEO_B: ("Old", "available"),
        "ggggggggggg": ("Old", "unavailable"),
    }
    await session.refresh(channel)
    assert channel.title == "A channel"

    youtube.quota_exceeded = True
    await session.execute(update(Video).values(metadata_updated_at=old))
    await session.commit()
    with pytest.raises(YouTubeAPIError):
        await refresh_batch(sessions, client)


async def test_new_videos_get_transcripts_only_if_wanted(
    api, session, user, youtube, monkeypatch  # noqa: F811
):
    monkeypatch.setattr(settings, "gemini_api_key", "key")
    headers = await auth_headers(api)
    song, later = "s" * 11, "n" * 11
    youtube.add_video(song)
    youtube.videos[song]["snippet"]["categoryId"] = "10"
    youtube.add_video(later)

    off = await api.get(PREFERENCES, headers=headers)
    assert off.json() == {
        "automatic_transcripts": False,
        "hindi_letters": "english",
    }
    await add(api, headers, VIDEO_A)
    assert await jobs(session) == []

    on = {"automatic_transcripts": True}
    changed = await api.patch(PREFERENCES, headers=headers, json=on)
    assert changed.status_code == 204
    # One can be changed without the other.
    letters = {"hindi_letters": "hindi"}
    await api.patch(PREFERENCES, headers=headers, json=letters)
    now = await api.get(PREFERENCES, headers=headers)
    assert now.json() == {**on, **letters}
    bad = {"hindi_letters": "french"}
    refused = await api.patch(PREFERENCES, headers=headers, json=bad)
    assert refused.status_code == 422
    await add(api, headers, VIDEO_A, VIDEO_B, song)
    assert await jobs(session) == [VIDEO_B]

    # Without the Gemini key nothing should wait for it.
    monkeypatch.setattr(settings, "gemini_api_key", None)
    await add(api, headers, later)
    assert await jobs(session) == [VIDEO_B]
    assert (await api.get(PREFERENCES)).status_code == 401


async def test_videos_saved_from_a_channel_count_as_new(
    api, session, user, youtube, monkeypatch  # noqa: F811
):
    monkeypatch.setattr(settings, "gemini_api_key", "key")
    user.automatic_transcripts = True
    channel = Channel(youtube_channel_id=CHANNEL, title="A channel")
    session.add(channel)
    await session.flush()
    names = ["c" * 11, "d" * 11, "e" * 11]
    videos = [
        Video(
            youtube_video_id=name,
            channel_id=channel.id,
            title=name,
            duration_seconds=60,
        )
        for name in names
    ]
    session.add_all(
        [UserChannel(user_id=user.id, channel_id=channel.id), *videos]
    )
    await session.commit()
    for name in names:
        youtube.add_video(name)
    youtube.videos[names[1]]["snippet"]["categoryId"] = "10"
    ids = [video.id for video in videos]
    headers = await auth_headers(api)

    await api.put(f"{VIDEOS}/{ids[0]}", headers=headers)
    await api.put(f"{VIDEOS}/{ids[1]}", headers=headers)
    assert await jobs(session) == [names[0]]

    # Saving goes on even if YouTube can't say what kind of video it is.
    youtube.failing = "videos"
    mine = await create_collection(api, headers, "Mine")
    path = f"/api/v1/collections/{mine['id']}/videos/{ids[2]}"
    assert (await api.put(path, headers=headers)).status_code == 204
    assert await jobs(session) == [names[0], names[2]]

    # Not a second time for one that was there already.
    await session.execute(delete(TranscriptJob))
    await session.commit()
    await api.put(path, headers=headers)
    assert await jobs(session) == []


async def test_music_is_known_by_the_channel():
    assert is_music_channel("AdeleVEVO") and is_music_channel("Queen - Topic")
    assert not is_music_channel("Topic of the day")
