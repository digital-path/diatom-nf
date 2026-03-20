from pydantic import BaseModel


class ResponseSchema(BaseModel):
    success: bool
    message: str
    filename: str
    size: int
    metadata: dict
    warnings: list[str] | None = None
