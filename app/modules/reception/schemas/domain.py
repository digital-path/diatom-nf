from pydantic import BaseModel, Field


class ReceiptModelX3Base(BaseModel):
    pass


class ReceiptModelX3GetResponse(ReceiptModelX3Base):
    pohnum: str = Field(..., alias="POHNUM")
    orddat: str = Field(..., alias="ORDDAT")
    bpsnum: str = Field(..., alias="BPSNUM")
    xqrazao: str = Field(..., alias="XQRAZAO")
    credat: str = Field(..., alias="CREDAT")


class ReceiptModelX3FindResponse(ReceiptModelX3Base):
    pthnum: str = Field(..., alias="PTHNUM")
    ptdlin: int = Field(..., alias="PTDLIN")
    pohnum: str = Field(..., alias="POHNUM")


class ReceiptModelX3FindKeyResponse(ReceiptModelX3Base):
    pthnum: str = Field(..., alias="NUM")
    data: str = Field(..., alias="DTSAIENT")
    numero_nfe: str = Field(..., alias="NUMNFE")
    serie: str = Field(..., alias="SERNFE")
    chave_nfe: str = Field(..., alias="CHAVENFE")
