from __future__ import annotations

import re
from typing import TYPE_CHECKING

from pydantic import BaseModel, Field

from app.core.config import settings
from app.core.integrations.x3 import X3HttpClient
from app.core.logging import logger
from app.modules.xml_import.integrations.x3.http.client import (
    get_order_by_bps_num,
    request_get_order_by_cnpj_fornecedor,
)
from app.modules.xml_import.integrations.x3.http.urls import (
    mount_cnpj_fornecedor_url,
    mount_pohnum_url,
)
from app.modules.xml_import.integrations.x3.parser import (
    Pedidos,
    parser_x3_to_bpsnum,
    parser_x3_to_product,
    parser_next_cursor,
    parser_total_results,
)

if TYPE_CHECKING:
    from app.workers.schemas.match import MatchExtra


ORDER_CURSOR_PATTERN = re.compile(r"^(?:lt|le|gt|ge)\.[A-Za-z0-9._:-]{1,120}$")


class PurchaseOrdersPage(BaseModel):
    orders: list[Pedidos] = Field(default_factory=list)
    next_cursor: str | None = None
    total_results: int | None = None


class InvalidOrderCursorError(ValueError):
    pass


def validate_order_cursor(cursor: str | None) -> str | None:
    if not cursor:
        return None
    if not ORDER_CURSOR_PATTERN.fullmatch(cursor):
        raise InvalidOrderCursorError("Cursor de pedidos inválido")
    return cursor


async def get_order_by_cnpj_fornecedor(
    cnpj_fornecedor: str,
    client: X3HttpClient,
    *,
    page_size: int = settings.purchase_order_max_page_size,
    max_pages: int = 1000,
) -> list[Pedidos]:
    """Return every supplier order across all cursor pages from YVSPYT2."""
    if max_pages < 1:
        raise ValueError("max_pages deve ser positivo")

    orders_by_key: dict[tuple[str, str], Pedidos] = {}
    cursor = None
    seen_cursors: set[str] = set()

    for page_number in range(1, max_pages + 1):
        page = await get_purchase_orders_page(
            cnpj_fornecedor=cnpj_fornecedor,
            client=client,
            page_size=page_size,
            cursor=cursor,
        )
        new_orders = 0
        for order in page.orders:
            key = (order.codigo_fornecedor, order.pedido)
            if key in orders_by_key:
                continue
            orders_by_key[key] = order
            new_orders += 1

        logger.info(
            "Consulta de pedidos do fornecedor | cnpj={} pagina={} "
            "recebidos={} novos={} acumulados={} total_x3={} proximo_cursor={}".format(
                cnpj_fornecedor,
                page_number,
                len(page.orders),
                new_orders,
                len(orders_by_key),
                page.total_results,
                page.next_cursor,
            )
        )

        if not page.next_cursor:
            return list(orders_by_key.values())
        if page.next_cursor in seen_cursors:
            raise ValueError(
                "A paginação de pedidos do X3 não avançou "
                f"(cursor repetido: {page.next_cursor})"
            )
        seen_cursors.add(page.next_cursor)
        cursor = page.next_cursor

    raise ValueError(
        f"A listagem de pedidos do fornecedor excedeu {max_pages} páginas"
    )


async def get_purchase_orders_page(
    cnpj_fornecedor: str,
    client: X3HttpClient,
    *,
    page_size: int = settings.purchase_order_page_size,
    cursor: str | None = None,
) -> PurchaseOrdersPage:
    # YVSPYT2 does not currently expose a verified open-order status field in
    # this project. Do not add an invented WHERE clause; the caller must treat
    # this as the supplier's available order list until the X3 contract adds it.
    safe_page_size = max(1, min(int(page_size), settings.purchase_order_max_page_size))
    safe_cursor = validate_order_cursor(cursor)

    url = mount_cnpj_fornecedor_url(
        cnpj_fornecedor,
        qtd_items=safe_page_size,
        cursor=safe_cursor,
    )
    payload = await request_get_order_by_cnpj_fornecedor(client=client, url=url)
    orders = parser_x3_to_bpsnum(payload) or []
    return PurchaseOrdersPage(
        orders=orders,
        next_cursor=parser_next_cursor(payload),
        total_results=parser_total_results(payload),
    )


async def get_order_summary_for_supplier(
    cnpj_fornecedor: str,
    order_number: str,
    client: X3HttpClient,
) -> Pedidos | None:
    url = mount_cnpj_fornecedor_url(
        cnpj_fornecedor,
        qtd_items=1,
        order_number=order_number,
    )
    payload = await request_get_order_by_cnpj_fornecedor(client=client, url=url)
    orders = parser_x3_to_bpsnum(payload) or []    
    return next((order for order in orders if order.pedido == order_number), None)


async def get_order_by_order_number(
    order_number: str, client: X3HttpClient
) -> list["MatchExtra"] | None:
    url = mount_pohnum_url(order_number, qtd_items=500)
    payload = await get_order_by_bps_num(client=client, url=url)
    return parser_x3_to_product(payload)
