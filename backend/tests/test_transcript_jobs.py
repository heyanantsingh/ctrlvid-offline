import json
from datetime import UTC, datetime, timedelta

import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select

from app.core.config import settings
from app.models import (
    Channel,
    Transcript,
    TranscriptJob,
    User,
    UserChannel,
    Video,
    VideoLibrary,
)
from app.services.transcriber import (
    Part,
    Transcriber,
    TranscriberError,
    read_lines,
)
from app.services.transcript_jobs import claim_next, get_overview
from app.services.transcripts import Passage, get_passages, save_transcript
from app.workers.transcript_worker import MAX_ATTEMPTS, transcribe_next_part
from test_api import api, auth_headers, user  # noqa: F401


ALL = "/api/v1/library/transcripts"


class FakeGemini:
    """Transcribes like Gemini, and remembers which parts it was sent."""

    def __init__(self):
        self.requests = []
        self.reply = None
        self.meanwhile = None

    async def __call__(self, request):
        body = json.loads(request.content)
        video = body["input"][0]
        start, end = (
            int(video["processing"][key][:-1])
            for key in ("start_offset", "end_offset")
        )
        self.requests.append((video["uri"][-11:-6], start, end))
        self.told = body["input"][1]["text"]

        if self.meanwhile:
            await self.meanwhile()
        if self.reply:
            return self.reply
        # One line every 100 seconds.
        return written(
            "\n".join(
                f"[{time // 60}:{time % 60:02}] Words at {time}"
                for time in range(start, end, 100)
            )
        )

    def client(self):
        return Transcriber(
            "key", httpx.AsyncClient(transport=httpx.MockTransport(self))
        )


def written(text, status="completed"):
    return httpx.Response(
        200,
        json={
            "status": status,
            "steps": [
                {"type": "thought", "signature": "x"},
                {
                    "type": "model_output",
                    "content": [{"type": "text", "text": text}],
                },
            ],
        },
    )


def refused(status, message="No"):
    return httpx.Response(status, json={"error": {"message": message}})


@pytest.fixture
def gemini():
    return FakeGemini()


@pytest.fixture(autouse=True)
def key(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "key")
    # Tried in tests of its own.
    monkeypatch.setattr(settings, "gemini_backup_model", "")


@pytest_asyncio.fixture
async def videos(session, user):  # noqa: F811
    """Saved: a long, a short and a live video. From a channel: another."""
    channel = Channel(youtube_channel_id="c", title="C")
    followed = Channel(youtube_channel_id="d", title="D")
    session.add_all([channel, followed])
    await session.flush()
    made = {
        name: Video(
            youtube_video_id=f"{name}xxxxxx",
            channel_id=(followed if name == "chann" else channel).id,
            title=name,
            duration_seconds=length,
        )
        for name, length in {
            "long1": 750,
            "short": 90,
            "live1": None,
            "chann": 60,
        }.items()
    }
    session.add_all(made.values())
    await session.flush()
    session.add(UserChannel(user_id=user.id, channel_id=followed.id))
    session.add_all(
        VideoLibrary(user_id=user.id, video_id=video.id)
        for name, video in made.items()
        if name != "chann"
    )
    await session.commit()
    return made


async def jobs(session):
    rows = await session.scalars(
        select(TranscriptJob)
        .order_by(TranscriptJob.id)
        .execution_options(populate_existing=True)
    )
    return list(rows)


async def add_job(session, user, video, **values):  # noqa: F811
    job = TranscriptJob(user_id=user.id, video_id=video.id, **values)
    session.add(job)
    await session.commit()
    return job


@pytest.mark.parametrize(
    ("text", "start", "end", "lines", "sure"),
    [
        ("[00:00] Hi\n[00:15] there", 0, 60, [(0, "Hi"), (15, "there")], True),
        # Minutes past an hour, hours, and hours left out.
        ("[61:40] a", 3600, 3800, [(3700, "a")], True),
        ("[1:01:40] a", 3600, 3800, [(3700, "a")], True),
        ("[01:40] a\n[02:00] b", 3600, 3800, [(3700, "a"), (3720, "b")], True),
        ("[11:40] a\n[12:00] b", 4200, 4400, [(4300, "a"), (4320, "b")], True),
        # Counted from where the part starts, or from somewhere else.
        ("[00:00] a\n[01:30] b", 600, 750, [(600, "a"), (690, "b")], True),
        ("[90:00] a\n[91:30] b", 9600, 9750, [(9600, "a"), (9690, "b")], True),
        # One odd time, one that goes back, and one just past the end.
        ("[10:05] a\n[59:00] b\n[10:02] c", 600, 700,
         [(605, "a"), (605, "b"), (605, "c")], True),
        ("[10:02] a\n[11:03] b", 600, 660, [(602, "a"), (660, "b")], True),
        ("Sure!\n[00:01] a\nmore\n\n[00:02]", 0, 60, [(1, "a more")], True),
        ("[00:01:  a\n[00:09]b", 0, 60, [(1, "a"), (9, "b")], True),
        # Times that ran off, and minutes left out.
        ("[10:00] a\n[15:00] b\n[20:00] c", 600, 700,
         [(600, "a"), (650, "b"), (700, "c")], False),
        ("[00:00] a\n[04:50] b", 0, 300, [(0, "a"), (290, "b")], False),
        ("[00:00] a", 0, 300, [(0, "a")], False),
        ("NO_SPEECH", 0, 300, [], True),
        ("[00:00] NO_SPEECH", 0, 300, [], True),
        ("I can't do that.", 0, 60, None, False),
        ("", 0, 60, None, False),
    ],
)
def test_reading_what_was_written(text, start, end, lines, sure):
    assert read_lines(text, start, end) == (lines, sure)


@pytest.mark.asyncio
async def test_a_video_is_done_in_parts(sessions, session, user, videos, gemini):  # noqa: F811
    await add_job(session, user, videos["long1"])

    assert await transcribe_next_part(sessions, gemini.client())
    [job] = await jobs(session)
    assert (job.done_seconds, job.claim_token) == (300, None)
    assert await get_passages(session, user.id, videos["long1"].id) == []

    while await transcribe_next_part(sessions, gemini.client()):
        pass

    assert gemini.requests == [
        ("long1", 0, 300), ("long1", 300, 600), ("long1", 600, 750),
    ]
    assert await jobs(session) == []
    passages = await get_passages(session, user.id, videos["long1"].id)
    assert passages == [
        Passage(time, f"Words at {time}") for time in range(0, 750, 100)
    ]
    assert await session.scalar(select(Transcript.by_ai)) is True


@pytest.mark.asyncio
async def test_a_short_rest_is_not_a_part_of_its_own(
    sessions, session, user, videos, gemini  # noqa: F811
):
    videos["short"].duration_seconds = 340
    await add_job(session, user, videos["short"])
    await transcribe_next_part(sessions, gemini.client())
    assert gemini.requests == [("short", 0, 340)]


@pytest.mark.asyncio
async def test_the_least_work_goes_first(
    sessions, session, user, videos, gemini  # noqa: F811
):
    await add_job(session, user, videos["long1"])
    await transcribe_next_part(sessions, gemini.client())
    await add_job(session, user, videos["short"])

    while await transcribe_next_part(sessions, gemini.client()):
        pass

    assert [name for name, *_ in gemini.requests] == [
        "long1", "short", "long1", "long1",
    ]


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("message", "reason"),
    [
        ("Quota exceeded: requests_per_day", "today"),
        ("Quota exceeded. Please retry in 7.5s.", "for now"),
        ("Quota exceeded", "for now"),
    ],
)
async def test_a_limit_holds_up_everything(
    sessions, session, user, videos, gemini, message, reason  # noqa: F811
):
    await add_job(session, user, videos["long1"], done_seconds=300,
                  lines=[[0, "Kept"]])
    await add_job(session, user, videos["short"])
    gemini.reply = refused(429, message)

    assert await transcribe_next_part(sessions, gemini.client())
    assert not await transcribe_next_part(sessions, gemini.client())

    waiting = await jobs(session)
    soon = datetime.now(UTC) + timedelta(minutes=4)
    assert all(job.resume_at > soon and not job.failed for job in waiting)
    assert waiting[0].lines == [[0, "Kept"]]
    overview = await get_overview(session, user.id)
    assert (overview.waiting, overview.resume_at) == (2, waiting[0].resume_at)
    assert reason in overview.problem


@pytest.mark.asyncio
async def test_a_wrong_key_holds_up_everything(
    sessions, session, user, videos, gemini  # noqa: F811
):
    await add_job(session, user, videos["short"])
    gemini.reply = httpx.Response(
        400, json=[{"error": {"message": "API key not valid."}}]
    )
    await transcribe_next_part(sessions, gemini.client())
    [job] = await jobs(session)
    assert "Settings page" in job.last_error and not job.failed


@pytest.mark.asyncio
async def test_a_busy_service_is_tried_again_in_smaller_parts(
    sessions, session, user, videos, gemini  # noqa: F811
):
    await add_job(session, user, videos["long1"])
    await add_job(session, user, videos["short"])

    for reply in (refused(503), written("[0:01] cut", "incomplete")):
        gemini.reply = reply
        await transcribe_next_part(sessions, gemini.client())

    # Both failed once, so neither is ready.
    assert not await transcribe_next_part(sessions, gemini.client())
    long_job, _ = await jobs(session)
    assert (long_job.attempt_count, long_job.failed) == (1, False)

    long_job.resume_at = None
    await session.commit()
    gemini.reply = None
    await transcribe_next_part(sessions, gemini.client())
    assert gemini.requests[-1] == ("long1", 0, 150)

    long_job.attempt_count = MAX_ATTEMPTS
    await session.commit()
    gemini.reply = refused(500)
    await transcribe_next_part(sessions, gemini.client())
    assert (await jobs(session))[0].failed


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("main", "backup", "reason"),
    [
        (503, 200, None),
        (429, 200, None),
        # The first problem says best how long to wait.
        (429, 503, "limit"),
        (503, None, "unavailable"),
        # Another model wouldn't help.
        (403, "unused", "not_public"),
        (200, "unused", None),
    ],
)
async def test_a_backup_model_steps_in(monkeypatch, main, backup, reason):
    monkeypatch.setattr(settings, "gemini_model", "main")
    monkeypatch.setattr(settings, "gemini_backup_model", "backup")
    asked = []

    def answer(request):
        model = json.loads(request.content)["model"]
        asked.append(model)
        status = main if model == "main" else backup
        if status is None:
            raise httpx.ReadTimeout("slow")
        return written("[0:01] Hi") if status == 200 else refused(status)

    http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    transcriber = Transcriber("key", http)

    if reason:
        with pytest.raises(TranscriberError) as caught:
            await transcriber.transcribe("v", 0, 60)
        assert caught.value.reason == reason
    else:
        assert await transcriber.transcribe("v", 0, 60) == Part([(1, "Hi")])
    assert asked == (["main"] if backup == "unused" else ["main", "backup"])


@pytest.mark.asyncio
async def test_a_doubtful_transcript_is_made_again(
    sessions, session, user, videos, gemini  # noqa: F811
):
    await add_job(session, user, videos["long1"])
    gemini.reply = written("[0:00] Only this")

    for _ in range(3):
        await transcribe_next_part(sessions, gemini.client())

    # Smaller parts leave less room for mistakes. In the end it's accepted.
    assert gemini.requests == [
        ("long1", 0, 300), ("long1", 0, 150), ("long1", 0, 150),
    ]
    [job] = await jobs(session)
    assert (job.done_seconds, job.lines) == (150, [[0, "Only this"]])
    assert (job.attempt_count, job.last_error) == (0, None)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reply", "problem"),
    [
        (refused(403), "may be private"),
        (refused(400), "couldn't process"),
        (written("NO_SPEECH"), "Nobody seems to speak"),
    ],
)
async def test_hopeless_videos_are_given_up_on(
    sessions, session, user, videos, gemini, reply, problem  # noqa: F811
):
    await add_job(session, user, videos["short"])
    gemini.reply = reply
    await transcribe_next_part(sessions, gemini.client())
    [job] = await jobs(session)
    assert job.failed and problem in job.last_error
    assert not await transcribe_next_part(sessions, gemini.client())
    assert (await get_overview(session, user.id)).waiting == 0


@pytest.mark.asyncio
async def test_cancelled_while_working(
    sessions, session, user, videos, gemini, api  # noqa: F811
):
    """Pasting one meanwhile counts, and AI doesn't replace it."""
    headers = await auth_headers(api)
    url = f"/api/v1/videos/{videos['short'].id}/transcript"
    assert (await api.post(f"{url}/job", headers=headers)).status_code == 202

    async def paste():
        working = (await api.get(url, headers=headers)).json()
        assert working["video"]["transcript_job"]["state"] == "working"
        await api.put(url, headers=headers, json={"text": "Mine"})

    gemini.meanwhile = paste
    await transcribe_next_part(sessions, gemini.client())

    after = (await api.get(url, headers=headers)).json()
    assert [p["text"] for p in after["passages"]] == ["Mine"]
    assert after["by_ai"] is False
    assert after["video"]["transcript_job"] is None


@pytest.mark.asyncio
async def test_a_stopped_worker_is_replaced(session, user, videos):  # noqa: F811
    job = await add_job(
        session, user, videos["short"], claim_token="old",
        lease_until=datetime.now(UTC) + timedelta(minutes=1),
    )
    assert await claim_next(session) is None

    job.lease_until = datetime.now(UTC) - timedelta(minutes=1)
    await session.commit()
    claimed, _ = await claim_next(session)
    assert claimed.claim_token != "old"


@pytest.mark.asyncio
async def test_videos_no_longer_in_the_library_wait(
    sessions, session, user, videos, gemini  # noqa: F811
):
    stranger = User(email="two@example.com", password_hash="x")
    session.add(stranger)
    await session.flush()
    await add_job(session, stranger, videos["short"])
    assert not await transcribe_next_part(sessions, gemini.client())


@pytest.mark.asyncio
async def test_getting_all(api, session, user, videos):  # noqa: F811
    headers = await auth_headers(api)
    before = (await api.get(ALL, headers=headers)).json()
    # Not the live one, or the one from a channel.
    assert before == {
        "ready": True, "missing": 2, "waiting": 0,
        "resume_at": None, "problem": None,
    }

    assert (await api.post(ALL, headers=headers)).status_code == 202
    assert (await api.post(ALL, headers=headers)).status_code == 202
    added = await jobs(session)
    assert {job.video_id for job in added} == {
        videos["long1"].id, videos["short"].id,
    }

    # One given up on stays that way until asked for by itself.
    added[0].failed = True
    added[1].resume_at = datetime.now(UTC) + timedelta(hours=1)
    await session.commit()
    await api.post(ALL, headers=headers)
    first, second = await jobs(session)
    assert first.failed and second.resume_at is None

    page = await api.get("/api/v1/library/videos", headers=headers)
    states = {
        v["title"]: v["transcript_job"] and v["transcript_job"]["state"]
        for v in page.json()["items"]
    }
    assert sorted(filter(None, states.values())) == ["failed", "waiting"]
    assert states["live1"] is None

    url = f"/api/v1/videos/{first.video_id}/transcript/job"
    await api.post(url, headers=headers)
    assert not (await jobs(session))[0].failed

    assert (await api.delete(ALL, headers=headers)).status_code == 204
    assert await jobs(session) == []


@pytest.mark.asyncio
async def test_all_leaves_out_videos_with_a_transcript(
    api, session, user, videos  # noqa: F811
):
    await save_transcript(
        session, user.id, videos["short"].id, [Passage(0, "Mine")]
    )
    await session.commit()
    await api.post(ALL, headers=await auth_headers(api))
    assert [j.video_id for j in await jobs(session)] == [videos["long1"].id]


@pytest.mark.asyncio
async def test_what_cannot_be_started(api, session, user, videos, monkeypatch):  # noqa: F811
    headers = await auth_headers(api)
    live = f"/api/v1/videos/{videos['live1'].id}/transcript"
    assert (await api.post(f"{live}/job", headers=headers)).status_code == 409
    assert (await api.get(live, headers=headers)).json()[
        "can_transcribe"
    ] is False
    missing = "/api/v1/videos/999999/transcript/job"
    assert (await api.post(missing, headers=headers)).status_code == 404
    assert (await api.post(ALL)).status_code == 401

    monkeypatch.setattr(settings, "gemini_api_key", None)
    for url in (ALL, f"{live}/job"):
        response = await api.post(url, headers=headers)
        assert response.status_code == 503
        assert "Add a Gemini key" in response.json()["detail"]
    with pytest.raises(TranscriberError):
        Transcriber()


@pytest.mark.asyncio
async def test_music_is_left_out_of_all(api, session, user, videos, youtube):  # noqa: F811
    song = videos["short"]
    song.youtube_video_id = "songsongson"
    await session.commit()
    youtube.add_video("songsongson")
    youtube.videos["songsongson"]["snippet"]["categoryId"] = "10"
    headers = await auth_headers(api)

    await api.post(ALL, headers=headers)
    left_out = {j.video_id: j.last_error for j in await jobs(session) if j.failed}
    assert left_out == {song.id: "Left out, as it's music."}

    # Unless it's asked for by itself.
    await api.post(f"/api/v1/videos/{song.id}/transcript/job", headers=headers)
    assert not any(j.failed for j in await jobs(session))


def heard(text, seconds):
    response = written(text)
    body = response.json()
    body["usage"] = {
        "input_tokens_by_modality": [
            {"modality": "text", "tokens": 56},
            {"modality": "video", "tokens": seconds * 25},
        ]
    }
    return httpx.Response(200, json=body)


LONG = "[0:01] a\n[2:00] b\n[4:00] c"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("start", "reply", "part"),
    [
        # The video ends within the part, or goes on after it.
        (0, heard("[0:01] Hi", 19.2), Part([(1, "Hi")], 19)),
        (0, heard(LONG, 300), Part([(1, "a"), (120, "b"), (240, "c")])),
        # The count can't be right, or there is none.
        (0, heard(LONG, 100), Part([(1, "a"), (120, "b"), (240, "c")])),
        (0, written(LONG), Part([(1, "a"), (120, "b"), (240, "c")])),
        # Asked for more than there is.
        (300, refused(400, "corrupted"), Part([], 300)),
    ],
)
async def test_finds_out_where_a_video_ends(gemini, start, reply, part):
    gemini.reply = reply
    assert (
        await gemini.client().transcribe(
            "v" * 11, start, start + 300, length_known=False
        )
        == part
    )


@pytest.mark.asyncio
async def test_what_cannot_be_heard_has_not_ended(gemini):
    gemini.reply = refused(400, "corrupted")
    for start, length_known in ((0, False), (300, True)):
        with pytest.raises(TranscriberError):
            await gemini.client().transcribe(
                "v" * 11, start, start + 300, length_known=length_known
            )


@pytest.mark.asyncio
async def test_a_video_of_unknown_length_is_done_to_its_end(
    api, sessions, session, user, videos, gemini  # noqa: F811
):
    video = videos["live1"]
    path = f"/api/v1/videos/{video.id}/transcript"
    headers = await auth_headers(api)
    assert (await api.post(f"{path}/job", headers=headers)).status_code == 409

    video.title_only = True
    await session.commit()
    assert (await api.post(f"{path}/job", headers=headers)).status_code == 202

    gemini.reply = heard("[0:01] a\n[2:00] b\n[4:00] c", 300)
    await transcribe_next_part(sessions, gemini.client())
    gemini.reply = heard("[5:10] d\n[6:50] e", 120)
    await transcribe_next_part(sessions, gemini.client())

    assert await jobs(session) == []
    passages = await get_passages(session, user.id, video.id)
    assert passages[-1] == Passage(410, "e")
    await session.refresh(video)
    assert video.duration_seconds == 420


@pytest.mark.asyncio
async def test_hindi_is_written_in_the_letters_chosen(
    api, sessions, session, user, videos, gemini  # noqa: F811
):
    headers = await auth_headers(api)
    job = f"/api/v1/videos/{videos['short'].id}/transcript/job"

    for letters, told in (
        ("english", "Never use Hindi (Devanagari) letters"),
        ("hindi", "write it in Hindi (Devanagari) letters"),
    ):
        user.hindi_letters = letters
        await session.commit()
        await api.post(job, headers=headers)
        assert await transcribe_next_part(sessions, gemini.client())
        assert told in gemini.told


@pytest.mark.asyncio
async def test_a_time_with_one_digit_is_still_a_time(gemini):
    gemini.reply = written("[0:8] Hello\n[1:05] there")
    part = await gemini.client().transcribe("v" * 11, 0, 100)
    assert part.lines == [(8, "Hello"), (65, "there")]
