from pydantic import BaseModel, ConfigDict, Field


class ProductX3Schema(BaseModel):
    registro_material: str = Field("85ME", alias="TCLCOD")
    descricao: str = Field(..., alias="DES1AXX")
    codigo_conta: str = Field("DESP_00083", alias="ACCCOD")
    item_referencia: str = Field(..., alias="PLMITMREF")
    icms_st: float = Field(0, alias="XQOICMSC")

    model_config = ConfigDict(
        populate_by_name=True,
    )
