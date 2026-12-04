from decimal import Decimal
from types import SimpleNamespace

import httpx
import pytest

from app.modules.change.integrations.x3.mapper import SageX3SOAPHandler
from app.modules.change.integrations.x3.parser import extract_x3_save_status
from app.modules.xml_import.exceptions.exceptions import (
    OrderItemConfirmationException,
)
from app.workers import jobs
from app.workers.helper import reconcile_order_lines_detailed
from app.workers.schemas.match import MatchExtra


def line(
    itmref="ART001",
    quantity="10",
    price="25.00",
    poplin=None,
):
    return MatchExtra(
        nome=f"PRODUTO {itmref}",
        item_referencia=itmref,
        quantidade=Decimal(quantity),
        valor_unitario=Decimal(price),
        linha=poplin,
    )


def test_reconciliation_distinguishes_same_item_with_different_price():
    expected = [line("ART001", "10", "25.00")]
    current = [line("ART001", "10", "24.50", 1000)]

    assignments, _, diagnostics = reconcile_order_lines_detailed(expected, current)

    assert assignments == {}
    assert diagnostics[0]["reason"] == "PRECO_DIVERGENTE"
    assert diagnostics[0]["returned_candidates"][0]["price"] == "24.50"


def test_reconciliation_distinguishes_same_item_with_different_quantity():
    expected = [line("ART001", "10", "25.00")]
    current = [line("ART001", "9.999", "25.00", 1000)]

    assignments, _, diagnostics = reconcile_order_lines_detailed(expected, current)

    assert assignments == {}
    assert diagnostics[0]["reason"] == "QUANTIDADE_DIVERGENTE"


def test_reconciliation_accepts_equivalent_decimal_precision():
    expected = [line("ART001", "10", "25")]
    current = [line(" ART001 ", "10.0000", "25.0000", 1000)]

    assignments, _, diagnostics = reconcile_order_lines_detailed(expected, current)

    assert assignments == {0: 0}
    assert diagnostics == []


@pytest.mark.anyio
async def test_confirmation_waits_until_composition_becomes_visible(monkeypatch):
    expected = [line("ART001"), line("ART002", price="10")]

    class FakeMatcher:
        calls = 0

        async def match_itens(self, payload):
            self.calls += 1
            if self.calls < 3:
                return [expected[0]]
            return list(expected)

    async def no_sleep(seconds):
        return None

    monkeypatch.setattr(jobs, "sleep", no_sleep)
    current, assignments = await jobs._confirm_order_composition(
        matcher=FakeMatcher(),
        order="PO001",
        expected_items=expected,
        xml_import_model=SimpleNamespace(id=13, numero_nfe="83951"),
        soap_status=1,
        soap_messages=[],
    )

    assert len(current) == 2
    assert assignments == {0: 0, 1: 1}


@pytest.mark.anyio
async def test_confirmation_reports_missing_item_and_returns_diagnostic(monkeypatch):
    expected = [line("ART001"), line("ART002", price="10")]

    class FakeMatcher:
        async def match_itens(self, payload):
            return [expected[0]]

    async def no_sleep(seconds):
        return None

    monkeypatch.setattr(jobs, "sleep", no_sleep)
    monkeypatch.setattr(jobs, "ORDER_CONFIRMATION_DELAYS_SECONDS", (0, 0, 0))

    with pytest.raises(OrderItemConfirmationException) as exc:
        await jobs._confirm_order_composition(
            matcher=FakeMatcher(),
            order="PO001",
            expected_items=expected,
            xml_import_model=SimpleNamespace(id=13, numero_nfe="83951"),
            soap_status=1,
            soap_messages=["Recalcular impostos?"],
        )

    assert "confirmados=1" in str(exc.value)
    assert exc.value.diagnostic["item_diagnostics"][0]["reason"] == (
        "REFERENCIA_AUSENTE_NO_RETORNO"
    )
    assert exc.value.diagnostic["soap_status"] == 1


@pytest.mark.anyio
async def test_confirmation_retries_http_failure_then_succeeds(monkeypatch):
    expected = [line("ART001")]

    class FakeMatcher:
        calls = 0

        async def match_itens(self, payload):
            self.calls += 1
            if self.calls == 1:
                raise httpx.ReadTimeout("consulta atrasada")
            return list(expected)

    async def no_sleep(seconds):
        return None

    monkeypatch.setattr(jobs, "sleep", no_sleep)
    current, assignments = await jobs._confirm_order_composition(
        matcher=FakeMatcher(),
        order="PO001",
        expected_items=expected,
        xml_import_model=SimpleNamespace(id=13, numero_nfe="83951"),
    )

    assert len(current) == 1
    assert assignments == {0: 0}


@pytest.mark.anyio
async def test_confirmation_preserves_original_http_error_when_all_queries_fail(
    monkeypatch,
):
    class FakeMatcher:
        async def match_itens(self, payload):
            raise httpx.ReadTimeout("X3 indisponível durante confirmação")

    async def no_sleep(seconds):
        return None

    monkeypatch.setattr(jobs, "sleep", no_sleep)
    monkeypatch.setattr(jobs, "ORDER_CONFIRMATION_DELAYS_SECONDS", (0, 0))

    with pytest.raises(OrderItemConfirmationException) as exc:
        await jobs._confirm_order_composition(
            matcher=FakeMatcher(),
            order="PO001",
            expected_items=[line("ART001")],
            xml_import_model=SimpleNamespace(id=13, numero_nfe="83951"),
        )

    assert isinstance(exc.value.__cause__, httpx.ReadTimeout)
    assert len(exc.value.diagnostic["query_errors"]) == 3


def test_extract_x3_functional_status_and_messages():
    xml = (
        "<Envelope><Body><modifyReturn><status>0</status></modifyReturn>"
        "<multiRef><message>Preço inválido</message></multiRef></Body></Envelope>"
    )

    status, messages = extract_x3_save_status(xml)

    assert status == 0
    assert messages == ["Preço inválido"]


def test_preparation_failure_identifies_item_and_original_error():
    items = [
        SimpleNamespace(
            id=1,
            product_description="PRODUTO FALHA",
            product_code="NCM001",
        )
    ]

    failures = jobs._preparation_failures(
        [RuntimeError("YITM rejeitado")],
        items,
    )

    assert failures == [
        {
            "item_id": 1,
            "description": "PRODUTO FALHA",
            "ncm": "NCM001",
            "error_type": "RuntimeError",
            "error": "YITM rejeitado",
        }
    ]


@pytest.mark.anyio
async def test_soap_functional_rejection_is_not_treated_as_success(
    monkeypatch,
    tmp_path,
):
    class FakeClient:
        async def post(self, **kwargs):
            return httpx.Response(
                200,
                text=(
                    "<Envelope><Body><modifyReturn><status>0</status>"
                    "</modifyReturn><multiRef><message>Linha inválida"
                    "</message></multiRef></Body></Envelope>"
                ),
            )

    monkeypatch.chdir(tmp_path)
    handler = SageX3SOAPHandler(FakeClient())
    handler.set_object_key("POHNUM", "PO001")
    handler.add_item("ART001", "10", "25")

    with pytest.raises(Exception, match="Linha inválida"):
        await handler.send_request()
