from datetime import datetime
from decimal import Decimal
from typing import Optional

import httpx
from pydantic import BaseModel, Field, StringConstraints
from typing_extensions import Annotated

from app.core.enums.xml_import_status import FornecedorStatus, TipoAcao
from app.modules.xml_import.exceptions.exceptions import EstabelecimentoNotFoundException
from app.modules.xml_import.integrations.x3.parser import parser_estabelecimento
from app.modules.xml_import.schemas.extract.base import (
    BaseExtractedSchema,
    BaseItemSchema,
)

from app.core.integrations.x3 import retry_policy
from app.shared.deps.http_client import http_sync_client

CNPJStr = Annotated[str, StringConstraints(min_length=11, max_length=14)]
ChaveNFeStr = Annotated[str, StringConstraints(min_length=44, max_length=44)]


@retry_policy
def find_estabelecimento(documento: str) -> str | None:
    url = f"http://186.233.223.22:3120/api1/x3/erp/DIAHOMX/YVSPYT8?representation=YVSPYT8.$query&key=lt&where=CNPJ eq '{documento}'&count=500"
    with http_sync_client() as client:
        response = client.get(url)
        response.raise_for_status()
        return parser_estabelecimento(response.json())


def remove_especial_chars(value: str) -> str:
    return "".join([char for char in value if char.isalnum()])


def tipo_estabelecimento(cnpj: str) -> str | None:
    ESTABELECIMENTOS = {"21373906634": "EB001", "43338797000144": "DM001"}

    return ESTABELECIMENTOS.get(remove_especial_chars(cnpj))


class NFeItemSchema(BaseItemSchema):
    codigo: str
    ean: Optional[str] = None
    descricao: str
    ncm: Optional[str] = None
    cest: Optional[str] = None
    cfop: Optional[str] = None
    unidade: Optional[str] = None
    quantidade: float
    valor_unitario: Decimal
    valor_total: Decimal

    required_fields = (
        "codigo",
        "descricao",
        "quantidade",
        "valor_unitario",
        "valor_total",
    )

    @classmethod
    def from_extracted_data(cls, data: dict) -> "NFeItemSchema":
        cls.validate_required_fields(data)

        return cls(
            codigo=cls.parse_str(data.get("codigo")),
            ean=cls.parse_str(data.get("ean")),
            descricao=cls.parse_str(data.get("descricao")),
            ncm=cls.parse_str(data.get("ncm")),
            cest=cls.parse_str(data.get("cest")),
            cfop=cls.parse_str(data.get("cfop")),
            unidade=cls.parse_str(data.get("unidade")),
            quantidade=cls.parse_decimal(data.get("quantidade")),
            valor_unitario=cls.parse_decimal(data.get("valor_unitario")),
            valor_total=cls.parse_decimal(data.get("valor_total")),
        )


class NFeSchema(BaseExtractedSchema):
    tipo_documento: str
    modelo: str
    chave_nfe: ChaveNFeStr
    numero_nfe: str
    serie_nfe: str
    data_emissao: datetime
    valor_total_nfe: Decimal
    observacoes: Optional[str] = None
    cnpj_emissor: CNPJStr
    razao_social_emissor: str
    cnpj_destinatario: CNPJStr
    razao_social_destinatario: str
    uf_emissor: str
    uf_destinatario: str
    same_uf: bool
    itens: list[NFeItemSchema]
    estabelecimento: str
    fornecedor_status: FornecedorStatus = FornecedorStatus.PENDENTE_VERIFICACAO

    required_fields = (
        "tipo_documento",
        "modelo",
        "chave_nfe",
        "numero_nfe",
        "serie_nfe",
        "data_emissao",
        "valor_total_nfe",
        "cnpj_emissor",
        "cnpj_destinatario",
        "itens",
        "razao_social_emissor",
        "razao_social_destinatario",
        "uf_emissor",
        "uf_destinatario",
        "same_uf",
        "estabelecimento",
    )

    @classmethod
    def from_extracted_data(cls, data: dict) -> "NFeSchema":
        estabelecimento = find_estabelecimento(data["cnpj_destinatario"])
        if not estabelecimento:
            raise EstabelecimentoNotFoundException(
                f"Estabelecimento não encontrado para o CNPJ {data['cnpj_destinatario']}"
            )

        data["estabelecimento"] = estabelecimento
        if data.get("uf_emissor") and data.get("uf_destinatario"):
            data["same_uf"] = cls.parse_str(data.get("uf_emissor")) == cls.parse_str(
                data.get("uf_destinatario")
            )
        else:
            data["same_uf"] = False

        cls.validate_required_fields(data)
        return cls(
            tipo_documento=cls.parse_str(data.get("tipo_documento")),
            modelo=cls.parse_str(data.get("modelo")),
            chave_nfe=cls.parse_str(data.get("chave_nfe")),
            numero_nfe=cls.parse_str(data.get("numero_nfe")),
            serie_nfe=cls.parse_str(data.get("serie_nfe")),
            data_emissao=cls.parse_datetime(data.get("data_emissao")),
            valor_total_nfe=cls.parse_decimal(data.get("valor_total_nfe")),
            observacoes=cls.parse_str(data.get("observacoes")),
            cnpj_emissor=cls.parse_str(data.get("cnpj_emissor")),
            cnpj_destinatario=cls.parse_str(data.get("cnpj_destinatario")),
            razao_social_emissor=cls.parse_str(data.get("razao_social_emissor")),
            razao_social_destinatario=cls.parse_str(
                data.get("razao_social_destinatario")
            ),
            itens=[
                NFeItemSchema.from_extracted_data(item)
                for item in data.get("itens", [])
            ],
            uf_emissor=cls.parse_str(data.get("uf_emissor")),
            uf_destinatario=cls.parse_str(data.get("uf_destinatario")),
            same_uf=data.get("same_uf"),
            estabelecimento=data.get("estabelecimento"),
        )


class ActionRequest(BaseModel):
    action: TipoAcao
    numero_nota_fiscal: Annotated[str | None, Field(alias="numeroNotaFiscal")] = None
    numero_pedido: Annotated[str | None, Field(alias="numeroPedido")] = None
    numero_nota_fiscal: Annotated[str | None, Field(alias="numeroNotaFiscal")]
    tipo_acao: Annotated[str | None, Field(alias="tipoAcao")] = None
    observacao: Annotated[str | None, Field(alias="observacao")] = None
