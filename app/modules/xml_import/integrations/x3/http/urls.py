from datetime import date
from dateutil.relativedelta import relativedelta
from urllib.parse import urlencode, quote

from app.core.config import settings


def mount_supplier_url(cnpj: str) -> str:
    """
    Monta a URL de consulta de fornecedor por CNPJ.

    Args:
        cnpj: CNPJ usado no filtro ``XQBPACRN``.

    Returns:
        str: URL completa da representação ``YVSPYT1``.
    """
    return (
        settings.x3_base_url
        + f"/YVSPYT1?representation=YVSPYT1.$query&where=XQBPACRN eq '{cnpj}'"
    )


def _x3_literal(value: str) -> str:
    """
    Escapa aspas simples para uso seguro em filtros OData do X3.

    Args:
        value: Valor textual do filtro.

    Returns:
        str: Valor com aspas simples duplicadas.
    """
    return value.replace("'", "''")


def mount_cnpj_fornecedor_url(
    cnpj_fornecedor: str,
    qtd_items: int = 25,
    *,
    cursor: str | None = None,
    order_number: str | None = None,
) -> str:
    """
    Monta a URL paginada de pedidos do fornecedor.

    Args:
        cnpj_fornecedor: CNPJ usado no filtro da representação ``YVSPYT2``.
        qtd_items: Quantidade solicitada ao X3.
        cursor: Cursor opcional para a próxima página.
        order_number: Número opcional para restringir a um pedido.

    Returns:
        str: URL codificada para consulta de pedidos.

    Observações:
        A ordenação por ``POHNUM desc`` deve permanecer estável entre páginas
        para que o cursor funcione corretamente.
    """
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
    """
    Monta a URL que consulta as linhas de um pedido no X3.

    Args:
        pohnum: Número do pedido.
        qtd_items: Quantidade máxima de linhas solicitada.

    Returns:
        str: URL completa da representação ``YVSPYT5``.

    Observações:
        O filtro de data usa literal ISO entre ``@`` porque o formato com barras
        foi rejeitado pelo X3. Esse filtro limita a consulta a pedidos recentes
        sem alterar a identificação dos itens retornados.
    """
    data_limite = (date.today() - relativedelta(months=3)).isoformat()

    where = (
        f"POHNUM eq '{_x3_literal(pohnum)}'"
        f" and ORDDAT ge @{data_limite}@"
    )

    params = urlencode(
        {
            "representation": "YVSPYT5.$query",
            "key": "lt",
            "where": where,
            "count": qtd_items,
        },
        quote_via=quote,
    )

    return f"{settings.x3_base_url}/YVSPYT5?{params}"
