from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints


class Exchange(BaseModel):
    question: str = Field(max_length=500)
    # Empty if nothing was found.
    answer: str = Field(max_length=20_000)
    # The videos it came from.
    video_titles: list[Annotated[str, Field(max_length=500)]] = Field(
        max_length=100
    )


class Question(BaseModel):
    question: Annotated[
        str,
        StringConstraints(strip_whitespace=True, min_length=1, max_length=500),
    ] = Field(examples=["What did they say about saving money?"])
    # What's said in videos, or their titles and descriptions.
    source: Literal["transcripts", "descriptions"] = "transcripts"
    # Only the videos in this collection of yours.
    collection_id: int | None = Field(default=None, ge=1, le=2_147_483_647)
    # What was asked before, oldest first, so this can build on it.
    earlier: list[Exchange] = Field(default=[], max_length=10)


class AskStatus(BaseModel):
    # False until the server has a key for an AI service.
    ready: bool
    # Where questions are sent: the first, or if that has reached its limit,
    # the next.
    services: list[str]
    # Whether the first one gets whole transcripts, not just what matches.
    reads_all: bool
    # Whether you have any transcripts to ask about.
    has_transcripts: bool


class AnswerSource(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    video_id: int
    youtube_video_id: str
    video_title: str
    channel_title: str
    # False if the text is the video's description.
    spoken: bool
    # None if the transcript came without times.
    start_seconds: int | None
    text: str


class AnswerPart(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    text: str
    # Which sources this rests on, counting from 1.
    sources: list[int]


class Answer(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # Both empty if nothing in your library answers the question.
    parts: list[AnswerPart]
    sources: list[AnswerSource]
