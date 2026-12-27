from datetime import datetime

from sqlalchemy import (
    Boolean,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


# As for videos: every word as written, plus English word stems.
PASSAGE_VECTOR_SQL = "to_tsvector('simple', text) || to_tsvector('english', text)"


class Transcript(Base):
    """What is said in a video, for the one user who added it."""

    __tablename__ = "transcripts"

    __table_args__ = (
        UniqueConstraint(
            "user_id",
            "video_id",
            name="uq_transcripts_user_id_video_id",
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    user_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )

    video_id: Mapped[int] = mapped_column(
        ForeignKey("videos.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    # Written by AI, rather than provided by the user.
    by_ai: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("false"),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )

    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class TranscriptPassage(Base):
    """A few sentences of a transcript: what one search result points at."""

    __tablename__ = "transcript_passages"

    __table_args__ = (
        Index(
            "ix_transcript_passages_search_vector",
            "search_vector",
            postgresql_using="gin",
        ),
    )

    transcript_id: Mapped[int] = mapped_column(
        ForeignKey("transcripts.id", ondelete="CASCADE"),
        primary_key=True,
    )

    # Counts from 0.
    position: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=False,
    )

    # Missing if the transcript came without times.
    start_seconds: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    text: Mapped[str] = mapped_column(
        Text,
        nullable=False,
    )

    # Maintained by PostgreSQL. Only loaded when asked for.
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed(PASSAGE_VECTOR_SQL, persisted=True),
        nullable=False,
        deferred=True,
    )
