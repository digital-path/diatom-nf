import httpx

from app.core.integrations.x3 import X3HttpClient
from app.modules.purchase_order.integrations.x3.mapper import product_to_x3_param_xml
from app.modules.purchase_order.integrations.x3.parser import parse_products_response
from app.modules.purchase_order.integrations.x3.urls import mount_product_url
from app.modules.purchase_order.schemas.x3 import ProductX3Schema

from app.core.config import settings


async def create_product(
    product_name: str, x3_client: X3HttpClient, is_fraction: bool = False
) -> httpx.Response:
    product_x3 = ProductX3Schema(descricao=product_name, item_referencia=product_name)
    payload = product_to_x3_param_xml(product_x3, is_fraction=is_fraction)
    return await x3_client.post(url=settings.x3_base_send_url, payload=payload)


async def fetch_products(product_name: str, x3_client: X3HttpClient) -> list[dict]:
    url = mount_product_url(product_name)
    response = await x3_client.get(url)
    return parse_products_response(response.json())
