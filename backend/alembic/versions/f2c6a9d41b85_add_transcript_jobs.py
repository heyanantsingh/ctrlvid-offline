"""add transcript jobs

Revision ID: f2c6a9d41b85
Revises: e1b94d6a3f72
Create Date: 2026-12-27 18:30:00

"""
from typing import Sequence, Union

from alembic import op
from sqlalchemy.dialects import postgresql
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'f2c6a9d41b85'
down_revision: Union[str, Sequence[str], None] = 'e1b94d6a3f72'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'transcripts',
        sa.Column(
            'by_ai',
            sa.Boolean(),
            server_default=sa.text('false'),
            nullable=False,
        ),
    )
    op.create_table(
        'transcript_jobs',
        sa.Column('id', sa.Integer(), nullable=False),
        sa.Column('user_id', sa.Integer(), nullable=False),
        sa.Column('video_id', sa.Integer(), nullable=False),
        sa.Column(
            'failed',
            sa.Boolean(),
            server_default=sa.text('false'),
            nullable=False,
        ),
        sa.Column(
            'done_seconds',
            sa.Integer(),
            server_default=sa.text('0'),
            nullable=False,
        ),
        sa.Column(
            'lines',
            postgresql.JSONB(),
            server_default=sa.text("'[]'"),
            nullable=False,
        ),
        sa.Column(
            'attempt_count',
            sa.Integer(),
            server_default=sa.text('0'),
            nullable=False,
        ),
        sa.Column('claim_token', sa.String(length=64), nullable=True),
        sa.Column(
            'lease_until', sa.DateTime(timezone=True), nullable=True
        ),
        sa.Column('resume_at', sa.DateTime(timezone=True), nullable=True),
        sa.Column('last_error', sa.Text(), nullable=True),
        sa.Column(
            'created_at',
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
            'user_id', 'video_id', name='uq_transcript_jobs_user_id_video_id'
        ),
    )
    op.create_index(
        op.f('ix_transcript_jobs_video_id'), 'transcript_jobs', ['video_id']
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('transcript_jobs')
    op.drop_column('transcripts', 'by_ai')
