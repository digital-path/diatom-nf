from app.core.integrations.x3 import X3HttpClient
from app.modules.supplier.integrations.x3.parser import (
    SupplyIntegrationX3,
    extrair_campos_resposta,
)


async def create_supplier(
    url: str, payload: str, x3_client: X3HttpClient
) -> SupplyIntegrationX3:
    with open("request.xml", "w") as f:
        f.write(payload)
    response = await x3_client.post(url=url, payload=payload)
    with open("response.xml", "w") as f:
        f.write(response.text)
    result = extrair_campos_resposta(response.text)
    return SupplyIntegrationX3(**result)
