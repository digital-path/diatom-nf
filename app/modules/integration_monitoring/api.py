from __future__ import annotations

from datetime import datetime

from fastapi import APIRouter, Depends, Header, HTTPException, Query
from fastapi.responses import PlainTextResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.modules.integration_monitoring.content import detect_content_format
from app.modules.integration_monitoring.schemas import X3IntegrationListSchema
from app.modules.integration_monitoring.service import X3IntegrationService
from app.shared.deps.db import get_session

router = APIRouter(prefix="/api/v1/x3-integrations", tags=["Monitoramento X3"])


def require_x3_monitor_access(
    x_monitor_token: str | None = Header(default=None, alias="X-Monitor-Token"),
) -> None:
    """
    Exige token administrativo para acesso aos payloads brutos.

    Args:
        x_monitor_token: Token enviado pelo cliente administrativo.

    Raises:
        HTTPException: Quando o token não está configurado ou não corresponde.
    """
    if not settings.x3_monitor_access_token:
        raise HTTPException(
            status_code=503,
            detail="O acesso ao histórico detalhado não está configurado",
        )
    if x_monitor_token != settings.x3_monitor_access_token:
        raise HTTPException(status_code=403, detail="Acesso não autorizado")


@router.get("", response_model=X3IntegrationListSchema)
async def list_integrations(
    tracking_id: int | None = None,
    invoice_number: str | None = None,
    order_number: str | None = None,
    operation: str | None = None,
    date_from: datetime | None = None,
    date_to: datetime | None = None,
    only_errors: bool = False,
    limit: int = Query(100, ge=1, le=500),
    offset: int = Query(0, ge=0),
    session: AsyncSession = Depends(get_session),
    _admin: None = Depends(require_x3_monitor_access),
):
    """Lista metadados das tentativas de comunicação com o X3."""
    return await X3IntegrationService(session).list(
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


@router.get("/tracking/{tracking_id}")
async def list_tracking_integrations(
    tracking_id: int,
    session: AsyncSession = Depends(get_session),
    _admin: None = Depends(require_x3_monitor_access),
):
    """Lista chamadas relacionadas a uma nota."""
    return await X3IntegrationService(session).list_for_tracking(tracking_id)


@router.get("/{communication_id}")
async def integration_detail(
    communication_id: str,
    session: AsyncSession = Depends(get_session),
    _: None = Depends(require_x3_monitor_access),
):
    """Retorna payloads completos de uma tentativa autorizada."""
    detail = await X3IntegrationService(session).get_detail(communication_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Comunicação não encontrada")
    return detail


@router.get("/{communication_id}/download")
async def download_integration(
    communication_id: str,
    kind: str = Query("both", pattern="^(request|response|both)$"),
    session: AsyncSession = Depends(get_session),
    _: None = Depends(require_x3_monitor_access),
):
    """Disponibiliza o conteúdo original no formato real da comunicação."""
    detail = await X3IntegrationService(session).get_detail(communication_id)
    if not detail:
        raise HTTPException(status_code=404, detail="Comunicação não encontrada")
    if kind == "request":
        content = detail.request_payload or ""
        content_format = detail.request_format
    elif kind == "response":
        content = detail.response_payload or detail.exception or ""
        content_format = detail.response_format
    else:
        content = (
            "=== REQUISIÇÃO ===\n"
            f"{detail.request_payload or ''}\n\n"
            "=== RESPOSTA ===\n"
            f"{detail.response_payload or ''}\n\n"
            "=== ERRO ===\n"
            f"{detail.exception or ''}\n"
        )
        content_format = (
            detail.request_format
            if detail.request_format == detail.response_format
            else "text"
        )
    if content_format not in {"xml", "json", "text"}:
        content_format = detect_content_format(content)
    media_type, extension = {
        "xml": ("application/xml", "xml"),
        "json": ("application/json", "json"),
        "text": ("text/plain", "txt"),
    }[content_format]
    return PlainTextResponse(
        content=content,
        media_type=media_type,
        headers={
            "Content-Disposition": (
                f'attachment; filename="x3-{communication_id}.{extension}"'
            )
        },
    )
