import json

import httpx
import numpy as np
import pytest
import pytest_asyncio
from sqlalchemy import select

from app.api.deps import get_ai_client, get_query_embedder
from app.core.config import settings
from app.main import app
from app.models import (
    Channel,
    Collection,
    CollectionVideo,
    PassageEmbedding,
    Transcript,
    User,
    Video,
    VideoEmbedding,
    VideoLibrary,
)
from app.services import answers
from app.services.ai_client import (
    AIClient,
    AIError,
    Service,
    reading_services,
)
from app.services.answers import (
    NO_ANSWER,
    READ_ROOM,
    SMALL_ROOM,
    Exchange,
    Request,
    Source,
    _tokens,
    gather,
    read_answer,
)
from app.services.embeddings import MODEL_NAME
from app.services.search import passages_about, split_terms, videos_about
from app.services.transcripts import Passage, save_transcript
from test_api import api, auth_headers, user  # noqa: F401


ASK = "/api/v1/ask"
SERVICE = Service("https://ai.test/v1", "test-key", "m", "low")
BACKUP = Service("https://backup.test", "key-2", "n", "")
READER = Service("https://reader.test", "key-3", "r", "")


def direction(*parts):
    vector = np.zeros(384, dtype=np.float32)
    vector[: len(parts)] = parts
    return vector / np.linalg.norm(vector)


def source(text="Words", video_id=1, spoken=True):
    return Source(video_id, "yt", "Title", "Channel", spoken, 5, text)


def parts(answer):
    return [(part.text, part.sources) for part in answer.parts]


class FakeAI:
    """Answers like an AI service, and remembers what it was sent."""

    def __init__(self, text="They save first [1].", status=200, headers=None):
        self.text, self.status, self.headers = text, status, headers
        self.requests = []
        # Whether it can take in long texts, and what goes wrong with those.
        self.reads = False
        self.reading_status = 200

    def __call__(self, request):
        self.requests.append(request)
        reading = request.url.host == "reader.test"
        return httpx.Response(
            self.reading_status if reading else self.status,
            headers=self.headers,
            json={"choices": [{"message": {"content": self.text}}]},
        )

    @property
    def hosts(self):
        return [request.url.host for request in self.requests]

    @property
    def sent(self):
        return json.loads(self.requests[-1].content)

    def client(self):
        return AIClient(
            [SERVICE],
            httpx.AsyncClient(transport=httpx.MockTransport(self)),
            [READER] if self.reads else None,
        )


async def find(
    session, user_id, question, kind="transcripts", room=80, says="", **more
):
    """What's gathered for a question, with so little room it has to search."""

    async def write(instructions, message, max_tokens):
        return says

    async def embed(text):
        return None

    request = Request(user_id, question, kind, **more)
    return await gather(session, request, embed, write, room)


@pytest.fixture
def ai():
    fake = FakeAI()
    app.dependency_overrides[get_ai_client] = fake.client
    return fake


@pytest_asyncio.fixture
async def library(session, user):  # noqa: F811
    """Two saved videos with transcripts, one without, and a stranger's."""
    stranger = User(email="two@example.com", password_hash="x")
    channel = Channel(youtube_channel_id="c", title="Finance Fox")
    other = Channel(youtube_channel_id="d", title="Kitchen")
    session.add_all([stranger, channel, other])
    await session.flush()
    money, food, plain, secret = videos = [
        Video(youtube_video_id="money", channel_id=channel.id, title="Budget"),
        Video(youtube_video_id="food", channel_id=other.id, title="Noodles"),
        Video(
            youtube_video_id="plain",
            channel_id=other.id,
            title="Garden tour",
            description="Growing tomatoes. https://example.com/shop #ad",
        ),
        Video(youtube_video_id="secret", channel_id=other.id, title="Secret"),
    ]
    session.add_all(videos)
    await session.flush()
    session.add_all(
        [VideoLibrary(user_id=user.id, video_id=v.id) for v in videos[:3]]
        + [VideoLibrary(user_id=stranger.id, video_id=secret.id)]
    )
    await save_transcript(
        session,
        user.id,
        money.id,
        [
            Passage(0, "They say hello to everyone"),
            Passage(30, "Put savings aside before you spend"),
            Passage(60, "They say it adds up over the years"),
            Passage(90, "They say goodbye"),
        ],
    )
    await save_transcript(
        session, user.id, food.id, [Passage(0, "They say boil the water")]
    )
    await save_transcript(
        session, stranger.id, secret.id, [Passage(0, "My secret savings")]
    )
    await session.commit()
    return {v.youtube_video_id: v for v in videos}


def test_citations_are_renumbered_and_unknown_ones_dropped():
    sources = [source(str(n)) for n in range(1, 6)]

    answer = read_answer("**First** [4].\nThen [2][4]. Last [9].", sources)

    assert parts(answer) == [
        ("First", [1]),
        (".\nThen", [2, 1]),
        (". Last", []),
        (".", []),
    ]
    assert [s.text for s in answer.sources] == ["4", "2"]


@pytest.mark.parametrize(
    ("written", "texts"),
    [
        ("A [1, 3].", ["1", "3"]),
        ("A [2-4].", ["2", "3", "4"]),
        ("A【2】", ["2"]),
        ("甲 [1，2]。", ["1", "2"]),
        ("A [1][1].", ["1"]),
        ("A [2-999999999999].", ["2", "3", "4", "5"]),
        ("A [0-2].", ["1", "2"]),
    ],
)
def test_other_ways_of_citing(written, texts):
    sources = [source(str(n)) for n in range(1, 6)]
    assert [s.text for s in read_answer(written, sources).sources] == texts


@pytest.mark.parametrize(
    "written",
    ["", "NOT_FOUND", "NOT_FOUND.", "Paris is a city.", "Paris [7].", "[0]"],
)
def test_nothing_is_shown_that_cannot_be_checked(written):
    assert read_answer(written, [source()]) == NO_ANSWER


@pytest.mark.asyncio
async def test_rare_words_count_more_than_common_ones(session, user, library):
    question = "What do they say about savings?"

    best = await passages_about(session, user.id, None, split_terms(question))

    # Three others have both "they" and "say".
    assert best[0][1] == 1
    assert len(best) == 5


@pytest.mark.asyncio
async def test_naming_a_channel_favors_its_videos(session, user, library):
    terms = split_terms("What does Kitchen say?")
    best = await passages_about(session, user.id, None, terms)
    food = await session.get(Transcript, best[0][0])
    assert food.video_id == library["food"].id

    # Even if none of the words are said in it.
    [found] = await find(session, user.id, "Summarize Noodles")
    assert (found.youtube_video_id, found.spoken) == ("food", True)


@pytest.mark.asyncio
async def test_passages_and_videos_are_found_by_meaning(
    session, user, library
):
    transcript_id, _ = (
        await passages_about(session, user.id, None, ["boil"])
    )[0]
    session.add_all(
        [
            PassageEmbedding(
                transcript_id=transcript_id,
                position=0,
                model_name=MODEL_NAME,
                embedding=direction(1),
            ),
            VideoEmbedding(
                video_id=library["plain"].id,
                model_name=MODEL_NAME,
                embedding=direction(1, 0.1),
            ),
            VideoEmbedding(
                video_id=library["secret"].id,
                model_name=MODEL_NAME,
                embedding=direction(1),
            ),
        ]
    )
    await session.flush()

    near, far = direction(1), direction(0, 0, 1)

    assert await passages_about(session, user.id, near, []) == [
        (transcript_id, 0)
    ]
    assert await videos_about(session, user.id, near, []) == [
        library["plain"].id
    ]
    assert await passages_about(session, user.id, far, []) == []
    assert await videos_about(session, user.id, far, []) == []


@pytest.mark.asyncio
async def test_sources_include_what_was_said_around(session, user, library):
    found = await find(session, user.id, "savings")

    assert [(s.start_seconds, s.spoken) for s in found] == [
        (0, True),
        (30, True),
        (60, True),
    ]
    assert {s.youtube_video_id for s in found} == {"money"}


@pytest.mark.asyncio
async def test_descriptions_are_a_source_of_their_own(
    session, user, library
):
    [found] = await find(session, user.id, "tomatoes", "descriptions", 40)

    assert (found.spoken, found.start_seconds) == (False, None)
    # Links and tags say nothing, and cost as much as words.
    assert found.text == "Growing tomatoes."
    assert await find(session, user.id, "tomatoes") == []

    # A video with a transcript has a title too.
    [budget] = await find(session, user.id, "budget", "descriptions", 30)
    assert (budget.youtube_video_id, budget.spoken) == ("money", False)


@pytest.mark.asyncio
async def test_choosing_the_source(api, user, library, ai):  # noqa: F811
    headers = await auth_headers(api)
    for source_name, has in (("transcripts", False), ("descriptions", True)):
        response = await api.post(
            ASK,
            json={"question": "tomatoes", "source": source_name},
            headers=headers,
        )
        [found] = response.json()["sources"]
        assert found["spoken"] is not has
        sent = ai.sent["messages"][1]["content"]
        assert ("Growing tomatoes" in sent) is has

    bad = {"question": "tomatoes", "source": "other"}
    response = await api.post(ASK, json=bad, headers=headers)
    assert response.status_code == 422
    status = await api.get(ASK, headers=headers)
    assert status.json()["has_transcripts"] is True


@pytest.mark.asyncio
@pytest.mark.parametrize("words", ["savings plan " * 20, "बचत करना " * 30])
async def test_sources_stay_within_the_limit(session, user, library, words):
    await save_transcript(
        session,
        user.id,
        library["money"].id,
        [Passage(n * 30, f"{n} {words}") for n in range(200)],
    )
    question = words.split()[0]

    found = await find(session, user.id, question, room=SMALL_ROOM)

    assert len(found) > 3
    assert sum(map(_tokens, found)) <= SMALL_ROOM


@pytest.mark.asyncio
async def test_asking(api, user, library, ai):  # noqa: F811
    ai.text = "<think>Hmm [2]</think>Save before spending [2]."

    response = await api.post(
        ASK,
        json={"question": "  How do savings work? "},
        headers=await auth_headers(api),
    )

    assert response.status_code == 200
    assert response.json() == {
        "parts": [
            {"text": "Save before spending", "sources": [1]},
            {"text": ".", "sources": []},
        ],
        "sources": [
            {
                "video_id": library["money"].id,
                "youtube_video_id": "money",
                "video_title": "Budget",
                "channel_title": "Finance Fox",
                "spoken": True,
                "start_seconds": 30,
                "text": "Put savings aside before you spend",
            }
        ],
    }
    [request] = ai.requests
    assert str(request.url) == "https://ai.test/v1/chat/completions"
    assert request.headers["authorization"] == "Bearer test-key"
    message = ai.sent["messages"][1]["content"]
    assert message.startswith('Video "Budget" by Finance Fox\n[1] (0:00) They say')
    assert message.endswith("\n\nQuestion: How do savings work?")
    # A stranger's transcript is about savings too.
    assert "secret" not in message.lower()


@pytest.mark.asyncio
async def test_asking_about_something_else(api, user, library, ai):  # noqa: F811
    ai.text = "NOT_FOUND"
    response = await api.post(
        ASK,
        json={"question": "volcano"},
        headers=await auth_headers(api),
    )
    assert response.json() == {"parts": [], "sources": []}


@pytest.mark.asyncio
async def test_with_nothing_to_read_the_service_is_not_asked(
    api, user, ai  # noqa: F811
):
    response = await api.post(
        ASK, json={"question": "Why?"}, headers=await auth_headers(api)
    )
    assert response.json() == {"parts": [], "sources": []}
    assert ai.requests == []


@pytest.mark.asyncio
async def test_everything_is_read_if_there_is_room(session, user, library):
    # None of these words are said anywhere.
    found = await find(session, user.id, "main point?", room=READ_ROOM)
    assert [one.start_seconds for one in found] == [0, 30, 60, 90, 0]
    assert {one.youtube_video_id for one in found} == {"money", "food"}


@pytest.mark.asyncio
async def test_a_large_library_is_searched_for_related_words(
    session, user, library
):
    assert await find(session, user.id, "cooking") == []
    [found] = await find(session, user.id, "cooking", says="Boil, simmer")
    assert found.youtube_video_id == "food"
    [found] = await find(
        session, user.id, "vegetables", "descriptions", 40, "tomatoes"
    )
    assert found.youtube_video_id == "plain"


@pytest.mark.asyncio
async def test_videos_are_picked_to_be_read_whole(
    session, user, library, monkeypatch
):
    monkeypatch.setattr(answers, "SMALL_ROOM", 50)
    monkeypatch.setattr(answers, "WHOLE_SHARE", 0.9)
    told = []

    async def write(instructions, message, max_tokens):
        told.append((instructions, message))
        # The latest one comes first. There is no ninth.
        return "nothing\nVIDEOS: 9, 2"

    async def embed(text):
        return None

    # Too little for both, but enough for the one picked.
    request = Request(user.id, "What is it about?")
    found = await gather(session, request, embed, write, 95)

    [(instructions, message)] = told
    assert "VIDEOS:" in instructions
    assert '[1] "Noodles" by Kitchen. Begins with: They say boil' in message
    assert [one.start_seconds for one in found] == [0, 30, 60, 90]


@pytest.mark.asyncio
async def test_a_question_can_build_on_earlier_ones(api, user, library, ai):  # noqa: F811
    earlier = [
        {"question": f"Q{n}", "answer": "A" * n, "video_titles": ["Budget"]}
        for n in range(5)
    ]
    response = await api.post(
        ASK,
        json={"question": "Why?", "earlier": earlier},
        headers=await auth_headers(api),
    )
    assert response.status_code == 200
    message = ai.sent["messages"][1]["content"]
    assert "Q0" not in message
    assert 'Question: Q4\nAnswer: AAAA (from "Budget")' in message
    assert message.endswith("The question to answer now: Why?")

    alone = Request(1, "Why?", earlier=[Exchange("Is it hot?", "", [])])
    assert "Answer: Nothing was found." in alone.in_context
    assert alone.for_embedding == "Is it hot? Why?"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "hosts", "code"),
    [
        (200, ["reader.test"], 200),
        (429, ["reader.test", "ai.test"], 200),
        (500, ["reader.test", "ai.test"], 200),
        # Something to put right, not to hide.
        (401, ["reader.test"], 502),
    ],
)
async def test_who_reads(api, user, library, ai, status, hosts, code):  # noqa: F811
    ai.reads, ai.reading_status = True, status
    response = await api.post(
        ASK, json={"question": "savings"}, headers=await auth_headers(api)
    )
    assert (response.status_code, ai.hosts) == (code, hosts)


def test_which_services_read(monkeypatch):
    monkeypatch.setattr(settings, "gemini_api_key", "key")
    monkeypatch.setattr(settings, "gemini_backup_model", "backup")
    monkeypatch.setattr(settings, "ai_api_key", "other")
    models = [settings.gemini_model, "backup"]
    groq = settings.ai_base_url

    assert [one.model for one in reading_services()] == models
    # Whoever chose a service of their own may not want Google to get it all.
    monkeypatch.setattr(settings, "ai_base_url", "http://localhost:11434/v1")
    assert reading_services() == []
    monkeypatch.setattr(settings, "ai_base_url", groq)
    monkeypatch.setattr(settings, "gemini_api_key", None)
    assert reading_services() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("question", ["", "   ", "x" * 501])
async def test_bad_questions(api, user, ai, question):  # noqa: F811
    response = await api.post(
        ASK, json={"question": question}, headers=await auth_headers(api)
    )
    assert response.status_code == 422


@pytest.mark.asyncio
async def test_odd_characters_are_harmless(api, user, library, ai):  # noqa: F811
    for question in ("sav\x00ings", "???", "' OR 1=1 --", "C++ %_\\"):
        response = await api.post(
            ASK,
            json={"question": question},
            headers=await auth_headers(api),
        )
        assert response.status_code == 200


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "headers", "code", "message"),
    [
        (401, {}, 502, "ai.test didn't accept its key"),
        (403, {}, 502, "ai.test didn't accept its key"),
        (404, {}, 502, "Check the server log"),
        (429, {}, 503, "Try again later"),
        (429, {"retry-after": "7"}, 503, "Try again in a minute"),
        (429, {"retry-after": "1200"}, 503, "about 21 minutes"),
        (429, {"retry-after": "7200"}, 503, "about 3 hours"),
        (500, {}, 503, "not responding"),
    ],
)
async def test_failures_are_explained(
    api, user, library, ai, status, headers, code, message  # noqa: F811
):
    ai.status, ai.headers = status, headers

    response = await api.post(
        ASK,
        json={"question": "savings"},
        headers=await auth_headers(api),
    )

    assert response.status_code == code
    assert message in response.json()["detail"]


@pytest.mark.asyncio
async def test_unreachable_or_unreadable_service():
    def broken(request):
        raise httpx.ReadTimeout("slow")

    def garbled(request):
        return httpx.Response(200, text="<html>")

    for handler in (broken, garbled):
        http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        with pytest.raises(AIError) as caught:
            await AIClient([SERVICE], http).write("a", "b", max_tokens=5)
        assert caught.value.reason == "unavailable"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "reason"),
    [(200, None), (429, None), (500, None), (401, "bad_api_key")],
)
async def test_another_service_takes_over(status, reason):
    asked = []

    def answer(request):
        body = json.loads(request.content)
        asked.append((request.url.host, body["model"], "reasoning_effort" in body))
        return httpx.Response(
            status if request.url.host == "ai.test" else 200,
            json={"choices": [{"message": {"content": "Hi"}}]},
        )

    http = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    client = AIClient([SERVICE, BACKUP], http)

    if reason:
        # Something to put right, not to hide.
        with pytest.raises(AIError) as caught:
            await client.write("a", "b", max_tokens=5)
        assert caught.value.reason == reason
    else:
        assert await client.write("a", "b", max_tokens=5) == "Hi"

    assert asked[0] == ("ai.test", "m", True)
    assert asked[1:] == (
        [("backup.test", "n", False)] if status in {429, 500} else []
    )


@pytest.mark.asyncio
async def test_if_all_fail_the_first_one_explains():
    def refuse(request):
        if request.url.host == "ai.test":
            return httpx.Response(429, headers={"retry-after": "1200"})
        return httpx.Response(400, text="API key not valid")

    http = httpx.AsyncClient(transport=httpx.MockTransport(refuse))
    with pytest.raises(AIError) as caught:
        await AIClient([SERVICE, BACKUP], http).write("a", "b", max_tokens=5)
    assert "about 21 minutes" in caught.value.user_message

    with pytest.raises(AIError) as caught:
        await AIClient([BACKUP], http).write("a", "b", max_tokens=5)
    assert "backup.test didn't accept" in caught.value.user_message


@pytest.mark.asyncio
async def test_without_a_key(api, user, monkeypatch):  # noqa: F811
    monkeypatch.setattr(settings, "ai_api_key", "")
    monkeypatch.setattr(settings, "gemini_api_key", "key")
    headers = await auth_headers(api)
    status = await api.get(ASK, headers=headers)
    assert status.json() == {
        "ready": True,
        "services": ["Google Gemini"],
        "reads_all": True,
        "has_transcripts": False,
    }

    monkeypatch.setattr(settings, "gemini_api_key", None)
    headers = await auth_headers(api)

    status = await api.get(ASK, headers=headers)
    asked = await api.post(ASK, json={"question": "Hi"}, headers=headers)

    assert status.json() == {
        "ready": False,
        "services": [],
        "reads_all": False,
        "has_transcripts": False,
    }
    assert asked.status_code == 503
    assert "Add a key" in asked.json()["detail"]


@pytest.mark.asyncio
async def test_asking_needs_a_login(api, ai):  # noqa: F811
    assert (await api.get(ASK)).status_code == 401
    assert (await api.post(ASK, json={"question": "a"})).status_code == 401
    assert ai.requests == []


@pytest.mark.asyncio
async def test_words_work_when_the_model_does_not(api, user, library, ai):  # noqa: F811
    async def no_vector(query):
        return None

    app.dependency_overrides[get_query_embedder] = lambda: no_vector
    response = await api.post(
        ASK,
        json={"question": "savings"},
        headers=await auth_headers(api),
    )
    assert response.json()["sources"]


@pytest.mark.asyncio
async def test_asking_within_a_collection(session, user, library):  # noqa: F811
    mine = Collection(user_id=user.id, name="Mine")
    session.add(mine)
    await session.flush()
    noodles = await session.scalar(
        select(Video.id).where(Video.youtube_video_id == "food")
    )
    stranger = await session.scalar(
        select(User.id).where(User.email == "two@example.com")
    )
    session.add(CollectionVideo(collection_id=mine.id, video_id=noodles))
    await session.commit()

    for kind, question in (
        ("transcripts", "savings noodles"),
        ("descriptions", "budget noodles tomatoes"),
    ):
        search = passages_about if kind == "transcripts" else videos_about
        terms = split_terms(question)
        found = await find(
            session, user.id, question, kind, collection_id=mine.id
        )
        assert {source.video_id for source in found} == {noodles}
        assert not await find(
            session, stranger, question, kind, collection_id=mine.id
        )
        # Also when there's too much to read, and it has to search.
        assert len(await search(session, user.id, None, terms, mine.id)) == 1
        assert not await search(session, stranger, None, terms, mine.id)
