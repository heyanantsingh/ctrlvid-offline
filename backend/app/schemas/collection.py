from typing import Annotated

from pydantic import BaseModel, StringConstraints


class CollectionName(BaseModel):
    name: Annotated[
        str,
        StringConstraints(
            strip_whitespace=True,
            min_length=1,
            max_length=120,
            # One line, and no NUL, which PostgreSQL can't store.
            pattern=r"^[^\x00-\x1f\x7f]+$",
        ),
    ]


class CollectionSummary(BaseModel):
    id: int
    name: str
    video_count: int
    # The picture of the video added last.
    thumbnail_url: str | None
