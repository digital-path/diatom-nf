from decimal import Decimal
from typing import Annotated, Optional

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field

from app.modules.purchase_order.integrations.x3.urls import sanitize_x3


class ProductX3Schema(BaseModel):
    registro_material: Annotated[
        str,
        Field("85ME", alias="TCLCOD"),
    ]

    descricao: Annotated[str, BeforeValidator(sanitize_x3), Field(..., alias="DES1AXX")]
    codigo_conta: Annotated[
        str, BeforeValidator(sanitize_x3), Field("DESP_00083", alias="ACCCOD")
    ]
    item_referencia: Annotated[
        str, BeforeValidator(sanitize_x3), Field(..., alias="PLMITMREF")
    ]
    icms_st: float = Field(0, alias="XQOICMSC")
    
    ncm: Optional[str] = Field(default=None, alias="XQNCMCOD")

    model_config = ConfigDict(
        populate_by_name=True,
    )



class ERPItemSchema(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        extra="ignore",
        str_strip_whitespace=True,
    )

    linha: int = Field(alias="NUM")

    item_referencia: int = Field(alias="ITMREF")

    quantidade: Optional[Decimal] = Field(
        default=None,
        alias="QTYSTU",
    )

    valor_unitario: Optional[Decimal] = Field(
        default=None,
        alias="NETPRI",
    )

    codigo_fiscal: Optional[str] = Field(
        default=None,
        alias="XQCFOP",
        max_length=10,
    )

    variacao_codigo_fiscal: Optional[str] = Field(
        default=None,
        alias="XQVARCFOP",
        max_length=10,
    )

    origem_icms: Optional[str] = Field(
        default="0",
        alias="XQORIGEMICMS",
        max_length=1,
    )

    codigo_tributario_icms: Optional[str] = Field(
        default=None,
        alias="XQCSTICMS",
        max_length=4,
    )

    codigo_tributario_ipi: Optional[str] = Field(
        default=None,
        alias="XQCSTIPI",
        max_length=4,
    )

    codigo_tributario_pis: Optional[str] = Field(
        default=None,
        alias="XQCSTPIS",
        max_length=4,
    )

    codigo_tributario_cofins: Optional[str] = Field(
        default=None,
        alias="XQCSTCOF",
        max_length=4,
    )