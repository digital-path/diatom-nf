import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)

retry_policy = retry(
    reraise=True,
    stop=stop_after_attempt(5),
    wait=wait_exponential(multiplier=0.5, max=5),
    retry=retry_if_exception_type(
        (
            httpx.ReadError,
            httpx.ConnectError,
            httpx.RemoteProtocolError,
            httpx.TimeoutException,
        )
    ),
)


class X3HttpClient:
    def __init__(self, client: httpx.AsyncClient):
        self.client = client

    def __repr__(self):
        return f"<X3HttpClient client={self.client}>"

    @retry_policy
    async def get(self, url: str) -> httpx.Response:
        response = await self.client.get(
            url,
            headers={"Accept": "application/json"},
        )
        response.raise_for_status()
        return response

    @retry_policy
    async def post(self, url: str, payload: str) -> httpx.Response:
        response = await self.client.post(
            url,
            content=payload.encode("utf-8"),
            headers={
                "Content-Type": "application/xml",
                "soapAction": "save",
            },
        )
        response.raise_for_status()
        return response

    @retry_policy
    async def post_run(self, url: str, payload: str) -> httpx.Response:
        response = await self.client.post(
            url,
            content=payload.encode("utf-8"),
            headers={
                "Content-Type": "application/xml",
                "soapAction": "run",
            },
        )
        response.raise_for_status()
        return response
