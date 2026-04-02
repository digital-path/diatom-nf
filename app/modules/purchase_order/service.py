from app.core.integrations.x3 import X3HttpClient
from app.modules.purchase_order.model import PurchaseOrderModel
from app.modules.purchase_order.repository import PurchaseOrderRepository
from app.shared.services.base import BaseService

from sqlalchemy.ext.asyncio import AsyncSession


class PurchaseOrderService(BaseService):
    def __init__(self, session: AsyncSession, client: X3HttpClient | None = None):
        super().__init__(session=session, client=client)
        self.repo = PurchaseOrderRepository(session)

    async def create_purchase_order(
        self, purchase_order_data: str, tracking_id: int
    ) -> PurchaseOrderModel:
        return await self.repo.create(
            purchase_order_data=purchase_order_data, tracking_id=tracking_id
        )
