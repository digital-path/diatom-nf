from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class MatchExtra:
    linha: int | None = None
    item_referencia: str | None = None
    nome: str | None = None
    quantidade: str | None = None
    valor_unitario: str | None = None
    codigo_fiscal: str | None = None
    variacao_codigo_fiscal: str | None = None
    codigo_tributario_icms: str | None = None
    codigo_tributario_pis: str | None = None
    codigo_tributario_cofins: str | None = None
    origem_icms: str | None = None
    codigo_tributario_ipi: str | None = None
    codigo_fornecedor: str | None = None
