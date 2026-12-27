from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, status
from sqlalchemy import RowMapping, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, OptionalYouTubeDep, SessionDep
from app.core.config import settings
from app.models import Channel, Transcript, Video
from app.schemas.transcript import (
    TranscriptOverview,
    TranscriptPassage,
    TranscriptUpload,
    VideoTranscript,
)
from app.schemas.video_library import CatalogVideo
from app.services.automatic import music_among
from app.services.catalog import video_columns
from app.services.search import in_library
from app.services.transcript_jobs import (
    cancel,
    get_overview,
    missing_videos,
    request_all,
    request_transcript,
)
from app.services.transcripts import (
    delete_transcript,
    get_passages,
    parse_transcript,
    save_transcript,
)
from app.services.youtube_titles import is_music_channel


router = APIRouter(
    prefix="/videos/{video_id}/transcript", tags=["transcripts"]
)
library_router = APIRouter(
    prefix="/library/transcripts", tags=["transcripts"]
)

# The largest PostgreSQL integer.
VideoId = Annotated[int, Path(ge=1, le=2_147_483_647)]


async def _visible_video(
    session: AsyncSession, user_id: int, video_id: int
) -> RowMapping:
    rows = await session.execute(
        select(*video_columns(user_id))
        .join(Channel, Channel.id == Video.channel_id)
        .where(Video.id == video_id, in_library(user_id, "all"))
    )
    video = rows.mappings().one_or_none()

    if video is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That video is not in your library."
        )

    return video


def _can_transcribe(video: RowMapping) -> bool:
    return (
        bool(video["duration_seconds"] or video["title_only"])
        and video["availability_status"] == "available"
    )


def _require_key() -> None:
    if not settings.gemini_api_key:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE,
            "Add a Gemini key on the Settings page first.",
        )


@router.get("")
async def read_transcript(
    video_id: VideoId, session: SessionDep, user: CurrentUser
) -> VideoTranscript:
    """Read a video's transcript, if you've added one."""
    video = await _visible_video(session, user.id, video_id)
    passages = await get_passages(session, user.id, video_id)

    return VideoTranscript(
        video=CatalogVideo(**video),
        passages=[TranscriptPassage.model_validate(p) for p in passages],
        by_ai=bool(
            await session.scalar(
                select(Transcript.by_ai).where(
                    Transcript.user_id == user.id,
                    Transcript.video_id == video_id,
                )
            )
        ),
        can_transcribe=bool(settings.gemini_api_key)
        and _can_transcribe(video),
    )


@router.put("", status_code=status.HTTP_204_NO_CONTENT)
async def add_transcript(
    video_id: VideoId,
    body: TranscriptUpload,
    session: SessionDep,
    user: CurrentUser,
) -> None:
    """Add or replace a video's transcript. Only you can see it."""
    await _visible_video(session, user.id, video_id)
    passages = parse_transcript(body.text)

    if not passages:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT,
            "There are no words in that transcript.",
        )

    # Yours counts, so AI needn't write one any more. Before saving, as the
    # worker locks these two in this order as well.
    await cancel(session, user.id, video_id)
    await save_transcript(session, user.id, video_id, passages)
    await session.commit()


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def remove_transcript(
    video_id: VideoId, session: SessionDep, user: CurrentUser
) -> None:
    await _visible_video(session, user.id, video_id)

    if not await delete_transcript(session, user.id, video_id):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That video has no transcript."
        )

    await session.commit()


@router.post("/job", status_code=status.HTTP_202_ACCEPTED)
async def start_transcript(
    video_id: VideoId, session: SessionDep, user: CurrentUser
) -> None:
    """Have AI write a transcript. Replaces the one there is, once done."""
    _require_key()
    video = await _visible_video(session, user.id, video_id)

    if not _can_transcribe(video):
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            "This video is live, or no longer on YouTube.",
        )

    await request_transcript(session, user.id, video_id)
    await session.commit()


@router.delete("/job", status_code=status.HTTP_204_NO_CONTENT)
async def stop_transcript(
    video_id: VideoId, session: SessionDep, user: CurrentUser
) -> None:
    await cancel(session, user.id, video_id)
    await session.commit()


@library_router.get("")
async def read_overview(
    session: SessionDep, user: CurrentUser
) -> TranscriptOverview:
    """How many of your saved videos lack a transcript or wait for one."""
    overview = await get_overview(session, user.id)
    return TranscriptOverview(
        ready=bool(settings.gemini_api_key),
        missing=overview.missing,
        waiting=overview.waiting,
        resume_at=overview.resume_at,
        problem=overview.problem,
    )


@library_router.post("", status_code=status.HTTP_202_ACCEPTED)
async def start_all_transcripts(
    session: SessionDep, user: CurrentUser, youtube: OptionalYouTubeDep
) -> None:
    """Have AI write transcripts for all your saved videos without one.

    Leaves out music. Also gives waiting ones another try right away.
    """
    _require_key()
    video_ids = await missing_videos(session, user.id)
    await session.commit()
    music: set[str] = set()

    if youtube and video_ids:
        music = music_among((await youtube.fetch_videos(video_ids)).items)
    elif video_ids:
        rows = await session.execute(
            select(Video.youtube_video_id, Channel.title)
            .join(Channel, Channel.id == Video.channel_id)
            .where(Video.youtube_video_id.in_(video_ids))
        )
        music = {id for id, title in rows if is_music_channel(title)}

    await request_all(session, user.id, music)
    await session.commit()


@library_router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def stop_all_transcripts(
    session: SessionDep, user: CurrentUser
) -> None:
    await cancel(session, user.id)
    await session.commit()
