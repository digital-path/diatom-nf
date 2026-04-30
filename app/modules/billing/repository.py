from app.modules.billing.model import BillingModel
from app.shared.repositories.repository import BaseRepository

from sqlalchemy.ext.asyncio import AsyncSession


class BillingRepository(BaseRepository[BillingModel]):
    def __init__(self, session: AsyncSession):
        super().__init__(session, BillingModel)

    async def save_billing(
        self, tracking_id: int, numero_faturamento: str
    ) -> BillingModel:
        billing = BillingModel(
            tracking_id=tracking_id, numero_faturamento=numero_faturamento
        )
        self.session.add(billing)
        await self.session.flush()
        return billing
