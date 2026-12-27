
from datetime import datetime

from sqlalchemy import (
    BigInteger,
    Boolean,
    Computed,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


# "simple" keeps every word as written, in any language. "english" adds word
# stems, so "hooks" finds "hook". Weights A and B mark words from the title,
# C and D words from the description.
SEARCH_VECTOR_SQL = """
setweight(to_tsvector('simple', title), 'A') ||
setweight(to_tsvector('english', title), 'B') ||
setweight(to_tsvector('simple', coalesce(description, '')), 'C') ||
setweight(to_tsvector('english', coalesce(description, '')), 'D')
"""


class Video(Base):
    __tablename__ = "videos"

    __table_args__ = (
        UniqueConstraint(
            "youtube_video_id",
            name="uq_videos_youtube_video_id",
        ),
        Index(
            "ix_videos_search_vector",
            "search_vector",
            postgresql_using="gin",
        ),
        Index(
            "ix_videos_title_trgm",
            "title",
            postgresql_using="gin",
            postgresql_ops={"title": "gin_trgm_ops"},
        ),
    )

    id: Mapped[int] = mapped_column(primary_key=True)

    channel_id: Mapped[int] = mapped_column(
        ForeignKey("channels.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )

    youtube_video_id: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
    )

    title: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
    )

    description: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    thumbnail_url: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
    )

    published_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        index=True,
    )

    duration_seconds: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
    )

    view_count: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    like_count: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    comment_count: Mapped[int | None] = mapped_column(
        BigInteger,
        nullable=True,
    )

    availability_status: Mapped[str] = mapped_column(
        String(32),
        default="available",
        server_default=text("'available'"),
        nullable=False,
    )

    # Saved without a key, so only the title, channel and picture are known.
    title_only: Mapped[bool] = mapped_column(
        Boolean,
        default=False,
        server_default=text("false"),
        nullable=False,
    )

    metadata_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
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

    # Maintained by PostgreSQL. Large, so only loaded when asked for.
    search_vector: Mapped[str] = mapped_column(
        TSVECTOR,
        Computed(SEARCH_VECTOR_SQL, persisted=True),
        nullable=False,
        deferred=True,
    )
