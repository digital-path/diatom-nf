from __future__ import annotations

from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, Numeric, func
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums.xml_import_status import XMLStatus
from app.db.base import Base

if TYPE_CHECKING:
    from app.shared.models.tracking import DocumentTrackingModel


class XMLImportModel(Base):
    __tablename__ = "xml_import"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True)
    chave_nfe: Mapped[str] = mapped_column(
        unique=True, nullable=False, index=True, comment="Chave da NFe"
    )
    numero_nfe: Mapped[str] = mapped_column(nullable=False, comment="Número da NFe")
    serie_nfe: Mapped[str] = mapped_column(nullable=False, comment="Série da NFe")
    cnpj_emissor: Mapped[str] = mapped_column(nullable=False, comment="CNPJ do emissor")
    razao_social_emissor: Mapped[str] = mapped_column(
        nullable=False, comment="Nome do emissor"
    )
    valor_total_nfe: Mapped[Decimal] = mapped_column(
        Numeric(15, 2), nullable=False, comment="Valor total da NFe"
    )
    razao_social_destinatario: Mapped[str] = mapped_column(
        nullable=False, comment="Nome do destinatário"
    )

    cnpj_destinatario: Mapped[str] = mapped_column(
        nullable=False, comment="CNPJ do destinatário"
    )
    status: Mapped[XMLStatus] = mapped_column(
        nullable=False,
        default=XMLStatus.PENDENTE,
        index=True,
    )
    created_at: Mapped[str] = mapped_column(
        DateTime,
        nullable=False,
        server_default=func.now(),
        comment="Data de criação",
    )

    tracking: Mapped["DocumentTrackingModel | None"] = relationship(
        back_populates="xml_import",
        cascade="all, delete-orphan",
        uselist=False,
    )

    def __repr__(self):
        return f"<XMLImportModel id={self.id}, chave_nfe={self.chave_nfe}>"
