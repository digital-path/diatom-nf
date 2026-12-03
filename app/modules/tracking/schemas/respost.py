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


class RecebidosRespostListSchema(BaseModel):
    data: list[RecebidosRespostSchema]
