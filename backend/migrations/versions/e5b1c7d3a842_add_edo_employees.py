"""add edo_employees (EDO bo'limlaridagi xodimlar)

Revision ID: e5b1c7d3a842
Revises: c4e8a2f6d913
Create Date: 2026-12-01 13:00:00.000000

"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "e5b1c7d3a842"
down_revision: Union[str, None] = "c4e8a2f6d913"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "edo_employees",
        sa.Column("department_id", sa.String(length=64), nullable=False),
        sa.Column("edo_id", sa.String(length=64), nullable=False),
        sa.Column("full_name", sa.String(length=300), nullable=False),
        sa.Column("position", sa.String(length=500), nullable=False),
        sa.Column("sort_order", sa.Integer(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False),
        sa.Column("synced_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["department_id"],
            ["edo_departments.edo_id"],
            name=op.f("fk_edo_employees_department_id_edo_departments"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint(
            "department_id", "edo_id", name=op.f("pk_edo_employees")
        ),
    )
    op.create_index(
        op.f("ix_edo_employees_edo_id"), "edo_employees", ["edo_id"], unique=False
    )


def downgrade() -> None:
    op.drop_index(op.f("ix_edo_employees_edo_id"), table_name="edo_employees")
    op.drop_table("edo_employees")
