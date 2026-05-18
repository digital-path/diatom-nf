from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.shared.models.tracking import DocumentTrackingModel



class BillingModel(Base):
    __tablename__ = "billing"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)

    tracking_id: Mapped[int] = mapped_column(
        ForeignKey("document_tracking.id"), nullable=False, unique=True
    )
    numero_faturamento: Mapped[str] = mapped_column(
        unique=True,
        index=True,
        comment="Número do faturamento, NUM",
        doc="Número do faturamento",
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        comment="Data de criação",
        init=False,
    )
    tracking: Mapped["DocumentTrackingModel"] = relationship(
        back_populates="billing", uselist=False, init=False
    )

    def __repr__(self):
        return f"BillingModel(id={self.id},created_at={self.created_at})"
