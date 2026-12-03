from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums.pedido import OrderSearchStatus
from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.core.enums.xml_import_status import resolve_front_status
from app.core.integrations.x3 import X3HttpClient
from app.modules.tracking.repository import TrackingRepository
from app.shared.models.tracking import DocumentTrackingModel
from app.shared.services.base import BaseService
from app.shared.services.document_counter_service import DocumentCounterService

ORDER_SEARCH_STATUS_LABELS = {
    OrderSearchStatus.AGUARDANDO_PESQUISA: "Aguardando pesquisa",
    OrderSearchStatus.PESQUISANDO: "Pesquisando pedidos",
    OrderSearchStatus.NAO_ENCONTRADO: "Não encontrado",
    OrderSearchStatus.SELECAO_MANUAL: "Seleção manual necessária",
    OrderSearchStatus.ENCONTRADO: "Pedido encontrado",
}


def resolve_order_search_status(tracking: DocumentTrackingModel) -> OrderSearchStatus:
    if tracking.purchase_order and tracking.purchase_order.order:
        return OrderSearchStatus.ENCONTRADO
    if tracking.status == FiscalDocumentStatus.ORDER_SELECTION_PENDING:
        return OrderSearchStatus.SELECAO_MANUAL
    if tracking.status == FiscalDocumentStatus.ORDER_SEARCHING:
        return OrderSearchStatus.PESQUISANDO
    if tracking.status in {
        FiscalDocumentStatus.ORDER_NOT_FOUND,
        FiscalDocumentStatus.ORDER_CREATED,
        FiscalDocumentStatus.PRODUCT_CREATE,
    }:
        return OrderSearchStatus.NAO_ENCONTRADO
    return OrderSearchStatus.AGUARDANDO_PESQUISA


def can_unlink_purchase_order(tracking: DocumentTrackingModel) -> bool:
    return bool(
        tracking.purchase_order
        and tracking.status == FiscalDocumentStatus.ORDER_FOUND
        and not tracking.reception
        and not tracking.billing
    )


def tracking_to_dict(tracking: DocumentTrackingModel):
    order = tracking.purchase_order.order if tracking.purchase_order else None
    found = bool(order)
    order_status = resolve_order_search_status(tracking)
    status = resolve_front_status(tracking.status, tracking.xml_import.status)
    return {
        "id": tracking.id,
        "numero": tracking.xml_import.numero_nfe,
        "status": status,
        "serie": tracking.xml_import.serie_nfe,
        "chave": tracking.xml_import.chave_nfe,
        "pedido_erp": order,
        "pedido_encontrado": found,
        "pedido_status": order_status.value,
        "pedido_status_label": ORDER_SEARCH_STATUS_LABELS[order_status],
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

    async def get_by_id(
        self, id: int, *, for_update: bool = False
    ) -> DocumentTrackingModel | None:
        if for_update:
            return await self.repo.get_by_id_for_update(id)
        return await self.repo.get_by_id(id)

    async def get_by_tracking_code(
        self, code: str, *, for_update: bool = False
    ) -> DocumentTrackingModel | None:
        if for_update:
            return await self.repo.get_by_tracking_code_for_update(code)
        return await self.repo.get_by_tracking_code(code)
