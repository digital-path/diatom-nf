"""Persist the purchase-order association type.

Revision ID: d4c9e1a7b2f6
Revises: e3b8f5c1a7d4
Create Date: 2026-12-04
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d4c9e1a7b2f6"
down_revision: Union[str, Sequence[str], None] = "e3b8f5c1a7d4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "purchase_order",
        sa.Column(
            "tipo_associacao",
            sa.Enum(
                "CONVENCIONAL",
                "USO_CONSUMO",
                name="tipoassociacao",
                native_enum=False,
            ),
            server_default="CONVENCIONAL",
            nullable=False,
            comment="Classificação do pedido por CFOP: convencional ou uso e consumo",
        ),
    )


def downgrade() -> None:
    op.drop_column("purchase_order", "tipo_associacao")
