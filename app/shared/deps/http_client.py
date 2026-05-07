from contextlib import asynccontextmanager, contextmanager

import httpx
from fastapi import Depends
from httpx_retries import Retry, RetryTransport

from app.core.config import settings
from app.core.constants.http import HTTP_RETRY_BACKOFF, HTTP_RETRY_TOTAL, TIMEOUT_MAX
from app.core.integrations.x3 import X3HttpClient

retry = Retry(total=HTTP_RETRY_TOTAL, backoff_factor=HTTP_RETRY_BACKOFF)
transport = RetryTransport(retry=retry)


async def get_http_client():
    async with httpx.AsyncClient(
        auth=httpx.BasicAuth(settings.user_x3, settings.password_x3),
        transport=transport,
        timeout=TIMEOUT_MAX,
    ) as client:
        yield client


@asynccontextmanager
async def http_client():
    async with httpx.AsyncClient(
        auth=httpx.BasicAuth(settings.user_x3, settings.password_x3),
        transport=transport,
        timeout=TIMEOUT_MAX,
    ) as client:
        yield client


async def get_x3_client(
    client: httpx.AsyncClient = Depends(get_http_client),
) -> X3HttpClient:
    return X3HttpClient(client)


@contextmanager
def http_sync_client():
    with httpx.Client(
        auth=httpx.BasicAuth(settings.user_x3, settings.password_x3),
        transport=transport,
        timeout=TIMEOUT_MAX,
    ) as client:
        yield client
