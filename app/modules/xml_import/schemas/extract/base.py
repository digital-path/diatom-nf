from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict

from app.modules.xml_import.exceptions.exceptions import XMLInvalidException


class BaseSchema(BaseModel):
    model_config = ConfigDict(
        populate_by_name=True,
        arbitrary_types_allowed=True,
        extra="allow",
    )


class BaseExtractedSchema(BaseSchema):
    required_fields: ClassVar[tuple[str, ...]] = ()

    @classmethod
    def parse_decimal(cls, value):
        if value is None:
            return None

        decimal_value = Decimal(str(value))

        return decimal_value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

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
            raise XMLInvalidException(
                f"Campos obrigatorios ausentes em {cls.__name__}: {', '.join(missing)}"
            )

    @classmethod
    def from_extracted_data(cls, data: dict):
        cls.validate_required_fields(data)
        return cls.model_validate(data)


class BaseItemSchema(BaseExtractedSchema):
    pass
