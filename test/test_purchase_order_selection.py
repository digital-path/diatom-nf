from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse

import pytest
import httpx
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.core.enums.pedido import TipoPedido
from app.core.enums.xml_import_status import TipoAcao
from app.modules.xml_import.integrations.x3.http import query as order_query
from app.modules.xml_import.integrations.x3.http.query import (
    PurchaseOrdersPage,
    get_purchase_orders_page,
)
from app.modules.xml_import.integrations.x3.parser import Pedidos
from app.modules.xml_import.schemas.nfe_55_schema import ActionRequest
from app.modules.xml_import.service import XMLMatcher
from app.workers import jobs
from app.workers.schemas.match import MatchExtra


def make_xml(description="PARAFUSO SEXTAVADO ACO INOX", quantity=10):
    item = SimpleNamespace(
        product_description=description,
        quantity=Decimal(quantity),
    )
    return SimpleNamespace(
        codigo_fornecedor="FOR001",
        valor_total_nfe=Decimal("100.00"),
        created_at=datetime(2026, 10, 20, tzinfo=timezone.utc),
        items=[item],
    )


def make_order(number="PO001"):
    return Pedidos(
        codigo_fornecedor="FOR001",
        pedido=number,
        valor=100.0,
        data_recebimento="20261019",
        operacao_fiscal="133",
    )


def normalized_order(number="PO001", description="PARAFUSO SEXTAVADO ACO INOX"):
    return {
        "fornecedor": "FOR001",
        "valor": Decimal("100.00"),
        "data": datetime(2026, 10, 19, tzinfo=timezone.utc),
        "itens": [
            {
                "descricao": description,
                "quantidade": Decimal("10"),
            }
        ],
        "raw": make_order(number),
    }


@pytest.fixture
def anyio_backend():
    return "asyncio"


@pytest.mark.anyio
async def test_single_high_confidence_order_remains_automatic(monkeypatch):
    matcher = XMLMatcher(client=None, embedding_service=None)

    async def normalize(order):
        return normalized_order(order.pedido)

    monkeypatch.setattr(matcher, "_normalizar_pedido", normalize)

    result = await matcher.match(make_xml(), [make_order()])

    assert result["tipo"].value == "unico"
    assert result["pedido"].pedido == "PO001"
    assert result["confianca"] >= Decimal("0.90")


@pytest.mark.anyio
async def test_similar_candidates_require_manual_selection(monkeypatch):
    matcher = XMLMatcher(client=None, embedding_service=None)

    async def normalize(order):
        return normalized_order(order.pedido)

    monkeypatch.setattr(matcher, "_normalizar_pedido", normalize)

    result = await matcher.match(make_xml(), [make_order("PO001"), make_order("PO002")])

    assert result["tipo"].value == "duvida"
    assert result["motivo"] == "CANDIDATOS_MUITO_PROXIMOS"
    assert "pedido" not in result


@pytest.mark.anyio
async def test_low_confidence_candidate_requires_manual_selection(monkeypatch):
    matcher = XMLMatcher(client=None, embedding_service=None)

    async def normalize(order):
        return normalized_order(
            order.pedido, description="PRODUTO COMPLETAMENTE DIFERENTE"
        )

    monkeypatch.setattr(matcher, "_normalizar_pedido", normalize)

    result = await matcher.match(make_xml(), [make_order()])

    assert result["tipo"].value == "duvida"
    assert result["motivo"] == "CONFIANCA_INSUFICIENTE"
    assert "pedido" not in result


@pytest.mark.anyio
async def test_generic_description_does_not_receive_fixed_full_confidence(
    monkeypatch,
):
    matcher = XMLMatcher(client=None, embedding_service=None)

    async def normalize(order):
        return normalized_order(order.pedido, description="MATERIAL DE LIMPEZA")

    monkeypatch.setattr(matcher, "_normalizar_pedido", normalize)

    result = await matcher.match(
        make_xml(description="MATERIAL DE LIMPEZA"), [make_order()]
    )

    assert result["tipo"].value == "duvida"
    assert result["confianca"] < Decimal("0.90")


@pytest.mark.anyio
async def test_x3_page_uses_bounded_count_ordering_and_next_cursor(monkeypatch):
    captured = {}

    async def fake_request(*, client, url):
        captured["url"] = url
        return {
            "$totalResults": 61,
            "$resources": [
                {
                    "BPSNUM": "FOR001",
                    "POHNUM": "PO025",
                    "TTNFE": "100",
                    "ORDDAT": "20261020",
                    "CODOPF": "133",
                }
            ],
            "$links": {
                "$next": {
                    "$url": "http://x3/api1/x3/erp/X/YVSPYT2"
                    "?representation=YVSPYT2.$query&key=lt.PO001"
                }
            },
        }

    monkeypatch.setattr(
        order_query, "request_get_order_by_cnpj_fornecedor", fake_request
    )

    page = await get_purchase_orders_page(
        "43338797000144",
        client=None,
        page_size=500,
    )

    params = parse_qs(urlparse(captured["url"]).query)
    assert "where=XQBPACRN%20eq%20%2743338797000144%27" in captured["url"]
    assert "orderBy=POHNUM%20desc" in captured["url"]
    assert "+" not in captured["url"]
    assert params["count"] == ["50"]
    assert params["orderBy"] == ["POHNUM desc"]
    assert page.next_cursor == "lt.PO001"
    assert page.total_results == 61
    assert len(page.orders) == 1


@pytest.mark.anyio
async def test_x3_page_rejects_invalid_cursor():
    with pytest.raises(ValueError, match="Cursor"):
        await get_purchase_orders_page(
            "43338797000144",
            client=None,
            cursor="http://unexpected.example",
        )


@pytest.mark.anyio
async def test_x3_next_page_reuses_cursor_with_same_ordering(monkeypatch):
    captured_urls = []

    async def fake_request(*, client, url):
        captured_urls.append(url)
        return {
            "$resources": [
                {
                    "BPSNUM": "FOR001",
                    "POHNUM": "PO024",
                    "TTNFE": "90",
                    "ORDDAT": "20261019",
                    "CODOPF": "133",
                }
            ]
        }

    monkeypatch.setattr(
        order_query, "request_get_order_by_cnpj_fornecedor", fake_request
    )

    await get_purchase_orders_page(
        "43338797000144",
        client=None,
        page_size=25,
        cursor="lt.PO001",
    )

    params = parse_qs(urlparse(captured_urls[0]).query)
    assert params["key"] == ["lt.PO001"]
    assert params["count"] == ["25"]
    assert params["orderBy"] == ["POHNUM desc"]


class FakeTrackingService:
    def __init__(self, tracking):
        self.tracking = tracking

    async def get_by_id(self, xml_id, **kwargs):
        return self.tracking

    async def get_by_tracking_code(self, code, **kwargs):
        return self.tracking


class FakeOutboxService:
    def __init__(self, *args, **kwargs):
        pass

    async def create(self, event):
        raise AssertionError("Listar pedidos não pode disparar eventos")


class FakeSession:
    def add(self, model):
        pass

    async def commit(self):
        pass


def make_tracking():
    return SimpleNamespace(
        id=10,
        tracking_code="DOC001",
        status=FiscalDocumentStatus.ORDER_SELECTION_PENDING,
        purchase_order=None,
        message=None,
        xml_import=SimpleNamespace(
            id=5,
            cnpj_emissor="43338797000144",
            codigo_fornecedor="FOR001",
        ),
    )


@pytest.mark.anyio
async def test_listing_orders_does_not_start_processing(monkeypatch):
    api = __import__("app.modules.xml_import.api", fromlist=["*"])
    tracking = make_tracking()

    monkeypatch.setattr(
        api, "TrackingService", lambda session, client: FakeTrackingService(tracking)
    )
    monkeypatch.setattr(api, "OutBoxService", FakeOutboxService)

    async def fake_page(**kwargs):
        return PurchaseOrdersPage(
            orders=[make_order()],
            next_cursor=None,
            total_results=1,
        )

    monkeypatch.setattr(api, "get_purchase_orders_page", fake_page)

    response = await api.list_purchase_orders(
        xml_id=10,
        page=1,
        page_size=25,
        cursor=None,
        session=FakeSession(),
        x3_client=None,
    )

    assert response.orders[0].numero == "PO001"
    assert response.has_more is False


@pytest.mark.anyio
async def test_empty_order_list_returns_empty_options(monkeypatch):
    api = __import__("app.modules.xml_import.api", fromlist=["*"])
    tracking = make_tracking()

    monkeypatch.setattr(
        api, "TrackingService", lambda session, client: FakeTrackingService(tracking)
    )

    async def empty_page(**kwargs):
        return PurchaseOrdersPage(orders=[], next_cursor=None, total_results=0)

    monkeypatch.setattr(api, "get_purchase_orders_page", empty_page)

    response = await api.list_purchase_orders(
        xml_id=10,
        page=1,
        page_size=25,
        cursor=None,
        session=FakeSession(),
        x3_client=None,
    )

    assert response.orders == []
    assert response.has_more is False


@pytest.mark.anyio
async def test_erp_timeout_returns_service_unavailable(monkeypatch):
    api = __import__("app.modules.xml_import.api", fromlist=["*"])
    tracking = make_tracking()

    monkeypatch.setattr(
        api, "TrackingService", lambda session, client: FakeTrackingService(tracking)
    )

    async def timeout(**kwargs):
        raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(api, "get_purchase_orders_page", timeout)

    with pytest.raises(HTTPException) as exc:
        await api.list_purchase_orders(
            xml_id=10,
            page=1,
            page_size=25,
            cursor=None,
            session=FakeSession(),
            x3_client=None,
        )

    assert exc.value.status_code == 503


@pytest.mark.anyio
async def test_manual_selection_rejects_order_from_another_supplier(monkeypatch):
    api = __import__("app.modules.xml_import.api", fromlist=["*"])
    tracking = make_tracking()
    created_events = []

    monkeypatch.setattr(
        api, "TrackingService", lambda session, client: FakeTrackingService(tracking)
    )

    class CapturingOutboxService:
        def __init__(self, *args, **kwargs):
            pass

        async def create(self, event):
            created_events.append(event)

    monkeypatch.setattr(api, "OutBoxService", CapturingOutboxService)

    async def wrong_summary(cnpj, order_number, client):
        return Pedidos(
            codigo_fornecedor="OTHER",
            pedido=order_number,
            valor=100,
            data_recebimento="20261020",
            operacao_fiscal="133",
        )

    async def order_items(order_number, client):
        return [
            MatchExtra(
                nome="PARAFUSO",
                quantidade=10,
                valor_unitario=10,
                linha=1000,
                item_referencia="P1",
                codigo_fornecedor="OTHER",
            )
        ]

    monkeypatch.setattr(api, "get_order_summary_for_supplier", wrong_summary)
    monkeypatch.setattr(api, "get_order_by_order_number", order_items)

    with pytest.raises(HTTPException) as exc:
        await api.execute_action(
            request=ActionRequest(
                action=TipoAcao.SEARCH_MANUAL,
                xmlId=10,
                numeroPedido="PO001",
            ),
            session=FakeSession(),
            x3_client=None,
        )

    assert exc.value.status_code == 422
    assert created_events == []
    assert tracking.status == FiscalDocumentStatus.ORDER_SELECTION_PENDING


@pytest.mark.anyio
async def test_manual_selection_enqueues_validation_after_supplier_check(
    monkeypatch,
):
    api = __import__("app.modules.xml_import.api", fromlist=["*"])
    purchase_order_service_module = __import__(
        "app.modules.purchase_order.service",
        fromlist=["PurchaseOrderService"],
    )
    tracking = make_tracking()
    created_events = []
    saved_orders = []

    monkeypatch.setattr(
        api, "TrackingService", lambda session, client: FakeTrackingService(tracking)
    )

    class CapturingOutboxService:
        def __init__(self, *args, **kwargs):
            pass

        async def create(self, event):
            created_events.append(event)

    class CapturingPurchaseOrderService:
        def __init__(self, *args, **kwargs):
            pass

        async def save_purchase_order(self, **kwargs):
            saved_orders.append(kwargs)

    monkeypatch.setattr(api, "OutBoxService", CapturingOutboxService)
    monkeypatch.setattr(
        purchase_order_service_module,
        "PurchaseOrderService",
        CapturingPurchaseOrderService,
    )

    async def correct_summary(cnpj, order_number, client):
        return make_order(order_number)

    async def order_items(order_number, client):
        return [
            MatchExtra(
                nome="PARAFUSO",
                quantidade=10,
                valor_unitario=10,
                linha=1000,
                item_referencia="P1",
                codigo_fornecedor="FOR001",
            )
        ]

    monkeypatch.setattr(api, "get_order_summary_for_supplier", correct_summary)
    monkeypatch.setattr(api, "get_order_by_order_number", order_items)

    response = await api.execute_action(
        request=ActionRequest(
            action=TipoAcao.SEARCH_MANUAL,
            xmlId=10,
            numeroPedido="PO001",
        ),
        session=FakeSession(),
        x3_client=None,
    )

    assert response["success"] is True
    assert tracking.status == FiscalDocumentStatus.ORDER_READY
    assert saved_orders[0]["purchase_order_data"] == "PO001"
    assert len(created_events) == 1
    assert created_events[0].event_type == "validate_selected_purchase_order"
    assert created_events[0].payload.purchase_order == "PO001"


def test_page_size_above_limit_is_rejected_by_api(monkeypatch):
    api = __import__("app.modules.xml_import.api", fromlist=["*"])
    app = FastAPI()
    app.include_router(api.router)

    app.dependency_overrides[api.get_session] = lambda: FakeSession()
    app.dependency_overrides[api.get_x3_client] = lambda: None

    with TestClient(app) as client:
        response = client.get("/api/v1/xml/validacao/10/purchase-orders?page_size=51")

    assert response.status_code == 422


@pytest.mark.anyio
async def test_confirmed_order_continues_existing_item_validation(monkeypatch):
    saved_match_results = []
    created_events = []

    class FakePurchaseOrderService:
        def __init__(self, *args, **kwargs):
            pass

        async def save_purchase_order(self, **kwargs):
            pass

    class FakeMatchResultService:
        def __init__(self, *args, **kwargs):
            pass

        async def save_match_result(self, **kwargs):
            saved_match_results.append(kwargs)

    class FakeOutboxService:
        async def create(self, event):
            created_events.append(event)

    monkeypatch.setattr(jobs, "PurchaseOrderService", FakePurchaseOrderService)
    monkeypatch.setattr(jobs, "MatchResultService", FakeMatchResultService)

    item = SimpleNamespace(
        id=1,
        product_description="PARAFUSO",
        quantity=Decimal("10"),
        unit_price=Decimal("10"),
    )
    xml_model = SimpleNamespace(
        id=5,
        status=None,
        items=[item],
    )
    tracking = SimpleNamespace(
        id=10,
        status=None,
        tracking_code="DOC001",
    )
    event = SimpleNamespace(
        session=FakeSession(),
        tracking_model=tracking,
        x3_client=None,
        outbox_service=FakeOutboxService(),
    )

    result = MatchExtra(
        nome="PARAFUSO",
        quantidade=Decimal("10"),
        valor_unitario=Decimal("10"),
        linha=1000,
        item_referencia="P1",
        codigo_fornecedor="FOR001",
    )

    class FakeMatcher:
        async def match_itens(self, payload):
            return [result]

    monkeypatch.setattr(jobs, "find_best_xml_item", lambda *args: item)

    await jobs._validate_purchase_order(
        event=event,
        xml_import_model=xml_model,
        order="PO001",
        operacao_fiscal="133",
        matcher=FakeMatcher(),
    )

    assert tracking.status == FiscalDocumentStatus.ORDER_FOUND
    assert len(saved_match_results) == 1
    assert len(created_events) == 1
    assert created_events[0].event_type == "receipt_created"


@pytest.mark.anyio
async def test_uncertain_automatic_match_stops_without_side_events(monkeypatch):
    created_events = []

    class FakeXMLImportService:
        def __init__(self, *args, **kwargs):
            pass

        async def find_outbox_by_id(self, id):
            return SimpleNamespace(
                id=5,
                cnpj_emissor="43338797000144",
                codigo_fornecedor="FOR001",
                status=None,
            )

        async def ensure_estabelecimento(self, xml):
            pass

        async def ensure_supplier(self, xml):
            pass

    class FakeMatcher:
        def __init__(self, *args, **kwargs):
            pass

        async def match(self, xml, orders):
            return {
                "tipo": TipoPedido.DUVIDA,
                "motivo": "CANDIDATOS_MUITO_PROXIMOS",
                "confianca": Decimal("0.95"),
                "margem": Decimal("0.02"),
            }

    class FakeOutboxService:
        async def create(self, event):
            created_events.append(event)

    class FakePurchaseOrderService:
        def __init__(self, *args, **kwargs):
            pass

    tracking = SimpleNamespace(
        id=10,
        status=None,
        tracking_code="DOC001",
        message=None,
    )
    event = SimpleNamespace(
        event=SimpleNamespace(id=99, aggregate_id=5),
        session=FakeSession(),
        x3_client=None,
        outbox_service=FakeOutboxService(),
        tracking_model=tracking,
    )

    monkeypatch.setattr(jobs, "XMLImportService", FakeXMLImportService)
    monkeypatch.setattr(jobs, "PurchaseOrderService", FakePurchaseOrderService)
    monkeypatch.setattr(jobs, "EmbeddingService", lambda: None)
    monkeypatch.setattr(jobs, "XMLMatcher", FakeMatcher)

    async def supplier_orders(*args, **kwargs):
        return [make_order()]

    monkeypatch.setattr(jobs, "get_order_by_cnpj_fornecedor", supplier_orders)

    await jobs.find_purchase_order.__wrapped__(event)

    assert tracking.status == FiscalDocumentStatus.ORDER_SELECTION_PENDING
    assert created_events == []
