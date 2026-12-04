"""Persist YITF state for each invoice item.

Revision ID: f8b3d6c2a1e9
Revises: d4c9e1a7b2f6
Create Date: 2026-12-04
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f8b3d6c2a1e9"
down_revision: Union[str, Sequence[str], None] = "d4c9e1a7b2f6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "item_match_result",
        sa.Column(
            "yitf_status",
            sa.Enum(
                "NOT_REQUIRED",
                "PENDING",
                "PROCESSING",
                "DONE",
                "ERROR",
                name="yitfstatus",
                native_enum=False,
            ),
            server_default="NOT_REQUIRED",
            nullable=False,
            comment="Estado da associação do artigo ao estabelecimento no X3",
        ),
    )
    op.add_column(
        "item_match_result",
        sa.Column(
            "yitf_error",
            sa.Text(),
            nullable=True,
            comment="Última falha funcional ou de comunicação do YITF",
        ),
    )
    op.add_column(
        "item_match_result",
        sa.Column(
            "yitf_updated_at",
            sa.DateTime(timezone=True),
            nullable=True,
            comment="Data da última atualização do estado YITF",
        ),
    )


def downgrade() -> None:
    op.drop_column("item_match_result", "yitf_updated_at")
    op.drop_column("item_match_result", "yitf_error")
    op.drop_column("item_match_result", "yitf_status")
