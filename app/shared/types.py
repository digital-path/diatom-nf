from typing import TypedDict


class SearchResultDict(TypedDict):
    name: str
    code: str
    precision: int | None


class ItemsDict(TypedDict):
    linha: int
    item_referencia: str
    nome: str
    quantidade: int
    valor_unitario: float
    codigo_fiscal: str
    codigo_fornecedor: str
    variacao_codigo_fiscal: str
    codigo_tributario_icms: str
    codigo_tributario_pis: str
    codigo_tributario_cofins: str
    origem_icms: str
    codigo_tributario_ipi: str
