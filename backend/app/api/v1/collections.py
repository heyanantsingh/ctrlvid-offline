from typing import Annotated

from fastapi import APIRouter, HTTPException, Path, Query, status
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import CurrentUser, OptionalYouTubeDep, SessionDep
from app.models import Channel, Collection, CollectionVideo, Video
from app.schemas.collection import CollectionName, CollectionSummary
from app.schemas.video_library import LibraryVideo, LibraryVideoPage
from app.services.automatic import is_saved, queue_saved_video
from app.services.catalog import video_columns
from app.services.collections import save_visible_video, summaries


router = APIRouter(prefix="/collections", tags=["collections"])

# The largest PostgreSQL integer.
RowId = Annotated[int, Path(ge=1, le=2_147_483_647)]

NOT_FOUND = HTTPException(
    status.HTTP_404_NOT_FOUND, "You don't have that collection."
)
NAME_TAKEN = HTTPException(
    status.HTTP_409_CONFLICT, "You already have a collection with that name."
)


async def _check_owner(
    session: AsyncSession, user_id: int, collection_id: int
) -> None:
    """Answer 404 unless it's the user's, and keep it from being deleted."""
    owned = await session.scalar(
        select(Collection.id)
        .where(Collection.id == collection_id, Collection.user_id == user_id)
        .with_for_update(key_share=True, read=True)
    )

    if owned is None:
        raise NOT_FOUND


async def _summary(
    session: AsyncSession, user_id: int, collection_id: int
) -> CollectionSummary:
    rows = await session.execute(
        summaries(user_id).where(Collection.id == collection_id)
    )
    row = rows.mappings().one_or_none()

    if row is None:
        raise NOT_FOUND

    return CollectionSummary(**row)


@router.get("")
async def list_collections(
    session: SessionDep, user: CurrentUser
) -> list[CollectionSummary]:
    """List your collections by name."""
    rows = await session.execute(summaries(user.id))
    return [CollectionSummary(**row) for row in rows.mappings()]


@router.post("", status_code=status.HTTP_201_CREATED)
async def create_collection(
    body: CollectionName, session: SessionDep, user: CurrentUser
) -> CollectionSummary:
    """Create an empty collection. Names ignore upper and lower case."""
    collection_id = await session.scalar(
        insert(Collection)
        .values(user_id=user.id, name=body.name)
        .on_conflict_do_nothing()
        .returning(Collection.id)
    )

    if collection_id is None:
        raise NAME_TAKEN

    await session.commit()
    return await _summary(session, user.id, collection_id)


@router.get("/{collection_id}")
async def get_collection(
    collection_id: RowId, session: SessionDep, user: CurrentUser
) -> CollectionSummary:
    return await _summary(session, user.id, collection_id)


@router.patch("/{collection_id}")
async def rename_collection(
    collection_id: RowId,
    body: CollectionName,
    session: SessionDep,
    user: CurrentUser,
) -> CollectionSummary:
    user_id = user.id
    try:
        await session.execute(
            update(Collection)
            .where(
                Collection.id == collection_id, Collection.user_id == user_id
            )
            .values(name=body.name)
            .execution_options(synchronize_session=False)
        )
        await session.commit()
    except IntegrityError:
        await session.rollback()
        raise NAME_TAKEN

    return await _summary(session, user_id, collection_id)


@router.delete("/{collection_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_collection(
    collection_id: RowId, session: SessionDep, user: CurrentUser
) -> None:
    """Delete a collection. Its videos stay in your library."""
    deleted = await session.scalar(
        delete(Collection)
        .where(Collection.id == collection_id, Collection.user_id == user.id)
        .returning(Collection.id)
    )

    if deleted is None:
        raise NOT_FOUND

    await session.commit()


@router.get("/{collection_id}/videos")
async def list_collection_videos(
    collection_id: RowId,
    session: SessionDep,
    user: CurrentUser,
    limit: Annotated[int, Query(ge=1, le=100)] = 50,
    offset: Annotated[int, Query(ge=0, le=1_000_000)] = 0,
) -> LibraryVideoPage:
    """List a collection's videos, most recently added first."""
    await _check_owner(session, user.id, collection_id)
    total = await session.scalar(
        select(func.count()).where(
            CollectionVideo.collection_id == collection_id
        )
    )
    rows = await session.execute(
        select(*video_columns(user.id), CollectionVideo.added_at)
        .join(CollectionVideo, CollectionVideo.video_id == Video.id)
        .join(Channel, Channel.id == Video.channel_id)
        .where(CollectionVideo.collection_id == collection_id)
        .order_by(CollectionVideo.added_at.desc(), CollectionVideo.id.desc())
        .limit(limit)
        .offset(offset)
    )

    return LibraryVideoPage(
        total=total or 0,
        items=[LibraryVideo(**row) for row in rows.mappings()],
    )


@router.put(
    "/{collection_id}/videos/{video_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def add_to_collection(
    collection_id: RowId,
    video_id: RowId,
    session: SessionDep,
    user: CurrentUser,
    youtube: OptionalYouTubeDep,
) -> None:
    """Add a video you can see. This also saves it to your library."""
    await _check_owner(session, user.id, collection_id)

    is_new = not await is_saved(session, user.id, video_id)

    if not await save_visible_video(session, user.id, video_id):
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That video is not in your library."
        )

    await session.execute(
        insert(CollectionVideo)
        .values(collection_id=collection_id, video_id=video_id)
        .on_conflict_do_nothing(index_elements=["collection_id", "video_id"])
    )
    await session.commit()

    if is_new:
        await queue_saved_video(session, user, video_id, youtube)
        await session.commit()


@router.delete(
    "/{collection_id}/videos/{video_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def remove_from_collection(
    collection_id: RowId,
    video_id: RowId,
    session: SessionDep,
    user: CurrentUser,
) -> None:
    """Take a video out of a collection. It stays in your library."""
    await _check_owner(session, user.id, collection_id)
    removed = await session.scalar(
        delete(CollectionVideo)
        .where(
            CollectionVideo.collection_id == collection_id,
            CollectionVideo.video_id == video_id,
        )
        .returning(CollectionVideo.id)
    )

    if removed is None:
        raise HTTPException(
            status.HTTP_404_NOT_FOUND, "That video is not in the collection."
        )

    await session.commit()
