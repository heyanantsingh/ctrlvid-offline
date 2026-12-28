"""add the letters Hindi is written in

Revision ID: b4d8f1c7e263
Revises: a9b3e7d2c514
Create Date: 2026-12-28 07:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'b4d8f1c7e263'
down_revision: Union[str, Sequence[str], None] = 'a9b3e7d2c514'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column(
        'users',
        sa.Column(
            'hindi_letters',
            sa.String(length=10),
            server_default=sa.text("'english'"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column('users', 'hindi_letters')
