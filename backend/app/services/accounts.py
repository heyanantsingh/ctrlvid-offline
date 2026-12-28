"""Deletes an account, and everything nobody else needs."""

from sqlalchemy import delete, exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Channel, User, UserChannel, Video, VideoLibrary
from app.services.api_keys import FIELDS, remove_key


async def delete_account(session: AsyncSession, user_id: int) -> None:
    """Delete someone's account and library, and commit.

    Videos and channels are shared, so only those that nobody else saved or
    follows go too. With the last account, the saved keys are deleted as well.
    """
    # The database deletes what belongs to the account along with it.
    await _delete(session, User, User.id == user_id)
    await _delete(
        session,
        Video,
        ~exists().where(VideoLibrary.video_id == Video.id),
        ~exists().where(UserChannel.channel_id == Video.channel_id),
    )
    await _delete(
        session,
        Channel,
        ~exists().where(UserChannel.channel_id == Channel.id),
        ~exists().where(Video.channel_id == Channel.id),
    )
    is_last = await session.scalar(select(User.id).limit(1)) is None
    await session.commit()

    if is_last:
        for name in FIELDS:
            remove_key(name)


async def _delete(session: AsyncSession, model, *conditions) -> None:
    await session.execute(
        delete(model)
        .where(*conditions)
        .execution_options(synchronize_session=False)
    )
