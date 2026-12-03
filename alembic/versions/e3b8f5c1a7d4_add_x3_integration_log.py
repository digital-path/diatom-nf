"""Persist every Sage X3 communication attempt.

Revision ID: e3b8f5c1a7d4
Revises: a1e7c9b3d5f2
Create Date: 2026-12-03
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "e3b8f5c1a7d4"
down_revision: Union[str, Sequence[str], None] = "a1e7c9b3d5f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "x3_integration_log",
        sa.Column("id", sa.String(length=36), nullable=False),
        sa.Column("tracking_id", sa.Integer(), nullable=True),
        sa.Column("outbox_event_id", sa.Integer(), nullable=True),
        sa.Column("order_number", sa.String(length=100), nullable=True),
        sa.Column(
            "occurred_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("method", sa.String(length=10), nullable=False),
        sa.Column("url", sa.Text(), nullable=False),
        sa.Column("operation", sa.String(length=100), nullable=True),
        sa.Column("content_type", sa.String(length=255), nullable=True),
        sa.Column("request_payload", sa.Text(), nullable=True),
        sa.Column("response_payload", sa.Text(), nullable=True),
        sa.Column("http_status", sa.Integer(), nullable=True),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("exception", sa.Text(), nullable=True),
        sa.Column("correlation_id", sa.String(length=100), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_x3_integration_log_tracking_id",
        "x3_integration_log",
        ["tracking_id"],
    )
    op.create_index(
        "ix_x3_integration_log_outbox_event_id",
        "x3_integration_log",
        ["outbox_event_id"],
    )
    op.create_index(
        "ix_x3_integration_log_order_number",
        "x3_integration_log",
        ["order_number"],
    )
    op.create_index(
        "ix_x3_integration_log_occurred_at",
        "x3_integration_log",
        ["occurred_at"],
    )
    op.create_index(
        "ix_x3_integration_log_correlation_id",
        "x3_integration_log",
        ["correlation_id"],
    )
    op.create_index(
        "ix_x3_integration_log_tracking_date",
        "x3_integration_log",
        ["tracking_id", "occurred_at"],
    )
    op.create_index(
        "ix_x3_integration_log_order_date",
        "x3_integration_log",
        ["order_number", "occurred_at"],
    )
    op.create_index(
        "ix_x3_integration_log_operation_date",
        "x3_integration_log",
        ["operation", "occurred_at"],
    )
    op.create_index(
        "ix_x3_integration_log_status_date",
        "x3_integration_log",
        ["http_status", "occurred_at"],
    )
    op.create_index(
        "ix_x3_integration_log_event",
        "x3_integration_log",
        ["outbox_event_id"],
    )


def downgrade() -> None:
    op.drop_table("x3_integration_log")
