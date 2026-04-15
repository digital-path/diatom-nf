from app.core.integrations.x3 import X3HttpClient
from app.core.logging import logger
from app.modules.purchase_order.integrations.x3.clients import create_product
from app.modules.purchase_order.integrations.x3.parser import (
    get_itmref_from_soap,
    parse_products_response,
)
from app.modules.purchase_order.integrations.x3.urls import mount_product_url
from app.workers.schemas.app import ProductCreate, ProductRow


def backoff_seconds(retry_count: int) -> int:
    # ajuste como quiser
    schedule = [10, 30, 60, 120, 300]
    idx = max(0, min(retry_count - 1, len(schedule) - 1))
    return schedule[idx]


async def product_handler(
    product: ProductRow, x3_client: X3HttpClient
) -> ProductCreate:
    logger.debug(f"Criando produto {product.name}")
    breakpoint()
    result = await create_product(product.name, x3_client=x3_client)
    _product = get_itmref_from_soap(result.text, product.name)
    return ProductCreate(**_product, quantity=product.quantity)


async def fetch_products(product_name: str, x3_client: X3HttpClient) -> list[dict]:
    url = mount_product_url(product_name)
    response = await x3_client.get(url)
    return parse_products_response(response.json())
