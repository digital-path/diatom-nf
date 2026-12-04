from decimal import Decimal

from pydantic import BaseModel, Field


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
    compatibility_score: Decimal | None = None
    matched_items: int = 0
    divergent_items: int = 0
    match_status: str = "not_calculated"
    is_best_match: bool = False
    modo_associacao: str | None = None
    compatibilidade_financeira: Decimal | None = None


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


class ItemAssociationInputSchema(BaseModel):
    xml_item_id: int
    order_line: int


class ItemAssociationsUpdateSchema(BaseModel):
    associations: list[ItemAssociationInputSchema]


class ItemAssociationResultSchema(BaseModel):
    xml_item_id: int
    order_line: int
    item_reference: str | None = None
    quantity: Decimal | None = None
    unit_price: Decimal | None = None
    score: Decimal | None = None
    source: str


class PurchaseOrderItemsResponseSchema(BaseModel):
    numero_pedido: str
    codigo_fornecedor: str
    items: list[PurchaseOrderItemSchema]
    suggestions: list[ItemAssociationResultSchema] = Field(default_factory=list)
    saved_associations: list[ItemAssociationResultSchema] = Field(
        default_factory=list
    )
    ambiguous: bool = False
    issues: list[dict] = Field(default_factory=list)
    modo_associacao: str | None = None


class ReprocessFlowRequest(BaseModel):
    requested_by: str = Field(min_length=3, max_length=100)
    reason: str | None = Field(default=None, max_length=500)
    event_id: int | None = None


class AdvanceFlowRequest(BaseModel):
    requested_by: str = Field(min_length=3, max_length=100)
    event_type: str = Field(min_length=3, max_length=50)
    reason: str | None = Field(default=None, max_length=500)


class AdminFlowOperationResponse(BaseModel):
    success: bool
    message: str
    event_id: int
    event_type: str
