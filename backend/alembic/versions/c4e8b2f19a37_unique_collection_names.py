"""unique collection names

Revision ID: c4e8b2f19a37
Revises: a3d1c7e5b920
Create Date: 2026-12-26 03:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = 'c4e8b2f19a37'
down_revision: Union[str, Sequence[str], None] = 'a3d1c7e5b920'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.create_index(
        'uq_collections_user_id_lower_name',
        'collections',
        ['user_id', sa.text('lower(name)')],
        unique=True,
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_index(
        'uq_collections_user_id_lower_name', table_name='collections'
    )
