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
        # Mantém formato simples, sem notação científica
        return format(value, "f")

    return str(value)
