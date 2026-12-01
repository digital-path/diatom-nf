"""Add order selection pending status.

Revision ID: b7f2c1d9a4e6
Revises: a94972497adf
Create Date: 2026-10-27
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op


revision: str = "b7f2c1d9a4e6"
down_revision: Union[str, Sequence[str], None] = "a94972497adf"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CURRENT_STATUSES = (
    "RECEIVED",
    "PARSED",
    "ORDER_FOUND",
    "ORDER_NOT_FOUND",
    "ORDER_CREATED",
    "ORDER_READY",
    "RECEPTION_PENDING",
    "RECEPTION_PROCESSING",
    "RECEPTION_DONE",
    "BILLING_PENDING",
    "BILLING_PROCESSING",
    "BILLING_DONE",
    "PROCESS_COMPLETED",
    "ERROR",
    "PRODUCT_CREATE",
)

UPDATED_STATUSES = (
    *CURRENT_STATUSES,
    "ORDER_SELECTION_PENDING",
)


def upgrade() -> None:
    op.alter_column(
        "document_tracking",
        "status",
        existing_type=sa.Enum(
            *CURRENT_STATUSES,
            name="fiscaldocumentstatus",
            native_enum=False,
        ),
        type_=sa.Enum(
            *UPDATED_STATUSES,
            name="fiscaldocumentstatus",
            native_enum=False,
        ),
        existing_nullable=False,
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "UPDATE document_tracking "
            "SET status = 'ORDER_NOT_FOUND' "
            "WHERE status = 'ORDER_SELECTION_PENDING'"
        )
    )
    op.alter_column(
        "document_tracking",
        "status",
        existing_type=sa.Enum(
            *UPDATED_STATUSES,
            name="fiscaldocumentstatus",
            native_enum=False,
        ),
        type_=sa.Enum(
            *CURRENT_STATUSES,
            name="fiscaldocumentstatus",
            native_enum=False,
        ),
        existing_nullable=False,
    )
