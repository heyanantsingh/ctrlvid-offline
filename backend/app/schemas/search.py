from typing import Literal

from pydantic import BaseModel, ConfigDict

from app.schemas.video_library import CatalogVideo


class SpokenMatch(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    # None if the transcript came without times.
    start_seconds: int | None
    snippet: str


class RelatedVideo(CatalogVideo):
    # The moment closest in meaning, if one in your transcript is close.
    spoken: SpokenMatch | None


class SearchMoment(SpokenMatch):
    # All moments with as many of the words, for showing them on a line.
    times: list[int]


class SearchHit(CatalogVideo):
    matched_in: list[
        Literal["title", "channel", "description", "transcript"]
    ]
    # Part of the description.
    snippet: str | None
    # The best moment in your transcript.
    spoken: SearchMoment | None


class SearchPage(BaseModel):
    total: int
    # What was searched for instead, if the query looked misspelled.
    corrected: str | None
    # The words searched for, so they can be highlighted.
    terms: list[str]
    items: list[SearchHit]
    # Similar in meaning, without containing every word. First page only.
    related: list[RelatedVideo]
