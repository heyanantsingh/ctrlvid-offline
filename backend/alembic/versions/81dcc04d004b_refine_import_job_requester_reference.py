"""Refine import job requester reference

Revision ID: 81dcc04d004b
Revises: fa9d5cd4c968
Create Date: 2026-11-10 16:50:42.042115

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '81dcc04d004b'
down_revision: Union[str, Sequence[str], None] = 'fa9d5cd4c968'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.drop_constraint(
        op.f("fk_import_jobs_user_id_users"),
        "import_jobs",
        type_="foreignkey",
    )
    op.drop_index(
        op.f("ix_import_jobs_user_id"),
        table_name="import_jobs",
    )
    op.alter_column(
        "import_jobs",
        "user_id",
        new_column_name="requested_by_user_id",
        existing_type=sa.Integer(),
        existing_nullable=False,
        nullable=True,
    )
    op.create_index(
        op.f("ix_import_jobs_requested_by_user_id"),
        "import_jobs",
        ["requested_by_user_id"],
        unique=False,
    )
    op.create_foreign_key(
        op.f("fk_import_jobs_requested_by_user_id_users"),
        "import_jobs",
        "users",
        ["requested_by_user_id"],
        ["id"],
        ondelete="SET NULL",
    )


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_constraint(
        op.f("fk_import_jobs_requested_by_user_id_users"),
        "import_jobs",
        type_="foreignkey",
    )
    op.drop_index(
        op.f("ix_import_jobs_requested_by_user_id"),
        table_name="import_jobs",
    )
    op.alter_column(
        "import_jobs",
        "requested_by_user_id",
        new_column_name="user_id",
        existing_type=sa.Integer(),
        existing_nullable=True,
        nullable=False,
    )
    op.create_index(
        op.f("ix_import_jobs_user_id"),
        "import_jobs",
        ["user_id"],
        unique=False,
    )
    op.create_foreign_key(
        op.f("fk_import_jobs_user_id_users"),
        "import_jobs",
        "users",
        ["user_id"],
        ["id"],
        ondelete="CASCADE",
    )
