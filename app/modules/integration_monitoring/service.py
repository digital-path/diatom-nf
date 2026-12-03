from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.integration_monitoring.model import X3IntegrationLogModel
from app.modules.integration_monitoring.repository import X3IntegrationRepository
from app.modules.integration_monitoring.schemas import (
    X3IntegrationDetailSchema,
    X3IntegrationSummarySchema,
)


def _summary(model: X3IntegrationLogModel) -> X3IntegrationSummarySchema:
    success = (
        model.http_status is not None
        and 200 <= model.http_status < 400
        and not model.exception
    )
    return X3IntegrationSummarySchema(
        id=model.id,
        tracking_id=model.tracking_id,
        outbox_event_id=model.outbox_event_id,
        order_number=model.order_number,
        occurred_at=model.occurred_at,
        method=model.method,
        operation=model.operation,
        http_status=model.http_status,
        duration_ms=model.duration_ms,
        success=success,
        correlation_id=model.correlation_id,
    )


def _detail(model: X3IntegrationLogModel) -> X3IntegrationDetailSchema:
    return X3IntegrationDetailSchema(
        **_summary(model).model_dump(),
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
        return {"data": [_summary(row) for row in rows], "total": total}

    async def get_detail(self, communication_id: str):
        """Retorna payloads completos de uma comunicação autorizada."""
        model = await self.repo.get(communication_id)
        return _detail(model) if model else None

    async def list_for_tracking(self, tracking_id: int):
        """Lista as comunicações relacionadas a uma nota."""
        rows = await self.repo.list_for_tracking(tracking_id)
        return [_summary(row) for row in rows]
