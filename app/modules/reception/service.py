from sqlalchemy.ext.asyncio import AsyncSession

from app.core.integrations.x3 import X3HttpClient
from app.modules.reception.repository import ReceptionRepository
from app.shared.services.base import BaseService


class ReceptionService(BaseService):
    def __init__(self, session: AsyncSession, client: X3HttpClient | None = None):
        super().__init__(session, client)
        self.repo = ReceptionRepository(session)

    async def create_reception(self, tracking_id: int, reception_code: str):
        return await self.repo.create(tracking_id, reception_code)
