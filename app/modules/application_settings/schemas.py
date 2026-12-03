from pydantic import BaseModel, Field


class ConsumptionCfopUpdateSchema(BaseModel):
    cfops: str = Field(
        max_length=500,
        description="CFOPs separados por vírgula.",
        examples=["1556, 2556"],
    )


class ConsumptionCfopResponseSchema(BaseModel):
    cfops: list[str]
    value: str
