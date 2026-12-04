from __future__ import annotations

from datetime import datetime

from sqlalchemy import Boolean, DateTime, Index, Integer, String, Text, func
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class X3IntegrationLogModel(Base):
    """Representa uma tentativa individual de comunicação com o Sage X3."""

    __tablename__ = "x3_integration_log"
    __table_args__ = (
        Index("ix_x3_integration_log_tracking_date", "tracking_id", "occurred_at"),
        Index("ix_x3_integration_log_order_date", "order_number", "occurred_at"),
        Index("ix_x3_integration_log_operation_date", "operation", "occurred_at"),
        Index("ix_x3_integration_log_status_date", "http_status", "occurred_at"),
        Index("ix_x3_integration_log_event", "outbox_event_id"),
    )

    id: Mapped[str] = mapped_column(String(36), primary_key=True)
    tracking_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)
    outbox_event_id: Mapped[int | None] = mapped_column(
        Integer, nullable=True, index=True
    )
    order_number: Mapped[str | None] = mapped_column(
        String(100), nullable=True, index=True
    )
    occurred_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        index=True,
    )
    method: Mapped[str] = mapped_column(String(10), nullable=False)
    url: Mapped[str] = mapped_column(Text, nullable=False)
    operation: Mapped[str | None] = mapped_column(String(100), nullable=True)
    content_type: Mapped[str | None] = mapped_column(String(255), nullable=True)
    request_payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    response_payload: Mapped[str | None] = mapped_column(Text, nullable=True)
    request_format: Mapped[str | None] = mapped_column(String(20), nullable=True)
    response_format: Mapped[str | None] = mapped_column(String(20), nullable=True)
    http_success: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    functional_success: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    http_status: Mapped[int | None] = mapped_column(Integer, nullable=True)
    duration_ms: Mapped[int | None] = mapped_column(Integer, nullable=True)
    exception: Mapped[str | None] = mapped_column(Text, nullable=True)
    correlation_id: Mapped[str] = mapped_column(
        String(100), nullable=False, index=True
    )
