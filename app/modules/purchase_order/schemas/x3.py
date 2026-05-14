from typing import Annotated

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

    model_config = ConfigDict(
        populate_by_name=True,
    )
