from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.purchase_order.model import PurchaseOrderModel
from app.shared.repositories.repository import BaseRepository


class PurchaseOrderRepository(BaseRepository[PurchaseOrderModel]):
    def __init__(self, session: AsyncSession):
        super().__init__(session, PurchaseOrderModel)

    async def create(
        self, purchase_order_data: str, tracking_id: int
    ) -> PurchaseOrderModel:
        purchase_order = PurchaseOrderModel(
            order=purchase_order_data, tracking_id=tracking_id
        )
        self.session.add(purchase_order)
        await self.session.flush()
        return purchase_order
