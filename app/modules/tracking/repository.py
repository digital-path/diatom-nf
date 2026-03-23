from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.shared.models.tracking import DocumentTrackingModel
from app.shared.repositories.repository import BaseRepository

from sqlalchemy.ext.asyncio import AsyncSession


class TrackingRepository(BaseRepository):
    def __init__(self, session: AsyncSession):
        super().__init__(session, DocumentTrackingModel)

    async def create_tracking(self, code: str) -> DocumentTrackingModel:
        model = DocumentTrackingModel(
            tracking_code=code, status=FiscalDocumentStatus.RECEIVED
        )
        self.session.add(model)
        await self.session.flush()
        return model

    async def get_all(self) -> list[DocumentTrackingModel]:
        stmt = select(DocumentTrackingModel).options(
            selectinload(DocumentTrackingModel.xml_import)
        )
        result = await self.session.execute(stmt)
        return result.scalars().all()
