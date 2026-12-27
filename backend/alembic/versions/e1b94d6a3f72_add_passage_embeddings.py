"""add passage embeddings

Revision ID: e1b94d6a3f72
Revises: d7a2f5c81b64
Create Date: 2026-12-27 10:00:00

"""
from typing import Sequence, Union

from alembic import op
from pgvector.sqlalchemy import Vector
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'e1b94d6a3f72'
down_revision: Union[str, Sequence[str], None] = 'd7a2f5c81b64'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_table(
        'passage_embeddings',
        sa.Column(
            'transcript_id', sa.Integer(), autoincrement=False, nullable=False
        ),
        sa.Column(
            'position', sa.Integer(), autoincrement=False, nullable=False
        ),
        sa.Column('model_name', sa.String(length=150), nullable=False),
        sa.Column('embedding', Vector(384), nullable=False),
        sa.Column(
            'created_at',
            sa.DateTime(timezone=True),
            server_default=sa.text('now()'),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ['transcript_id', 'position'],
            [
                'transcript_passages.transcript_id',
                'transcript_passages.position',
            ],
            name='fk_passage_embeddings_passage',
            ondelete='CASCADE',
        ),
        sa.PrimaryKeyConstraint('transcript_id', 'position', 'model_name'),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_table('passage_embeddings')
