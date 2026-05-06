from app.core.integrations.x3 import X3HttpClient
from app.modules.billing.integrations.x3.mapper import extrair_codigo_faturamento
from app.modules.billing.integrations.x3.parser import parser_billing
from app.modules.billing.integrations.x3.url import mount_pthnum_url
from app.modules.billing.repository import BillingRepository
from app.modules.reception.integrations.x3.parser import extrair_messages_x3
from app.shared.services.base import BaseService
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings
from app.core.logging import logger


class BillingService(BaseService):
    def __init__(self, session: AsyncSession, client: X3HttpClient | None = None):
        super().__init__(session=session, client=client)
        self.repo = BillingRepository(session)

    async def create_billing(self, xml: str):
        with open("request_billing.xml", "w") as f:
            f.write(xml)
        response = await self.client.post(url=settings.x3_base_send_url, payload=xml)
        with open("response_billing.xml", "w") as f:
            f.write(response.text)
        codigo_fatura = extrair_codigo_faturamento(response.text)
        if not codigo_fatura:
            message = extrair_messages_x3(response.text)
            logger.error(f"Erro ao criar faturamento: {message}")
            raise Exception(f"Erro ao criar faturamento: {message}")
        return codigo_fatura

    async def save_billing(self, tracking_id: int, numero_faturamento: str):
        await self.repo.save_billing(
            tracking_id=tracking_id, numero_faturamento=numero_faturamento
        )

    async def verify_billing(self, reception_code: str) -> str | None:
        url = mount_pthnum_url(key=reception_code)
        response = await self.client.get(url=url)
        return parser_billing(response.json())
