"""Add persistent block for automatic purchase-order association.

Revision ID: a1e7c9b3d5f2
Revises: f6d72a4c1e90
Create Date: 2026-12-03
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "a1e7c9b3d5f2"
down_revision: Union[str, Sequence[str], None] = "f6d72a4c1e90"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "document_tracking",
        sa.Column(
            "automatic_order_match_blocked",
            sa.Boolean(),
            server_default=sa.false(),
            nullable=False,
            comment=(
                "Impede que o processamento automático associe novamente um "
                "pedido após desassociação ou seleção manual"
            ),
        ),
    )


def downgrade() -> None:
    op.drop_column("document_tracking", "automatic_order_match_blocked")
