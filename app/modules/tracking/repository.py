from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.modules.xml_import.model import XMLImportItems, XMLImportModel
from app.shared.models.tracking import DocumentTrackingModel
from app.shared.repositories.repository import BaseRepository


class TrackingRepository(BaseRepository):
    def __init__(self, session: AsyncSession):
        super().__init__(session, DocumentTrackingModel)

    async def create_tracking(
        self, code: str, method_payment: bool
    ) -> DocumentTrackingModel:
        model = DocumentTrackingModel(
            tracking_code=code,
            status=FiscalDocumentStatus.RECEIVED,
            credit_card_payment=method_payment,
        )
        self.session.add(model)
        await self.session.flush()
        return model

    async def get_all(self) -> list[DocumentTrackingModel]:
        stmt = select(DocumentTrackingModel).options(
            selectinload(DocumentTrackingModel.xml_import)
            .selectinload(XMLImportModel.items)
            .selectinload(XMLImportItems.match_result),
            selectinload(DocumentTrackingModel.purchase_order),
            selectinload(DocumentTrackingModel.reception),
            selectinload(DocumentTrackingModel.billing),
        )
        result = await self.session.execute(stmt)
        return result.scalars().all()

    def _details_statement(self, id: int):
        return (
            select(DocumentTrackingModel)
            .where(DocumentTrackingModel.id == id)
            .options(
                selectinload(DocumentTrackingModel.xml_import)
                .selectinload(XMLImportModel.items)
                .selectinload(XMLImportItems.match_result),
                selectinload(DocumentTrackingModel.purchase_order),
                selectinload(DocumentTrackingModel.reception),
                selectinload(DocumentTrackingModel.billing),
            )
        )

    async def get_by_id(self, id: int) -> DocumentTrackingModel | None:
        stmt = self._details_statement(id)
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_id_for_update(self, id: int) -> DocumentTrackingModel | None:
        stmt = self._details_statement(id).with_for_update()
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_tracking_code(self, code: str) -> DocumentTrackingModel | None:
        stmt = (
            select(DocumentTrackingModel)
            .where(DocumentTrackingModel.tracking_code == code)
            .options(
                selectinload(DocumentTrackingModel.xml_import),
                selectinload(DocumentTrackingModel.xml_import)
                .selectinload(XMLImportModel.items)
                .selectinload(XMLImportItems.match_result),
            )
        )

        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def get_by_tracking_code_for_update(
        self, code: str
    ) -> DocumentTrackingModel | None:
        stmt = (
            select(DocumentTrackingModel)
            .where(DocumentTrackingModel.tracking_code == code)
            .options(
                selectinload(DocumentTrackingModel.purchase_order),
                selectinload(DocumentTrackingModel.xml_import),
            )
            .with_for_update()
        )
        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()
