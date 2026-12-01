"""Persist the NF-e issue date used by purchase-order matching.

Revision ID: c8d4f0a21b73
Revises: b7f2c1d9a4e6
Create Date: 2026-12-01
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "c8d4f0a21b73"
down_revision: Union[str, Sequence[str], None] = "b7f2c1d9a4e6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "xml_import",
        sa.Column(
            "data_emissao",
            sa.DateTime(timezone=True),
            nullable=True,
            comment="Data de emissão da NF-e extraída do XML",
        ),
    )


def downgrade() -> None:
    op.drop_column("xml_import", "data_emissao")
