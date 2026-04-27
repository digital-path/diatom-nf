import httpx
from httpx_retries import Retry, RetryTransport

retry = Retry(total=5, backoff_factor=0.5)
transport = RetryTransport(retry=retry)


async def search_cnpj(cnpj: str) -> httpx.Response:
    """Procura os dados fornecedor pelo CNPJ

    Arguments:
        cnpj -- cnpj do cliente
        client -- Client assincrono para realizar a busca

    Returns:
        Schema do fornecedor
    """
    async with httpx.AsyncClient(transport=transport, timeout=5) as client:
        response = await client.get(f"https://minhareceita.org/{cnpj}")
        response.raise_for_status()
        return response
