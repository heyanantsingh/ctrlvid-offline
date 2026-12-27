"""Named groups of a user's saved videos.

Every video in a collection is also in its owner's video library: adding one
here saves it, and removing it from the library takes it out of here.
"""

from typing import Any

from sqlalchemy import Select, delete, func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Collection, CollectionVideo, Video, VideoLibrary
from app.services.search import in_library


def summaries(user_id: int) -> Select[Any]:
    """What CollectionSummary needs, for each of a user's collections."""
    video_count = (
        select(func.count())
        .where(CollectionVideo.collection_id == Collection.id)
        .scalar_subquery()
    )
    thumbnail_url = (
        select(Video.thumbnail_url)
        .join(CollectionVideo, CollectionVideo.video_id == Video.id)
        .where(
            CollectionVideo.collection_id == Collection.id,
            Video.thumbnail_url.is_not(None),
        )
        .order_by(CollectionVideo.added_at.desc(), CollectionVideo.id.desc())
        .limit(1)
        .scalar_subquery()
    )
    return (
        select(
            Collection.id,
            Collection.name,
            video_count.label("video_count"),
            thumbnail_url.label("thumbnail_url"),
        )
        .where(Collection.user_id == user_id)
        .order_by(func.lower(Collection.name))
    )


async def save_visible_video(
    session: AsyncSession, user_id: int, video_id: int
) -> bool:
    """Save a video the user can already see. False if they can't see it.

    The caller owns the transaction. The library row stays locked until it
    ends, so the video can't be removed halfway through.
    """
    visible = await session.scalar(
        select(Video.id).where(
            Video.id == video_id, in_library(user_id, "all")
        )
    )

    if visible is None:
        return False

    statement = insert(VideoLibrary).values(user_id=user_id, video_id=video_id)
    await session.execute(
        statement.on_conflict_do_update(
            index_elements=["user_id", "video_id"],
            # Changes nothing, but unlike "do nothing" it takes the lock.
            set_={"video_id": statement.excluded.video_id},
        )
    )
    return True


async def remove_saved_video(
    session: AsyncSession, user_id: int, video_id: int
) -> bool:
    """Remove a video from the library and every collection of the user's.

    False if it wasn't saved. The caller owns the transaction.
    """
    removed = await session.scalar(
        delete(VideoLibrary)
        .where(
            VideoLibrary.user_id == user_id,
            VideoLibrary.video_id == video_id,
        )
        .returning(VideoLibrary.id)
    )

    if removed is None:
        return False

    await session.execute(
        delete(CollectionVideo)
        .where(
            CollectionVideo.video_id == video_id,
            CollectionVideo.collection_id.in_(
                select(Collection.id).where(Collection.user_id == user_id)
            ),
        )
        .execution_options(synchronize_session=False)
    )
    return True
