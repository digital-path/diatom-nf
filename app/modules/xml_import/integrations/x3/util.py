from datetime import date, datetime
from decimal import Decimal


def format_date(value: datetime | date | None) -> str:
    if value is None:
        return ""

    if isinstance(value, datetime):
        return value.strftime("%Y%m%d")

    if isinstance(value, date):
        return value.strftime("%Y%m%d")

    return str(value)


def to_text(value: object | None) -> str:
    if value is None:
        return ""

    if isinstance(value, Decimal):
        # remove zeros à direita
        normalized = value.normalize()

        # evita notação científica (ex: 8E+1)
        return format(normalized, "f").rstrip("0").rstrip(".") or "0"

    return str(value)
