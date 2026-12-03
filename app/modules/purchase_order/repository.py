from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.purchase_order.model import PurchaseOrderModel
from app.modules.purchase_order.schemas.x3 import ERPItemSchema
from app.modules.xml_import.model import ItemMatchResult, XMLImportItems
from app.shared.repositories.repository import BaseRepository
from app.core.logging import logger


class PurchaseOrderRepository(BaseRepository[PurchaseOrderModel]):
    def __init__(self, session: AsyncSession):
        super().__init__(session, PurchaseOrderModel)

    async def create(
        self,
        purchase_order_data: str,
        tracking_id: int,
        operacao_fiscal: str,
        # order_date: datetime,
        was_created: bool = False,
    ) -> PurchaseOrderModel | None:

        stmt = insert(PurchaseOrderModel).values(
            tracking_id=tracking_id,
            order=purchase_order_data,
            operacao_fiscal=operacao_fiscal,
            was_created=was_created,
        )

        stmt = stmt.on_conflict_do_update(
            index_elements=[PurchaseOrderModel.tracking_id],
            set_={
                "order": purchase_order_data,
                "operacao_fiscal": operacao_fiscal,
                "was_created": was_created,
            },
        )

        await self.session.execute(stmt)
        await self.session.flush()

    async def update_lines(
        self, xml_import_id: int, linhas_erp: list[ERPItemSchema]
    ) -> int:
        subquery = select(XMLImportItems.id).where(
            XMLImportItems.xml_import_id == xml_import_id
        )

        total_atualizados = 0

        for linha in linhas_erp:
            stmt = (
                update(ItemMatchResult)
                .where(ItemMatchResult.item_referencia == str(linha.item_referencia))
                .where(ItemMatchResult.item_id.in_(subquery))
                .values(**linha.model_dump())
            )

            result = await self.session.execute(stmt)

            # 👇 soma quantas linhas foram afetadas
            if result.rowcount:
                total_atualizados += result.rowcount
        logger.info(f"Total de linhas atualizadas: {total_atualizados}")
        return total_atualizados

    async def delete_by_tracking_id(self, tracking_id: int) -> int:
        stmt = delete(PurchaseOrderModel).where(
            PurchaseOrderModel.tracking_id == tracking_id
        )
        result = await self.session.execute(stmt)
        await self.session.flush()
        return result.rowcount or 0
