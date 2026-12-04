from datetime import datetime
from decimal import Decimal
from typing import Annotated, List, Optional

from pydantic import AfterValidator, BaseModel, Field


def format_ref(value):
    if isinstance(value, bool):
        return "Sim" if value else "Não"
    return value


class XMLItemSchema(BaseModel):
    id: Optional[int] = None
    codigo: str
    descricao: Optional[str]
    quantidade: Optional[Decimal]
    unidade: Optional[str] = None
    valorUnitario: Optional[Decimal]
    valorTotal: Optional[Decimal] = None
    cfop: Optional[str] = None


class ValidationResultSchema(BaseModel):
    type: str
    count: Optional[int] = None
    severity: Optional[str] = None


class ERPItemSchema(BaseModel):
    codigo: str
    descricao: Optional[str]
    quantidade: Optional[float]
    valorUnitario: Optional[float]
    status: Optional[str]


class XMLSchema(BaseModel):
    xml_import_id: int | None = None
    numero_nfe: str | None = None
    chave_nfe: str | None = None
    numero: str
    serie: Optional[str]
    dataEmissao: str
    data_emissao: datetime | None = None
    fornecedor: Optional[str]
    cnpj: Optional[str]
    valor_total: Decimal | None = None
    pedidoRef: Annotated[Optional[bool | str], AfterValidator(format_ref)]
    itens: List[XMLItemSchema]


class ERPSchema(BaseModel):
    numero: Optional[str]
    numero_fatura: Optional[str]
    recepcao: Optional[str]
    status: Optional[str]
    cliente: Optional[str]
    vendedor: Optional[str]
    itens: List[ERPItemSchema]
    numero_recepcao: Optional[str]


class TimelineItemSchema(BaseModel):
    stage: str
    title: str
    status: str
    description: str
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: str | None = None
    duration_ms: int | None = None


class ProcessingFlowStepSchema(BaseModel):
    key: str
    title: str
    status: str
    description: str
    technical_code: str | None = None
    started_at: datetime | None = None
    finished_at: datetime | None = None
    error: str | None = None


class YitfItemSchema(BaseModel):
    xml_item_id: int
    description: str | None = None
    itmref: str | None = None
    status: str
    error: str | None = None


class ManualFlowActionSchema(BaseModel):
    action: str
    event_type: str | None = None
    event_id: int | None = None
    label: str
    description: str
    enabled: bool = True
    blocked_reason: str | None = None


class XMLChangeAuditSchema(BaseModel):
    id: int
    requested_by: str
    reason: str | None = None
    changed_fields: list[str]
    created_at: datetime


class ValidacaoResponseSchema(BaseModel):
    xml: XMLSchema
    erp: ERPSchema
    found: bool
    validationResult: ValidationResultSchema
    can_unlink_order: bool = False
    operation_in_progress: bool = False
    timeline: list[TimelineItemSchema] = Field(default_factory=list)
    flow: list[ProcessingFlowStepSchema] = Field(default_factory=list)
    available_actions: list[ManualFlowActionSchema] = Field(default_factory=list)
    tipo_associacao: str | None = None
    estabelecimento: str | None = None
    yitf_items: list[YitfItemSchema] = Field(default_factory=list)
    edit_history: list[XMLChangeAuditSchema] = Field(default_factory=list)
