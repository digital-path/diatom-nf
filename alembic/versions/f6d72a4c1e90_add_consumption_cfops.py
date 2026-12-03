"""Persist the CFOPs configured for use and consumption.

Revision ID: f6d72a4c1e90
Revises: c8d4f0a21b73
Create Date: 2026-12-03
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f6d72a4c1e90"
down_revision: Union[str, Sequence[str], None] = "c8d4f0a21b73"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    table = op.create_table(
        "consumption_cfop",
        sa.Column(
            "cfop",
            sa.String(length=4),
            nullable=False,
            comment="CFOP considerado de uso e consumo",
        ),
        sa.PrimaryKeyConstraint("cfop"),
    )
    op.bulk_insert(
        table,
        [
            {"cfop": "1556"},
            {"cfop": "2556"},
        ],
    )


def downgrade() -> None:
    op.drop_table("consumption_cfop")
