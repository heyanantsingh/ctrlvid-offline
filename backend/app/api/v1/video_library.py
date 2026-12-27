from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import func, select

from app.api.deps import (
    CurrentUser,
    OptionalYouTubeDep,
    SessionDep,
    TitlesDep,
)
from app.models import Channel, Video, VideoLibrary
from app.schemas.video_library import (
    AddVideosRequest,
    AddVideosResponse,
    LibraryVideo,
    LibraryVideoPage,
)
from app.services.automatic import (
    is_saved,
    queue_new_videos,
    queue_saved_video,
)
from app.services.catalog import video_columns
from app.services.collections import (
    remove_saved_video,
    save_visible_video,
)
from app.services.video_importer import import_titles, import_videos
from app.services.youtube_urls import split_valid_video_ids


router = APIRouter(prefix="/library/videos", tags=["video library"])

NOT_SAVED = HTTPException(
    status.HTTP_404_NOT_FOUND, "That video is not in your library."
)


@router.post("")
async def add_videos(
    body: AddVideosRequest,
    session: SessionDep,
    user: CurrentUser,
    youtube: OptionalYouTubeDep,
    titles: TitlesDep,
) -> AddVideosResponse:
    """Save individual videos. Bad links are reported, not fatal.

    Without a YouTube key only their titles are known at first.
    """
    video_ids, invalid = split_valid_video_ids(body.urls)
    result = (
        await import_videos(session, youtube, user.id, video_ids)
        if youtube
        else await import_titles(session, titles, user.id, video_ids)
    )
    await queue_new_videos(session, user, result.added_ids, result.music_ids)
    await session.commit()

    response = AddVideosResponse.model_validate(result)
    response.invalid = invalid
    return response


@router.get("")
async def list_videos(
    session: SessionDep,
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> LibraryVideoPage:
    """List your saved videos, most recently added first."""
    total = await session.scalar(
        select(func.count()).where(VideoLibrary.user_id == user.id)
    )
    rows = await session.execute(
        select(*video_columns(user.id), VideoLibrary.added_at)
        .join(VideoLibrary, VideoLibrary.video_id == Video.id)
        .join(Channel, Channel.id == Video.channel_id)
        .where(VideoLibrary.user_id == user.id)
        .order_by(VideoLibrary.added_at.desc(), VideoLibrary.id.desc())
        .limit(limit)
        .offset(offset)
    )

    return LibraryVideoPage(
        total=total or 0,
        items=[LibraryVideo(**row) for row in rows.mappings()],
    )


@router.put("/{video_id}", status_code=status.HTTP_204_NO_CONTENT)
async def save_video(
    video_id: int,
    session: SessionDep,
    user: CurrentUser,
    youtube: OptionalYouTubeDep,
) -> None:
    """Save a video from one of your channels, using its `id`."""
    is_new = not await is_saved(session, user.id, video_id)

    if not await save_visible_video(session, user.id, video_id):
        raise NOT_SAVED

    await session.commit()

    if is_new:
        await queue_saved_video(session, user, video_id, youtube)
        await session.commit()


@router.delete("/{video_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_video(
    video_id: int,
    session: SessionDep,
    user: CurrentUser,
) -> None:
    """Remove a video, using its `id`, from your library and collections."""
    if not await remove_saved_video(session, user.id, video_id):
        raise NOT_SAVED

    await session.commit()
