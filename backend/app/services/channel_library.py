from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import UserChannel
from app.services.catalog import upsert_channels
from app.services.import_jobs import enqueue_import
from app.services.youtube_api import YouTubeAPIClient
from app.services.youtube_urls import parse_channel_ref


@dataclass(slots=True)
class AddChannelsResult:
    added: list[str] = field(default_factory=list)
    already_saved: list[str] = field(default_factory=list)
    not_found: list[str] = field(default_factory=list)
    invalid: list[str] = field(default_factory=list)


async def add_channels(
    session: AsyncSession,
    client: YouTubeAPIClient,
    user_id: int,
    links: Sequence[str],
) -> AddChannelsResult:
    """Save channels to a user's library and queue their imports.

    `added` and `already_saved` hold channel titles; the others repeat the
    input. The caller owns the transaction. All YouTube requests are made
    before the first write, so a failed one saves nothing.
    """
    result = AddChannelsResult()
    refs = {}

    for link in links:
        try:
            refs.setdefault(parse_channel_ref(link), link)
        except ValueError:
            result.invalid.append(link)

    found = {}

    for ref, link in refs.items():
        item = await client.find_channel(ref)

        if item is None:
            result.not_found.append(link)
        else:
            found[item["id"]] = item

    channel_pks = await upsert_channels(session, list(found.values()))

    for youtube_id, item in found.items():
        channel_id = channel_pks[youtube_id]
        title = item["snippet"]["title"]
        is_new = await session.scalar(
            insert(UserChannel)
            .values(user_id=user_id, channel_id=channel_id)
            .on_conflict_do_nothing(index_elements=["user_id", "channel_id"])
            .returning(UserChannel.id)
        )

        if is_new:
            await enqueue_import(session, channel_id, user_id)
            result.added.append(title)
        else:
            result.already_saved.append(title)

    return result


async def owns_channel(
    session: AsyncSession, user_id: int, channel_id: int
) -> bool:
    row = await session.scalar(
        select(UserChannel.id).where(
            UserChannel.user_id == user_id,
            UserChannel.channel_id == channel_id,
        )
    )
    return row is not None
