import re
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.modules.xml_import.integrations.x3.http.urls import mount_pohnum_url
from app.modules.xml_import.service import XMLMatcher
from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.core.enums.xml_import_status import XMLStatus
from app.workers import JOBS
from app.workers import jobs
from app.workers.event_types import OutboxEventType
from app.workers.helper import match_xml_items_to_order
from app.workers.outbox_jobs import JOB_REGISTRY
from app.workers.schemas.match import MatchExtra


def make_xml_item(description, quantity, unit_price, *, item_id):
    quantity = Decimal(str(quantity))
    unit_price = Decimal(str(unit_price))
    return SimpleNamespace(
        id=item_id,
        product_description=description,
        quantity=quantity,
        unit_price=unit_price,
        total_price=(quantity * unit_price).quantize(Decimal("0.01")),
        unit="UN",
        codigo_cfop="5101",
    )


def make_order_item(line, unit_price, *, code="80001", quantity="6", unit=None):
    return MatchExtra(
        linha=line,
        item_referencia=code,
        nome="MATERIAIS SEGURANCA",
        quantidade=quantity,
        valor_unitario=unit_price,
        unidade=unit,
        codigo_fiscal="1556",
    )


def assign(items, order_items):
    matcher = XMLMatcher(client=None, consumption_cfops=["1556"])
    ordered_results = sorted(order_items, key=lambda item: item.linha or 0)
    assignments, issues = match_xml_items_to_order(
        ordered_results,
        items,
        matcher,
    )
    return ordered_results, assignments, issues


def test_reported_repeated_code_scenario_uses_exact_financial_values():
    items = [
        make_xml_item("CAPUZ EM ARAMIDA CARBONO", "6", "1935.00", item_id=1),
        make_xml_item("LUVA DE 5 DEDOS", "6", "459.49", item_id=2),
        make_xml_item("PALETO EM ARAMIDA CARBONO", "6", "1984.84", item_id=3),
    ]
    order_items = [
        make_order_item("1000", "459.49"),
        make_order_item("2000", "1984.84"),
        make_order_item("3000", "1935.00"),
    ]

    ordered_results, assignments, issues = assign(items, order_items)

    assert issues == []
    assert assignments[0].product_description == "LUVA DE 5 DEDOS"
    assert assignments[1].product_description == "PALETO EM ARAMIDA CARBONO"
    assert assignments[2].product_description == "CAPUZ EM ARAMIDA CARBONO"
    assert ordered_results[0].linha == 1000
    assert ordered_results[1].linha == 2000
    assert ordered_results[2].linha == 3000
    assert len({item.id for item in assignments.values()}) == 3
    assert all(item.codigo_cfop == "5101" for item in assignments.values())
    assert all(
        result.codigo_fiscal == "1556" for result in ordered_results
    )


@pytest.mark.parametrize(
    "items",
    [
        [
            {
                "description": "PALETO",
                "price": "1984.84",
                "id": 11,
            },
            {
                "description": "CAPUZ",
                "price": "1935.00",
                "id": 12,
            },
            {
                "description": "LUVA",
                "price": "459.49",
                "id": 13,
            },
        ]
    ],
)
def test_assignment_does_not_depend_on_xml_order(items):
    xml_items = [
        make_xml_item(
            item["description"],
            "6",
            item["price"],
            item_id=item["id"],
        )
        for item in items
    ]
    order_items = [
        make_order_item("1000", "459.49"),
        make_order_item("2000", "1984.84"),
        make_order_item("3000", "1935.00"),
    ]

    _, assignments, issues = assign(xml_items, order_items)

    assert issues == []
    assert assignments[0].product_description == "LUVA"
    assert assignments[1].product_description == "PALETO"
    assert assignments[2].product_description == "CAPUZ"


def test_identical_repeated_code_values_remain_ambiguous():
    items = [
        make_xml_item("PRODUTO A", "1", "10.00", item_id=1),
        make_xml_item("PRODUTO B", "1", "10.00", item_id=2),
    ]
    order_items = [
        make_order_item("1000", "10.00", quantity="1"),
        make_order_item("2000", "10.00", quantity="1"),
    ]

    matcher = XMLMatcher(client=None, consumption_cfops=["1556"])
    result = matcher.assign_items(items, order_items)

    assert result["ambiguous"] is True
    assert {issue["motivo"] for issue in result["issues"]} == {"LINHAS_AMBIGUAS"}


def test_item_without_safe_match_is_not_consumed_by_another_item():
    items = [
        make_xml_item("PRODUTO EXATO", "1", "20.00", item_id=1),
        make_xml_item("PRODUTO SEM PAR", "1", "99.00", item_id=2),
    ]
    order_items = [make_order_item("1000", "20.00", quantity="1")]

    _, assignments, issues = assign(items, order_items)

    assert assignments == {0: items[0]}
    assert any(issue["motivo"] == "ITEM_XML_SEM_LINHA" for issue in issues)
    assert assignments[0].id == 1


def test_validate_selected_purchase_order_is_registered_for_poller():
    event_type = OutboxEventType.VALIDATE_SELECTED_PURCHASE_ORDER

    assert event_type in JOB_REGISTRY
    assert JOB_REGISTRY[event_type].fn is JOBS[event_type]


def test_pohnum_query_uses_x3_compatible_iso_date_literal():
    url = mount_pohnum_url("C00061603")

    assert "ORDDAT%20ge%20%40" in url
    assert re.search(r"ORDDAT%20ge%20%40\d{4}-\d{2}-\d{2}%40", url)


@pytest.mark.anyio
async def test_manual_validation_persists_expected_item_mapping(monkeypatch):
    items = [
        make_xml_item("CAPUZ EM ARAMIDA CARBONO", "6", "1935.00", item_id=1),
        make_xml_item("LUVA DE 5 DEDOS", "6", "459.49", item_id=2),
        make_xml_item("PALETO EM ARAMIDA CARBONO", "6", "1984.84", item_id=3),
    ]
    order_items = [
        make_order_item("1000", "459.49"),
        make_order_item("2000", "1984.84"),
        make_order_item("3000", "1935.00"),
    ]
    saved_matches = {}
    created_events = []

    class FakePurchaseOrderService:
        def __init__(self, session, client):
            pass

        async def save_purchase_order(self, **kwargs):
            pass

    class FakeMatchResultService:
        def __init__(self, session):
            pass

        async def save_match_result(self, item_id, data):
            saved_matches[item_id] = data

    class FakeOutboxService:
        async def create(self, event):
            created_events.append(event)

    class FakeSession:
        def add(self, model):
            pass

    matcher = XMLMatcher(client=None, consumption_cfops=["1556"])

    async def order_results(payload):
        return order_items

    monkeypatch.setattr(matcher, "match_itens", order_results)
    monkeypatch.setattr(jobs, "PurchaseOrderService", FakePurchaseOrderService)
    monkeypatch.setattr(jobs, "MatchResultService", FakeMatchResultService)

    tracking = SimpleNamespace(
        id=10,
        tracking_code="DOC001",
        status=FiscalDocumentStatus.ORDER_READY,
    )
    xml_model = SimpleNamespace(
        id=5,
        status=XMLStatus.PENDENTE,
        items=items,
    )
    event = SimpleNamespace(
        session=FakeSession(),
        x3_client=None,
        tracking_model=tracking,
        outbox_service=FakeOutboxService(),
    )

    await jobs._validate_purchase_order(
        event=event,
        xml_import_model=xml_model,
        order="C00061603",
        operacao_fiscal="133",
        matcher=matcher,
        order_items=order_items,
    )

    assert saved_matches[1].linha == 3000
    assert saved_matches[1].valor_unitario == Decimal("1935.00")
    assert saved_matches[2].linha == 1000
    assert saved_matches[2].valor_unitario == Decimal("459.49")
    assert saved_matches[3].linha == 2000
    assert saved_matches[3].valor_unitario == Decimal("1984.84")
    assert tracking.status == FiscalDocumentStatus.ORDER_FOUND
    assert xml_model.status == XMLStatus.VALIDADO
    assert len(created_events) == 1
    assert all(
        data.yitf_status.value == "pending" for data in saved_matches.values()
    )
    assert created_events[0].event_type == "ensure_product_establishment"
