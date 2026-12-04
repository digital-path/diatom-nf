from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.integration_monitoring.content import (
    analyze_communication_result,
    detect_content_format,
)
from app.modules.integration_monitoring.model import X3IntegrationLogModel
from app.modules.integration_monitoring.repository import X3IntegrationRepository
from app.modules.integration_monitoring.schemas import (
    X3IntegrationDetailSchema,
    X3IntegrationSummarySchema,
)

OPERATION_LABELS = {
    "YITM": "Criando artigo no ERP",
    "YITF": "Associando artigo ao estabelecimento",
    "YPOH": "Criando pedido de compra",
    "YPTH": "Criando recepção",
    "YPIH": "Criando faturamento",
    "YVALIDFAT": "Validando faturamento no Sage IVA",
    "YBPS": "Cadastrando fornecedor",
    "YEXCENCPOH": "Removendo linha do pedido",
    "YVSPYT1": "Consultando fornecedor",
    "YVSPYT2": "Consultando pedidos do fornecedor",
    "YVSPYT3": "Consultando recepção por pedido",
    "YVSPYT4": "Consultando recepção pela chave da NF-e",
    "YVSPYT5": "Consultando itens do pedido",
    "YVSPYT7": "Consultando faturamento",
    "YVSPYT8": "Localizando estabelecimento",
}

EVENT_STAGES = {
    "find_purchase_order": "Pesquisa do pedido",
    "validate_selected_purchase_order": "Validação do pedido",
    "create_product": "Preparação dos artigos",
    "ensure_product_establishment": "Associação ao estabelecimento",
    "order_created": "Criação do pedido",
    "update_order": "Atualização do pedido",
    "receipt_created": "Recepção",
    "billing_created": "Finalização da nota fiscal",
}


def _operation_context(
    operation: str | None,
    event_type: str | None,
) -> tuple[str | None, str | None]:
    if operation == "YPOH" and event_type == "update_order":
        return "Atualizando a composição do pedido", EVENT_STAGES.get(event_type)
    if operation == "YVALIDFAT":
        return "Validando faturamento no Sage IVA", "Finalização da nota fiscal"
    return OPERATION_LABELS.get(operation or ""), EVENT_STAGES.get(event_type or "")


def _summary(
    model: X3IntegrationLogModel,
    event=None,
) -> X3IntegrationSummarySchema:
    event_type = event.event_type if event else None
    request_format = getattr(model, "request_format", None) or detect_content_format(
        model.request_payload,
        None,
    )
    response_format = getattr(model, "response_format", None) or detect_content_format(
        model.response_payload,
        model.content_type,
    )
    if getattr(model, "functional_success", None) is None:
        http_success, functional_success = analyze_communication_result(
            http_status=model.http_status,
            response_payload=model.response_payload,
            content_type=model.content_type,
            exception=model.exception,
        )
    else:
        http_success = bool(getattr(model, "http_success", False))
        functional_success = bool(model.functional_success)
    operation_label, stage = _operation_context(model.operation, event_type)
    return X3IntegrationSummarySchema(
        id=model.id,
        tracking_id=model.tracking_id,
        outbox_event_id=model.outbox_event_id,
        order_number=model.order_number,
        occurred_at=model.occurred_at,
        method=model.method,
        operation=model.operation,
        operation_code=model.operation,
        operation_label=operation_label,
        stage=stage,
        origin_event=event_type,
        http_status=model.http_status,
        duration_ms=model.duration_ms,
        success=functional_success,
        http_success=http_success,
        functional_success=functional_success,
        request_format=request_format,
        response_format=response_format,
        correlation_id=model.correlation_id,
    )


def _detail(model: X3IntegrationLogModel, event=None) -> X3IntegrationDetailSchema:
    return X3IntegrationDetailSchema(
        **_summary(model, event).model_dump(),
        url=model.url,
        content_type=model.content_type,
        request_payload=model.request_payload,
        response_payload=model.response_payload,
        exception=model.exception,
    )


class X3IntegrationService:
    """Consulta o histórico persistido de chamadas ao Sage X3."""

    def __init__(self, session: AsyncSession):
        """Inicializa o serviço de consulta com o repositório persistente."""
        self.repo = X3IntegrationRepository(session)

    async def list(
        self,
        *,
        tracking_id: int | None = None,
        invoice_number: str | None = None,
        order_number: str | None = None,
        operation: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        only_errors: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> dict:
        """Lista metadados das tentativas aplicando filtros e paginação."""
        rows, total = await self.repo.list(
            tracking_id=tracking_id,
            invoice_number=invoice_number,
            order_number=order_number,
            operation=operation,
            date_from=date_from,
            date_to=date_to,
            only_errors=only_errors,
            limit=limit,
            offset=offset,
        )
        events = await self.repo.get_events_by_ids(
            {
                row.outbox_event_id
                for row in rows
                if row.outbox_event_id is not None
            }
        )
        page_size = max(1, limit)
        return {
            "data": [
                _summary(row, events.get(row.outbox_event_id)) for row in rows
            ],
            "total": total,
            "limit": limit,
            "offset": offset,
            "page": offset // page_size + 1,
            "page_size": page_size,
            "total_pages": max(1, (total + page_size - 1) // page_size),
        }

    async def get_detail(self, communication_id: str):
        """Retorna payloads completos de uma comunicação autorizada."""
        model = await self.repo.get(communication_id)
        if not model:
            return None
        events = await self.repo.get_events_by_ids(
            {model.outbox_event_id}
            if model.outbox_event_id is not None
            else set()
        )
        return _detail(model, events.get(model.outbox_event_id))

    async def list_for_tracking(self, tracking_id: int):
        """Lista as comunicações relacionadas a uma nota."""
        rows = await self.repo.list_for_tracking(tracking_id)
        events = await self.repo.get_events_by_ids(
            {
                row.outbox_event_id
                for row in rows
                if row.outbox_event_id is not None
            }
        )
        return [
            _summary(row, events.get(row.outbox_event_id)) for row in rows
        ]
