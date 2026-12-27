from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest
import pytest_asyncio

from app.api.deps import (
    get_optional_youtube_client,
    get_query_embedder,
    get_youtube_client,
)
from app.core.config import settings
from app.core.database import get_db
from app.core.security import hash_password
from app.main import app
from app.models import Channel, User, UserChannel, Video, VideoLibrary
from app.workers.channel_worker import run_next_job
from fakes import CHANNEL, VIDEO_A, VIDEO_B


PASSWORD = "correct horse"
VIDEOS = "/api/v1/library/videos"
CHANNELS = "/api/v1/library/channels"
COLLECTIONS = "/api/v1/collections"
ME = "/api/v1/auth/me"

pytestmark = pytest.mark.asyncio


async def no_model(query):
    return None


@pytest_asyncio.fixture
async def api(session, client):
    app.dependency_overrides[get_db] = lambda: session
    app.dependency_overrides[get_youtube_client] = lambda: client
    app.dependency_overrides[get_optional_youtube_client] = lambda: client
    app.dependency_overrides[get_query_embedder] = lambda: no_model

    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as http:
        yield http

    app.dependency_overrides.clear()


@pytest_asyncio.fixture
async def user(session):
    user = User(email="one@example.com", password_hash=hash_password(PASSWORD))
    session.add(user)
    await session.commit()
    return user


async def log_in(api, email="one@example.com", password=PASSWORD):
    return await api.post(
        "/api/v1/auth/login", data={"username": email, "password": password}
    )


async def auth_headers(api, email="one@example.com"):
    token = (await log_in(api, email)).json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


async def test_login_ignores_email_case(api, user):
    assert (await log_in(api, " One@Example.com ")).status_code == 200

    response = await api.get(ME, headers=await auth_headers(api))

    assert response.json() == {"id": user.id, "email": "one@example.com"}


async def test_failed_logins_are_indistinguishable(api, user):
    wrong_password = await log_in(api, password="wrong")
    unknown_email = await log_in(api, "nobody@example.com")

    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()


async def test_logout_voids_existing_tokens(api, user):
    old = await auth_headers(api)

    assert (
        await api.post("/api/v1/auth/logout", headers=old)
    ).status_code == 204
    assert (await api.get(ME, headers=old)).status_code == 401
    new = await auth_headers(api)
    assert (await api.get(ME, headers=new)).status_code == 200


async def test_deactivated_user_is_locked_out(api, user, session):
    headers = await auth_headers(api)
    user.is_active = False
    await session.commit()

    assert (await api.get(ME, headers=headers)).status_code == 401
    assert (await log_in(api)).status_code == 401


@pytest.mark.parametrize(
    ("changes", "key"),
    [
        ({"exp": datetime.now(UTC) - timedelta(minutes=1)}, None),
        ({}, "a-different-secret-key-of-enough-length"),
    ],
    ids=["expired", "forged"],
)
async def test_bad_tokens_are_rejected(api, user, changes, key):
    payload = {
        "sub": str(user.id),
        "ver": user.token_version,
        "exp": datetime.now(UTC) + timedelta(minutes=5),
        **changes,
    }
    token = jwt.encode(payload, key or settings.secret_key, "HS256")

    response = await api.get(ME, headers={"Authorization": f"Bearer {token}"})

    assert response.status_code == 401


@pytest.mark.parametrize(
    ("method", "path"),
    [
        ("GET", ME),
        ("POST", "/api/v1/auth/logout"),
        ("GET", VIDEOS),
        ("POST", VIDEOS),
        ("DELETE", f"{VIDEOS}/1"),
        ("PUT", f"{VIDEOS}/1"),
        ("GET", CHANNELS),
        ("POST", CHANNELS),
        ("GET", f"{CHANNELS}/1"),
        ("GET", f"{CHANNELS}/videos"),
        ("GET", f"{CHANNELS}/1/videos"),
        ("POST", f"{CHANNELS}/1/sync"),
        ("DELETE", f"{CHANNELS}/1"),
        ("GET", "/api/v1/search?q=x"),
        ("GET", "/api/v1/videos/1/transcript"),
        ("PUT", "/api/v1/videos/1/transcript"),
        ("DELETE", "/api/v1/videos/1/transcript"),
        ("GET", COLLECTIONS),
        ("POST", COLLECTIONS),
        ("GET", f"{COLLECTIONS}/1"),
        ("PATCH", f"{COLLECTIONS}/1"),
        ("DELETE", f"{COLLECTIONS}/1"),
        ("GET", f"{COLLECTIONS}/1/videos"),
        ("PUT", f"{COLLECTIONS}/1/videos/1"),
        ("DELETE", f"{COLLECTIONS}/1/videos/1"),
    ],
)
async def test_login_is_required(api, method, path):
    body = {"urls": [VIDEO_A]} if method == "POST" else None

    assert (await api.request(method, path, json=body)).status_code == 401


async def test_add_list_and_remove(api, user):
    headers = await auth_headers(api)

    added = await api.post(
        VIDEOS,
        headers=headers,
        json={
            "urls": [
                f"https://youtu.be/{VIDEO_A}",
                "https://example.com/nope",
                VIDEO_B,
                "zzzzzzzzzzz",
                VIDEO_A,
            ]
        },
    )

    assert added.status_code == 200
    assert added.json() == {
        "added_ids": [VIDEO_A, VIDEO_B],
        "already_saved_ids": [],
        "unavailable_ids": ["zzzzzzzzzzz"],
        "channel_unresolved_ids": [],
        "invalid": ["https://example.com/nope"],
    }

    page = (await api.get(VIDEOS, headers=headers)).json()
    assert page["total"] == 2
    assert page["items"][0]["channel_title"] == "A channel"

    path = f"{VIDEOS}/{page['items'][0]['id']}"
    assert (await api.delete(path, headers=headers)).status_code == 204
    assert (await api.delete(path, headers=headers)).status_code == 404
    assert (await api.get(VIDEOS, headers=headers)).json()["total"] == 1


async def test_pages_do_not_overlap(api, user):
    headers = await auth_headers(api)
    await api.post(VIDEOS, headers=headers, json={"urls": [VIDEO_A, VIDEO_B]})

    seen = []
    for offset in (0, 1):
        page = await api.get(
            VIDEOS, headers=headers, params={"limit": 1, "offset": offset}
        )
        assert page.json()["total"] == 2
        seen += [item["youtube_video_id"] for item in page.json()["items"]]

    assert sorted(seen) == [VIDEO_A, VIDEO_B]


async def test_libraries_are_private(api, user, session):
    session.add(
        User(email="two@example.com", password_hash=hash_password(PASSWORD))
    )
    await session.commit()
    mine = await auth_headers(api)
    theirs = await auth_headers(api, "two@example.com")
    await api.post(VIDEOS, headers=mine, json={"urls": [VIDEO_A]})
    video_id = (await api.get(VIDEOS, headers=mine)).json()["items"][0]["id"]

    assert (await api.get(VIDEOS, headers=theirs)).json()["total"] == 0
    response = await api.delete(f"{VIDEOS}/{video_id}", headers=theirs)
    assert response.status_code == 404
    assert (await api.get(VIDEOS, headers=mine)).json()["total"] == 1


async def test_youtube_outage_gives_a_clear_error(api, user, youtube):
    headers = await auth_headers(api)
    youtube.failing = "videos"

    response = await api.post(
        VIDEOS, headers=headers, json={"urls": [VIDEO_A]}
    )

    assert response.status_code == 503
    assert "try again" in response.json()["detail"]


async def test_channel_lifecycle(api, user, youtube, sessions, client):
    headers = await auth_headers(api)
    youtube.add_uploads(3)

    added = await api.post(
        CHANNELS,
        headers=headers,
        json={
            "urls": [
                "https://www.youtube.com/@achannel",
                CHANNEL,
                "@nobody",
                "https://example.com/x",
            ]
        },
    )

    assert added.status_code == 200
    assert added.json() == {
        "added": ["A channel"],
        "already_saved": [],
        "not_found": ["@nobody"],
        "invalid": ["https://example.com/x"],
    }
    [channel] = (await api.get(CHANNELS, headers=headers)).json()
    assert channel["latest_import"]["status"] == "queued"

    assert await run_next_job(sessions, client)

    path = f"{CHANNELS}/{channel['id']}"
    channel = (await api.get(path, headers=headers)).json()
    assert channel["latest_import"]["status"] == "completed"
    assert channel["video_count"] == 3
    page = (await api.get(f"{path}/videos", headers=headers)).json()
    assert page["total"] == len(page["items"]) == 3
    # The two libraries stay separate.
    assert (await api.get(VIDEOS, headers=headers)).json()["total"] == 0

    assert (await api.post(f"{path}/sync", headers=headers)).status_code == 202
    assert (await api.delete(path, headers=headers)).status_code == 204
    assert (await api.get(CHANNELS, headers=headers)).json() == []
    # Removing the channel cancelled the sync that was still queued.
    assert not await run_next_job(sessions, client)


async def test_channels_are_private(api, user, session):
    session.add(
        User(email="two@example.com", password_hash=hash_password(PASSWORD))
    )
    await session.commit()
    mine = await auth_headers(api)
    theirs = await auth_headers(api, "two@example.com")
    await api.post(CHANNELS, headers=mine, json={"urls": [CHANNEL]})
    [channel] = (await api.get(CHANNELS, headers=mine)).json()
    path = f"{CHANNELS}/{channel['id']}"

    assert (await api.get(CHANNELS, headers=theirs)).json() == []
    for method, url in [
        ("GET", path),
        ("GET", f"{path}/videos"),
        ("POST", f"{path}/sync"),
        ("DELETE", path),
    ]:
        response = await api.request(method, url, headers=theirs)
        assert response.status_code == 404
    assert len((await api.get(CHANNELS, headers=mine)).json()) == 1


async def test_search(api, user):
    headers = await auth_headers(api)
    await api.post(VIDEOS, headers=headers, json={"urls": [VIDEO_A]})

    response = await api.get(
        "/api/v1/search", headers=headers, params={"q": "channel video"}
    )

    assert response.status_code == 200
    page = response.json()
    assert (page["total"], page["corrected"]) == (1, None)
    assert page["items"][0]["youtube_video_id"] == VIDEO_A
    assert page["items"][0]["matched_in"] == ["channel"]
    odd = await api.get(
        "/api/v1/search", headers=headers, params={"q": "a\x00b"}
    )
    assert odd.status_code == 200


async def test_latest_mixes_saved_channels_newest_first(api, session, user):
    other = User(email="two@example.com", password_hash="x")
    channels = [
        Channel(youtube_channel_id=key, title=key)
        for key in ("one", "two", "theirs", "unsaved")
    ]
    session.add_all([other, *channels])
    await session.flush()
    one, two, theirs, unsaved = (channel.id for channel in channels)

    def video(key, channel_id, day):
        published = day and datetime(2026, 1, day, tzinfo=UTC)
        row = Video(
            youtube_video_id=key,
            channel_id=channel_id,
            title=key,
            published_at=published,
        )
        session.add(row)
        return row

    video("undated", one, None)
    video("oldest", one, 1)
    video("middle", two, 2)
    video("newest", one, 3)
    video("theirs", theirs, 9)
    single = video("single", unsaved, 9)
    await session.flush()
    session.add_all(
        [
            UserChannel(user_id=user.id, channel_id=one),
            UserChannel(user_id=user.id, channel_id=two),
            UserChannel(user_id=other.id, channel_id=two),
            UserChannel(user_id=other.id, channel_id=theirs),
            # Saved on its own, so its channel isn't followed.
            VideoLibrary(user_id=user.id, video_id=single.id),
        ]
    )
    await session.commit()
    headers = await auth_headers(api)

    async def latest(**params):
        response = await api.get(
            f"{CHANNELS}/videos", headers=headers, params=params
        )
        page = response.json()
        return page["total"], [v["youtube_video_id"] for v in page["items"]]

    assert await latest() == (4, ["newest", "middle", "oldest", "undated"])
    assert await latest(limit=2, offset=1) == (4, ["middle", "oldest"])


async def test_save_a_video_from_a_channel(api, session, user, youtube):
    other = User(email="two@example.com", password_hash=hash_password(PASSWORD))
    channel = Channel(youtube_channel_id="mine", title="Mine")
    session.add_all([other, channel])
    await session.flush()
    session.add_all(
        [
            UserChannel(user_id=user.id, channel_id=channel.id),
            Video(youtube_video_id="v1", channel_id=channel.id, title="Clip"),
        ]
    )
    await session.commit()
    mine = await auth_headers(api)
    theirs = await auth_headers(api, "two@example.com")

    async def saved_flags():
        """The flag as every list reports it."""
        flags = []
        for path in (
            f"{CHANNELS}/videos",
            f"{CHANNELS}/{channel.id}/videos",
            "/api/v1/search?q=clip",
        ):
            page = (await api.get(path, headers=mine)).json()
            flags.append(page["items"][0]["saved"])
        return flags

    assert await saved_flags() == [False] * 3
    video_id = (await api.get(f"{CHANNELS}/videos", headers=mine)).json()[
        "items"
    ][0]["id"]
    path = f"{VIDEOS}/{video_id}"

    # Someone who doesn't follow the channel can't tell the video exists.
    refused = await api.put(path, headers=theirs)
    missing = await api.put(f"{VIDEOS}/999999", headers=theirs)
    assert refused.status_code == missing.status_code == 404
    assert refused.json() == missing.json()

    # Saving twice is fine, and never asks YouTube.
    for _ in range(2):
        assert (await api.put(path, headers=mine)).status_code == 204
    assert youtube.requests == []
    assert await saved_flags() == [True] * 3
    library = (await api.get(VIDEOS, headers=mine)).json()
    assert (library["total"], library["items"][0]["saved"]) == (1, True)

    assert (await api.delete(path, headers=mine)).status_code == 204
    assert await saved_flags() == [False] * 3


@pytest_asyncio.fixture
async def clips(session, user):
    """Two videos on a channel the user follows; neither is saved."""
    channel = Channel(youtube_channel_id="mine", title="Mine")
    session.add(channel)
    await session.flush()
    videos = [
        Video(
            youtube_video_id=name,
            channel_id=channel.id,
            title=name,
            thumbnail_url=f"{name}.jpg",
        )
        for name in ("clip1", "clip2")
    ]
    session.add_all(
        [UserChannel(user_id=user.id, channel_id=channel.id), *videos]
    )
    await session.commit()
    return [video.id for video in videos]


async def create_collection(api, headers, name):
    response = await api.post(
        COLLECTIONS, headers=headers, json={"name": name}
    )
    assert response.status_code == 201
    return response.json()


async def test_search_within_a_collection(api, session, user, clips):
    headers = await auth_headers(api)
    mine = await create_collection(api, headers, "Mine")
    await api.put(
        f"{COLLECTIONS}/{mine['id']}/videos/{clips[0]}", headers=headers
    )
    stranger = User(
        email="two@example.com", password_hash=hash_password(PASSWORD)
    )
    session.add(stranger)
    await session.commit()

    async def find(collection_id, headers=headers):
        page = await api.get(
            "/api/v1/search",
            headers=headers,
            params={"q": "clip", "collection_id": collection_id},
        )
        return [item["id"] for item in page.json()["items"]]

    assert await find(mine["id"]) == [clips[0]]
    assert await find(999_999) == []
    theirs = await auth_headers(api, "two@example.com")
    assert await find(mine["id"], theirs) == []


async def test_collection_lifecycle(api, clips):
    headers = await auth_headers(api)
    cooking = await create_collection(api, headers, "  Cooking ")
    await create_collection(api, headers, "ai")
    path = f"{COLLECTIONS}/{cooking['id']}"

    assert cooking == {
        "id": cooking["id"],
        "name": "Cooking",
        "video_count": 0,
        "thumbnail_url": None,
    }

    for video_id in (*clips, clips[0]):  # Adding twice is fine.
        added = await api.put(f"{path}/videos/{video_id}", headers=headers)
        assert added.status_code == 204

    listed = (await api.get(COLLECTIONS, headers=headers)).json()
    assert [(c["name"], c["video_count"]) for c in listed] == [
        ("ai", 0),
        ("Cooking", 2),
    ]
    assert listed[1]["thumbnail_url"] in ("clip1.jpg", "clip2.jpg")

    renamed = await api.patch(path, headers=headers, json={"name": "Baking"})
    assert (renamed.json()["name"], renamed.json()["video_count"]) == (
        "Baking",
        2,
    )

    # Taking a video out, or deleting the collection, keeps it saved.
    video = f"{path}/videos/{clips[0]}"
    assert (await api.delete(video, headers=headers)).status_code == 204
    assert (await api.delete(video, headers=headers)).status_code == 404
    page = (await api.get(f"{path}/videos", headers=headers)).json()
    assert (page["total"], page["items"][0]["id"]) == (1, clips[1])
    assert (await api.delete(path, headers=headers)).status_code == 204
    assert (await api.get(path, headers=headers)).status_code == 404
    assert (await api.get(VIDEOS, headers=headers)).json()["total"] == 2


async def test_collections_hold_only_saved_videos(api, clips):
    headers = await auth_headers(api)
    first = await create_collection(api, headers, "First")
    second = await create_collection(api, headers, "Second")
    video_id = clips[0]

    async def state():
        """How every list describes the video."""
        found = set()
        for path in (f"{CHANNELS}/videos", "/api/v1/search?q=clip1"):
            items = (await api.get(path, headers=headers)).json()["items"]
            [item] = [item for item in items if item["id"] == video_id]
            found.add((item["saved"], tuple(sorted(item["collection_ids"]))))
        [only] = found
        return only

    assert await state() == (False, ())

    for collection in (first, second):
        await api.put(
            f"{COLLECTIONS}/{collection['id']}/videos/{video_id}",
            headers=headers,
        )
    assert await state() == (True, (first["id"], second["id"]))

    await api.delete(f"{VIDEOS}/{video_id}", headers=headers)
    assert await state() == (False, ())

    # Saving it again doesn't bring back the collections it was in.
    await api.put(f"{VIDEOS}/{video_id}", headers=headers)
    assert await state() == (True, ())


async def test_collection_names(api, user, session):
    headers = await auth_headers(api)
    await create_collection(api, headers, "Cooking")
    other = await create_collection(api, headers, "संगीत 音乐")
    path = f"{COLLECTIONS}/{other['id']}"

    for name in ("", "   ", "x" * 121, "two\nlines", "nul\x00"):
        for method, url in (("POST", COLLECTIONS), ("PATCH", path)):
            response = await api.request(
                method, url, headers=headers, json={"name": name}
            )
            assert response.status_code == 422

    taken = [
        await api.post(COLLECTIONS, headers=headers, json={"name": "COOKING"}),
        await api.patch(path, headers=headers, json={"name": "cooking"}),
    ]
    assert [response.status_code for response in taken] == [409, 409]
    assert (await api.get(path, headers=headers)).json() == other

    # Changing only the case of its own name is allowed.
    again = await api.patch(path, headers=headers, json={"name": other["name"]})
    assert again.status_code == 200

    session.add(
        User(email="two@example.com", password_hash=hash_password(PASSWORD))
    )
    await session.commit()
    theirs = await auth_headers(api, "two@example.com")
    await create_collection(api, theirs, "Cooking")


async def test_collections_are_private(api, clips, session):
    session.add(
        User(email="two@example.com", password_hash=hash_password(PASSWORD))
    )
    await session.commit()
    mine = await auth_headers(api)
    theirs = await auth_headers(api, "two@example.com")
    collection = await create_collection(api, mine, "Mine")
    path = f"{COLLECTIONS}/{collection['id']}"
    await api.put(f"{path}/videos/{clips[0]}", headers=mine)

    assert (await api.get(COLLECTIONS, headers=theirs)).json() == []
    for method, url, body in (
        ("GET", path, None),
        ("PATCH", path, {"name": "Stolen"}),
        ("DELETE", path, None),
        ("GET", f"{path}/videos", None),
        ("PUT", f"{path}/videos/{clips[1]}", None),
        ("DELETE", f"{path}/videos/{clips[0]}", None),
    ):
        refused = await api.request(method, url, headers=theirs, json=body)
        missing = await api.request(
            method,
            url.replace(path, f"{COLLECTIONS}/999999"),
            headers=theirs,
            json=body,
        )
        assert refused.status_code == 404
        assert refused.json() == missing.json()

    # Nor can their own collection reveal a video they can't see.
    own = await create_collection(api, theirs, "Theirs")
    hidden = await api.put(
        f"{COLLECTIONS}/{own['id']}/videos/{clips[0]}", headers=theirs
    )
    assert hidden.status_code == 404

    # Removing their copy of a video leaves my collection alone.
    await api.post(VIDEOS, headers=theirs, json={"urls": [VIDEO_A]})
    [saved] = (await api.get(VIDEOS, headers=theirs)).json()["items"]
    await api.post(VIDEOS, headers=mine, json={"urls": [VIDEO_A]})
    await api.put(f"{path}/videos/{saved['id']}", headers=mine)
    listed = (await api.get(VIDEOS, headers=theirs)).json()["items"]
    assert listed[0]["collection_ids"] == []
    await api.delete(f"{VIDEOS}/{saved['id']}", headers=theirs)
    summary = (await api.get(path, headers=mine)).json()
    assert summary["video_count"] == 2
