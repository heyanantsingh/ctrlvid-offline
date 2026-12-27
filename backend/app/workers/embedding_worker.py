"""Gives every video and transcript passage a vector, to find it by meaning.

One without a vector is simply work left to do, so there is no queue to keep:
imports add videos, changed texts lose their vector, and this fills the gaps.
"""

import asyncio
import logging
from collections.abc import Callable, Sequence

import numpy as np
from sqlalchemy import select, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import (
    PassageEmbedding,
    Transcript,
    TranscriptPassage,
    Video,
    VideoEmbedding,
)
from app.services.embeddings import (
    MODEL_NAME,
    ModelMissingError,
    embed_passages,
    embed_videos,
    get_embedder,
)


logger = logging.getLogger(__name__)

SessionFactory = Callable[[], AsyncSession]
# (title, description) pairs in, one vector each out.
EmbedVideos = Callable[[Sequence[tuple[str, str | None]]], np.ndarray]
EmbedPassages = Callable[[Sequence[str]], np.ndarray]

BATCH_SIZE = 16
POLL_SECONDS = 5
ERROR_PAUSE_SECONDS = 60


async def run_embedding_worker(sessions: SessionFactory) -> None:
    """Fill in missing vectors until cancelled."""
    try:
        await asyncio.to_thread(get_embedder)
    except ModelMissingError as error:
        logger.warning("Search by meaning is off. %s", error)
        return
    except Exception:
        logger.exception("Search by meaning is off")
        return

    while True:
        try:
            # Take turns, so a long import doesn't hold up a new transcript.
            busy = [
                await embed_next_batch(sessions),
                await embed_next_passages(sessions),
            ]
            delay = 0 if any(busy) else POLL_SECONDS
        except Exception:
            logger.exception("Embedding worker error")
            delay = ERROR_PAUSE_SECONDS

        await asyncio.sleep(delay)


async def embed_next_batch(
    sessions: SessionFactory, embed: EmbedVideos = embed_videos
) -> bool:
    """Embed some videos. Returns False if there were none left."""
    has_vector = (
        select(VideoEmbedding.video_id)
        .where(
            VideoEmbedding.video_id == Video.id,
            VideoEmbedding.model_name == MODEL_NAME,
        )
        .exists()
    )

    async with sessions() as session:
        result = await session.execute(
            select(Video.id, Video.title, Video.description)
            .where(~has_vector)
            .limit(BATCH_SIZE)
        )
        texts = {id: (title, text) for id, title, text in result}

    if not texts:
        return False

    # Slow, so off the event loop and with no transaction open.
    vectors = await asyncio.to_thread(embed, list(texts.values()))

    async with sessions() as session:
        # An import may have changed or removed a video in the meantime.
        # Same lock order as imports: by YouTube ID.
        current = await session.execute(
            select(Video.id, Video.title, Video.description)
            .where(Video.id.in_(texts))
            .order_by(Video.youtube_video_id)
            .with_for_update(read=True)
        )
        unchanged = {
            id for id, title, text in current if texts[id] == (title, text)
        }
        rows = [
            {"video_id": id, "model_name": MODEL_NAME, "embedding": vector}
            for id, vector in zip(texts, vectors)
            if id in unchanged
        ]

        if rows:
            await session.execute(
                insert(VideoEmbedding).on_conflict_do_nothing(), rows
            )

        await session.commit()

    return True


async def embed_next_passages(
    sessions: SessionFactory, embed: EmbedPassages = embed_passages
) -> bool:
    """Embed some transcript passages. Returns False if none were left."""
    key = (TranscriptPassage.transcript_id, TranscriptPassage.position)
    has_vector = (
        select(PassageEmbedding.position)
        .where(
            PassageEmbedding.transcript_id == TranscriptPassage.transcript_id,
            PassageEmbedding.position == TranscriptPassage.position,
            PassageEmbedding.model_name == MODEL_NAME,
        )
        .exists()
    )

    async with sessions() as session:
        result = await session.execute(
            select(*key, TranscriptPassage.text)
            .where(~has_vector)
            .order_by(*key)
            .limit(BATCH_SIZE)
        )
        texts = {(id, position): text for id, position, text in result}

    if not texts:
        return False

    vectors = await asyncio.to_thread(embed, list(texts.values()))

    async with sessions() as session:
        transcript_ids = {id for id, _ in texts}
        # Whoever replaces or deletes a transcript locks it first. So with
        # these locked, the passages read next can't change any more.
        await session.execute(
            select(Transcript.id)
            .where(Transcript.id.in_(transcript_ids))
            .order_by(Transcript.id)
            .with_for_update(read=True)
        )
        current = await session.execute(
            select(*key, TranscriptPassage.text).where(
                tuple_(*key).in_(list(texts))
            )
        )
        unchanged = {
            (id, position)
            for id, position, text in current
            if texts[id, position] == text
        }
        rows = [
            {
                "transcript_id": id,
                "position": position,
                "model_name": MODEL_NAME,
                "embedding": vector,
            }
            for (id, position), vector in zip(texts, vectors)
            if (id, position) in unchanged
        ]

        if rows:
            await session.execute(
                insert(PassageEmbedding).on_conflict_do_nothing(), rows
            )

        await session.commit()

    return True
