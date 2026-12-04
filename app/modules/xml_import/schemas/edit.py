from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator


class XMLImportItemEditSchema(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: int
    product_code: str = Field(min_length=1, max_length=60)
    product_description: str = Field(min_length=1, max_length=255)
    quantity: Decimal = Field(ge=0)
    unit: str = Field(min_length=1, max_length=10)
    unit_price: Decimal = Field(ge=0)
    total_price: Decimal = Field(ge=0)
    codigo_cfop: str = Field(pattern=r"^\d{4}$")


class XMLImportDataEditRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requested_by: str = Field(min_length=3, max_length=100)
    reason: str | None = Field(default=None, max_length=500)
    numero_nfe: str = Field(min_length=1, max_length=100)
    serie_nfe: str = Field(min_length=1, max_length=20)
    data_emissao: datetime
    razao_social_emissor: str = Field(min_length=1, max_length=255)
    cnpj_emissor: str = Field(min_length=11, max_length=14)
    valor_total_nfe: Decimal = Field(ge=0)
    items: list[XMLImportItemEditSchema] = Field(min_length=1)

    @field_validator("cnpj_emissor")
    @classmethod
    def validate_cnpj(cls, value: str) -> str:
        digits = "".join(char for char in value if char.isdigit())
        if len(digits) not in {11, 14}:
            raise ValueError("CNPJ deve conter 11 ou 14 dígitos")
        return digits


class XMLImportDataEditResponse(BaseModel):
    success: bool
    message: str
    audit_id: int
    changed_fields: list[str]
    revalidation_event_id: int


class YitfCorrectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    requested_by: str = Field(min_length=3, max_length=100)
    reason: str | None = Field(default=None, max_length=500)
    itmref: str = Field(min_length=1, max_length=255)
    stofcy: str = Field(min_length=1, max_length=50)
    description: str | None = Field(default=None, max_length=255)


class YitfCorrectionResponse(BaseModel):
    success: bool
    message: str
    audit_id: int
    item_id: int
    itmref: str
    stofcy: str
