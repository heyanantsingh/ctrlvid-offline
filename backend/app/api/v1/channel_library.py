from typing import Annotated

from fastapi import APIRouter, HTTPException, Query, status
from sqlalchemy import ColumnElement, delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, SessionDep, YouTubeDep
from app.models import Channel, ImportJob, UserChannel, Video
from app.schemas.channel_library import (
    AddChannelsRequest,
    AddChannelsResponse,
    ChannelSearch,
    ImportStatus,
    LibraryChannel,
)
from app.schemas.video_library import CatalogVideo, ChannelVideoPage
from app.services.catalog import video_columns
from app.services.channel_library import (
    SearchProblem,
    add_channels,
    find_channels,
    owns_channel,
)
from app.services.import_jobs import (
    cancel_if_unwanted,
    enqueue_import,
    next_sync_at,
)


router = APIRouter(prefix="/library/channels", tags=["channel library"])

NOT_SAVED = HTTPException(
    status.HTTP_404_NOT_FOUND, "That channel is not in your library."
)


@router.post("")
async def add(
    body: AddChannelsRequest,
    session: SessionDep,
    user: CurrentUser,
    youtube: YouTubeDep,
) -> AddChannelsResponse:
    """Save channels. Their videos are imported in the background."""
    result = await add_channels(session, youtube, user.id, body.urls)
    await session.commit()
    return AddChannelsResponse.model_validate(result)


@router.get("")
async def list_all(
    session: SessionDep, user: CurrentUser
) -> list[LibraryChannel]:
    """List your saved channels by name, with their import progress."""
    return await _load_channels(session, user.id)


# These two are declared before "/{channel_id}", which would match them.
@router.get("/search")
async def search(
    q: Annotated[str, Query(max_length=10_000)],
    user: CurrentUser,
    youtube: YouTubeDep,
) -> ChannelSearch:
    """Find channels on YouTube, by name, link or @name. Saves nothing."""
    try:
        found = await find_channels(youtube, q)
    except SearchProblem as problem:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_CONTENT, str(problem)
        ) from problem
    return ChannelSearch.model_validate(found)


@router.get("/videos")
async def list_latest_videos(
    session: SessionDep,
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> ChannelVideoPage:
    """List videos from all your saved channels, newest first."""
    saved = select(UserChannel.channel_id).where(
        UserChannel.user_id == user.id
    )
    return await _newest_videos(
        session, user.id, Video.channel_id.in_(saved), limit, offset
    )


@router.get("/{channel_id}")
async def get_one(
    channel_id: int, session: SessionDep, user: CurrentUser
) -> LibraryChannel:
    channels = await _load_channels(session, user.id, channel_id)

    if not channels:
        raise NOT_SAVED

    return channels[0]


@router.get("/{channel_id}/videos")
async def list_channel_videos(
    channel_id: int,
    session: SessionDep,
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> ChannelVideoPage:
    """List a saved channel's videos, newest first."""
    if not await owns_channel(session, user.id, channel_id):
        raise NOT_SAVED

    return await _newest_videos(
        session, user.id, Video.channel_id == channel_id, limit, offset
    )


@router.post("/{channel_id}/sync", status_code=status.HTTP_202_ACCEPTED)
async def sync(
    channel_id: int, session: SessionDep, user: CurrentUser
) -> None:
    """Check a channel for new videos, unless it's already importing."""
    if not await owns_channel(session, user.id, channel_id):
        raise NOT_SAVED

    await enqueue_import(session, channel_id, user.id)
    await session.commit()


@router.delete("/{channel_id}", status_code=status.HTTP_204_NO_CONTENT)
async def remove(
    channel_id: int, session: SessionDep, user: CurrentUser
) -> None:
    """Remove a channel. Videos you saved individually are kept."""
    removed = await session.scalar(
        delete(UserChannel)
        .where(
            UserChannel.user_id == user.id,
            UserChannel.channel_id == channel_id,
        )
        .returning(UserChannel.id)
    )

    if removed is None:
        raise NOT_SAVED

    await cancel_if_unwanted(session, channel_id)
    await session.commit()


async def _load_channels(
    session: AsyncSession, user_id: int, channel_id: int | None = None
) -> list[LibraryChannel]:
    video_count = (
        select(func.count())
        .where(Video.channel_id == Channel.id)
        .correlate(Channel)
        .scalar_subquery()
    )
    latest_job_id = (
        select(func.max(ImportJob.id))
        .where(ImportJob.channel_id == Channel.id)
        .correlate(Channel)
        .scalar_subquery()
    )
    query = (
        select(Channel, UserChannel.added_at, video_count, ImportJob)
        .join(UserChannel, UserChannel.channel_id == Channel.id)
        .outerjoin(ImportJob, ImportJob.id == latest_job_id)
        .where(UserChannel.user_id == user_id)
        .order_by(func.lower(Channel.title), Channel.id)
    )

    if channel_id is not None:
        query = query.where(Channel.id == channel_id)

    return [
        LibraryChannel(
            id=channel.id,
            youtube_channel_id=channel.youtube_channel_id,
            title=channel.title,
            custom_url=channel.custom_url,
            thumbnail_url=channel.thumbnail_url,
            video_count=count,
            last_synced_at=channel.last_synced_at,
            next_sync_at=next_sync_at(job),
            added_at=added_at,
            latest_import=job
            and ImportStatus(
                status=job.status,
                processed=job.processed,
                next_resume_at=job.next_resume_at,
                last_error=job.last_error,
            ),
        )
        for channel, added_at, count, job in await session.execute(query)
    ]


async def _newest_videos(
    session: AsyncSession,
    user_id: int,
    condition: ColumnElement[bool],
    limit: int,
    offset: int,
) -> ChannelVideoPage:
    total = await session.scalar(
        select(func.count()).select_from(Video).where(condition)
    )
    rows = await session.execute(
        select(*video_columns(user_id))
        .join(Channel, Channel.id == Video.channel_id)
        .where(condition)
        .order_by(Video.published_at.desc().nulls_last(), Video.id.desc())
        .limit(limit)
        .offset(offset)
    )

    return ChannelVideoPage(
        total=total or 0,
        items=[CatalogVideo(**row) for row in rows.mappings()],
    )
