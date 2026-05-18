from decimal import Decimal

from pydantic import BaseModel


class MatchExtra(BaseModel):
    nome: str | None = None
    quantidade: Decimal | None = None
    valor_unitario: Decimal | None = None
    codigo_fiscal: str | None = None # XQCFOP
    variacao_codigo_fiscal: str | None = None # XQVARCFOP
    origem_icms: str | None = None # XQORIGEMICMS
    codigo_tributario_icms: str | None = None # XQCSTICMS
    codigo_tributario_ipi: str | None = None # XQCSTIPI
    codigo_tributario_pis: str | None = None # XQCSTPIS
    linha: int | None = None # POPLIN
    item_referencia: int | None = None # ITMREF
    codigo_tributario_cofins: str | None = None # XQCSTCOF
    codigo_fornecedor: str | None = None
