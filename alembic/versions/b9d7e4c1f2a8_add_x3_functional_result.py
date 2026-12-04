"""Store content format and functional result for X3 monitoring.

Revision ID: b9d7e4c1f2a8
Revises: f8b3d6c2a1e9
Create Date: 2026-12-04
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b9d7e4c1f2a8"
down_revision: Union[str, Sequence[str], None] = "f8b3d6c2a1e9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "x3_integration_log",
        sa.Column("request_format", sa.String(length=20), nullable=True),
    )
    op.add_column(
        "x3_integration_log",
        sa.Column("response_format", sa.String(length=20), nullable=True),
    )
    op.add_column(
        "x3_integration_log",
        sa.Column("http_success", sa.Boolean(), nullable=True),
    )
    op.add_column(
        "x3_integration_log",
        sa.Column("functional_success", sa.Boolean(), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("x3_integration_log", "functional_success")
    op.drop_column("x3_integration_log", "http_success")
    op.drop_column("x3_integration_log", "response_format")
    op.drop_column("x3_integration_log", "request_format")
