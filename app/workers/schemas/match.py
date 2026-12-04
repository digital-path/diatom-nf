from decimal import Decimal

from pydantic import BaseModel

from app.core.enums.pedido import YitfStatus
from app.core.enums.xml_import_status import ERPStatus


class MatchExtra(BaseModel):
    nome: str | None = None
    quantidade: Decimal | None = None
    valor_unitario: Decimal | None = None
    unidade: str | None = None
    # Campos abaixo são somente auxiliares. O matcher deriva o total de linha
    # exclusivamente de quantidade x preço quando não houver valor comparável.
    valor_total: Decimal | None = None
    valor_total_comparacao: Decimal | None = None
    valor_total_visualizacao: Decimal | None = None
    codigo_fiscal: str | None = None  # XQCFOP
    variacao_codigo_fiscal: str | None = None  # XQVARCFOP
    origem_icms: str | None = None  # XQORIGEMICMS
    codigo_tributario_icms: str | None = None  # XQCSTICMS
    codigo_tributario_ipi: str | None = None  # XQCSTIPI
    codigo_tributario_pis: str | None = None  # XQCSTPIS
    linha: int | None = None  # POPLIN
    item_referencia: str | None = None  # ITMREF
    codigo_tributario_cofins: str | None = None  # XQCSTCOF
    codigo_fornecedor: str | None = None
    status: ERPStatus | None = None
    yitf_status: YitfStatus | None = None
