from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.core.enums.pedido import TipoAssociacao, YitfStatus
from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.modules.outbox.model import OutboxStatus
from app.modules.tracking.service import build_available_actions, build_processing_flow
from app.modules.xml_import import api as xml_api
from app.modules.xml_import.schemas.response_schema import ReprocessFlowRequest
from app.workers import jobs
from app.workers.schemas.match import MatchExtra


def make_tracking(*, yitf_status=YitfStatus.DONE):
    item = SimpleNamespace(
        id=1,
        product_description="ARTIGO TESTE",
        match_result=SimpleNamespace(
            item_referencia="ART001",
            nome="ARTIGO TESTE",
            yitf_status=yitf_status,
            yitf_error=None,
        ),
    )
    return SimpleNamespace(
        id=10,
        tracking_code="DOC001",
        status=FiscalDocumentStatus.ORDER_FOUND,
        created_at=None,
        credit_card_payment=False,
        purchase_order=SimpleNamespace(
            tipo_associacao=TipoAssociacao.USO_CONSUMO,
            order="PO001",
        ),
        reception=None,
        billing=None,
        xml_import=SimpleNamespace(
            id=5,
            items=[item],
            codigo_fornecedor="FOR001",
            estabelecimento="DM001",
        ),
    )


def test_pending_yitf_blocks_receipt_and_offers_yitf_action():
    tracking = make_tracking(yitf_status=YitfStatus.PENDING)

    actions = build_available_actions(tracking, [])

    assert [action.event_type for action in actions] == [
        "ensure_product_establishment"
    ]
    flow = build_processing_flow(tracking, [])
    yitf_step = next(step for step in flow if step.key == "yitf")
    assert yitf_step.status == "current"


def test_conventional_flow_marks_yitf_not_applicable():
    tracking = make_tracking()
    tracking.purchase_order.tipo_associacao = TipoAssociacao.CONVENCIONAL

    flow = build_processing_flow(tracking, [])

    yitf_step = next(step for step in flow if step.key == "yitf")
    assert yitf_step.status == "not_applicable"


def test_manual_flow_routes_require_admin_dependency():
    from main import app
    from app.modules.integration_monitoring.api import require_x3_monitor_access

    protected_paths = {
        "/api/v1/xml/validacao/{xml_id}/reprocess",
        "/api/v1/xml/validacao/{xml_id}/advance",
        "/api/v1/xml/validacao/{xml_id}/data",
        "/api/v1/xml/validacao/{xml_id}/yitf/{item_id}",
    }
    routes = {
        route.path: route
        for route in app.routes
        if getattr(route, "path", None) in protected_paths
    }

    assert set(routes) == protected_paths
    for route in routes.values():
        assert require_x3_monitor_access in [
            dependency.call for dependency in route.dependant.dependencies
        ]


def test_manual_diagnostic_script_has_no_active_execution():
    from pathlib import Path

    script = Path("apagar.py").read_text()

    assert "\nasyncio.run(create_product(" not in script


@pytest.mark.anyio
async def test_reprocess_failed_event_creates_new_audited_group(monkeypatch):
    tracking = make_tracking(yitf_status=YitfStatus.ERROR)
    failed_event = SimpleNamespace(
        id=7,
        tracking_id=10,
        aggregate_type="xml_model",
        aggregate_id=5,
        event_type="ensure_product_establishment",
        status=OutboxStatus.ABANDONED,
        payload={"quotation_id": 10, "quotation_number": "DOC001"},
    )
    created = []

    async def get_tracking(**kwargs):
        return tracking

    class FakeEventRepository:
        def __init__(self, session):
            pass

        async def list_by_tracking_ids(self, ids):
            return [failed_event]

    class FakeOutboxService:
        def __init__(self, session, client):
            pass

        async def create(self, event):
            created.append(event)
            return SimpleNamespace(id=22)

    class FakeSession:
        def add(self, model):
            pass

        async def commit(self):
            pass

    monkeypatch.setattr(xml_api, "_get_tracking", get_tracking)
    monkeypatch.setattr(xml_api, "OutBoxEventRepository", FakeEventRepository)
    monkeypatch.setattr(xml_api, "OutBoxService", FakeOutboxService)

    response = await xml_api.reprocess_flow(
        xml_id=10,
        payload=ReprocessFlowRequest(
            requested_by="operador.teste",
            reason="Retry após ajuste",
            event_id=7,
        ),
        session=FakeSession(),
        x3_client=None,
        _admin=None,
    )

    assert response.event_id == 22
    assert created[0].event_type == "ensure_product_establishment"
    assert ":manual:" in created[0].group_key
    assert created[0].payload.previous_event_id == 7
    assert created[0].payload.requested_by == "operador.teste"
    assert created[0].payload.request_reason == "Retry após ajuste"


@pytest.mark.anyio
async def test_advance_rejects_unavailable_receipt_while_yitf_pending(monkeypatch):
    tracking = make_tracking(yitf_status=YitfStatus.PENDING)

    async def get_tracking(**kwargs):
        return tracking

    class FakeEventRepository:
        def __init__(self, session):
            pass

        async def list_by_tracking_ids(self, ids):
            return []

    class FakeSession:
        def add(self, model):
            pass

        async def commit(self):
            pass

    monkeypatch.setattr(xml_api, "_get_tracking", get_tracking)
    monkeypatch.setattr(xml_api, "OutBoxEventRepository", FakeEventRepository)

    with pytest.raises(HTTPException) as exc:
        await xml_api.advance_flow(
            xml_id=10,
            payload=SimpleNamespace(
                requested_by="operador.teste",
                event_type="receipt_created",
                reason=None,
            ),
            session=FakeSession(),
            x3_client=None,
            _admin=None,
        )

    assert exc.value.status_code == 409


@pytest.mark.anyio
async def test_advance_schedules_allowed_yitf_job(monkeypatch):
    tracking = make_tracking(yitf_status=YitfStatus.PENDING)
    created = []

    async def get_tracking(**kwargs):
        return tracking

    class FakeEventRepository:
        def __init__(self, session):
            pass

        async def list_by_tracking_ids(self, ids):
            return []

    class FakeOutboxService:
        def __init__(self, session, client):
            pass

        async def create(self, event):
            created.append(event)
            return SimpleNamespace(id=31)

    class FakeSession:
        def add(self, model):
            pass

        async def commit(self):
            pass

    monkeypatch.setattr(xml_api, "_get_tracking", get_tracking)
    monkeypatch.setattr(xml_api, "OutBoxEventRepository", FakeEventRepository)
    monkeypatch.setattr(xml_api, "OutBoxService", FakeOutboxService)

    response = await xml_api.advance_flow(
        xml_id=10,
        payload=SimpleNamespace(
            requested_by="operador.teste",
            event_type="ensure_product_establishment",
            reason="Execução manual",
        ),
        session=FakeSession(),
        x3_client=None,
        _admin=None,
    )

    assert response.event_id == 31
    assert created[0].event_type == "ensure_product_establishment"
    assert created[0].payload.requested_by == "operador.teste"
    assert created[0].aggregate_id == 5


@pytest.mark.anyio
async def test_yitf_job_calls_x3_before_scheduling_receipt(monkeypatch):
    tracking = make_tracking(yitf_status=YitfStatus.PENDING)
    match_result = SimpleNamespace(
        item_id=1,
        item_referencia="ART001",
        nome="ARTIGO TESTE",
        yitf_status=YitfStatus.PENDING,
    )
    created_events = []
    ensure_calls = []

    class FakeXMLImportService:
        def __init__(self, session, client=None):
            pass

        async def find_outbox_by_id(self, id):
            return tracking.xml_import

        async def ensure_estabelecimento(self, xml_import):
            return "DM001"

    class FakePurchaseOrderService:
        def __init__(self, session, client=None):
            pass

        async def ensure_product_in_establishment(self, **kwargs):
            ensure_calls.append(kwargs)

    class FakeMatchResultService:
        def __init__(self, session, client=None):
            pass

        async def list_by_xml_import(self, xml_import_id):
            return [match_result]

        async def update_yitf_status(self, *, item_ids, status, error=None):
            for item_id in item_ids:
                if item_id == match_result.item_id:
                    match_result.yitf_status = status
            return len(item_ids)

    class FakeMatcher:
        async def match_itens(self, payload):
            return [MatchExtra(codigo_fiscal="1556")]

        def classificar_uso_consumo(self, items):
            return TipoAssociacao.USO_CONSUMO

    async def build_matcher(**kwargs):
        return FakeMatcher()

    class FakeOutboxService:
        async def list_active_by_tracking(self, **kwargs):
            return []

        async def create(self, event):
            created_events.append(event)

    class FakeSession:
        def add(self, model):
            pass

        async def commit(self):
            pass

    monkeypatch.setattr(jobs, "XMLImportService", FakeXMLImportService)
    monkeypatch.setattr(jobs, "PurchaseOrderService", FakePurchaseOrderService)
    monkeypatch.setattr(jobs, "MatchResultService", FakeMatchResultService)
    monkeypatch.setattr(jobs, "_build_matcher", build_matcher)

    event = SimpleNamespace(
        session=FakeSession(),
        x3_client=object(),
        event=SimpleNamespace(aggregate_id=5),
        tracking_model=tracking,
        outbox_service=FakeOutboxService(),
    )

    await jobs.ensure_product_establishment.__wrapped__(event)

    assert ensure_calls == [
        {
            "itmref": "ART001",
            "estabelecimento": "DM001",
            "product_description": "ARTIGO TESTE",
        }
    ]
    assert match_result.yitf_status == YitfStatus.DONE
    assert [event.event_type for event in created_events] == ["receipt_created"]
