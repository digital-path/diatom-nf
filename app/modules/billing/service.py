from app.core.integrations.x3 import X3HttpClient
from app.modules.billing.integrations.x3.mapper import extrair_codigo_faturamento
from app.modules.billing.repository import BillingRepository
from app.shared.services.base import BaseService
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.config import settings


class BillingService(BaseService):
    def __init__(self, session: AsyncSession, client: X3HttpClient | None = None):
        super().__init__(session=session, client=client)
        self.repo = BillingRepository(session)

    async def create_billing(self, xml: str):
        with open("request.xml", "w") as f:
            f.write(xml)
        response = await self.client.post(url=settings.x3_base_send_url, payload=xml)
        with open("response.xml", "w") as f:
            f.write(response.text)
        return extrair_codigo_faturamento(response.text)
    
    async def save_billing(self, tracking_id: int, numero_faturamento: str):
        await self.repo.save_billing(tracking_id=tracking_id, numero_faturamento=numero_faturamento)
