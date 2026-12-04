from decimal import Decimal
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import httpx
import pytest

from app.core.enums.pedido import TipoAssociacao
from app.workers import helper
from app.modules.purchase_order import service as purchase_order_service
from app.modules.purchase_order.integrations.x3.mapper import (
    build_yitf_object_xml,
    product_to_yitf_param_xml,
)
from app.modules.purchase_order.integrations.x3.parser import (
    get_itmref_from_soap,
    parse_yitf_response,
)
from app.modules.purchase_order.service import PurchaseOrderService
from app.modules.xml_import.service import XMLMatcher
from app.workers.schemas.app import ProductCreate, ProductRow
from app.workers.schemas.match import MatchExtra


def make_soap_response(
    *,
    result_xml: str | None = None,
    status: str = "1",
    messages: tuple[str, ...] = (),
    operation: str = "save",
) -> str:
    result = (
        f"<resultXml><![CDATA[{result_xml}]]></resultXml>"
        if result_xml
        else '<resultXml xsi:nil="true"/>'
    )
    refs = "".join(
        f'<multiRef><type>3</type><message>{message}</message></multiRef>'
        for message in messages
    )
    return (
        '<soapenv:Envelope xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" '
        'xmlns:wss="http://www.adonix.com/WSS" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        "<soapenv:Body>"
        f"<wss:{operation}Response><{operation}Return>"
        f"{result}<status>{status}</status>"
        f"</{operation}Return></wss:{operation}Response>"
        f"{refs}"
        "</soapenv:Body></soapenv:Envelope>"
    )


def yitm_response(*, itmref: str = "ART001", description: str = "PRODUTO 1") -> str:
    result_xml = (
        '<RESULT><GRP><FLD NAME="ITMREF">'
        f"{itmref}"
        '</FLD><FLD NAME="DES1AXX">'
        f"{description}"
        "</FLD></GRP></RESULT>"
    )
    return make_soap_response(result_xml=result_xml)


def make_item(item_id: int = 1) -> SimpleNamespace:
    return SimpleNamespace(
        id=item_id,
        xml_import_id=5,
        product_code="73182200",
        product_description="ARRUELA TESTE",
        unit="UN",
        quantity=Decimal("3"),
        unit_price=Decimal("10.00"),
    )


def test_yitf_object_xml_uses_dynamic_article_and_establishment():
    object_xml = build_yitf_object_xml(itmref="ART123", stofcy="DM999")
    root = ET.fromstring(object_xml)

    assert root.tag == "PARAM"
    assert {
        field.attrib["NAME"]: field.text for field in root.findall("FLD")
    } == {"ITMREF": "ART123", "STOFCY": "DM999"}


def test_yitf_envelope_contains_structured_object_xml():
    envelope = product_to_yitf_param_xml(itmref="ART123", stofcy="DM999")
    root = ET.fromstring(envelope)

    public_name = root.find(".//{*}publicName")
    object_xml_node = root.find(".//{*}objectXml")
    object_payload = object_xml_node.text.strip()
    if object_payload.startswith("<?xml"):
        object_payload = object_payload.split("?>", 1)[1].lstrip()
    object_root = ET.fromstring(object_payload)

    assert public_name.text == "YITF"
    assert object_root.find("FLD[@NAME='ITMREF']").text == "ART123"
    assert object_root.find("FLD[@NAME='STOFCY']").text == "DM999"
    assert "85832" not in envelope


@pytest.mark.parametrize(
    ("itmref", "stofcy"),
    [
        ("", "DM001"),
        (None, "DM001"),
        ("   ", "DM001"),
        ("ART001", ""),
        ("ART001", None),
    ],
)
def test_yitf_rejects_missing_required_values(itmref, stofcy):
    with pytest.raises(ValueError, match="YITF exige"):
        build_yitf_object_xml(itmref=itmref, stofcy=stofcy)


def test_get_itmref_from_yitm_response():
    result = get_itmref_from_soap(
        yitm_response(itmref="ART777", description="PECA TESTE"),
        "PECA TESTE",
    )

    assert result == {"name": "PECA TESTE", "code": "ART777", "precision": 100}


def test_get_itmref_rejects_yitm_response_without_code():
    response = make_soap_response(
        result_xml="<RESULT><GRP><FLD NAME='DES1AXX'>PECA</FLD></GRP></RESULT>"
    )

    assert get_itmref_from_soap(response, "PECA") is None


def test_get_itmref_ignores_numeric_message_from_failed_yitm():
    response = make_soap_response(
        status="0",
        messages=("Falha ao criar artigo, código 85832",),
    )

    assert get_itmref_from_soap(response, "PECA") is None


def test_parse_yitf_success_and_existing_registration():
    success = parse_yitf_response(make_soap_response(status="1"))
    existing = parse_yitf_response(
        make_soap_response(
            status="0",
            messages=("Artigo já cadastrado neste estabelecimento",),
        )
    )

    assert success["success"] is True
    assert success["already_registered"] is False
    assert existing["success"] is True
    assert existing["already_registered"] is True


def test_parse_yitf_does_not_turn_generic_error_into_success():
    result = parse_yitf_response(
        make_soap_response(status="0", messages=("Erro zona [M:ITF1]",))
    )

    assert result["success"] is False
    assert result["already_registered"] is False


@pytest.mark.anyio
async def test_service_runs_yitm_then_yitf_with_returned_itmref(monkeypatch):
    calls = []

    async def fake_yitm(*args, **kwargs):
        calls.append("YITM")
        return httpx.Response(200, text=yitm_response(itmref="ART555"))

    async def fake_yitf(*, itmref, stofcy, x3_client):
        calls.append("YITF")
        assert itmref == "ART555"
        assert stofcy == "DM999"
        return httpx.Response(
            200,
            text=make_soap_response(status="1"),
        )

    monkeypatch.setattr(purchase_order_service, "create_product", fake_yitm)
    monkeypatch.setattr(purchase_order_service, "send_yitf", fake_yitf)

    service = PurchaseOrderService(session=SimpleNamespace(), client=object())
    product = await service.create_product(
        ProductRow(
            name="PECA TESTE",
            quantity=Decimal("2"),
            unidade="UN",
            ncm="73182200",
        ),
        tipo_associacao=TipoAssociacao.USO_CONSUMO,
        estabelecimento="DM999",
    )

    assert calls == ["YITM", "YITF"]
    assert product.code == "ART555"


@pytest.mark.anyio
async def test_conventional_product_creation_does_not_send_yitf(monkeypatch):
    calls = []

    async def fake_yitm(*args, **kwargs):
        calls.append("YITM")
        return httpx.Response(200, text=yitm_response(itmref="ART555"))

    async def fail_yitf(**kwargs):
        calls.append("YITF")
        raise AssertionError("YITF não deve ser chamado")

    monkeypatch.setattr(purchase_order_service, "create_product", fake_yitm)
    monkeypatch.setattr(purchase_order_service, "send_yitf", fail_yitf)

    service = PurchaseOrderService(session=SimpleNamespace(), client=object())
    await service.create_product(
        ProductRow(
            name="PECA TESTE",
            quantity=Decimal("2"),
            unidade="UN",
            ncm="73182200",
        ),
    )

    assert calls == ["YITM"]


@pytest.mark.anyio
async def test_yitm_failure_does_not_send_yitf(monkeypatch):
    async def fake_yitm(*args, **kwargs):
        return httpx.Response(
            200,
            text=make_soap_response(status="0", messages=("Erro no YITM",)),
        )

    async def fail_yitf(**kwargs):
        raise AssertionError("YITF não deve ser chamado")

    monkeypatch.setattr(purchase_order_service, "create_product", fake_yitm)
    monkeypatch.setattr(purchase_order_service, "send_yitf", fail_yitf)

    service = PurchaseOrderService(session=SimpleNamespace(), client=object())
    with pytest.raises(ValueError, match="ITMREF"):
        await service.create_product(
            ProductRow(
                name="PECA TESTE",
                quantity=Decimal("2"),
                unidade="UN",
                ncm="73182200",
            ),
            tipo_associacao=TipoAssociacao.USO_CONSUMO,
            estabelecimento="DM001",
        )


@pytest.mark.anyio
async def test_yitf_failure_prevents_item_processing(monkeypatch):
    async def fake_yitm(*args, **kwargs):
        return httpx.Response(200, text=yitm_response(itmref="ART555"))

    async def fake_yitf(**kwargs):
        return httpx.Response(
            200,
            text=make_soap_response(status="0", messages=("Falha ao gravar",)),
        )

    monkeypatch.setattr(purchase_order_service, "create_product", fake_yitm)
    monkeypatch.setattr(purchase_order_service, "send_yitf", fake_yitf)

    service = PurchaseOrderService(session=SimpleNamespace(), client=object())
    with pytest.raises(RuntimeError, match="não confirmou"):
        await service.create_product(
            ProductRow(
                name="PECA TESTE",
                quantity=Decimal("2"),
                unidade="UN",
                ncm="73182200",
            ),
            tipo_associacao=TipoAssociacao.USO_CONSUMO,
            estabelecimento="DM001",
        )


@pytest.mark.anyio
async def test_existing_article_is_registered_in_establishment(monkeypatch):
    ensured = []

    class FakePurchaseOrderService:
        async def fetch_products(self, ncm):
            return [{"name": "PECA EXISTENTE", "code": "ARTEX"}]

        async def ensure_product_in_establishment(self, **kwargs):
            ensured.append(kwargs)

    class FakeMatchResultService:
        async def save_match_result(self, *, item_id, data):
            return ItemMatchResultStub(item_id=item_id, data=data)

    result = await helper.process_item(
        make_item(),
        FakePurchaseOrderService(),
        FakeMatchResultService(),
        extra=MatchExtra(codigo_fiscal="1556"),
        tipo_associacao=TipoAssociacao.USO_CONSUMO,
        estabelecimento="DM001",
    )

    assert result.item_id == 1
    assert ensured == [
        {
            "itmref": "ARTEX",
            "estabelecimento": "DM001",
            "product_description": "PECA EXISTENTE",
        }
    ]


@pytest.mark.anyio
async def test_worker_retry_does_not_duplicate_yitm(monkeypatch):
    yitm_calls = 0
    yitf_calls = 0

    class FakePurchaseOrderService:
        fetch_calls = 0

        async def fetch_products(self, ncm):
            self.fetch_calls += 1
            if self.fetch_calls == 1:
                return []
            return [{"name": "PECA RETRY", "code": "ARTRETRY"}]

        async def ensure_product_in_establishment(self, **kwargs):
            nonlocal yitf_calls
            yitf_calls += 1
            if yitf_calls == 1:
                raise RuntimeError("falha transitória no YITF")

        async def create_product(self, product, **kwargs):
            nonlocal yitm_calls
            yitm_calls += 1
            await self.ensure_product_in_establishment(**kwargs)
            return ProductCreate(
                id=1,
                name="PECA RETRY",
                code="ARTRETRY",
                quantity=Decimal("3"),
            )

    class FakeMatchResultService:
        async def save_match_result(self, *, item_id, data):
            return ItemMatchResultStub(item_id=item_id, data=data)

    service = FakePurchaseOrderService()
    match_service = FakeMatchResultService()
    item = make_item()

    first_result = await helper.process_item(
        item,
        service,
        match_service,
        extra=MatchExtra(codigo_fiscal="1556"),
        tipo_associacao=TipoAssociacao.USO_CONSUMO,
        estabelecimento="DM001",
    )

    second_result = await helper.process_item(
        item,
        service,
        match_service,
        extra=MatchExtra(codigo_fiscal="1556"),
        tipo_associacao=TipoAssociacao.USO_CONSUMO,
        estabelecimento="DM001",
    )

    assert first_result is None
    assert second_result is not None
    assert yitm_calls == 1
    assert yitf_calls == 2


def test_order_classification_uses_order_cfop_not_invoice_item_cfop():
    invoice_item = SimpleNamespace(codigo_cfop="5102")
    order_line = MatchExtra(codigo_fiscal="1556")
    matcher = XMLMatcher(client=None, consumption_cfops=["1556"])

    assert invoice_item.codigo_cfop not in matcher.consumption_cfops
    assert (
        matcher.classificar_uso_consumo([order_line])
        == TipoAssociacao.USO_CONSUMO
    )


class ItemMatchResultStub:
    def __init__(self, *, item_id: int, data: MatchExtra):
        self.item_id = item_id
        self.item_referencia = data.item_referencia
        self.linha = data.linha
        self.quantidade = data.quantidade
        self.valor_unitario = data.valor_unitario
