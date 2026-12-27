from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.video_library import CatalogVideo


class TranscriptUpload(BaseModel):
    text: str = Field(
        max_length=1_000_000,
        description=(
            "The contents of an .srt, .vtt or .sbv file, or plain text with "
            "or without times."
        ),
        examples=["0:00\nWelcome back\n0:04\nToday we're cooking"],
    )


class TranscriptPassage(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # None if the transcript came without times.
    start_seconds: int | None
    text: str


class VideoTranscript(BaseModel):
    video: CatalogVideo
    # Empty if you haven't added a transcript.
    passages: list[TranscriptPassage]
    # Whether AI wrote it.
    by_ai: bool
    # Whether AI could write one: the server has a key, and the video is
    # still on YouTube.
    can_transcribe: bool


class TranscriptOverview(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # False until the server has a key for Gemini.
    ready: bool
    # Your saved videos that could get a transcript.
    missing: int
    # Videos waiting for one now.
    waiting: int
    # Set if all of those are held up, for example by a daily limit.
    resume_at: datetime | None
    problem: str | None
