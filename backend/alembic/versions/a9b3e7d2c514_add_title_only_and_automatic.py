"""add title-only videos and automatic transcripts

Revision ID: a9b3e7d2c514
Revises: f2c6a9d41b85
Create Date: 2026-12-28 00:30:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'a9b3e7d2c514'
down_revision: Union[str, Sequence[str], None] = 'f2c6a9d41b85'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    for table, column in (
        ('videos', 'title_only'),
        ('users', 'automatic_transcripts'),
    ):
        op.add_column(
            table,
            sa.Column(
                column,
                sa.Boolean(),
                server_default=sa.text('false'),
                nullable=False,
            ),
        )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('users', 'automatic_transcripts')
    op.drop_column('videos', 'title_only')
