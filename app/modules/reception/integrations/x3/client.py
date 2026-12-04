from app.core.integrations.x3 import X3HttpClient
from app.core.logging import logger
from app.modules.reception.integrations.x3.parser import (
    parse_pohnum_response,
    parse_pthnum_response,
)
from app.modules.reception.integrations.x3.urls import (
    mount_pohnum_url,
    mount_pthnum_url,
)
from app.modules.reception.schemas.domain import (
    ReceiptModelX3Base,
    ReceiptModelX3GetResponse,
)


async def get_pohnum(
    pohnum: str,
    x3_client: X3HttpClient,
    version: str = "2",
    model: ReceiptModelX3Base = ReceiptModelX3GetResponse,
) -> ReceiptModelX3GetResponse:
    url = mount_pohnum_url(pohnum=pohnum, api_version=version)
    logger.info(f"Buscando recepção no X3 na versão {version} pelo pohnum {pohnum}")
    response = await x3_client.get(url)
    data = response.json()
    return parse_pohnum_response(data=data, model=model)


async def get_reception_by_invoice_key(
    invoice_key: str,
    x3_client: X3HttpClient,
):
    """
    Consulta uma recepção existente pela chave de acesso da NF-e.

    Args:
        invoice_key: Chave de acesso com 44 posições.
        x3_client: Cliente X3.

    Returns:
        Recebimento encontrado ou ``None``.
    """
    url = mount_pthnum_url(invoice_key)
    response = await x3_client.get(url)
    result = parse_pthnum_response(response.json())
    if isinstance(result, list):
        return result[0] if result else None
    return result
