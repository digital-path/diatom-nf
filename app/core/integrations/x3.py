import time

import httpx
from tenacity import (
    retry,
    retry_if_exception_type,
    stop_after_attempt,
    wait_exponential,
)
from app.modules.integration_monitoring.diagnostics import (
    record_x3_communication,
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
        """
        Executa GET no X3 e registra cada tentativa no histórico.

        Args:
            url: URL completa, incluindo representação e filtros.

        Returns:
            Resposta JSON validada por HTTP status.
        """
        started_at = time.monotonic()
        response = None
        try:
            response = await self.client.get(
                url,
                headers={"Accept": "application/json"},
            )
            response.raise_for_status()
        except Exception as exc:
            await record_x3_communication(
                method="GET",
                url=url,
                payload=url,
                started_at=started_at,
                response=response,
                error=exc,
            )
            raise
        await record_x3_communication(
            method="GET",
            url=url,
            payload=url,
            started_at=started_at,
            response=response,
        )
        return response

    @retry_policy
    async def post(self, url: str, payload: str) -> httpx.Response:
        """
        Executa POST SOAP de gravação e registra payload e resposta.

        Args:
            url: Endpoint SOAP genérico.
            payload: Envelope XML completo.

        Returns:
            Resposta original do X3.
        """
        return await self._recorded_post(
            url=url,
            payload=payload,
            soap_action="save",
        )

    @retry_policy
    async def post_run(self, url: str, payload: str) -> httpx.Response:
        """
        Executa POST SOAP de processamento e registra a tentativa.

        Args:
            url: Endpoint SOAP genérico.
            payload: Envelope XML completo.

        Returns:
            Resposta original do X3.
        """
        return await self._recorded_post(
            url=url,
            payload=payload,
            soap_action="run",
        )

    async def _recorded_post(
        self,
        *,
        url: str,
        payload: str,
        soap_action: str,
    ) -> httpx.Response:
        """Executa POST SOAP e registra requisição, resposta e falhas."""
        started_at = time.monotonic()
        response = None
        try:
            response = await self.client.post(
                url,
                content=payload.encode("utf-8"),
                headers={
                    "Content-Type": "application/xml",
                    "soapAction": soap_action,
                },
            )
            response.raise_for_status()
        except Exception as exc:
            await record_x3_communication(
                method="POST",
                url=url,
                payload=payload,
                started_at=started_at,
                response=response,
                error=exc,
            )
            raise
        await record_x3_communication(
            method="POST",
            url=url,
            payload=payload,
            started_at=started_at,
            response=response,
        )
        return response
