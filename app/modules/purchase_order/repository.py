from sqlalchemy import delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums.pedido import TipoAssociacao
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
        tipo_associacao: TipoAssociacao = TipoAssociacao.CONVENCIONAL,
    ) -> PurchaseOrderModel | None:

        stmt = insert(PurchaseOrderModel).values(
            tracking_id=tracking_id,
            order=purchase_order_data,
            operacao_fiscal=operacao_fiscal,
            was_created=was_created,
            tipo_associacao=tipo_associacao,
        )

        stmt = stmt.on_conflict_do_update(
            index_elements=[PurchaseOrderModel.tracking_id],
            set_={
                "order": purchase_order_data,
                "operacao_fiscal": operacao_fiscal,
                "was_created": was_created,
                "tipo_associacao": tipo_associacao,
            },
        )

        await self.session.execute(stmt)
        await self.session.flush()

    async def update_lines(
        self, xml_import_id: int, linhas_erp: list[ERPItemSchema]
    ) -> int:
        """
        Associa as linhas retornadas pelo X3 aos itens XML na ordem de criação.

        Args:
            xml_import_id: ID da nota.
            linhas_erp: Linhas retornadas após criar o pedido.

        Returns:
            int: Quantidade de registros de associação atualizados.

        Raises:
            ValueError: Quando a quantidade de linhas não coincide com os itens.

        Efeitos colaterais:
            Executa ``UPDATE`` em ``ItemMatchResult``.
        """
        item_ids = list(
            (
                await self.session.execute(
                    select(XMLImportItems.id)
                    .where(XMLImportItems.xml_import_id == xml_import_id)
                    .order_by(XMLImportItems.id)
                )
            )
            .scalars()
            .all()
        )
        if len(item_ids) != len(linhas_erp):
            raise ValueError(
                "Quantidade de linhas retornadas pelo X3 difere dos itens da nota"
            )

        total_atualizados = 0

        for item_id, linha in zip(
            item_ids,
            sorted(linhas_erp, key=lambda item: item.linha),
            strict=True,
        ):
            values = linha.model_dump()
            values["linha"] = (
                linha.linha if linha.linha < 1000 else int(linha.linha / 1000)
            )
            stmt = (
                update(ItemMatchResult)
                .where(ItemMatchResult.item_id == item_id)
                .values(**values)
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
