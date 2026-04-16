from app.core.integrations.x3 import X3HttpClient
from app.modules.reception.integrations.x3.parser import parse_pohnum_response
from app.modules.reception.integrations.x3.urls import mount_pohnum_url
from app.modules.reception.schemas.domain import (
    ReceiptModelX3Base,
    ReceiptModelX3GetResponse,
)

from app.core.logging import logger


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
