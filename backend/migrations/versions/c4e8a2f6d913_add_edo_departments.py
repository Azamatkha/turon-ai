"""add edo_departments (EDO tashkiliy tuzilmasi)

Revision ID: c4e8a2f6d913
Revises: a9c4e7d1b623
Create Date: 2026-12-01 00:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "c4e8a2f6d913"
down_revision: Union[str, None] = "a9c4e7d1b623"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "edo_departments",
        sa.Column("edo_id", sa.String(length=64), nullable=False),
        sa.Column("parent_id", sa.String(length=64), nullable=True),
        sa.Column("name", sa.String(length=500), nullable=False),
        sa.Column("level", sa.Integer(), nullable=False),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["parent_id"],
            ["edo_departments.edo_id"],
            name=op.f("fk_edo_departments_parent_id_edo_departments"),
            ondelete="SET NULL",
        ),
        sa.PrimaryKeyConstraint("edo_id", name=op.f("pk_edo_departments")),
    )
    op.create_index(
        op.f("ix_edo_departments_parent_id"), "edo_departments", ["parent_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_edo_departments_parent_id"), table_name="edo_departments")
    op.drop_table("edo_departments")
