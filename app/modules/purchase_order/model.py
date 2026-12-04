from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Enum as SAEnum, ForeignKey, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums.pedido import TipoAssociacao
from app.db.base import Base

if TYPE_CHECKING:
    from app.shared.models.tracking import DocumentTrackingModel



class PurchaseOrderModel(Base):
    __tablename__ = "purchase_order"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    tracking_id: Mapped[int] = mapped_column(
        ForeignKey("document_tracking.id"), nullable=False, unique=True, index=True
    )
    order: Mapped[str] = mapped_column(
        nullable=False,
        index=True,
        comment="Número do pedido de compra. POHNUM",
        doc="Número do pedido de compra. POHNUM",
    )

    operacao_fiscal: Mapped[str] = mapped_column(
        nullable=True,
        comment="Código da operação fiscal (CODOPF) do pedido de compra",
        doc="Código da operação fiscal (CODOPF) do pedido de compra",
    )

    was_created: Mapped[bool] = mapped_column(
        nullable=False,
        default=False,
        comment="Indica se o pedido de compra foi criado no X3",
        doc="Indica se o pedido de compra foi criado no X3",
    )

    tipo_associacao: Mapped[TipoAssociacao] = mapped_column(
        SAEnum(TipoAssociacao, native_enum=False),
        nullable=False,
        default=TipoAssociacao.CONVENCIONAL,
        server_default=TipoAssociacao.CONVENCIONAL.name,
        comment="Classificação do pedido por CFOP: convencional ou uso e consumo",
    )

    # order_date: Mapped[datetime] = mapped_column(
    #     DateTime(timezone=True), nullable=True, comment="Data do pedido de compra. ORDDAT"
    # )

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
        back_populates="purchase_order",
        uselist=False,
        init=False,
    )
