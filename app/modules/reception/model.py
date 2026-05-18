from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base

if TYPE_CHECKING:
    from app.shared.models.tracking import DocumentTrackingModel



class ReceptionModel(Base):
    __tablename__ = "reception"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    tracking_id: Mapped[int] = mapped_column(
        ForeignKey("document_tracking.id", ondelete="CASCADE"), unique=True
    )
    reception_code: Mapped[str] = mapped_column(
        unique=True,
        index=True,
        comment="Código de recepção, PTHNUM",
        doc="Código de recepção",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False, init=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
        init=False,
    )

    tracking: Mapped["DocumentTrackingModel"] = relationship(
        "DocumentTrackingModel",
        back_populates="reception",
        uselist=False,
        init=False,
    )
