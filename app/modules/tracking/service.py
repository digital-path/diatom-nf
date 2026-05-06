from sqlalchemy.ext.asyncio import AsyncSession

from app.core.integrations.x3 import X3HttpClient
from app.modules.tracking.repository import TrackingRepository
from app.shared.models.tracking import DocumentTrackingModel
from app.shared.services.base import BaseService
from app.shared.services.document_counter_service import DocumentCounterService


def tracking_to_dict(tracking: DocumentTrackingModel):
    order = tracking.purchase_order.order if tracking.purchase_order else None
    return {
        "id": tracking.id,
        "numero": tracking.xml_import.numero_nfe,
        "status": tracking.xml_import.status.lower(),
        "serie": tracking.xml_import.serie_nfe,
        "chave": tracking.xml_import.chave_nfe,
        "pedido_erp": order,
        "pedido_encontrado": True if order else False,
        "fornecedor": tracking.xml_import.razao_social_emissor,
        "cnpj": tracking.xml_import.cnpj_emissor,
        "valor_total": tracking.xml_import.valor_total_nfe,
        "data_recebimento": tracking.xml_import.created_at,
    }


class TrackingService(BaseService):
    def __init__(self, session: AsyncSession, client: X3HttpClient | None = None):
        super().__init__(session, client)
        self.repo = TrackingRepository(session)

    async def create(self, method_payment: bool) -> DocumentTrackingModel:
        code = await DocumentCounterService(self.session).generate_quotation_code()
        return await self.repo.create_tracking(code, method_payment)

    async def xmls_list(self) -> list[DocumentTrackingModel | None]:
        models = await self.repo.get_all()
        if models:
            return [tracking_to_dict(tracking) for tracking in models]
        return []

    async def get_by_id(self, id: int) -> DocumentTrackingModel | None:
        return await self.repo.get_by_id(id)

    async def get_by_tracking_code(self, code: str) -> DocumentTrackingModel | None:
        return await self.repo.get_by_tracking_code(code)
