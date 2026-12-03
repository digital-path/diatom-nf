from datetime import datetime

from pydantic import BaseModel


class RecebidosRespostSchema(BaseModel):
    id: int
    numero: str
    status: str
    serie: str
    chave: str
    pedido_erp: str | None
    pedido_encontrado: bool
    pedido_status: str
    pedido_status_label: str
    fornecedor: str
    cnpj: str
    valor_total: float
    data_recebimento: datetime
    updated_at: datetime
    status_interno: str
    processing_stage: str
    processing_description: str
    processing_error: str | None = None
    outbox_status: str | None = None
    outbox_event_type: str | None = None
    retry_at: datetime | None = None
    is_active: bool = False


class RecebidosRespostListSchema(BaseModel):
    data: list[RecebidosRespostSchema]
