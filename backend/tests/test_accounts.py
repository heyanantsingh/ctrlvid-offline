"""Deleting an account, and what goes with it."""

import pytest
from sqlalchemy import func, select

from app.core import config
from app.core.config import settings
from app.models import (
    Channel,
    Collection,
    Transcript,
    User,
    UserChannel,
    Video,
    VideoLibrary,
)
from app.services.api_keys import save_key
from app.services.transcripts import Passage, save_transcript
from test_api import ME, api, auth_headers, user  # noqa: F401


pytestmark = pytest.mark.asyncio


@pytest.fixture(autouse=True)
def keys_file(monkeypatch, tmp_path):
    path = tmp_path / "keys.json"
    monkeypatch.setattr(config, "KEYS_FILE", path)
    monkeypatch.setitem(
        type(settings).model_config, "json_file", path
    )
    for name in ("youtube_api_key", "gemini_api_key", "ai_api_key"):
        monkeypatch.setattr(settings, name, None)
    return path


async def count(session, model):
    return await session.scalar(select(func.count()).select_from(model))


async def test_only_what_nobody_else_needs_is_deleted(
    api, session, user, keys_file  # noqa: F811
):
    other = User(email="two@example.com", password_hash="x")
    channels = [Channel(youtube_channel_id=c, title=c) for c in "abc"]
    session.add_all([other, *channels])
    await session.flush()
    mine, shared, followed = channels
    videos = [
        Video(youtube_video_id=name, channel_id=channel.id, title=name)
        for name, channel in (
            ("mine", mine), ("shared", shared), ("followed", followed)
        )
    ]
    session.add_all(videos)
    await session.flush()
    session.add_all(
        [VideoLibrary(user_id=user.id, video_id=v.id) for v in videos]
        + [
            VideoLibrary(user_id=other.id, video_id=videos[1].id),
            UserChannel(user_id=other.id, channel_id=followed.id),
            UserChannel(user_id=user.id, channel_id=mine.id),
            Collection(user_id=user.id, name="Mine"),
        ]
    )
    await save_transcript(session, user.id, videos[1].id, [Passage(0, "Hi")])
    await session.commit()
    save_key("gemini", "a-saved-key")
    headers = await auth_headers(api)

    assert (await api.delete(ME, headers=headers)).status_code == 204

    # Logged out as well. Real requests each have a session of their own.
    session.expunge_all()
    assert (await api.get(ME, headers=headers)).status_code == 401
    left = await session.scalars(select(Video.title).order_by(Video.title))
    assert list(left) == ["followed", "shared"]
    assert await count(session, Channel) == 2
    assert await count(session, Transcript) == 0
    assert await count(session, Collection) == 0
    # Someone else still uses it.
    assert "a-saved-key" in keys_file.read_text()


async def test_the_last_account_takes_the_keys_along(
    api, session, user, keys_file  # noqa: F811
):
    save_key("gemini", "a-saved-key")
    await api.delete(ME, headers=await auth_headers(api))
    assert await count(session, User) == 0
    assert "a-saved-key" not in keys_file.read_text()


async def test_needs_a_login(api, session, user):  # noqa: F811
    assert (await api.delete(ME)).status_code == 401
    assert await count(session, User) == 1
