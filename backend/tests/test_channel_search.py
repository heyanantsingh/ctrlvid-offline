"""Finding channels on YouTube by name, link or @name."""

import pytest
from sqlalchemy import func, select

from app.models import UserChannel
from fakes import CHANNEL
from test_api import CHANNELS, api, auth_headers, user  # noqa: F401


pytestmark = pytest.mark.asyncio


async def search(api, headers, wanted):  # noqa: F811
    return await api.get(
        f"{CHANNELS}/search", params={"q": wanted}, headers=headers
    )


def asked(youtube):
    return [resource for resource, _ in youtube.requests]


async def test_by_name(api, user, session, youtube):  # noqa: F811
    headers = await auth_headers(api)

    found = await search(api, headers, "  a channel ")

    assert found.json() == {
        "channels": [
            {
                "youtube_channel_id": CHANNEL,
                "title": "A channel",
                "handle": "@achannel",
                "description": "About it",
                "thumbnail_url": None,
                "subscribers": 1200,
            }
        ],
        "not_found": [],
        "by_name": True,
    }
    assert asked(youtube) == ["search", "channels"]
    # Looking isn't following.
    assert await session.scalar(select(func.count(UserChannel.id))) == 0

    nothing = await search(api, headers, "nothing like it")
    assert nothing.json()["channels"] == []


async def test_links_do_not_use_up_searches(api, user, youtube):  # noqa: F811
    headers = await auth_headers(api)

    found = await search(api, headers, f"@achannel, {CHANNEL} @nobody")

    body = found.json()
    assert [one["title"] for one in body["channels"]] == ["A channel"]
    assert (body["not_found"], body["by_name"]) == (["@nobody"], False)
    assert "search" not in asked(youtube)


async def test_hidden_subscribers(api, user, youtube):  # noqa: F811
    youtube.channels[CHANNEL]["statistics"] = {
        "subscriberCount": "0",
        "hiddenSubscriberCount": True,
    }
    found = await search(api, await auth_headers(api), CHANNEL)
    assert found.json()["channels"][0]["subscribers"] is None


@pytest.mark.parametrize(
    ("wanted", "message"),
    [
        ("  ", "Type a channel's name"),
        ("https://youtu.be/dQw4w9WgXcQ", "isn't a link to a YouTube channel"),
        (" ".join(f"@c{n}" for n in range(51)), "up to 50 at a time"),
    ],
)
async def test_what_cannot_be_searched(
    api, user, youtube, wanted, message  # noqa: F811
):
    response = await search(api, await auth_headers(api), wanted)
    assert response.status_code == 422
    assert message in response.json()["detail"]
    assert youtube.requests == []


async def test_when_searches_are_used_up(api, user, youtube):  # noqa: F811
    headers = await auth_headers(api)
    youtube.quota_exceeded = True
    response = await search(api, headers, "a channel")
    assert response.status_code == 503
    assert "link or @name instead" in response.json()["detail"]


async def test_needs_a_login(api, youtube):  # noqa: F811
    assert (await search(api, {}, "a channel")).status_code == 401
    assert youtube.requests == []
