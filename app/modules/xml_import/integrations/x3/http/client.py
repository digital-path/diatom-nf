import httpx

from app.core.integrations.x3 import X3HttpClient


async def fetch_suppliers_client(client: X3HttpClient, url: str) -> httpx.Response:
    return await client.get(url)


async def get_order_by_bps_num(client: X3HttpClient, url: str) -> dict:
    response = await client.get(url)
    breakpoint()
    return response.json()


async def request_get_order_by_cnpj_fornecedor(client: X3HttpClient, url: str) -> dict:
    response = await client.get(url)
    return response.json()
