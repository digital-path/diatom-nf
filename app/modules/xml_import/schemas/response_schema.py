from pydantic import BaseModel


class ResponseSchema(BaseModel):
    success: bool
    message: str
    filename: str
    metadata: dict
    warnings: list[str] | None = None
