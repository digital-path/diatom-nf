from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    DateTime,
    Enum as SAEnum,
    ForeignKey,
    Integer,
    JSON,
    Numeric,
    String,
    Text,
    func,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.enums.pedido import YitfStatus
from app.core.enums.xml_import_status import ERPStatus, FornecedorStatus, XMLStatus
from app.db.base import Base
from app.modules.xml_import.schemas.nfe_55_schema import NFeItemSchema

if TYPE_CHECKING:
    from app.shared.models.tracking import DocumentTrackingModel


class XMLImportModel(Base):
    __tablename__ = "xml_import"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)

    tracking_id: Mapped[int] = mapped_column(
        ForeignKey("document_tracking.id", ondelete="CASCADE"), nullable=False
    )
    tracking: Mapped[DocumentTrackingModel] = relationship("DocumentTrackingModel")

    chave_nfe: Mapped[str] = mapped_column(
        unique=True, nullable=False, index=True, comment="Chave da NFe.CHAVENFE"
    )
    numero_nfe: Mapped[str] = mapped_column(
        nullable=False, comment="Número da NFe. NUMNFE"
    )
    serie_nfe: Mapped[str] = mapped_column(
        nullable=False, comment="Série da NFe. SERNFE"
    )
    cnpj_emissor: Mapped[str] = mapped_column(nullable=False, comment="CNPJ do emissor")
    razao_social_emissor: Mapped[str] = mapped_column(
        nullable=False, comment="Nome do emissor"
    )
    valor_total_nfe: Mapped[Decimal] = mapped_column(
        Numeric(15, 2), nullable=False, comment="Valor total da NFe"
    )
    data_emissao: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        comment="Data de emissão da NF-e extraída do XML",
    )
    razao_social_destinatario: Mapped[str] = mapped_column(
        nullable=False, comment="Nome do destinatário"
    )
    codigo_fornecedor: Mapped[str] = mapped_column(
        nullable=False, comment="Código do fornecedor no X3(BPSNUM)"
    )

    cnpj_destinatario: Mapped[str] = mapped_column(
        nullable=False, comment="CNPJ do destinatário"
    )
    estabelecimento: Mapped[str] = mapped_column(
        nullable=False, comment="Estabelecimento (POHFCY)"
    )
    same_uf: Mapped[bool] = mapped_column(
        nullable=False, comment="UF do emissor e destinatário sao iguais"
    )

    status: Mapped[XMLStatus] = mapped_column(
        SAEnum(XMLStatus, native_enum=False),
        nullable=False,
        default=XMLStatus.PENDENTE,
        index=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        comment="Data de criação",
        init=False,
    )

    fornecedor_status: Mapped[FornecedorStatus] = mapped_column(
        SAEnum(FornecedorStatus, native_enum=False),
        nullable=False,
        default=FornecedorStatus.PENDENTE_VERIFICACAO,
        comment="Status do fornecedor no ERP: EXISTENTE, CRIADO, ERRO_CADASTRO",
    )

    tracking: Mapped["DocumentTrackingModel | None"] = relationship(
        back_populates="xml_import", uselist=False, init=False
    )

    items: Mapped[list[XMLImportItems]] = relationship(
        back_populates="xml_import", init=False
    )

    def __repr__(self):
        return f"<XMLImportModel id={self.id}, chave_nfe={self.chave_nfe}>"


class XMLImportItems(Base):
    __tablename__ = "xml_import_items"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)

    # Itens vem da NFe
    xml_import_id: Mapped[int] = mapped_column(
        ForeignKey("xml_import.id", ondelete="CASCADE"), nullable=False
    )

    product_code: Mapped[str] = mapped_column(
        String(60),
        nullable=True,
        index=True,
        comment="Código do produto NCM. XQNCMCOD",
    )
    unit: Mapped[str] = mapped_column(
        String(10),
        nullable=True,
        comment="Unidade do produto.",
    )

    quantity: Mapped[Decimal] = mapped_column(
        Numeric(15, 4),
        nullable=True,
        comment="Quantidade do produto.",
    )
    unit_price: Mapped[Decimal] = mapped_column(
        Numeric(15, 4),
        nullable=True,
        comment="Preço unitário.",
    )
    total_price: Mapped[Decimal] = mapped_column(
        Numeric(15, 2), nullable=True, comment="Total do item"
    )

    codigo_cfop: Mapped[str] = mapped_column(
        String(10),
        nullable=True,
        index=True,
        comment="Codigo CFOP da NF-e.",
    )

    product_description: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        comment="Descrição do produto.",
    )

    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        comment="Data de criação",
        init=False,
    )
    xml_import: Mapped[XMLImportModel] = relationship(
        "XMLImportModel", back_populates="items", init=False
    )
    match_result: Mapped["ItemMatchResult | None"] = relationship(
        "ItemMatchResult",
        back_populates="item",
        uselist=False,
        init=False,
    )

    @classmethod
    def from_extracted_data(
        cls, schema: NFeItemSchema, xml_import_id: int
    ) -> "XMLImportItems":
        return cls(
            product_code=schema.codigo,
            product_description=schema.descricao,
            unit=schema.unidade,
            quantity=schema.quantidade,
            unit_price=schema.valor_unitario,
            total_price=schema.valor_total,
            codigo_cfop=schema.cfop,
            xml_import_id=xml_import_id,
        )


class ItemMatchResult(Base):
    __tablename__ = "item_match_result"
    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    item_id: Mapped[int] = mapped_column(
        ForeignKey("xml_import_items.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    nome: Mapped[str] = mapped_column(
        String(255),
        nullable=True,
        comment="Nome do item no ERP (X3).",
    )
    quantidade: Mapped[Decimal] = mapped_column(
        Numeric(15, 4),
        nullable=True,
        comment="Quantidade do item no ERP (X3).",
    )
    valor_unitario: Mapped[Decimal] = mapped_column(
        Numeric(15, 4),
        nullable=True,
        comment="Valor unitário do item no ERP (X3).",
    )

    codigo_fiscal: Mapped[str] = mapped_column(
        String(10),
        nullable=True,
        index=True,
        comment="CFOP do item da NF-e. Campo X3: XQCFOP.",
    )

    variacao_codigo_fiscal: Mapped[str | None] = mapped_column(
        String(10),
        nullable=True,
        comment="Variação do CFOP do item da NF-e. Usado para indicar divergências. Campo X3: XQVARCFOP.",
    )

    origem_icms: Mapped[str | None] = mapped_column(
        String(1),
        nullable=True,
        comment="Origem da mercadoria para o ICMS. Campo X3: XQORIGEMICMS.",
    )

    codigo_tributario_icms: Mapped[str | None] = mapped_column(
        String(4),
        nullable=True,
        comment="CST/CSOSN do ICMS do item. Campo X3: XQCSTICMS.",
    )

    codigo_tributario_ipi: Mapped[str | None] = mapped_column(
        String(4),
        nullable=True,
        comment="CST do IPI do item. Campo X3: XQCSTIPI.",
    )

    codigo_tributario_pis: Mapped[str | None] = mapped_column(
        String(4),
        nullable=True,
        comment="CST do PIS do item. Campo X3: XQCSTPIS.",
    )

    codigo_tributario_cofins: Mapped[str | None] = mapped_column(
        String(4),
        nullable=True,
        comment="CST do COFINS do item. Campo X3: XQCSTCOF.",
    )

    linha: Mapped[int | None] = mapped_column(
        Integer,
        nullable=True,
        comment="Número da linha do pedido/nota no X3. Ex.: POPLIN = 1000, 2000, 3000...",
    )

    item_referencia: Mapped[str | None] = mapped_column(
        String(255),
        nullable=True,
        comment="Código de referência do item/produto no X3. Relacionado ao ITMREF.",
    )
    status: Mapped[ERPStatus] = mapped_column(
        SAEnum(ERPStatus, native_enum=False),
        nullable=False,
        default=ERPStatus.SEM_DIVERGENCIA,
        index=True,
    )
    yitf_status: Mapped[YitfStatus] = mapped_column(
        SAEnum(YitfStatus, native_enum=False),
        nullable=False,
        default=YitfStatus.NOT_REQUIRED,
        server_default=YitfStatus.NOT_REQUIRED.name,
        comment="Estado da associação do artigo ao estabelecimento no X3",
    )
    yitf_error: Mapped[str | None] = mapped_column(
        Text,
        nullable=True,
        default=None,
        comment="Última falha funcional ou de comunicação do YITF",
    )
    yitf_updated_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
        default=None,
        comment="Data da última atualização do estado YITF",
    )
    item: Mapped["XMLImportItems"] = relationship(
        "XMLImportItems", back_populates="match_result", init=False
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        comment="Data de criação",
        init=False,
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        server_default=func.now(),
        onupdate=func.now(),
        comment="Data de atualização",
        init=False,
    )

    @classmethod
    def from_create_item(
        cls,
        nome: str,
        quantidade: Decimal,
        valor_unitario: Decimal,
        codigo_fiscal: str,
        xml_import_item_id: int,
        item_referencia: str,
        status: ERPStatus,
        yitf_status: YitfStatus = YitfStatus.NOT_REQUIRED,
    ):
        return cls(
            nome=nome,
            quantidade=quantidade,
            valor_unitario=valor_unitario,
            codigo_fiscal=codigo_fiscal,
            item_id=xml_import_item_id,
            item_referencia=item_referencia,
            status=status,
            yitf_status=yitf_status,
        )


class XMLImportChangeModel(Base):
    """Auditoria das correções administrativas aplicadas aos dados da NF-e."""

    __tablename__ = "xml_import_change"

    id: Mapped[int] = mapped_column(primary_key=True, autoincrement=True, init=False)
    xml_import_id: Mapped[int] = mapped_column(
        ForeignKey("xml_import.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    tracking_id: Mapped[int] = mapped_column(
        ForeignKey("document_tracking.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    requested_by: Mapped[str] = mapped_column(String(100), nullable=False)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    changed_fields: Mapped[list[str]] = mapped_column(JSON, nullable=False)
    old_values: Mapped[dict] = mapped_column(JSON, nullable=False)
    new_values: Mapped[dict] = mapped_column(JSON, nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
        init=False,
    )
