from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


VideoLink = Annotated[str, Field(max_length=2048)]


class AddVideosRequest(BaseModel):
    urls: list[VideoLink] = Field(
        min_length=1,
        max_length=500,
        description="YouTube video links or 11-character video IDs.",
        examples=[["https://youtu.be/dQw4w9WgXcQ"]],
    )


class AddVideosResponse(BaseModel):
    """Lists YouTube video IDs, except `invalid`, which repeats the input."""

    model_config = ConfigDict(from_attributes=True)

    added_ids: list[str]
    already_saved_ids: list[str]
    unavailable_ids: list[str]
    channel_unresolved_ids: list[str]
    invalid: list[str] = []


class TranscriptJobStatus(BaseModel):
    """How far AI is with writing down what's said in a video."""

    state: Literal["waiting", "working", "paused", "failed"]
    done_seconds: int
    resume_at: datetime | None
    # Why it's paused or failed.
    problem: str | None


class CatalogVideo(BaseModel):
    id: int
    youtube_video_id: str
    title: str
    description: str | None
    thumbnail_url: str | None
    published_at: datetime | None
    duration_seconds: int | None
    view_count: int | None
    availability_status: str
    channel_title: str
    youtube_channel_id: str
    # Whether you saved this video on its own.
    saved: bool
    # Your collections it's in.
    collection_ids: list[int]
    # Whether you've added what is said in it.
    has_transcript: bool
    # Set while waiting for one written by AI, or if that failed.
    transcript_job: TranscriptJobStatus | None


class LibraryVideo(CatalogVideo):
    added_at: datetime


class LibraryVideoPage(BaseModel):
    total: int
    items: list[LibraryVideo]


class ChannelVideoPage(BaseModel):
    total: int
    items: list[CatalogVideo]
