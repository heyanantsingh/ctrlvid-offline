from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field


ChannelLink = Annotated[str, Field(max_length=2048)]


class AddChannelsRequest(BaseModel):
    urls: list[ChannelLink] = Field(
        min_length=1,
        max_length=100,
        description="YouTube channel links, @handles or UC... IDs.",
        examples=[["https://www.youtube.com/@Fireship"]],
    )


class AddChannelsResponse(BaseModel):
    """Channel titles, except `not_found` and `invalid`: the input."""

    model_config = ConfigDict(from_attributes=True)

    added: list[str]
    already_saved: list[str]
    not_found: list[str]
    invalid: list[str]


class FoundChannel(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    youtube_channel_id: str
    title: str
    # Its @name.
    handle: str | None
    description: str
    thumbnail_url: str | None
    # None if the channel hides it.
    subscribers: int | None


class ChannelSearch(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # The best matches first.
    channels: list[FoundChannel]
    # Links that lead nowhere.
    not_found: list[str]
    # False if these are the channels of links or @names.
    by_name: bool


class ImportStatus(BaseModel):
    status: str
    processed: int
    next_resume_at: datetime | None
    last_error: str | None


class LibraryChannel(BaseModel):
    id: int
    youtube_channel_id: str
    title: str
    custom_url: str | None
    thumbnail_url: str | None
    video_count: int
    last_synced_at: datetime | None
    # When it's next checked automatically. None while importing, or if off.
    next_sync_at: datetime | None
    added_at: datetime
    latest_import: ImportStatus | None
