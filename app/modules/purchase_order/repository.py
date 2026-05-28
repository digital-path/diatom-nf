from sqlalchemy import select, update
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

            # origem_icms = linha.get("XQORIGEMICMS") or "0"

            # valores = {
            #     "linha": int(linha["NUM"]),
            #     "item_referencia": linha["ITMREF"],
            #     "codigo_fiscal": linha["XQCFOP"],
            #     "origem_icms": origem_icms,
            #     "codigo_tributario_icms": linha["XQCSTICMS"],
            #     "codigo_tributario_ipi": linha["XQCSTIPI"],
            #     "codigo_tributario_pis": linha["XQCSTPIS"],
            #     "codigo_tributario_cofins": linha["XQCSTCOF"],
            #     "variacao_codigo_fiscal": linha.get("XQVARCFOP"),
            # }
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
