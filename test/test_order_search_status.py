from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.core.enums.pedido import OrderSearchStatus
from app.core.enums.xml_import_status import XMLStatus
from app.modules.tracking.service import (
    _processing_state,
    can_unlink_purchase_order,
    resolve_order_search_status,
    tracking_to_dict,
)
from app.modules.outbox.model import OutboxStatus
from app.modules.xml_import.rules import map_validacao_response
from app.workers import jobs

ROOT = Path(__file__).resolve().parents[1]


def make_tracking(
    status,
    *,
    order=None,
    reception=None,
    billing=None,
    blocked=False,
):
    xml_import = SimpleNamespace(
        numero_nfe="56559",
        serie_nfe="1",
        chave_nfe="1" * 44,
        razao_social_emissor="FORNECEDOR",
        cnpj_emissor="15207513000145",
        valor_total_nfe=Decimal("499.24"),
        created_at=datetime(2026, 12, 3, tzinfo=timezone.utc),
        status=XMLStatus.PENDENTE,
        items=[],
    )
    return SimpleNamespace(
        id=1,
        tracking_code="DOC001",
        status=status,
        automatic_order_match_blocked=blocked,
        purchase_order=SimpleNamespace(order=order, was_created=False)
        if order
        else None,
        reception=reception,
        billing=billing,
        xml_import=xml_import,
    )


@pytest.mark.parametrize(
    ("status", "order", "expected"),
    [
        (FiscalDocumentStatus.RECEIVED, None, OrderSearchStatus.AGUARDANDO_PESQUISA),
        (
            FiscalDocumentStatus.ORDER_SEARCHING,
            None,
            OrderSearchStatus.PESQUISANDO,
        ),
        (
            FiscalDocumentStatus.ORDER_NOT_FOUND,
            None,
            OrderSearchStatus.NAO_ENCONTRADO,
        ),
        (
            FiscalDocumentStatus.ORDER_SELECTION_PENDING,
            None,
            OrderSearchStatus.SELECAO_MANUAL,
        ),
        (
            FiscalDocumentStatus.ORDER_FOUND,
            "C00061596",
            OrderSearchStatus.ENCONTRADO,
        ),
    ],
)
def test_order_search_status_differs_from_empty_order_number(
    status, order, expected
):
    tracking = make_tracking(status, order=order)

    assert resolve_order_search_status(tracking) == expected


def test_tracking_list_exposes_backend_order_status_and_label():
    waiting = tracking_to_dict(make_tracking(FiscalDocumentStatus.RECEIVED))
    found = tracking_to_dict(
        make_tracking(
            FiscalDocumentStatus.ORDER_FOUND,
            order="C00061596",
        )
    )

    assert waiting["pedido_erp"] is None
    assert waiting["pedido_status"] == "aguardando_pesquisa"
    assert waiting["pedido_status_label"] == "Aguardando pesquisa"
    assert found["pedido_erp"] == "C00061596"
    assert found["pedido_status"] == "encontrado"
    assert found["pedido_status_label"] == "Pedido encontrado"


def test_unlink_is_available_only_before_reception_and_billing():
    allowed = make_tracking(
        FiscalDocumentStatus.ORDER_FOUND,
        order="C00061596",
    )
    reception_started = make_tracking(
        FiscalDocumentStatus.RECEPTION_PENDING,
        order="C00061596",
        reception=SimpleNamespace(reception_code="REC001"),
    )

    assert can_unlink_purchase_order(allowed) is True
    assert can_unlink_purchase_order(reception_started) is False


def test_validation_response_exposes_backend_unlink_permission():
    response = map_validacao_response(
        make_tracking(
            FiscalDocumentStatus.ORDER_FOUND,
            order="C00061596",
        )
    )

    assert response.can_unlink_order is True


def test_validation_response_marks_async_order_operation_in_progress():
    response = map_validacao_response(
        make_tracking(
            FiscalDocumentStatus.ORDER_READY,
            order="C00061596",
        )
    )

    assert response.operation_in_progress is True


@pytest.mark.parametrize(
    ("event_status", "expected_active", "expected_text"),
    [
        (OutboxStatus.PENDING, True, "Aguardando processamento"),
        (OutboxStatus.PROCESSING, True, "Enviando"),
        (OutboxStatus.FAILED, True, "tentará novamente"),
        (OutboxStatus.ABANDONED, False, "interrompido"),
    ],
)
def test_outbox_state_drives_real_processing_indicator(
    event_status, expected_active, expected_text
):
    tracking = make_tracking(
        FiscalDocumentStatus.ORDER_CREATED,
        order="C00061603",
    )
    event = SimpleNamespace(
        event_type="receipt_created",
        status=event_status,
        error_message="Falha definitiva no X3",
    )

    stage, description, active = _processing_state(tracking, event)

    assert active is expected_active
    assert expected_text in stage or expected_text in description


def test_completed_note_is_not_active():
    tracking = make_tracking(
        FiscalDocumentStatus.PROCESS_COMPLETED,
        order="C00061603",
    )
    event = SimpleNamespace(
        event_type="billing_created",
        status=OutboxStatus.PROCESSED,
        error_message=None,
    )

    _, _, active = _processing_state(tracking, event)

    assert active is False


def test_order_status_is_used_in_desktop_and_mobile_rendering():
    javascript = (ROOT / "app/static/js/xmls.js").read_text()

    assert javascript.count("xml.pedidoStatusLabel") >= 2
    assert "pedido-status-${xml.pedidoStatus" in javascript
    assert javascript.count("xml.pedidoErp || xml.pedidoStatusLabel") == 2


@pytest.mark.anyio
async def test_find_purchase_order_marks_search_before_querying_x3(monkeypatch):
    observed_statuses = []
    xml_model = SimpleNamespace(
        id=5,
        cnpj_emissor="15207513000145",
        codigo_fornecedor="BR00001344",
        status=XMLStatus.PENDENTE,
        items=[],
    )
    tracking = make_tracking(FiscalDocumentStatus.RECEIVED)

    class FakeXMLImportService:
        def __init__(self, *args, **kwargs):
            pass

        async def find_outbox_by_id(self, id):
            return xml_model

        async def ensure_estabelecimento(self, xml):
            return None

        async def ensure_supplier(self, xml):
            return None

    class FakePurchaseOrderService:
        def __init__(self, *args, **kwargs):
            pass

    class FakeMatcher:
        async def match(self, xml, orders):
            return {
                "tipo": "nao_encontrado",
                "motivo": "SEM_CANDIDATOS_DO_FORNECEDOR",
            }

    async def build_matcher(*args, **kwargs):
        return FakeMatcher()

    async def supplier_orders(*args, **kwargs):
        observed_statuses.append(tracking.status)
        return []

    class FakeSession:
        def add(self, model):
            pass

        async def commit(self):
            pass

    class FakeOutboxService:
        async def create(self, event):
            pass

    monkeypatch.setattr(jobs, "XMLImportService", FakeXMLImportService)
    monkeypatch.setattr(jobs, "PurchaseOrderService", FakePurchaseOrderService)
    monkeypatch.setattr(jobs, "_build_matcher", build_matcher)
    monkeypatch.setattr(
        jobs,
        "get_order_by_cnpj_fornecedor",
        supplier_orders,
    )

    event = SimpleNamespace(
        event=SimpleNamespace(id=99, aggregate_id=5),
        session=FakeSession(),
        x3_client=None,
        tracking_model=tracking,
        outbox_service=FakeOutboxService(),
    )

    await jobs.find_purchase_order.__wrapped__(event)

    assert observed_statuses == [FiscalDocumentStatus.ORDER_SEARCHING]
    assert tracking.status == FiscalDocumentStatus.ORDER_NOT_FOUND
