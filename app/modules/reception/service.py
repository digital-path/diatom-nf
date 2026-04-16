from sqlalchemy.ext.asyncio import AsyncSession

from app.core.integrations.x3 import X3HttpClient
from app.modules.reception.integrations.x3.client import get_pohnum
from app.modules.reception.repository import ReceptionRepository
from app.modules.reception.schemas.domain import ReceiptModelX3FindResponse
from app.shared.services.base import BaseService


class ReceptionService(BaseService):
    def __init__(self, session: AsyncSession, client: X3HttpClient | None = None):
        super().__init__(session, client)
        self.repo = ReceptionRepository(session)

    async def create_reception(self, tracking_id: int, reception_code: str):
        return await self.repo.create(tracking_id, reception_code)

    async def get_by_pohnum(self, pohnum: str) -> ReceiptModelX3FindResponse:
        return await get_pohnum(
            pohnum=pohnum,
            x3_client=self.client,
            version="3",
            model=ReceiptModelX3FindResponse,
        )
