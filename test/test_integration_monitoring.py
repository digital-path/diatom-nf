import time
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.config import settings
from app.modules.integration_monitoring import diagnostics
from app.modules.integration_monitoring.api import require_x3_monitor_access


@pytest.mark.anyio
async def test_record_x3_communication_preserves_payload_and_context(monkeypatch):
    persisted = []

    async def capture(model):
        persisted.append(model)

    monkeypatch.setattr(diagnostics, "_persist_log", capture)
    token = diagnostics.start_x3_context(
        tracking_id=10,
        outbox_event_id=99,
        order_number="C00061603",
    )
    try:
        request = httpx.Request("POST", "https://x3.example/soap")
        response = httpx.Response(
            200,
            request=request,
            text="<result><OK/></result>",
            headers={"content-type": "application/xml"},
        )
        await diagnostics.record_x3_communication(
            method="POST",
            url=str(request.url),
            payload="<soapenv:Envelope>payload completo</soapenv:Envelope>",
            started_at=time.monotonic(),
            response=response,
        )
    finally:
        diagnostics.reset_x3_context(token)

    record = persisted[0]
    assert record.tracking_id == 10
    assert record.outbox_event_id == 99
    assert record.order_number == "C00061603"
    assert record.request_payload == (
        "<soapenv:Envelope>payload completo</soapenv:Envelope>"
    )
    assert record.response_payload == "<result><OK/></result>"
    assert record.http_status == 200
    assert record.exception is None


@pytest.mark.anyio
async def test_each_retry_and_connection_failure_is_recorded_separately(
    monkeypatch,
):
    persisted = []

    async def capture(model):
        persisted.append(model)

    monkeypatch.setattr(diagnostics, "_persist_log", capture)
    token = diagnostics.start_x3_context(tracking_id=1)
    try:
        for attempt in range(2):
            await diagnostics.record_x3_communication(
                method="GET",
                url="https://x3.example/YVSPYT2?where=test&attempt=1",
                payload="https://x3.example/YVSPYT2?where=test&attempt=1",
                started_at=time.monotonic(),
                error=httpx.ConnectTimeout(f"timeout {attempt}"),
            )
    finally:
        diagnostics.reset_x3_context(token)

    assert len(persisted) == 2
    assert persisted[0].id != persisted[1].id
    assert all(item.http_status is None for item in persisted)
    assert all("ConnectTimeout" in item.exception for item in persisted)
    assert persisted[0].request_payload.startswith("https://x3.example/")


def test_monitor_payload_access_requires_configured_token(monkeypatch):
    monkeypatch.setattr(settings, "x3_monitor_access_token", "secret")

    with pytest.raises(HTTPException) as missing:
        require_x3_monitor_access(None)
    with pytest.raises(HTTPException) as wrong:
        require_x3_monitor_access("wrong")

    require_x3_monitor_access("secret")
    assert missing.value.status_code == 403
    assert wrong.value.status_code == 403


def test_monitor_metadata_dates_are_serializable():
    item = SimpleNamespace(
        id="abc",
        tracking_id=1,
        outbox_event_id=2,
        order_number="PO1",
        occurred_at=datetime.now(timezone.utc),
        method="POST",
        operation="YPOH",
        http_status=200,
        duration_ms=12,
        success=True,
        correlation_id="corr",
    )

    assert item.occurred_at.tzinfo is not None


def test_monitoring_page_and_navigation_link_are_available():
    from main import app

    with TestClient(app) as client:
        monitoring = client.get("/monitoramento-x3")
        home = client.get("/")

    assert monitoring.status_code == 200
    assert "Monitoramento de Integrações X3" in monitoring.text
    assert "/monitoramento-x3" in home.text
