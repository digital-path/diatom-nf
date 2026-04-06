from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.reception.model import ReceptionModel
from app.shared.repositories.repository import BaseRepository


class ReceptionRepository(BaseRepository[ReceptionModel]):
    def __init__(self, session: AsyncSession):
        super().__init__(session, ReceptionModel)

    async def create(self, tracking_id: int, reception_code: str) -> ReceptionModel:
        reception = ReceptionModel(
            tracking_id=tracking_id, reception_code=reception_code
        )
        self.session.add(reception)
        await self.session.flush()
        return reception
