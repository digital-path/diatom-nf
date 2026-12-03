from decimal import Decimal

from pydantic import BaseModel


class ResponseSchema(BaseModel):
    success: bool
    message: str
    filename: str
    metadata: dict
    warnings: list[str] | None = None


class PurchaseOrderOptionSchema(BaseModel):
    numero: str
    data_pedido: str | None
    codigo_fornecedor: str
    valor_total: Decimal | None
    operacao_fiscal: str | None


class PurchaseOrdersPageSchema(BaseModel):
    orders: list[PurchaseOrderOptionSchema]
    page: int
    page_size: int
    has_more: bool
    next_cursor: str | None = None
    total_results: int | None = None


class PurchaseOrderItemSchema(BaseModel):
    codigo: str | None
    descricao: str | None
    linha: int | None
    quantidade: Decimal | None
    unidade: str | None
    valor_unitario: Decimal | None
    valor_total: Decimal | None
    valor_total_calculado: bool = False
    cfop: str | None


class PurchaseOrderItemsResponseSchema(BaseModel):
    numero_pedido: str
    codigo_fornecedor: str
    items: list[PurchaseOrderItemSchema]
