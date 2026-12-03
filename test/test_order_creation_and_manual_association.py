from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.core.enums.xml_import_status import TipoAcao, XMLStatus
from app.modules.xml_import import api as xml_api
from app.modules.xml_import.schemas.nfe_55_schema import ActionRequest
from app.modules.xml_import.schemas.response_schema import (
    ItemAssociationInputSchema,
    ItemAssociationsUpdateSchema,
)
from app.workers import jobs
from app.workers.schemas.match import MatchExtra


def make_tracking(status=FiscalDocumentStatus.ORDER_SELECTION_PENDING):
    xml_import = SimpleNamespace(
        id=5,
        status=XMLStatus.PENDENTE,
        cnpj_emissor="15207513000145",
        codigo_fornecedor="BR00001344",
        items=[
            SimpleNamespace(id=1),
            SimpleNamespace(id=2),
        ],
    )
    return SimpleNamespace(
        id=10,
        tracking_code="DOC001",
        status=status,
        automatic_order_match_blocked=False,
        purchase_order=None,
        reception=None,
        billing=None,
        message=None,
        xml_import=xml_import,
    )


def make_order_items():
    return [
        MatchExtra(
            nome="MATERIAIS SEGURANCA",
            quantidade=Decimal(6),
            valor_unitario=Decimal("459.49"),
            linha=1000,
            item_referencia="80001",
            codigo_fornecedor="BR00001344",
        ),
        MatchExtra(
            nome="MATERIAIS SEGURANCA",
            quantidade=Decimal(6),
            valor_unitario=Decimal("1984.84"),
            linha=2000,
            item_referencia="80001",
            codigo_fornecedor="BR00001344",
        ),
    ]


class FakeSession:
    def add(self, model):
        pass

    async def commit(self):
        pass


@pytest.mark.anyio
async def test_create_order_action_uses_existing_product_and_order_workers(
    monkeypatch,
):
    tracking = make_tracking(FiscalDocumentStatus.ORDER_NOT_FOUND)
    created_events = []

    class FakeTrackingService:
        def __init__(self, *args, **kwargs):
            pass

        async def get_by_id(self, xml_id, **kwargs):
            return tracking

        async def get_by_tracking_code(self, code, **kwargs):
            return tracking

    class FakeOutboxService:
        def __init__(self, *args, **kwargs):
            pass

        async def list_active_by_tracking(self, tracking_id, event_types):
            return []

        async def create(self, event):
            created_events.append(event)

    monkeypatch.setattr(xml_api, "TrackingService", FakeTrackingService)
    monkeypatch.setattr(xml_api, "OutBoxService", FakeOutboxService)

    response = await xml_api.execute_action(
        ActionRequest(
            action=TipoAcao.CREATE_ORDER,
            xmlId=10,
            numeroNotaFiscal="DOC001",
        ),
        session=FakeSession(),
        x3_client=None,
    )

    assert response["success"] is True
    assert tracking.status == FiscalDocumentStatus.PRODUCT_CREATE
    assert tracking.automatic_order_match_blocked is True
    assert len(created_events) == 1
    assert created_events[0].event_type == "create_product"


@pytest.mark.anyio
async def test_create_order_action_rejects_duplicate_creation(monkeypatch):
    tracking = make_tracking(FiscalDocumentStatus.ORDER_NOT_FOUND)

    class FakeTrackingService:
        def __init__(self, *args, **kwargs):
            pass

        async def get_by_id(self, xml_id, **kwargs):
            return tracking

    class FakeOutboxService:
        def __init__(self, *args, **kwargs):
            pass

        async def list_active_by_tracking(self, tracking_id, event_types):
            return [SimpleNamespace(event_type="create_product")]

    monkeypatch.setattr(xml_api, "TrackingService", FakeTrackingService)
    monkeypatch.setattr(xml_api, "OutBoxService", FakeOutboxService)

    with pytest.raises(HTTPException) as exc:
        await xml_api.execute_action(
            ActionRequest(
                action=TipoAcao.CREATE_ORDER,
                xmlId=10,
                numeroNotaFiscal="DOC001",
            ),
            session=FakeSession(),
            x3_client=None,
        )

    assert exc.value.status_code == 409
    assert "já está em andamento" in exc.value.detail


@pytest.mark.anyio
async def test_manual_associations_validate_and_persist_x3_line(monkeypatch):
    tracking = make_tracking()
    saved = []

    class FakeTrackingService:
        def __init__(self, *args, **kwargs):
            pass

        async def get_by_id(self, xml_id, **kwargs):
            return tracking

    class FakeMatchResultService:
        def __init__(self, session, client=None):
            pass

        async def save_manual_assignment(self, *, item_id, data, linha):
            saved.append((item_id, data.item_referencia, linha))
            return SimpleNamespace(
                item_id=item_id,
                linha=linha / 1000,
                item_referencia=data.item_referencia,
                quantidade=data.quantidade,
                valor_unitario=data.valor_unitario,
            )

    async def correct_summary(cnpj, order_number, client):
        return SimpleNamespace(
            codigo_fornecedor="BR00001344",
            operacao_fiscal="133",
        )

    async def order_items(order_number, client):
        return make_order_items()

    monkeypatch.setattr(xml_api, "TrackingService", FakeTrackingService)
    monkeypatch.setattr(xml_api, "MatchResultService", FakeMatchResultService)
    monkeypatch.setattr(xml_api, "get_order_summary_for_supplier", correct_summary)
    monkeypatch.setattr(xml_api, "get_order_by_order_number", order_items)

    response = await xml_api.save_item_associations(
        xml_id=10,
        numero_pedido="C00061603",
        payload=ItemAssociationsUpdateSchema(
            associations=[
                ItemAssociationInputSchema(xml_item_id=1, order_line=2000),
                ItemAssociationInputSchema(xml_item_id=2, order_line=1000),
            ]
        ),
        session=FakeSession(),
        x3_client=None,
    )

    assert response["success"] is True
    assert saved == [
        (1, "80001", 2000),
        (2, "80001", 1000),
    ]
    assert tracking.status == FiscalDocumentStatus.ORDER_SELECTION_PENDING


@pytest.mark.anyio
async def test_manual_associations_reject_duplicate_order_line(monkeypatch):
    tracking = make_tracking()

    class FakeTrackingService:
        def __init__(self, *args, **kwargs):
            pass

        async def get_by_id(self, xml_id, **kwargs):
            return tracking

    async def correct_summary(cnpj, order_number, client):
        return SimpleNamespace(
            codigo_fornecedor="BR00001344",
            operacao_fiscal="133",
        )

    async def order_items(order_number, client):
        return make_order_items()

    monkeypatch.setattr(xml_api, "TrackingService", FakeTrackingService)
    monkeypatch.setattr(xml_api, "get_order_summary_for_supplier", correct_summary)
    monkeypatch.setattr(xml_api, "get_order_by_order_number", order_items)

    with pytest.raises(HTTPException) as exc:
        await xml_api.save_item_associations(
            xml_id=10,
            numero_pedido="C00061603",
            payload=ItemAssociationsUpdateSchema(
                associations=[
                    ItemAssociationInputSchema(xml_item_id=1, order_line=1000),
                    ItemAssociationInputSchema(xml_item_id=2, order_line=1000),
                ]
            ),
            session=FakeSession(),
            x3_client=None,
        )

    assert exc.value.status_code == 422
    assert "mais de uma vez" in exc.value.detail


@pytest.mark.anyio
async def test_update_all_items_enqueues_single_update_order_event(monkeypatch):
    tracking = make_tracking()
    created_events = []
    saved_orders = []

    class FakeTrackingService:
        def __init__(self, *args, **kwargs):
            pass

        async def get_by_id(self, xml_id, **kwargs):
            return tracking

    class FakeOutboxService:
        def __init__(self, *args, **kwargs):
            pass

        async def list_active_by_tracking(self, tracking_id, event_types):
            return []

        async def create(self, event):
            created_events.append(event)

    class FakePurchaseOrderService:
        def __init__(self, session, client):
            pass

        async def save_purchase_order(self, **kwargs):
            saved_orders.append(kwargs)

    async def correct_summary(cnpj, order_number, client):
        return SimpleNamespace(
            codigo_fornecedor="BR00001344",
            operacao_fiscal="133",
        )

    async def order_items(order_number, client):
        return make_order_items()

    monkeypatch.setattr(xml_api, "TrackingService", FakeTrackingService)
    monkeypatch.setattr(xml_api, "OutBoxService", FakeOutboxService)
    monkeypatch.setattr(
        "app.modules.purchase_order.service.PurchaseOrderService",
        FakePurchaseOrderService,
    )
    monkeypatch.setattr(xml_api, "get_order_summary_for_supplier", correct_summary)
    monkeypatch.setattr(xml_api, "get_order_by_order_number", order_items)

    response = await xml_api.execute_action(
        ActionRequest(
            action=TipoAcao.UPDATE_ALL_ITEMS,
            xmlId=10,
            numeroNotaFiscal="DOC001",
            numeroPedido="C00061603",
        ),
        session=FakeSession(),
        x3_client=None,
    )

    assert response["success"] is True
    assert saved_orders[0]["purchase_order_data"] == "C00061603"
    assert len(created_events) == 1
    assert created_events[0].event_type == "update_order"
    assert tracking.status == FiscalDocumentStatus.ORDER_READY


def test_frontend_contains_all_three_selection_flows():
    from pathlib import Path

    javascript = Path("app/static/js/validacao.js").read_text()
    assert "Criar novo pedido com os itens do XML" in javascript
    assert "Salvar associações" in javascript
    assert "Atualizar todos os itens do pedido com os dados do XML" in javascript
    assert "item-associations" in javascript


@pytest.mark.anyio
async def test_create_product_worker_only_advances_after_all_products_are_ready(
    monkeypatch,
):
    created_events = []
    xml_model = SimpleNamespace(
        id=5,
        items=[SimpleNamespace(id=1), SimpleNamespace(id=2)],
        same_uf=True,
    )
    tracking = SimpleNamespace(
        id=10,
        tracking_code="DOC001",
        status=FiscalDocumentStatus.PRODUCT_CREATE,
    )

    class FakeResult:
        pass

    class FakeXMLImportService:
        def __init__(self, *args, **kwargs):
            pass

        async def find_by_tracking_id(self, tracking_id):
            return xml_model

    class FakePurchaseOrderService:
        def __init__(self, *args, **kwargs):
            pass

    class FakeMatchResultService:
        def __init__(self, *args, **kwargs):
            pass

    async def process(item, *args, **kwargs):
        return FakeResult()

    class FakeSession:
        def add(self, model):
            pass

        def add_all(self, models):
            pass

        async def commit(self):
            pass

    class FakeOutboxService:
        async def create(self, event):
            created_events.append(event)

    monkeypatch.setattr(jobs, "XMLImportService", FakeXMLImportService)
    monkeypatch.setattr(jobs, "PurchaseOrderService", FakePurchaseOrderService)
    monkeypatch.setattr(jobs, "MatchResultService", FakeMatchResultService)
    monkeypatch.setattr(jobs, "ItemMatchResult", FakeResult)
    monkeypatch.setattr(jobs, "process_item", process)

    event = SimpleNamespace(
        event=SimpleNamespace(id=99, tracking_id=10),
        session=FakeSession(),
        x3_client=None,
        tracking_model=tracking,
        outbox_service=FakeOutboxService(),
    )
    await jobs.create_product.__wrapped__(event)

    assert len(created_events) == 1
    assert created_events[0].event_type == "order_created"

    async def failing_process(item, *args, **kwargs):
        if item.id == 2:
            raise RuntimeError("falha no produto")
        return FakeResult()

    created_events.clear()
    monkeypatch.setattr(jobs, "process_item", failing_process)
    with pytest.raises(RuntimeError, match="todos os produtos"):
        await jobs.create_product.__wrapped__(event)
    assert created_events == []


@pytest.mark.anyio
async def test_order_created_updates_local_lines_and_enqueues_reception(monkeypatch):
    created_events = []
    updated_lines = []
    saved_orders = []
    xml_model = SimpleNamespace(
        id=5,
        items=[SimpleNamespace(id=1)],
        same_uf=True,
        codigo_fornecedor="BR00001344",
        estabelecimento="DM001",
        status=XMLStatus.PENDENTE,
    )
    tracking = SimpleNamespace(
        id=10,
        tracking_code="DOC001",
        status=FiscalDocumentStatus.PRODUCT_CREATE,
        purchase_order=None,
    )
    erp_line = SimpleNamespace(item_referencia="80001")

    class FakeXMLImportService:
        def __init__(self, *args, **kwargs):
            pass

        async def find_by_tracking_id(self, tracking_id):
            return xml_model

    class FakePurchaseOrderService:
        def __init__(self, *args, **kwargs):
            pass

        async def create_order(self, *args, **kwargs):
            return "PO100", [erp_line]

        async def save_purchase_order(self, **kwargs):
            saved_orders.append(kwargs)

        async def update_lines(self, *, xml_import_id, lines):
            updated_lines.append((xml_import_id, lines))

    class FakeSession:
        def add(self, model):
            pass

        async def commit(self):
            pass

    class FakeOutboxService:
        async def create(self, event):
            created_events.append(event)

    monkeypatch.setattr(jobs, "XMLImportService", FakeXMLImportService)
    monkeypatch.setattr(jobs, "PurchaseOrderService", FakePurchaseOrderService)

    event = SimpleNamespace(
        event=SimpleNamespace(id=99, tracking_id=10),
        session=FakeSession(),
        x3_client=None,
        tracking_model=tracking,
        outbox_service=FakeOutboxService(),
    )
    await jobs.order_created.__wrapped__(event)

    assert saved_orders[0]["purchase_order_data"] == "PO100"
    assert saved_orders[0]["was_created"] is True
    assert updated_lines == [(5, [erp_line])]
    assert created_events[0].event_type == "receipt_created"
    assert tracking.status == FiscalDocumentStatus.ORDER_CREATED


@pytest.mark.anyio
async def test_order_created_retry_recovers_missing_reception_event(monkeypatch):
    created_events = []
    xml_model = SimpleNamespace(id=5)
    tracking = SimpleNamespace(
        id=10,
        tracking_code="DOC001",
        status=FiscalDocumentStatus.PRODUCT_CREATE,
        purchase_order=SimpleNamespace(order="PO100", was_created=True),
    )

    class FakeXMLImportService:
        def __init__(self, *args, **kwargs):
            pass

        async def find_by_tracking_id(self, tracking_id):
            return xml_model

    class FakeSession:
        def add(self, model):
            pass

        async def commit(self):
            pass

    class FakeOutboxService:
        async def list_active_by_tracking(self, tracking_id, event_types):
            return []

        async def create(self, event):
            created_events.append(event)

    monkeypatch.setattr(jobs, "XMLImportService", FakeXMLImportService)
    event = SimpleNamespace(
        event=SimpleNamespace(id=99, tracking_id=10),
        session=FakeSession(),
        x3_client=None,
        tracking_model=tracking,
        outbox_service=FakeOutboxService(),
    )

    await jobs.order_created.__wrapped__(event)

    assert len(created_events) == 1
    assert created_events[0].event_type == "receipt_created"
    assert tracking.status == FiscalDocumentStatus.ORDER_CREATED


@pytest.mark.anyio
async def test_saved_manual_associations_are_reused_when_confirming_order(
    monkeypatch,
):
    item_one = SimpleNamespace(id=1)
    item_two = SimpleNamespace(id=2)
    xml_model = SimpleNamespace(
        id=5,
        codigo_fornecedor="BR00001344",
        items=[item_one, item_two],
    )
    tracking = SimpleNamespace(
        id=10,
        status=FiscalDocumentStatus.ORDER_READY,
    )
    captured = []

    class FakeXMLImportService:
        def __init__(self, *args, **kwargs):
            pass

        async def find_outbox_by_id(self, id):
            return xml_model

    class FakeMatchResultService:
        def __init__(self, session, client=None):
            pass

        async def list_by_xml_import(self, xml_import_id):
            return [
                SimpleNamespace(linha=2, item=item_two),
                SimpleNamespace(linha=1, item=item_one),
            ]

    async def order_items(order_number, client):
        return make_order_items()

    async def build_matcher(*args, **kwargs):
        return SimpleNamespace()

    async def capture_validation(**kwargs):
        captured.append(kwargs)

    monkeypatch.setattr(jobs, "XMLImportService", FakeXMLImportService)
    monkeypatch.setattr(jobs, "MatchResultService", FakeMatchResultService)
    monkeypatch.setattr(jobs, "get_order_by_order_number", order_items)
    monkeypatch.setattr(jobs, "_build_matcher", build_matcher)
    monkeypatch.setattr(jobs, "_validate_purchase_order", capture_validation)

    event = SimpleNamespace(
        event=SimpleNamespace(
            id=99,
            aggregate_id=5,
            payload={
                "purchase_order": "C00061603",
                "operacao_fiscal": "133",
            },
        ),
        session=SimpleNamespace(add=lambda model: None),
        x3_client=None,
        tracking_model=tracking,
    )

    await jobs.validate_selected_purchase_order.__wrapped__(event)

    assert captured[0]["manual_assignments"] == {
        0: item_one,
        1: item_two,
    }
