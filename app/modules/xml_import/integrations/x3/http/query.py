from __future__ import annotations

from typing import TYPE_CHECKING

from app.core.integrations.x3 import X3HttpClient
from app.modules.xml_import.integrations.x3.http.client import (
    get_order_by_bps_num,
    request_get_order_by_cnpj_fornecedor,
)
from app.modules.xml_import.integrations.x3.http.urls import (
    mount_cnpj_fornecedor_url,
    mount_pohnum_url,
)
from app.modules.xml_import.integrations.x3.parser import (
    parser_x3_to_bpsnum,
    parser_x3_to_product,
)
if TYPE_CHECKING:
    from app.workers.schemas.match import MatchExtra


async def get_order_by_cnpj_fornecedor(
    cnpj_fornecedor: str, client: X3HttpClient
) -> list[str]:

    url = mount_cnpj_fornecedor_url(cnpj_fornecedor, qtd_items=1000)
    payload = await request_get_order_by_cnpj_fornecedor(client=client, url=url)
    return parser_x3_to_bpsnum(payload)


async def get_order_by_order_number(
    order_number: str, client: X3HttpClient
) -> list["MatchExtra"] | None:
    url = mount_pohnum_url(order_number, qtd_items=500)
    payload = await get_order_by_bps_num(client=client, url=url)
    return parser_x3_to_product(payload)
