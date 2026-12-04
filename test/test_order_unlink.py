from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.core.enums.xml_import_status import TipoAcao, XMLStatus
from app.modules.xml_import import api as xml_api
from app.modules.xml_import.schemas.nfe_55_schema import ActionRequest
from app.workers import jobs
from app.workers.schemas.match import MatchExtra

ROOT = Path(__file__).resolve().parents[1]


class EmptySettingsService:
    def __init__(self, *args, **kwargs):
        pass

    async def get_consumption_cfops(self):
        return []


def make_tracking(*, reception=None, billing=None):
    xml_import = SimpleNamespace(
        id=5,
        status=XMLStatus.VALIDADO,
        items=["item-1", "item-2", "item-3", "item-4"],
        cnpj_emissor="15207513000145",
        codigo_fornecedor="BR00001344",
    )
    return SimpleNamespace(
        id=10,
        tracking_code="DOC001",
        status=FiscalDocumentStatus.ORDER_FOUND,
        automatic_order_match_blocked=False,
        purchase_order=SimpleNamespace(order="C00061596"),
        reception=reception,
        billing=billing,
        message=None,
        xml_import=xml_import,
    )


@pytest.mark.anyio
async def test_confirming_unlink_removes_only_local_link_and_blocks_reassociation(
    monkeypatch,
):
    tracking = make_tracking()
    abandoned = []
    deleted = []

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
            assert tracking_id == 10
            assert "receipt_created" in event_types
            return [
                SimpleNamespace(
                    event_type="receipt_created",
                    status="PENDING",
                )
            ]

        async def abandon_event(self, event, error=None):
            abandoned.append((event, error))

        async def create(self, event):
            raise AssertionError("Desassociação não deve criar processamento")

    class FakePurchaseOrderService:
        def __init__(self, session, client):
            pass

        async def delete_by_tracking_id(self, tracking_id):
            deleted.append(tracking_id)
            return 1

    class FakeReceptionService:
        def __init__(self, session, client):
            pass

        async def get_by_pohnum(self, pohnum):
            return None

    class FakeSession:
        def add(self, model):
            pass

        async def commit(self):
            pass

    monkeypatch.setattr(xml_api, "TrackingService", FakeTrackingService)
    monkeypatch.setattr(xml_api, "OutBoxService", FakeOutboxService)
    monkeypatch.setattr(xml_api, "ReceptionService", FakeReceptionService)
    monkeypatch.setattr(
        "app.modules.purchase_order.service.PurchaseOrderService",
        FakePurchaseOrderService,
    )

    response = await xml_api.execute_action(
        ActionRequest(
            action=TipoAcao.UNLINK_ORDER,
            xml_id=10,
            numero_nota_fiscal="DOC001",
        ),
        session=FakeSession(),
        x3_client=None,
    )

    assert response["success"] is True
    assert deleted == [10]
    assert len(abandoned) == 1
    assert tracking.status == FiscalDocumentStatus.ORDER_SELECTION_PENDING
    assert tracking.xml_import.status == XMLStatus.PENDENTE
    assert tracking.automatic_order_match_blocked is True
    assert tracking.xml_import.items == [
        "item-1",
        "item-2",
        "item-3",
        "item-4",
    ]
    assert "C00061596" in tracking.message


@pytest.mark.anyio
async def test_unlink_is_blocked_after_reception_started(monkeypatch):
    tracking = make_tracking(
        reception=SimpleNamespace(reception_code="REC001")
    )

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

    monkeypatch.setattr(xml_api, "TrackingService", FakeTrackingService)
    monkeypatch.setattr(xml_api, "OutBoxService", FakeOutboxService)

    with pytest.raises(HTTPException) as exc:
        await xml_api.execute_action(
            ActionRequest(
                action=TipoAcao.UNLINK_ORDER,
                xml_id=10,
                numero_nota_fiscal="DOC001",
            ),
            session=SimpleNamespace(),
            x3_client=None,
        )

    assert exc.value.status_code == 409
    assert "recepção ou faturamento" in exc.value.detail
    assert tracking.purchase_order is not None
    assert tracking.automatic_order_match_blocked is False


@pytest.mark.anyio
async def test_unlink_is_blocked_while_update_order_is_active(monkeypatch):
    tracking = make_tracking()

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
            return [
                SimpleNamespace(
                    event_type="update_order",
                    status="PROCESSING",
                )
            ]

    class FakeReceptionService:
        def __init__(self, session, client):
            pass

        async def get_by_pohnum(self, pohnum):
            return None

    monkeypatch.setattr(xml_api, "TrackingService", FakeTrackingService)
    monkeypatch.setattr(xml_api, "OutBoxService", FakeOutboxService)
    monkeypatch.setattr(xml_api, "ReceptionService", FakeReceptionService)

    with pytest.raises(HTTPException) as exc:
        await xml_api.execute_action(
            ActionRequest(
                action=TipoAcao.UNLINK_ORDER,
                xml_id=10,
                numero_nota_fiscal="DOC001",
            ),
            session=SimpleNamespace(),
            x3_client=None,
        )

    assert exc.value.status_code == 409
    assert "processamento ativo" in exc.value.detail
    assert tracking.status == FiscalDocumentStatus.ORDER_FOUND


@pytest.mark.anyio
async def test_unlink_is_blocked_when_x3_already_has_reception(monkeypatch):
    tracking = make_tracking()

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

    class FakeReceptionService:
        def __init__(self, session, client):
            pass

        async def get_by_pohnum(self, pohnum):
            return SimpleNamespace(pthnum="REC001")

    monkeypatch.setattr(xml_api, "TrackingService", FakeTrackingService)
    monkeypatch.setattr(xml_api, "OutBoxService", FakeOutboxService)
    monkeypatch.setattr(xml_api, "ReceptionService", FakeReceptionService)

    with pytest.raises(HTTPException) as exc:
        await xml_api.execute_action(
            ActionRequest(
                action=TipoAcao.UNLINK_ORDER,
                xml_id=10,
                numero_nota_fiscal="DOC001",
            ),
            session=SimpleNamespace(),
            x3_client=object(),
        )

    assert exc.value.status_code == 409
    assert "recepção no ERP" in exc.value.detail
    assert tracking.purchase_order is not None


def test_unlink_confirmation_is_distinct_and_cancel_only_closes_modal():
    javascript = (ROOT / "app/static/js/validacao.js").read_text()

    assert "Desassociar pedido" in javascript
    assert "data-action=\"unlink_order\"" in javascript
    assert "Pedido que será desassociado" in javascript
    assert "document.getElementById('modalCancel').addEventListener" in javascript


@pytest.mark.anyio
async def test_manual_selection_remains_allowed_after_unlink(monkeypatch):
    tracking = make_tracking()
    tracking.status = FiscalDocumentStatus.ORDER_SELECTION_PENDING
    tracking.automatic_order_match_blocked = True
    tracking.purchase_order = None
    created_events = []
    saved_orders = []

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

        async def create(self, event):
            created_events.append(event)

    class FakePurchaseOrderService:
        def __init__(self, session, client):
            pass

        async def save_purchase_order(self, **kwargs):
            saved_orders.append(kwargs)

    async def order_summary(cnpj, order_number, client):
        return SimpleNamespace(
            codigo_fornecedor="BR00001344",
            operacao_fiscal="133",
        )

    async def order_items(order_number, client):
        return [
            MatchExtra(
                nome="PEDIDO CORRETO",
                quantidade=Decimal(1),
                valor_unitario=Decimal(value),
                linha=line,
                item_referencia=f"P{index}",
                codigo_fornecedor="BR00001344",
            )
            for index, (line, value) in enumerate(
                [
                    (1000, "10.00"),
                    (2000, "20.00"),
                    (3000, "30.00"),
                    (4000, "40.00"),
                ],
                start=1,
            )
        ]

    monkeypatch.setattr(xml_api, "TrackingService", FakeTrackingService)
    monkeypatch.setattr(xml_api, "ApplicationSettingsService", EmptySettingsService)
    monkeypatch.setattr(xml_api, "OutBoxService", FakeOutboxService)
    monkeypatch.setattr(
        xml_api,
        "get_order_summary_for_supplier",
        order_summary,
    )
    monkeypatch.setattr(xml_api, "get_order_by_order_number", order_items)
    class CompleteManualAssociations:
        def __init__(self, session):
            pass

        async def list_by_xml_import(self, xml_import_id):
            return [
                SimpleNamespace(linha=1000),
                SimpleNamespace(linha=2000),
                SimpleNamespace(linha=3000),
                SimpleNamespace(linha=4000),
            ]

    monkeypatch.setattr(
        xml_api,
        "MatchResultService",
        CompleteManualAssociations,
    )
    monkeypatch.setattr(
        "app.modules.purchase_order.service.PurchaseOrderService",
        FakePurchaseOrderService,
    )

    class FakeSession:
        def add(self, model):
            pass

        async def commit(self):
            pass

    response = await xml_api.execute_action(
        ActionRequest(
            action=TipoAcao.SEARCH_MANUAL,
            xmlId=10,
            numeroPedido="C00061596",
        ),
        session=FakeSession(),
        x3_client=None,
    )

    assert response["success"] is True
    assert tracking.status == FiscalDocumentStatus.ORDER_READY
    assert tracking.automatic_order_match_blocked is True
    assert saved_orders[0]["purchase_order_data"] == "C00061596"
    assert created_events[0].event_type == "validate_selected_purchase_order"


@pytest.mark.anyio
async def test_receipt_event_stops_after_local_unlink(monkeypatch):
    tracking = make_tracking()
    tracking.status = FiscalDocumentStatus.ORDER_SELECTION_PENDING
    tracking.automatic_order_match_blocked = True

    class FakeResult:
        def one_or_none(self):
            return SimpleNamespace(
                status=FiscalDocumentStatus.ORDER_SELECTION_PENDING,
                automatic_order_match_blocked=True,
            )

    class FakeSession:
        async def execute(self, statement):
            return FakeResult()

        async def scalar(self, statement):
            return None

        def add(self, model):
            pass

    async def no_sleep(seconds):
        return None

    monkeypatch.setattr(jobs, "sleep", no_sleep)
    event = SimpleNamespace(
        event=SimpleNamespace(id=99),
        session=FakeSession(),
        x3_client=None,
        tracking_model=tracking,
    )

    await jobs.receipt_created.__wrapped__(event)

    assert tracking.status == FiscalDocumentStatus.ORDER_SELECTION_PENDING
