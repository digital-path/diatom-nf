from __future__ import annotations

import re
import time
import uuid
from contextvars import ContextVar, Token
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx

from app.core.logging import logger
from app.db.session import SessionProd
from app.modules.integration_monitoring.model import X3IntegrationLogModel
from app.modules.integration_monitoring.content import (
    analyze_communication_result,
    detect_content_format,
)


@dataclass(frozen=True)
class X3DiagnosticContext:
    tracking_id: int | None = None
    outbox_event_id: int | None = None
    order_number: str | None = None
    operation: str | None = None
    correlation_id: str = ""


_EMPTY_CONTEXT = X3DiagnosticContext()
_x3_context: ContextVar[X3DiagnosticContext] = ContextVar(
    "x3_diagnostic_context",
    default=_EMPTY_CONTEXT,
)
_SOAP_OPERATION = re.compile(
    r"<publicName[^>]*>\s*([^<]+)\s*</publicName>",
    re.IGNORECASE,
)


def start_x3_context(
    *,
    tracking_id: int | None = None,
    outbox_event_id: int | None = None,
    order_number: str | None = None,
    operation: str | None = None,
) -> Token:
    """Ativa contexto de correlação para chamadas X3 da tarefa atual."""
    correlation_id = str(uuid.uuid4())
    return _x3_context.set(
        X3DiagnosticContext(
            tracking_id=tracking_id,
            outbox_event_id=outbox_event_id,
            order_number=order_number,
            operation=operation,
            correlation_id=correlation_id,
        )
    )


def reset_x3_context(token: Token) -> None:
    """Restaura o contexto anterior."""
    _x3_context.reset(token)


def update_x3_context(**values: Any) -> None:
    """Atualiza campos conhecidos apenas depois de carregar pedido/nota."""
    current = _x3_context.get()
    _x3_context.set(replace(current, **values))


def current_x3_context() -> X3DiagnosticContext:
    """Retorna o contexto atual, criando correlação se necessário."""
    current = _x3_context.get()
    if not current.correlation_id:
        current = replace(current, correlation_id=str(uuid.uuid4()))
        _x3_context.set(current)
    return current


def infer_operation(method: str, url: str, payload: str | None) -> str:
    """Identifica a operação pelo publicName SOAP ou representação da URL."""
    if payload:
        match = _SOAP_OPERATION.search(payload)
        if match:
            return match.group(1).strip()

    parsed = urlparse(url)
    representation = parse_qs(parsed.query).get("representation", [None])[0]
    if representation:
        return representation.replace(".$query", "")
    return f"{method.upper()} {parsed.path.rsplit('/', 1)[-1]}"


def _request_payload(method: str, url: str, payload: str | None) -> str:
    if payload is not None:
        return payload
    return url


async def _persist_log(model: X3IntegrationLogModel) -> None:
    try:
        async with SessionProd() as session:
            session.add(model)
            await session.commit()
    except Exception:
        # Diagnóstico nunca deve interromper a operação fiscal.
        logger.exception("Falha ao persistir histórico de integração X3")


async def record_x3_communication(
    *,
    method: str,
    url: str,
    payload: str | None,
    started_at: float,
    response: httpx.Response | None = None,
    error: Exception | None = None,
    operation: str | None = None,
) -> None:
    """
    Persiste uma tentativa individual de comunicação com o X3.

    Args:
        method: Método HTTP.
        url: URL completa chamada.
        payload: Corpo enviado ou URL no caso de GET.
        started_at: Instante monotônico inicial.
        response: Resposta HTTP, quando existente.
        error: Exceção capturada, incluindo timeouts.
        operation: Nome explícito da operação.

    Efeitos colaterais:
        Abre uma sessão de banco independente. Falhas de gravação são apenas
        registradas em log e não alteram o processamento fiscal.
    """
    context = current_x3_context()
    response_text = response.text if response is not None else None
    content_type = (
        response.headers.get("content-type") if response is not None else None
    )
    exception_text = (
        f"{error.__class__.__name__}: {error}" if error is not None else None
    )
    http_success, functional_success = analyze_communication_result(
        http_status=response.status_code if response is not None else None,
        response_payload=response_text,
        content_type=content_type,
        exception=exception_text,
    )
    model = X3IntegrationLogModel(
        id=str(uuid.uuid4()),
        tracking_id=context.tracking_id,
        outbox_event_id=context.outbox_event_id,
        order_number=context.order_number,
        occurred_at=datetime.now(timezone.utc),
        method=method.upper(),
        url=url,
        operation=operation or infer_operation(method, url, payload),
        content_type=content_type,
        request_payload=_request_payload(method, url, payload),
        response_payload=response_text,
        request_format=detect_content_format(payload, None),
        response_format=detect_content_format(response_text, content_type),
        http_success=http_success,
        functional_success=functional_success,
        http_status=response.status_code if response is not None else None,
        duration_ms=max(0, int((time.monotonic() - started_at) * 1000)),
        exception=exception_text,
        correlation_id=context.correlation_id,
    )
    await _persist_log(model)
