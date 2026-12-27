import pytest

from app.models import Channel, User, Video, VideoLibrary
from app.core.security import hash_password
from app.services.transcripts import Passage, parse_transcript
from test_api import (  # noqa: F401
    PASSWORD,
    api,
    auth_headers,
    clips,
    user,
)


SRT = """1
00:00:01,000 --> 00:00:04,000
<i>Welcome</i> back &amp; hello

2
00:00:40,500 --> 00:00:44,000
Chop 3 onions
12

3
01:02:03,000 --> 01:02:05,000
Goodbye
"""
VTT = """WEBVTT - Some title
Kind: captions

NOTE made by
hand

STYLE
::cue { color: red }

intro
00:01.000 --> 00:04.000 align:start position:0%
<v Anna>Welcome<00:00:02.000><c> back</c>

00:04.000 --> 00:06.000
Welcome back
to the show
"""


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        (
            SRT,
            [
                (1, "Welcome back & hello"),
                (40, "Chop 3 onions 12"),
                (3723, "Goodbye"),
            ],
        ),
        # Scrolling captions repeat the line before; Windows line endings.
        (
            "\ufeff" + VTT.replace("\n", "\r\n"),
            [(1, "Welcome back to the show")],
        ),
        # What YouTube Studio exports.
        (
            "0:00:00.599,0:00:04.160\nHello\n\n0:00:31.000,0:00:33.000\nBye",
            [(0, "Hello"), (31, "Bye")],
        ),
        # Copied from YouTube's transcript panel.
        (
            "0:00\nHello\n0:04\n4 seconds\nthere\n1:05\n"
            "1 minute, 5 seconds\n10 seconds\nlater",
            [(0, "Hello there"), (65, "10 seconds later")],
        ),
        ("[0:00] Hello\n(1:00:00) - Bye", [(0, "Hello"), (3600, "Bye")]),
        # Times that aren't positions in the video stay in the text.
        ("Meet at\n10:30 or later", [(None, "Meet at 10:30 or later")]),
        ("10:30 start\n9:15 before", [(None, "10:30 start 9:15 before")]),
        # No spaces are added inside Chinese; Hindi has them.
        ("0:00\n今天我们\n0:02\n做饭", [(0, "今天我们做饭")]),
        ("0:00\nआज हम\n0:02\nखाना", [(0, "आज हम खाना")]),
        ("nul\x00char", [(None, "nul char")]),
        ("", []),
        ("0:00\n0:01\n", []),
        ("WEBVTT\n\n00:01.000 --> 00:02.000\n\n", []),
    ],
)
def test_parse(text, expected):
    assert parse_transcript(text) == [Passage(*item) for item in expected]


def test_long_text_is_split_without_losing_any():
    words = [f"word{n}" for n in range(500)]
    passages = parse_transcript(" ".join(words))
    assert max(len(p.text) for p in passages) <= 300
    assert " ".join(p.text for p in passages).split() == words

    chinese = "学" * 1000
    passages = parse_transcript(chinese)
    assert max(len(p.text) for p in passages) <= 300
    assert "".join(p.text for p in passages) == chinese


def transcript(video_id):
    return f"/api/v1/videos/{video_id}/transcript"


@pytest.mark.asyncio
async def test_transcript_lifecycle(api, clips):  # noqa: F811
    headers = await auth_headers(api)
    path = transcript(clips[0])

    async def read():
        body = (await api.get(path, headers=headers)).json()
        return body["video"]["has_transcript"], body["passages"]

    async def put(text):
        response = await api.put(path, headers=headers, json={"text": text})
        return response.status_code

    assert await read() == (False, [])
    assert (await api.delete(path, headers=headers)).status_code == 404

    assert await put(SRT) == 204
    has_transcript, passages = await read()
    assert has_transcript and len(passages) == 3
    assert passages[0] == {"start_seconds": 1, "text": "Welcome back & hello"}

    # A new one replaces the old one; an empty one is refused.
    assert await put("Only this") == 204
    assert await put(" \n 0:00\n0:01") == 422
    assert await put("x" * 1_000_001) == 422
    only = [{"start_seconds": None, "text": "Only this"}]
    assert await read() == (True, only)

    assert (await api.delete(path, headers=headers)).status_code == 204
    assert await read() == (False, [])


@pytest.mark.asyncio
async def test_search_finds_what_is_said(api, clips):  # noqa: F811
    headers = await auth_headers(api)
    await api.put(
        transcript(clips[0]),
        headers=headers,
        json={
            "text": "0:05\nFirst the onions\n1:10\nNow fry the onions with "
            "turmeric\n2:20\n然后加入酱油\n3:30\nफिर नमक डालो"
        },
    )

    async def search(query):
        response = await api.get(
            "/api/v1/search", headers=headers, params={"q": query}
        )
        return response.json()

    # The moment with the most of the words, not just the first.
    page = await search("turmeric onion")
    [hit] = page["items"]
    assert (page["total"], hit["id"]) == (1, clips[0])
    assert hit["matched_in"] == ["transcript"]
    assert hit["snippet"] is None
    assert hit["spoken"] == {
        "start_seconds": 70,
        "snippet": "Now fry the onions with turmeric",
            "times": [70],
    }

    # Another form of a word, and words inside Chinese and Hindi.
    for query, start in (("frying", 70), ("酱油", 140), ("नमक", 210)):
        [hit] = (await search(query))["items"]
        assert hit["spoken"]["start_seconds"] == start
        assert hit["spoken"]["snippet"]

    # The title and the transcript can each have some of the words.
    page = await search("clip1 onions")
    assert page["items"][0]["matched_in"] == ["title", "transcript"]
    assert (await search("clip2 onions"))["total"] == 0

    # Titles still come first.
    await api.put(
        transcript(clips[0]), headers=headers, json={"text": "clip2 clip2"}
    )
    items = (await search("clip2"))["items"]
    assert [item["id"] for item in items] == [clips[1], clips[0]]
    assert items[0]["spoken"] is None


@pytest.mark.asyncio
async def test_transcripts_are_private(api, clips, session):  # noqa: F811
    other = User(email="two@example.com", password_hash=hash_password(PASSWORD))
    channel = Channel(youtube_channel_id="shared", title="Shared")
    session.add_all([other, channel])
    await session.flush()
    shared = Video(
        youtube_video_id="both", channel_id=channel.id, title="Shared video"
    )
    session.add(shared)
    await session.flush()
    session.add(VideoLibrary(user_id=other.id, video_id=shared.id))
    await session.commit()
    video_id = shared.id
    mine = await auth_headers(api)
    theirs = await auth_headers(api, "two@example.com")
    path = transcript(video_id)
    text = {"text": "zanzibar"}

    # I can't see the video, so it looks the same as one that isn't there.
    for method in ("GET", "PUT", "DELETE"):
        body = text if method == "PUT" else None
        refused = await api.request(method, path, headers=mine, json=body)
        missing = await api.request(
            method, transcript(999999), headers=mine, json=body
        )
        assert refused.status_code == missing.status_code == 404
        assert refused.json() == missing.json()

    assert (await api.put(path, headers=theirs, json=text)).status_code == 204

    # Now we both have the video, but the transcript is still only theirs.
    me = (await api.get("/api/v1/auth/me", headers=mine)).json()
    session.add(VideoLibrary(user_id=me["id"], video_id=video_id))
    await session.commit()

    def search(headers, query):
        return api.get(f"/api/v1/search?q={query}", headers=headers)

    body = (await api.get(path, headers=mine)).json()
    assert (body["video"]["has_transcript"], body["passages"]) == (False, [])
    assert (await search(mine, "zanzibar")).json()["total"] == 0
    assert (await search(theirs, "zanzibar")).json()["total"] == 1
    [hit] = (await search(mine, "shared")).json()["items"]
    assert (hit["has_transcript"], hit["spoken"]) == (False, None)

    # Mine doesn't touch theirs.
    await api.put(path, headers=mine, json={"text": "timbuktu"})
    await api.delete(path, headers=mine)
    assert (await search(theirs, "zanzibar")).json()["total"] == 1
