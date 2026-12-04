"""Add administrative XML editing audit.

Revision ID: c4e8a1b7d9f2
Revises: b9d7e4c1f2a8
Create Date: 2026-12-04
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "c4e8a1b7d9f2"
down_revision: Union[str, Sequence[str], None] = "b9d7e4c1f2a8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "xml_import_change",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("xml_import_id", sa.Integer(), nullable=False),
        sa.Column("tracking_id", sa.Integer(), nullable=False),
        sa.Column("requested_by", sa.String(length=100), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("changed_fields", sa.JSON(), nullable=False),
        sa.Column("old_values", sa.JSON(), nullable=False),
        sa.Column("new_values", sa.JSON(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.ForeignKeyConstraint(
            ["xml_import_id"],
            ["xml_import.id"],
            ondelete="CASCADE",
        ),
        sa.ForeignKeyConstraint(
            ["tracking_id"],
            ["document_tracking.id"],
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_xml_import_change_xml_import_id",
        "xml_import_change",
        ["xml_import_id"],
    )
    op.create_index(
        "ix_xml_import_change_tracking_id",
        "xml_import_change",
        ["tracking_id"],
    )


def downgrade() -> None:
    op.drop_index(
        "ix_xml_import_change_tracking_id",
        table_name="xml_import_change",
    )
    op.drop_index(
        "ix_xml_import_change_xml_import_id",
        table_name="xml_import_change",
    )
    op.drop_table("xml_import_change")
