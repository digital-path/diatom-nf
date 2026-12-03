from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, DateTime, Integer, false, func
from sqlalchemy import Enum as SAEnum
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.db.base import Base

if TYPE_CHECKING:
    from app.modules.billing.model import BillingModel
    from app.modules.purchase_order.model import PurchaseOrderModel
    from app.modules.reception.model import ReceptionModel
    from app.modules.xml_import.model import XMLImportModel


class DocumentCounterModel(Base):
    __tablename__ = "document_counter"

    year: Mapped[int] = mapped_column(Integer, primary_key=True)

    last_number: Mapped[int] = mapped_column(Integer, nullable=False)

    def __repr__(self):
        return f"<DocumentCounterModel year={self.year} last_number={self.last_number}>"


class DocumentTrackingModel(Base):
    __tablename__ = "document_tracking"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)

    tracking_code: Mapped[str] = mapped_column(
        unique=True,
        nullable=False,
        index=True,
    )

    credit_card_payment: Mapped[bool] = mapped_column(
        nullable=False,
        default=False,
        comment="Indica se a nota foi paga com cartão de crédito",
    )

    status: Mapped[FiscalDocumentStatus] = mapped_column(
        SAEnum(FiscalDocumentStatus, native_enum=False),
        nullable=False,
        index=True,
        comment="Status atual do processamento",
        default=FiscalDocumentStatus.RECEIVED,
    )

    automatic_order_match_blocked: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=False,
        server_default=false(),
        comment=(
            "Impede que o processamento automático associe novamente um "
            "pedido após desassociação ou seleção manual"
        ),
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        init=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
        init=False,
    )

    xml_import: Mapped[XMLImportModel] = relationship(
        "XMLImportModel",
        back_populates="tracking",
        uselist=False,
        init=False,
    )
    message: Mapped[str | None] = mapped_column(
        nullable=True,
        comment="Campo para armazenar mensagens de erro ou informações adicionais sobre o processamento",
        init=False,
    )

    purchase_order: Mapped[PurchaseOrderModel | None] = relationship(
        "PurchaseOrderModel",
        back_populates="tracking",
        uselist=False,
        init=False,
    )

    reception: Mapped[list[ReceptionModel]] = relationship(
        "ReceptionModel",
        back_populates="tracking",
        uselist=False,
        init=False,
    )

    billing: Mapped[BillingModel] = relationship(
        "BillingModel",
        back_populates="tracking",
        uselist=False,
        init=False,
    )

    def __repr__(self):
        return f"<DocumentTrackingModel tracking_code={self.tracking_code} status={self.status} credit_card_payment={self.credit_card_payment}>"
