from urllib.parse import quote, urlencode

from app.core.config import settings


def mount_supplier_url(cnpj: str) -> str:
    return (
        settings.x3_base_url
        + f"/YVSPYT1?representation=YVSPYT1.$query&where=XQBPACRN eq '{cnpj}'"
    )


def _x3_literal(value: str) -> str:
    return value.replace("'", "''")


def mount_cnpj_fornecedor_url(
    cnpj_fornecedor: str,
    qtd_items: int = 25,
    *,
    cursor: str | None = None,
    order_number: str | None = None,
) -> str:
    where = f"XQBPACRN eq '{_x3_literal(cnpj_fornecedor)}'"
    if order_number:
        where += f" and POHNUM eq '{_x3_literal(order_number)}'"

    params = [
        ("representation", "YVSPYT2.$query"),
        ("where", where),
        ("orderBy", "POHNUM desc"),
        ("count", str(qtd_items)),
    ]
    if cursor:
        params.append(("key", cursor))
    return f"{settings.x3_base_url}/YVSPYT2?{urlencode(params, quote_via=quote)}"


def mount_pohnum_url(pohnum: str, qtd_items: int = 50) -> str:
    params = urlencode(
        {
            "representation": "YVSPYT5.$query",
            "key": "lt",
            "where": f"POHNUM eq '{_x3_literal(pohnum)}'",
            "count": qtd_items,
        },
        quote_via=quote,
    )
    return f"{settings.x3_base_url}/YVSPYT5?{params}"
