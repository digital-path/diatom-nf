from datetime import datetime
from decimal import Decimal
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict


class BaseSchema(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        arbitrary_types_allowed=True,
        extra="ignore",
    )


class BaseExtractedSchema(BaseSchema):
    required_fields: ClassVar[tuple[str, ...]] = ()

    @classmethod
    def parse_decimal(cls, value: Any) -> Decimal | None:
        if value is None or value == "":
            return None
        if isinstance(value, Decimal):
            return value
        return Decimal(str(value))

    @classmethod
    def parse_datetime(cls, value: Any) -> datetime | None:
        if value is None or value == "":
            return None
        if isinstance(value, datetime):
            return value
        return datetime.fromisoformat(str(value))

    @classmethod
    def parse_int(cls, value: Any) -> int | None:
        if value is None or value == "":
            return None
        if isinstance(value, int):
            return value
        return int(value)

    @classmethod
    def parse_str(cls, value: Any) -> str | None:
        if value is None:
            return None
        value = str(value).strip()
        return value or None

    @classmethod
    def validate_required_fields(cls, data: dict) -> None:
        missing = [
            field for field in cls.required_fields if data.get(field) in (None, "", [])
        ]
        if missing:
            raise ValueError(
                f"Campos obrigatorios ausentes em {cls.__name__}: {', '.join(missing)}"
            )

    @classmethod
    def from_extracted_data(cls, data: dict):
        cls.validate_required_fields(data)
        return cls.model_validate(data)


class BaseItemSchema(BaseExtractedSchema):
    pass
