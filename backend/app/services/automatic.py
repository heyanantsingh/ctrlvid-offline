"""Gets transcripts for new videos, for users who turned that on."""

import logging
from collections.abc import Collection

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models import Transcript, User, Video, VideoLibrary
from app.services.transcript_jobs import CAN_TRANSCRIBE, request_transcript
from app.services.youtube_api import YouTubeAPIClient, YouTubeAPIError


logger = logging.getLogger(__name__)

# YouTube's number for the category.
MUSIC = "10"


async def queue_new_videos(
    session: AsyncSession,
    user: User,
    youtube_video_ids: Collection[str],
    music: Collection[str],
) -> None:
    """Put videos that were just saved on the list. The caller commits.

    Music is left out: lyrics are of little use for searching and asking, and
    would use up the limit.
    """
    if not (user.automatic_transcripts and settings.gemini_api_key):
        return

    video_ids = await session.scalars(
        select(Video.id)
        .where(
            Video.youtube_video_id.in_(set(youtube_video_ids) - set(music)),
            CAN_TRANSCRIBE,
            ~exists().where(
                Transcript.video_id == Video.id, Transcript.user_id == user.id
            ),
        )
        .order_by(Video.id)
    )

    for video_id in video_ids.all():
        await request_transcript(session, user.id, video_id)


async def is_saved(
    session: AsyncSession, user_id: int, video_id: int
) -> bool:
    return bool(
        await session.scalar(
            select(
                exists().where(
                    VideoLibrary.user_id == user_id,
                    VideoLibrary.video_id == video_id,
                )
            )
        )
    )


async def queue_saved_video(
    session: AsyncSession,
    user: User,
    video_id: int,
    youtube: YouTubeAPIClient | None,
) -> None:
    """The same for one that came from a channel. The caller commits."""
    if not (user.automatic_transcripts and settings.gemini_api_key):
        return

    youtube_id = await session.scalar(
        select(Video.youtube_video_id).where(Video.id == video_id)
    )

    if youtube_id is None:
        return

    music: set[str] = set()

    if youtube:
        try:
            found = await youtube.fetch_videos([youtube_id])
            music = music_among(found.items)
        except YouTubeAPIError as error:
            # Saving it matters more than leaving out a song.
            logger.warning("Could not look up a category: %s", error)

    await queue_new_videos(session, user, [youtube_id], music)


def music_among(items: list[dict]) -> set[str]:
    return {
        item["id"]
        for item in items
        if item["snippet"].get("categoryId") == MUSIC
    }
