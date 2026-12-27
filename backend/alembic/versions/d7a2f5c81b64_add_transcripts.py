"""add transcripts

Revision ID: d7a2f5c81b64
Revises: c4e8b2f19a37
Create Date: 2026-12-26 13:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


# revision identifiers, used by Alembic.
revision: str = 'd7a2f5c81b64'
down_revision: Union[str, Sequence[str], None] = 'c4e8b2f19a37'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'transcripts',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('video_id', sa.Integer(), nullable=False),
        sa.Column(
            'created_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.Column(
            'updated_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
        sa.ForeignKeyConstraint(
            ['video_id'], ['videos.id'], ondelete='CASCADE'
        ),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint(
            'user_id', 'video_id', name='uq_transcripts_user_id_video_id'
        ),
    )
    op.create_index(
        op.f('ix_transcripts_video_id'), 'transcripts', ['video_id']
    )
    op.create_table(
        'transcript_passages',
        sa.Column('transcript_id', sa.Integer(), nullable=False),
        sa.Column(
            'position', sa.Integer(), autoincrement=False, nullable=False
        ),
        sa.Column('start_seconds', sa.Integer(), nullable=True),
        sa.Column('text', sa.Text(), nullable=False),
        sa.Column(
            'search_vector',
            postgresql.TSVECTOR(),
            sa.Computed(
                "to_tsvector('simple', text) || to_tsvector('english', text)",
                persisted=True,
            ),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ['transcript_id'], ['transcripts.id'], ondelete='CASCADE'
        ),
        sa.PrimaryKeyConstraint('transcript_id', 'position'),
    )
    op.create_index(
        'ix_transcript_passages_search_vector',
        'transcript_passages',
        ['search_vector'],
        postgresql_using='gin',
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('transcript_passages')
    op.drop_table('transcripts')
