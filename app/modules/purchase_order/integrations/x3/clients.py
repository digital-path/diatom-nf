import httpx

from app.core.config import settings
from app.core.integrations.x3 import X3HttpClient
from app.core.logging import logger
from app.modules.purchase_order.integrations.x3.mapper import (
    product_to_x3_param_xml,
    product_to_yitf_param_xml,
)
from app.modules.purchase_order.integrations.x3.parser import parse_products_response
from app.modules.purchase_order.integrations.x3.urls import mount_product_url
from app.modules.purchase_order.schemas.x3 import ProductX3Schema


async def create_product(
    product_name: str, x3_client: X3HttpClient, ncm: str, tipo_produto: str = "KG"
) -> httpx.Response:
    product_x3 = ProductX3Schema(
        descricao=product_name,
        item_referencia=product_name,
        ncm=ncm,
    )
    payload = product_to_x3_param_xml(product_x3, tipo_produto=tipo_produto)
    with open("payload.xml", "w", encoding="utf-8") as f:
        f.write(payload)
    result = await x3_client.post(url=settings.x3_base_send_url, payload=payload)
    with open("response.xml", "w", encoding="utf-8") as f:
        f.write(result.text)
    return result


async def ensure_product_in_establishment(
    *,
    itmref: str,
    stofcy: str,
    x3_client: X3HttpClient,
) -> httpx.Response:
    """
    Envia o ``YITF`` para associar um artigo ao estabelecimento.

    Args:
        itmref: Código do artigo no X3.
        stofcy: Código do estabelecimento da NF-e.
        x3_client: Cliente HTTP compartilhado da integração.

    Returns:
        httpx.Response: Resposta original do X3.

    Raises:
        ValueError: Quando o artigo ou o estabelecimento está vazio.

    Efeitos colaterais:
        Envia uma requisição SOAP e a registra no monitoramento do X3.
    """
    item_code = str(itmref or "").strip()
    site_code = str(stofcy or "").strip()
    payload = product_to_yitf_param_xml(itmref=item_code, stofcy=site_code)
    logger.info(
        "Enviando YITF | itmref={} stofcy={}".format(
            item_code,
            site_code,
        )
    )
    return await x3_client.post(url=settings.x3_base_send_url, payload=payload)


async def fetch_products(product_name: str, x3_client: X3HttpClient) -> list[dict]:
    url = mount_product_url(product_name)
    response = await x3_client.get(url)
    return parse_products_response(response.json())
