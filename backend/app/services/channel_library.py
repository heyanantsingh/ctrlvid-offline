import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import UserChannel
from app.services.catalog import best_thumbnail, parse_count, upsert_channels
from app.services.import_jobs import enqueue_import
from app.services.youtube_api import YouTubeAPIClient
from app.services.youtube_urls import parse_channel_ref


MAX_LINKS = 50
MAX_NAME_LENGTH = 100
_LOOKS_LIKE_LINK = re.compile(r"https?://|(?:www\.)?youtu", re.IGNORECASE)


class SearchProblem(ValueError):
    """Says what to type instead."""


@dataclass(frozen=True, slots=True)
class FoundChannel:
    """A channel someone could follow, with what helps to recognize it."""

    youtube_channel_id: str
    title: str
    # Its @name.
    handle: str | None
    description: str
    thumbnail_url: str | None
    # None if the channel hides it.
    subscribers: int | None


@dataclass(slots=True)
class ChannelSearch:
    channels: list[FoundChannel] = field(default_factory=list)
    # Links that lead nowhere.
    not_found: list[str] = field(default_factory=list)
    # False if these are the channels of links or @names.
    by_name: bool = False


async def find_channels(client: YouTubeAPIClient, wanted: str) -> ChannelSearch:
    """Find channels by name, or by links and @names, one or many."""
    text = wanted.strip()
    refs = {}

    try:
        for link in filter(None, re.split(r"[\s,]+", text)):
            refs.setdefault(parse_channel_ref(link), link)
    except ValueError:
        # A name can have several words, so only links are taken apart.
        if _LOOKS_LIKE_LINK.match(text):
            raise SearchProblem(
                "That isn't a link to a YouTube channel. "
                "Type the channel's name instead."
            ) from None

        items = await client.search_channels(text[:MAX_NAME_LENGTH])
        return ChannelSearch([_found(item) for item in items], by_name=True)

    if not refs:
        raise SearchProblem("Type a channel's name, or paste its link.")
    if len(refs) > MAX_LINKS:
        raise SearchProblem(
            f"That's {len(refs)} channels. Look up to {MAX_LINKS} at a time."
        )

    found = {}
    not_found = []

    for ref, link in refs.items():
        item = await client.find_channel(ref)

        if item is None:
            not_found.append(link)
        else:
            found[item["id"]] = _found(item)

    return ChannelSearch(list(found.values()), not_found)


def _found(item: dict[str, Any]) -> FoundChannel:
    snippet = item["snippet"]
    statistics = item.get("statistics", {})
    hidden = statistics.get("hiddenSubscriberCount")
    return FoundChannel(
        youtube_channel_id=item["id"],
        title=snippet["title"],
        handle=snippet.get("customUrl"),
        description=snippet.get("description", ""),
        thumbnail_url=best_thumbnail(snippet),
        subscribers=(
            None if hidden else parse_count(statistics.get("subscriberCount"))
        ),
    )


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
