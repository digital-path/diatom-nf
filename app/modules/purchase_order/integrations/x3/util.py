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


def get_first_codigo_fiscal(items: list) -> str:
    for item in items:
        if item.codigo_fiscal:
            return str(item.codigo_fiscal)
    return ""


def sum_total_price(items: list) -> Decimal:
    total = Decimal("0")
    for item in items:
        if item.total_price is not None:
            total += item.total_price
    return total
