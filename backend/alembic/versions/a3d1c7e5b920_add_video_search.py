"""add video search

Revision ID: a3d1c7e5b920
Revises: f489b965cfa2
Create Date: 2026-12-25 23:10:00

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = 'a3d1c7e5b920'
down_revision: Union[str, Sequence[str], None] = 'f489b965cfa2'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute("CREATE EXTENSION IF NOT EXISTS fuzzystrmatch")
    op.execute(
        """
        ALTER TABLE videos ADD COLUMN search_vector tsvector NOT NULL
        GENERATED ALWAYS AS (
            setweight(to_tsvector('simple', title), 'A') ||
            setweight(to_tsvector('english', title), 'B') ||
            setweight(to_tsvector('simple', coalesce(description, '')), 'C') ||
            setweight(to_tsvector('english', coalesce(description, '')), 'D')
        ) STORED
        """
    )
    op.create_index(
        'ix_videos_search_vector',
        'videos',
        ['search_vector'],
        postgresql_using='gin',
    )
    op.create_index(
        'ix_videos_title_trgm',
        'videos',
        ['title'],
        postgresql_using='gin',
        postgresql_ops={'title': 'gin_trgm_ops'},
    )


def downgrade() -> None:
    """Downgrade schema."""
    # The extensions stay: dropping them could break other tables.
    op.drop_index('ix_videos_title_trgm', table_name='videos')
    op.drop_index('ix_videos_search_vector', table_name='videos')
    op.drop_column('videos', 'search_vector')
