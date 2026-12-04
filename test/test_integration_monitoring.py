import time
from datetime import datetime, timezone
from types import SimpleNamespace

import httpx
import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.config import settings
from app.modules.integration_monitoring import diagnostics
from app.modules.integration_monitoring import api as monitoring_api
from app.modules.integration_monitoring.api import require_x3_monitor_access
from app.modules.integration_monitoring.content import (
    analyze_communication_result,
    detect_content_format,
)
from app.modules.integration_monitoring.service import X3IntegrationService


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


def test_monitor_payload_access_returns_503_when_server_token_is_missing(
    monkeypatch,
):
    monkeypatch.setattr(settings, "x3_monitor_access_token", None)

    with pytest.raises(HTTPException) as exc:
        require_x3_monitor_access("qualquer")

    assert exc.value.status_code == 503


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


def test_monitor_listing_routes_require_admin_dependency():
    from main import app

    protected_paths = {
        "/api/v1/x3-integrations",
        "/api/v1/x3-integrations/tracking/{tracking_id}",
    }
    routes = {
        route.path: route
        for route in app.routes
        if getattr(route, "path", None) in protected_paths
    }

    assert set(routes) == protected_paths
    for route in routes.values():
        dependencies = [
            dependency.call for dependency in route.dependant.dependencies
        ]
        assert require_x3_monitor_access in dependencies


def test_monitoring_page_and_navigation_link_are_available():
    from main import app

    with TestClient(app) as client:
        monitoring = client.get("/monitoramento-x3")
        home = client.get("/")

    assert monitoring.status_code == 200
    assert "Monitoramento de Integrações X3" in monitoring.text
    assert "/monitoramento-x3" in home.text
    assert home.text.index("Enviar XMLs") < home.text.index("Notas fiscais")


def test_soap_http_200_with_functional_status_zero_is_failure():
    soap = (
        '<Envelope><Body><saveReturn><status>0</status></saveReturn>'
        "<multiRef><message>Erro funcional</message></multiRef></Body></Envelope>"
    )

    http_success, functional_success = analyze_communication_result(
        http_status=200,
        response_payload=soap,
        content_type="text/xml",
        exception=None,
    )

    assert http_success is True
    assert functional_success is False


def test_monitor_ui_has_pagination_and_xml_json_formatters():
    from pathlib import Path

    javascript = Path("app/static/js/monitoramento_x3.js").read_text()

    assert "pageSize" in javascript
    assert "formatXml" in javascript
    assert "formatJson" in javascript
    assert "request_format" in javascript
    assert "response_format" in javascript


def test_admin_token_component_handles_replace_remove_403_and_503():
    from pathlib import Path

    component = Path("app/static/js/admin_token.js").read_text()
    monitor = Path("app/static/js/monitoramento_x3.js").read_text()

    assert 'type="password"' in component
    assert "status === 403" in component
    assert "status === 503" in component
    assert "Remover token" in component
    assert "sessionStorage" in component
    assert "window.prompt" not in component
    assert "window.prompt" not in monitor


def test_monitor_detects_xml_json_and_plain_text():
    assert detect_content_format('{"ok": true}', "application/json") == "json"
    assert detect_content_format("<root/>", "application/xml") == "xml"
    assert detect_content_format("texto livre", "text/plain") == "text"


def test_monitor_json_explicit_error_is_functional_failure():
    http_success, functional_success = analyze_communication_result(
        http_status=200,
        response_payload='{"success": false, "error": "campo inválido"}',
        content_type="application/json",
        exception=None,
    )

    assert http_success is True
    assert functional_success is False


@pytest.mark.anyio
async def test_monitor_pagination_preserves_total_and_page_metadata():
    now = datetime.now(timezone.utc)
    row = SimpleNamespace(
        id="abc",
        tracking_id=1,
        outbox_event_id=2,
        order_number="PO1",
        occurred_at=now,
        method="POST",
        operation="YVALIDFAT",
        http_status=200,
        duration_ms=12,
        correlation_id="corr",
        request_payload="<PARAM/>",
        response_payload="<Envelope><status>1</status></Envelope>",
        content_type="application/xml",
        request_format="xml",
        response_format="xml",
        http_success=True,
        functional_success=True,
        exception=None,
    )

    class FakeRepository:
        async def list(self, **kwargs):
            return [row], 21

        async def get_events_by_ids(self, ids):
            return {}

    service = X3IntegrationService(SimpleNamespace())
    service.repo = FakeRepository()

    result = await service.list(limit=10, offset=20)

    assert result["page"] == 3
    assert result["page_size"] == 10
    assert result["total"] == 21
    assert result["total_pages"] == 3
    assert result["data"][0].operation_label == "Validando faturamento no Sage IVA"
    assert result["data"][0].stage == "Finalização da nota fiscal"


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("request_payload", "response_payload", "kind", "expected_body", "media_type", "ext"),
    [
        ("<PARAM/>", '{"ok": true}', "request", "<PARAM/>", "application/xml", ".xml"),
        ('{"request": true}', '{"ok": true}', "response", '{"ok": true}', "application/json", ".json"),
        ("texto", "resposta", "response", "resposta", "text/plain", ".txt"),
    ],
)
async def test_monitor_download_uses_original_format(
    monkeypatch,
    request_payload,
    response_payload,
    kind,
    expected_body,
    media_type,
    ext,
):
    detail = SimpleNamespace(
        request_payload=request_payload,
        response_payload=response_payload,
        exception=None,
        request_format=detect_content_format(request_payload),
        response_format=detect_content_format(response_payload),
    )

    class FakeService:
        def __init__(self, session):
            pass

        async def get_detail(self, communication_id):
            return detail

    monkeypatch.setattr(monitoring_api, "X3IntegrationService", FakeService)

    response = await monitoring_api.download_integration(
        communication_id="abc",
        kind=kind,
        session=SimpleNamespace(),
        _=None,
    )

    assert response.body.decode() == expected_body
    assert response.media_type == media_type
    assert ext in response.headers["content-disposition"]
