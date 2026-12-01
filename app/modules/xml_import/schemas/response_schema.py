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
    valor_total: float | None
    operacao_fiscal: str | None


class PurchaseOrdersPageSchema(BaseModel):
    orders: list[PurchaseOrderOptionSchema]
    page: int
    page_size: int
    has_more: bool
    next_cursor: str | None = None
    total_results: int | None = None
