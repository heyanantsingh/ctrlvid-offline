import asyncio

import numpy as np
import pytest
import pytest_asyncio
from sqlalchemy import func, select, update

from app.api.deps import get_query_embedder
from app.main import app
from app.models import (
    Channel,
    PassageEmbedding,
    Transcript,
    TranscriptPassage,
    User,
    UserChannel,
    Video,
    VideoEmbedding,
    VideoLibrary,
)
from app.services.embeddings import (
    MODEL_DIR,
    MODEL_NAME,
    embed_passages,
    embed_query,
    embed_videos,
)
from app.services.search import MIN_SPOKEN_SIMILARITY, related_videos
from app.services.transcripts import Passage, save_transcript
from app.services.video_importer import import_videos
from app.workers.embedding_worker import (
    BATCH_SIZE,
    embed_next_batch,
    embed_next_passages,
)
from fakes import VIDEO_A, VIDEO_B
from test_api import api, auth_headers, user  # noqa: F401


def direction(*parts):
    """A unit vector pointing along the first few dimensions."""
    vector = np.zeros(384, dtype=np.float32)
    vector[: len(parts)] = parts
    return vector / np.linalg.norm(vector)


def fake_embed(videos):
    return np.array([direction(1, len(title)) for title, _ in videos])


async def count_vectors(session):
    return await session.scalar(
        select(func.count()).select_from(VideoEmbedding)
    )


@pytest_asyncio.fixture
async def videos(session):
    """Twenty saved videos and one of someone else's, all alike in meaning."""
    one = User(email="a@example.com", password_hash="x")
    two = User(email="b@example.com", password_hash="x")
    mine = Channel(youtube_channel_id="mine", title="Mine")
    other = Channel(youtube_channel_id="other", title="Other")
    session.add_all([one, two, mine, other])
    await session.flush()
    rows = [
        Video(youtube_video_id=f"v{n}", channel_id=mine.id, title=f"Clip {n}")
        for n in range(20)
    ]
    rows.append(
        Video(youtube_video_id="secret", channel_id=other.id, title="Secret")
    )
    session.add_all(rows)
    await session.flush()
    session.add_all(
        [
            UserChannel(user_id=one.id, channel_id=mine.id),
            VideoLibrary(user_id=two.id, video_id=rows[-1].id),
        ]
    )
    await session.commit()
    return one.id, two.id


@pytest.mark.asyncio
async def test_worker_fills_every_gap_once(sessions, session, videos):
    assert BATCH_SIZE < 21
    assert await embed_next_batch(sessions, fake_embed)
    assert await count_vectors(session) == BATCH_SIZE
    assert await embed_next_batch(sessions, fake_embed)
    assert await count_vectors(session) == 21
    assert not await embed_next_batch(sessions, fake_embed)


@pytest.mark.asyncio
async def test_worker_drops_vectors_of_text_that_just_changed(
    sessions, session, videos
):
    changed = await session.scalar(select(func.min(Video.id)))

    # The text changes while the (slow) model is still working on it.
    async def change():
        async with sessions() as other:
            await other.execute(
                update(Video).where(Video.id == changed).values(title="New")
            )
            await other.commit()

    loop = asyncio.get_running_loop()

    def slow_embed(texts):
        asyncio.run_coroutine_threadsafe(change(), loop).result(10)
        return fake_embed(texts)

    await embed_next_batch(sessions, slow_embed)
    ids = set(await session.scalars(select(VideoEmbedding.video_id)))

    assert changed not in ids
    assert len(ids) == BATCH_SIZE - 1


@pytest.mark.asyncio
async def test_only_changed_videos_are_embedded_again(
    sessions, session, client, youtube, user  # noqa: F811
):
    await import_videos(session, client, user.id, [VIDEO_A, VIDEO_B])
    await session.commit()
    await embed_next_batch(sessions, fake_embed)
    assert await count_vectors(session) == 2

    youtube.videos[VIDEO_A]["snippet"]["title"] = "A new title"
    youtube.videos[VIDEO_B]["statistics"] = {"viewCount": "999"}
    await import_videos(session, client, user.id, [VIDEO_A, VIDEO_B])
    await session.commit()

    left = await session.scalars(
        select(Video.youtube_video_id).join(
            VideoEmbedding, VideoEmbedding.video_id == Video.id
        )
    )
    assert list(left) == [VIDEO_B]


@pytest.mark.asyncio
async def test_related_is_ranked_private_and_not_a_repeat(session, videos):
    one, two = videos
    ids = dict(
        (await session.execute(select(Video.youtube_video_id, Video.id))).all()
    )
    vectors = {
        "v0": direction(1, 0),
        "v1": direction(1, 0.5),
        "v2": direction(0, 1),  # Unrelated.
        "v3": direction(1, 0.1),
        "secret": direction(1, 0),
    }
    session.add_all(
        VideoEmbedding(
            video_id=ids[key], model_name=MODEL_NAME, embedding=vector
        )
        for key, vector in vectors.items()
    )
    await session.commit()

    async def related(user_id, terms, **options):
        rows = await related_videos(
            session, user_id, direction(1, 0), terms, **options
        )
        return [row["youtube_video_id"] for row, _ in rows]

    # Videos without a description must not be lost along the way.
    assert await related(one, ["zzz"]) == ["v0", "v3", "v1"]
    # "Clip 3" already matches these words, so it isn't repeated.
    assert await related(one, ["clip", "3"]) == ["v0", "v1"]
    assert await related(one, ["zzz"], scope="videos") == []
    assert await related(two, ["zzz"]) == ["secret"]


async def add_passages(session, user_id, key, *vectors):
    """Give a video a transcript, one passage per vector."""
    video_id = await session.scalar(
        select(Video.id).where(Video.youtube_video_id == key)
    )
    await save_transcript(
        session,
        user_id,
        video_id,
        [Passage(n * 10, f"{key} says {n}") for n in range(len(vectors))],
    )
    transcript_id = await session.scalar(
        select(Transcript.id).where(
            Transcript.user_id == user_id, Transcript.video_id == video_id
        )
    )
    session.add_all(
        PassageEmbedding(
            transcript_id=transcript_id,
            position=n,
            model_name=MODEL_NAME,
            embedding=vector,
        )
        for n, vector in enumerate(vectors)
    )
    await session.commit()


@pytest.mark.asyncio
async def test_related_finds_what_is_said(session, videos):
    one, two = videos
    # Similarities to the query below: 1, 0.6, 0.35.
    exact, near, far = direction(3, 0), direction(3, 4), direction(35, 94)
    v0 = await session.scalar(
        select(Video.id).where(Video.youtube_video_id == "v0")
    )
    session.add(
        VideoEmbedding(video_id=v0, model_name=MODEL_NAME, embedding=near)
    )
    await add_passages(session, one, "v0", far)
    await add_passages(session, one, "v1", far, near, exact)
    await add_passages(session, one, "v2", near, near)
    await add_passages(session, one, "v3", far)
    # Someone else's transcript of my video, and of theirs.
    await add_passages(session, two, "v4", exact)
    await add_passages(session, two, "secret", exact)

    async def related(user_id, terms=("zzz",), **options):
        rows = await related_videos(
            session, user_id, direction(1, 0), list(terms), **options
        )
        return [
            (row["youtube_video_id"], said and (said.start_seconds, said.snippet))
            for row, said in rows
        ]

    # Each video once, with its closest moment. 0.6 is further above the bar
    # for videos (v0) than above the one for passages (v2).
    assert await related(one) == [
        ("v1", (20, "v1 says 2")),
        ("v0", None),
        ("v2", (0, "v2 says 0")),
    ]
    # Not a repeat of what the words found, in a transcript too.
    assert await related(one, ["v1", "says"]) == [
        ("v0", None),
        ("v2", (0, "v2 says 0")),
    ]
    # v4 isn't in their library any more, so it stays hidden.
    assert await related(two) == [("secret", (0, "secret says 0"))]


@pytest.mark.asyncio
async def test_worker_embeds_passages(sessions, session, videos):
    one, _ = videos
    video_id = await session.scalar(select(func.min(Video.id)))

    def fake(texts):
        return np.array([direction(1, len(text)) for text in texts])

    async def save(*texts):
        async with sessions() as other:
            await save_transcript(
                other, one, video_id, [Passage(None, text) for text in texts]
            )
            await other.commit()

    async def embedded():
        rows = await session.scalars(
            select(TranscriptPassage.text)
            .join(
                PassageEmbedding,
                (PassageEmbedding.position == TranscriptPassage.position)
                & (
                    PassageEmbedding.transcript_id
                    == TranscriptPassage.transcript_id
                ),
            )
            .order_by(TranscriptPassage.position)
        )
        texts = list(rows)
        await session.rollback()
        return texts

    many = [f"text {n}" for n in range(BATCH_SIZE + 1)]
    await save(*many)
    assert await embed_next_passages(sessions, fake)
    assert await embed_next_passages(sessions, fake)
    assert not await embed_next_passages(sessions, fake)
    assert await embedded() == many

    # A replaced transcript starts again.
    await save("a", "b")
    assert await embedded() == []

    # It's replaced while the (slow) model is still working on it.
    loop = asyncio.get_running_loop()

    def slow(texts):
        asyncio.run_coroutine_threadsafe(save("new", "b"), loop).result(10)
        return fake(texts)

    await embed_next_passages(sessions, slow)
    assert await embedded() == ["b"]


@pytest.mark.asyncio
async def test_api_returns_related(api, session, user):  # noqa: F811
    headers = await auth_headers(api)
    await api.post(
        "/api/v1/library/videos", headers=headers, json={"urls": [VIDEO_A]}
    )
    session.add(
        VideoEmbedding(
            video_id=await session.scalar(select(Video.id)),
            model_name=MODEL_NAME,
            embedding=direction(1),
        )
    )
    await session.commit()

    async def embed(query):
        return direction(1)

    app.dependency_overrides[get_query_embedder] = lambda: embed

    async def related(**params):
        response = await api.get(
            "/api/v1/search", headers=headers, params=params
        )
        assert response.status_code == 200
        return [v["youtube_video_id"] for v in response.json()["related"]]

    assert await related(q="something else") == [VIDEO_A]
    assert await related(q="something else", offset=50) == []
    assert await related(q="???") == []


@pytest.mark.skipif(not MODEL_DIR.exists(), reason="model not downloaded")
def test_real_model_understands_meaning_across_languages():
    vectors = embed_videos(
        [
            ("Easy potato curry recipe", "Cook dinner in 20 minutes"),
            ("आलू की सब्जी बनाने का आसान तरीका", None),
            ("How hackers broke into a bank", "https://example.com #crime"),
        ]
    )
    assert vectors.shape == (3, 384)
    assert np.allclose(np.linalg.norm(vectors, axis=1), 1)

    scores = vectors @ embed_query("how to cook potatoes")
    assert min(scores[0], scores[1]) > scores[2] + 0.2


@pytest.mark.skipif(not MODEL_DIR.exists(), reason="model not downloaded")
def test_real_model_understands_speech():
    vectors = embed_passages(
        [
            "take your onions and here's a little trick, put them in the "
            "freezer for ten minutes first and you won't cry at all",
            "रात को सोने से पहले मोबाइल बंद कर दीजिए, इससे जल्दी नींद आएगी",
            "先把鸡肉切成小块，然后加一点盐和料酒腌二十分钟，炒出来的肉才会嫩",
        ]
    )
    questions = (
        "切洋葱不流泪",
        "how to fall asleep faster",
        "how to keep chicken tender",
    )

    for expected, question in enumerate(questions):
        scores = vectors @ embed_query(question)
        assert scores.argmax() == expected
        assert scores.max() > MIN_SPOKEN_SIMILARITY

    unrelated = vectors @ embed_query("history of the roman empire")
    assert unrelated.max() < MIN_SPOKEN_SIMILARITY
