from datetime import datetime

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    DateTime,
    ForeignKeyConstraint,
    Integer,
    String,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class PassageEmbedding(Base):
    """What a transcript passage means.

    There is no approximate index: searches compare one user's passages
    exactly, which such an index can't be limited to.
    """

    __tablename__ = "passage_embeddings"

    __table_args__ = (
        ForeignKeyConstraint(
            ["transcript_id", "position"],
            [
                "transcript_passages.transcript_id",
                "transcript_passages.position",
            ],
            name="fk_passage_embeddings_passage",
            ondelete="CASCADE",
        ),
    )

    transcript_id: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=False,
    )

    position: Mapped[int] = mapped_column(
        Integer,
        primary_key=True,
        autoincrement=False,
    )

    model_name: Mapped[str] = mapped_column(
        String(150),
        primary_key=True,
    )

    embedding: Mapped[list[float]] = mapped_column(
        Vector(384),
        nullable=False,
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )
