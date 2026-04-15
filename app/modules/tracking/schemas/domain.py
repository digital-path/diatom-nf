from typing import List, Optional
from pydantic import BaseModel


class XMLItemSchema(BaseModel):
    codigo: str
    descricao: Optional[str]
    quantidade: Optional[float]
    valorUnitario: Optional[float]


class ERPItemSchema(BaseModel):
    codigo: str
    descricao: Optional[str]
    quantidade: Optional[float]
    valorUnitario: Optional[float]
    status: Optional[str]


class XMLSchema(BaseModel):
    numero: str
    serie: Optional[str]
    dataEmissao: str
    fornecedor: Optional[str]
    cnpj: Optional[str]
    pedidoRef: Optional[bool]
    itens: List[XMLItemSchema]


class ERPSchema(BaseModel):
    numero: Optional[str]
    dataCriacao: Optional[str]
    recepcao: Optional[str]
    status: Optional[str]
    cliente: Optional[str]
    vendedor: Optional[str]
    itens: List[ERPItemSchema]


class ValidacaoResponseSchema(BaseModel):
    xml: XMLSchema
    erp: ERPSchema
    found: bool