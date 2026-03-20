from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey, Integer, Text, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.db.base import Base

if TYPE_CHECKING:
    from app.modules.xml_import.model import XMLImportModel


class DocumentCounterModel(Base):
    __tablename__ = "document_counter"

    year: Mapped[int] = mapped_column(Integer, primary_key=True)

    last_number: Mapped[int] = mapped_column(Integer, nullable=False)

    def __repr__(self):
        return f"<DocumentCounterModel year={self.year} last_number={self.last_number}>"


class DocumentTrackingModel(Base):
    __tablename__ = "document_tracking"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)

    xml_import_id: Mapped[int] = mapped_column(
        ForeignKey("xml_import.id"),
        nullable=False,
        unique=True,  # importante para 1:1
        index=True,
    )

    tracking_code: Mapped[str] = mapped_column(
        unique=True,
        nullable=False,
        index=True,
    )

    status: Mapped[FiscalDocumentStatus] = mapped_column(
        nullable=False,
        index=True,
        comment="Status atual do processamento",
        default=FiscalDocumentStatus.RECEIVED,
    )

    current_step: Mapped[str | None] = mapped_column(
        nullable=True,
        comment="Etapa atual",
    )

    purchase_order_id: Mapped[int | None] = mapped_column(nullable=True)
    purchase_order_number: Mapped[str | None] = mapped_column(nullable=True)

    reception_id: Mapped[int | None] = mapped_column(nullable=True)
    billing_id: Mapped[int | None] = mapped_column(nullable=True)

    retry_count: Mapped[int] = mapped_column(default=0, nullable=False)

    error_message: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        comment="Último erro ocorrido",
    )

    created_at: Mapped[str] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
    )
    updated_at: Mapped[str] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
    )

    xml_import: Mapped["XMLImportModel"] = relationship(
        back_populates="tracking",
        lazy="selectin",
    )
