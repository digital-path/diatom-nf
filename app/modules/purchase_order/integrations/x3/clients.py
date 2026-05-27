import httpx

from app.core.config import settings
from app.core.integrations.x3 import X3HttpClient
from app.modules.purchase_order.integrations.x3.mapper import product_to_x3_param_xml
from app.modules.purchase_order.integrations.x3.parser import parse_products_response
from app.modules.purchase_order.integrations.x3.urls import mount_product_url
from app.modules.purchase_order.schemas.x3 import ProductX3Schema


async def create_product(
    product_name: str, x3_client: X3HttpClient,ncm: str, tipo_produto: str = "KG"
) -> httpx.Response:
    product_x3 = ProductX3Schema(descricao=product_name, item_referencia=product_name, ncm=ncm)
    payload = product_to_x3_param_xml(product_x3, tipo_produto=tipo_produto)
    with open("payload.xml", "w", encoding="utf-8") as f:
        f.write(payload)
    result = await x3_client.post(url=settings.x3_base_send_url, payload=payload)
    with open("response.xml", "w", encoding="utf-8") as f:
        f.write(result.text)
    return result


async def fetch_products(product_name: str, x3_client: X3HttpClient) -> list[dict]:
    url = mount_product_url(product_name)
    response = await x3_client.get(url)
    return parse_products_response(response.json())
