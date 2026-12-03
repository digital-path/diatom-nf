from datetime import datetime, timezone
from decimal import ROUND_HALF_UP, Decimal
from types import SimpleNamespace
from xml.etree import ElementTree as ET

import pytest
from fastapi import HTTPException
from fastapi.testclient import TestClient

from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.core.enums.pedido import TipoAssociacao, TipoPedido
from app.core.enums.xml_import_status import XMLStatus
from app.modules.application_settings import service as settings_service
from app.modules.application_settings.service import (
    ApplicationSettingsService,
    InvalidConsumptionCfopError,
    normalize_consumption_cfops,
)
from app.modules.xml_import.handlers.nfe.handler import NFe55
from app.modules.xml_import.integrations.x3.http import query as order_query
from app.modules.xml_import.integrations.x3.parser import Pedidos
from app.modules.xml_import.model import ItemMatchResult, XMLImportItems
from app.modules.xml_import import service as xml_import_service
from app.modules.xml_import.service import XMLMatcher
from app.workers import jobs
from app.workers.helper import order_lines_total, reconcile_order_lines
from app.workers.schemas.match import MatchExtra


ITEM_ID = 0


def make_xml_item(
    description,
    quantity,
    unit_price,
    cfop,
    *,
    item_id=None,
):
    global ITEM_ID
    ITEM_ID += 1
    quantity = Decimal(str(quantity))
    unit_price = Decimal(str(unit_price))
    return SimpleNamespace(
        id=item_id or ITEM_ID,
        product_description=description,
        product_code=f"NCM-{ITEM_ID}",
        quantity=quantity,
        unit_price=unit_price,
        total_price=(quantity * unit_price).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        ),
        unit="UN",
        codigo_cfop=cfop,
    )


def consumption_items(cfop="1556"):
    return [
        make_xml_item("PRODUTO 1", 3, 100, cfop),
        make_xml_item("PRODUTO 2", 3, 150, cfop),
        make_xml_item("PRODUTO 3", 5, 50, cfop),
        make_xml_item("PRODUTO 4", 5, 100, cfop),
    ]


def make_xml(
    items=None,
    total="1500.00",
    supplier="FOR001",
    *,
    xml_id=1,
    numero_nfe="56559",
    cnpj_emissor="15207513000145",
):
    return SimpleNamespace(
        id=xml_id,
        numero_nfe=numero_nfe,
        cnpj_emissor=cnpj_emissor,
        codigo_fornecedor=supplier,
        valor_total_nfe=Decimal(str(total)),
        data_emissao=None,
        created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        items=items or consumption_items(),
    )


def build_nfe_xml(cfop="1556", *, missing_cfop_index: int | None = None):
    root = ET.Element("nfeProc")
    nfe = ET.SubElement(root, "NFe")
    inf_nfe = ET.SubElement(nfe, "infNFe", {"Id": "NFe" + "1" * 44})
    ide = ET.SubElement(inf_nfe, "ide")
    ET.SubElement(ide, "mod").text = "55"
    ET.SubElement(ide, "nNF").text = "56559"
    ET.SubElement(ide, "serie").text = "1"
    ET.SubElement(ide, "dhEmi").text = "2026-12-01T10:00:00-03:00"

    emit = ET.SubElement(inf_nfe, "emit")
    ET.SubElement(emit, "CNPJ").text = "15207513000145"
    ET.SubElement(emit, "xNome").text = "FORNECEDOR TESTE"
    emit_address = ET.SubElement(emit, "enderEmit")
    ET.SubElement(emit_address, "UF").text = "SP"

    dest = ET.SubElement(inf_nfe, "dest")
    ET.SubElement(dest, "CNPJ").text = "43338797000144"
    ET.SubElement(dest, "xNome").text = "DESTINATARIO TESTE"
    dest_address = ET.SubElement(dest, "enderDest")
    ET.SubElement(dest_address, "UF").text = "SP"

    products = [
        ("P1", "PRODUTO 1", "73182200", "3", "100.00", "300.00"),
        ("P2", "PRODUTO 2", "39174090", "3", "150.00", "450.00"),
        ("P3", "PRODUTO 3", "27101932", "5", "50.00", "250.00"),
        ("P4", "PRODUTO 4", "32141010", "5", "100.00", "500.00"),
    ]
    for index, (code, description, ncm, quantity, price, total) in enumerate(
        products, start=1
    ):
        det = ET.SubElement(inf_nfe, "det", {"nItem": str(index)})
        prod = ET.SubElement(det, "prod")
        ET.SubElement(prod, "cProd").text = code
        ET.SubElement(prod, "cEAN").text = "SEM GTIN"
        ET.SubElement(prod, "xProd").text = description
        ET.SubElement(prod, "NCM").text = ncm
        if index != missing_cfop_index:
            ET.SubElement(prod, "CFOP").text = cfop
        ET.SubElement(prod, "uCom").text = "UN"
        ET.SubElement(prod, "qCom").text = quantity
        ET.SubElement(prod, "vUnCom").text = price
        ET.SubElement(prod, "vProd").text = total

    total = ET.SubElement(inf_nfe, "total")
    icms_total = ET.SubElement(total, "ICMSTot")
    ET.SubElement(icms_total, "vNF").text = "1500.00"

    prot_nfe = ET.SubElement(root, "protNFe")
    inf_prot = ET.SubElement(prot_nfe, "infProt")
    ET.SubElement(inf_prot, "chNFe").text = "1" * 44
    return ET.tostring(root, encoding="unicode")


def make_real_nfe_model(cfop="1556", *, missing_cfop_index: int | None = None):
    handler = NFe55(
        build_nfe_xml(cfop, missing_cfop_index=missing_cfop_index).encode()
    )
    assert handler.can_handle()
    schema = handler.extract()
    items = []
    for index, schema_item in enumerate(schema.itens, start=1):
        item = XMLImportItems.from_extracted_data(schema_item, xml_import_id=1)
        item.id = index
        items.append(item)

    xml_model = SimpleNamespace(
        id=1,
        numero_nfe=schema.numero_nfe,
        cnpj_emissor=schema.cnpj_emissor,
        codigo_fornecedor="BR00001344",
        valor_total_nfe=schema.valor_total_nfe,
        data_emissao=schema.data_emissao,
        created_at=datetime(2026, 12, 1, tzinfo=timezone.utc),
        items=items,
    )
    return xml_model, schema


def make_order(number="PO001", value="1500.00", supplier="FOR001"):
    return Pedidos(
        codigo_fornecedor=supplier,
        pedido=number,
        valor=Decimal(str(value)),
        data_recebimento="20261201",
        operacao_fiscal="133",
    )


def normalized_order(xml_items, number="PO001", value="1500.00"):
    return {
        "fornecedor": "FOR001",
        "valor": Decimal(str(value)),
        "data": datetime(2026, 12, 1, tzinfo=timezone.utc),
        "itens": [
            {
                "descricao": item.product_description,
                "quantidade": item.quantity,
                "preco_unitario": item.unit_price,
                "valor_total": item.total_price,
                "unidade": item.unit,
            }
            for item in xml_items
        ],
        "raw": make_order(number, value=value),
    }


@pytest.mark.anyio
@pytest.mark.parametrize("cfop", ["1556", "2556"])
async def test_consumption_rule_matches_exact_total_without_item_validation(
    monkeypatch, cfop
):
    matcher = XMLMatcher(client=None, consumption_cfops=["1556", "2556"])

    async def must_not_load_order_items(order):
        raise AssertionError("Itens do pedido não devem ser consultados")

    monkeypatch.setattr(matcher, "_normalizar_pedido", must_not_load_order_items)

    result = await matcher.match(
        make_xml(consumption_items(cfop)),
        [make_order()],
    )

    assert result["tipo"] == TipoPedido.UNICO
    assert result["modo_associacao"] == TipoAssociacao.USO_CONSUMO
    assert result["motivo"] == "MATCH_USO_CONSUMO_VALOR_EXATO"
    assert result["pedido"].pedido == "PO001"


@pytest.mark.anyio
@pytest.mark.parametrize("cfop", ["1556", "2556", "1407"])
async def test_real_nfe_extraction_reaches_consumption_match(monkeypatch, cfop):
    xml, schema = make_real_nfe_model(cfop)
    assert all(item.codigo_cfop == cfop for item in xml.items)
    assert schema.valor_total_nfe == Decimal("1500.00")

    matcher = XMLMatcher(client=None, consumption_cfops=[cfop])

    async def must_not_load_order_items(order):
        raise AssertionError("Itens do pedido não devem ser consultados")

    monkeypatch.setattr(matcher, "_normalizar_pedido", must_not_load_order_items)
    order = make_order(
        number="C00061596",
        value="1500.00",
        supplier="BR00001344",
    )

    result = await matcher.match(xml, [order])

    assert result["tipo"] == TipoPedido.UNICO
    assert result["modo_associacao"] == TipoAssociacao.USO_CONSUMO
    assert result["motivo"] == "MATCH_USO_CONSUMO_VALOR_EXATO"
    assert result["pedido"] == order


@pytest.mark.anyio
async def test_missing_xml_cfop_does_not_activate_consumption_rule(monkeypatch):
    xml, _ = make_real_nfe_model("1556", missing_cfop_index=2)
    assert xml.items[1].codigo_cfop is None
    matcher = XMLMatcher(client=None, consumption_cfops=["1556"])

    async def normalize(order):
        return {
            "fornecedor": "BR00001344",
            "valor": Decimal("1500.00"),
            "data": datetime(2026, 12, 1, tzinfo=timezone.utc),
            "itens": [
                {
                    "descricao": "MATERIAL DIVERSO",
                    "quantidade": Decimal(1),
                    "preco_unitario": Decimal("1500.00"),
                    "valor_total": Decimal("1500.00"),
                    "unidade": "UN",
                }
            ],
            "raw": order,
        }

    monkeypatch.setattr(matcher, "_normalizar_pedido", normalize)

    result = await matcher.match(
        xml,
        [make_order(value="1500.00", supplier="BR00001344")],
    )

    assert result.get("modo_associacao") != TipoAssociacao.USO_CONSUMO
    assert result["motivo"] != "MATCH_USO_CONSUMO_VALOR_EXATO"


@pytest.mark.anyio
async def test_unconfigured_cfop_keeps_conventional_logic(monkeypatch):
    matcher = XMLMatcher(client=None, consumption_cfops=["2556"])
    xml = make_xml(consumption_items("1556"))

    async def normalize(order):
        generic_item = {
            "descricao": "MATERIAL DIVERSO",
            "quantidade": Decimal(1),
            "preco_unitario": Decimal("1500.00"),
            "valor_total": Decimal("1500.00"),
            "unidade": "UN",
        }
        return {
            "fornecedor": "FOR001",
            "valor": Decimal("1500.00"),
            "data": datetime(2026, 12, 1, tzinfo=timezone.utc),
            "itens": [generic_item],
            "raw": order,
        }

    monkeypatch.setattr(matcher, "_normalizar_pedido", normalize)

    result = await matcher.match(xml, [make_order()])

    assert result["tipo"] == TipoPedido.DUVIDA
    assert result.get("modo_associacao") != TipoAssociacao.USO_CONSUMO


@pytest.mark.anyio
async def test_one_cent_difference_does_not_use_consumption_rule(monkeypatch):
    matcher = XMLMatcher(client=None, consumption_cfops=["1556"])
    xml = make_xml(total="1500.00")

    async def must_not_load_order_items(order):
        raise AssertionError("Itens do pedido não devem ser consultados")

    monkeypatch.setattr(matcher, "_normalizar_pedido", must_not_load_order_items)

    result = await matcher.match(xml, [make_order(value="1500.01")])

    assert result["tipo"] == TipoPedido.DUVIDA
    assert result["modo_associacao"] == TipoAssociacao.USO_CONSUMO
    assert result["motivo"] == "PEDIDO_USO_CONSUMO_SEM_VALOR_EXATO"


@pytest.mark.anyio
async def test_consumption_without_exact_value_does_not_fallback_to_confidence(
    monkeypatch,
):
    matcher = XMLMatcher(client=None, consumption_cfops=["1556"])

    async def must_not_calculate_conventional_score(order):
        raise AssertionError(
            "A modalidade de uso e consumo não pode cair no score convencional"
        )

    monkeypatch.setattr(
        matcher,
        "_normalizar_pedido",
        must_not_calculate_conventional_score,
    )

    result = await matcher.match(
        make_xml(total="1500.00"),
        [make_order(value="1499.99")],
    )

    assert result["tipo"] == TipoPedido.DUVIDA
    assert result["motivo"] == "PEDIDO_USO_CONSUMO_SEM_VALOR_EXATO"
    assert result["modo_associacao"] == TipoAssociacao.USO_CONSUMO
    assert "pedido" not in result


@pytest.mark.anyio
async def test_two_orders_with_same_total_require_manual_selection(monkeypatch):
    matcher = XMLMatcher(client=None, consumption_cfops=["1556"])

    async def must_not_load_order_items(order):
        raise AssertionError("Itens do pedido não devem ser consultados")

    monkeypatch.setattr(matcher, "_normalizar_pedido", must_not_load_order_items)

    result = await matcher.match(
        make_xml(),
        [make_order("PO001"), make_order("PO002")],
    )

    assert result["tipo"] == TipoPedido.DUVIDA
    assert result["motivo"] == "PEDIDO_USO_CONSUMO_AMBIGUO"
    assert result["modo_associacao"] == TipoAssociacao.USO_CONSUMO
    assert result["pedidos_empatados"] == ["PO001", "PO002"]


@pytest.mark.anyio
async def test_consumption_rule_never_matches_another_supplier(monkeypatch):
    matcher = XMLMatcher(client=None, consumption_cfops=["1556"])

    async def must_not_load_order_items(order):
        raise AssertionError("Itens de outro fornecedor não devem ser consultados")

    monkeypatch.setattr(matcher, "_normalizar_pedido", must_not_load_order_items)

    result = await matcher.match(
        make_xml(),
        [make_order(supplier="FOR999")],
    )

    assert result["tipo"] == TipoPedido.DUVIDA
    assert result["motivo"] == "PEDIDO_USO_CONSUMO_SEM_VALOR_EXATO"
    assert "pedido" not in result


@pytest.mark.anyio
async def test_mixed_cfops_keep_conventional_match(monkeypatch):
    matcher = XMLMatcher(client=None, consumption_cfops=["1556", "2556"])
    items = [
        make_xml_item("PRODUTO A", 1, 100, "1556"),
        make_xml_item("PRODUTO B", 1, 50, "5102"),
    ]
    xml = make_xml(items=items, total="150.00")

    async def normalize(order):
        return normalized_order(items, value="150.00")

    monkeypatch.setattr(matcher, "_normalizar_pedido", normalize)

    result = await matcher.match(xml, [make_order(value="150.00")])

    assert result["tipo"] == TipoPedido.UNICO
    assert result["modo_associacao"] == TipoAssociacao.CONVENCIONAL


def test_consumption_diagnostic_logs_each_cfop_and_configuration(monkeypatch):
    logged = []
    monkeypatch.setattr(
        xml_import_service.logger,
        "info",
        lambda message: logged.append(message),
    )
    matcher = XMLMatcher(client=None, consumption_cfops=["1556", "2556"])
    xml = make_xml(consumption_items("5102"))

    ativa, motivo = matcher._log_consumption_diagnostic(
        matcher._normalizar_nf(xml)
    )

    assert ativa is False
    assert motivo == "CFOP_NAO_CONFIGURADO"
    assert "cfops_por_item" in logged[0]
    assert "'5102'" in logged[0]
    assert "cfops_configurados=['1556', '2556']" in logged[0]
    assert "regra_ativa=False" in logged[0]
    assert "valor_total_nfe=1500.00" in logged[0]


@pytest.mark.anyio
async def test_supplier_order_fetch_follows_all_pages(monkeypatch):
    requested_urls = []

    async def fake_request(*, client, url):
        requested_urls.append(url)
        if len(requested_urls) == 1:
            return {
                "$totalResults": 2,
                "$resources": [
                    {
                        "BPSNUM": "BR00001344",
                        "POHNUM": "C00061597",
                        "TTNFE": "82.00",
                        "ORDDAT": "20261201",
                        "CODOPF": "133",
                    }
                ],
                "$links": {
                    "$next": {
                        "$url": "http://x3/YVSPYT2?key=lt.C00061597"
                    }
                },
            }
        return {
            "$totalResults": 2,
            "$resources": [
                {
                    "BPSNUM": "BR00001344",
                    "POHNUM": "C00061596",
                    "TTNFE": "1500.00",
                    "ORDDAT": "20261201",
                    "CODOPF": "133",
                }
            ],
        }

    monkeypatch.setattr(
        order_query,
        "request_get_order_by_cnpj_fornecedor",
        fake_request,
    )

    orders = await order_query.get_order_by_cnpj_fornecedor(
        "15207513000145",
        client=None,
        page_size=1,
    )
    assert [order.pedido for order in orders] == ["C00061597", "C00061596"]
    assert "key=lt.C00061597" in requested_urls[1]

    xml, _ = make_real_nfe_model("1556")
    matcher = XMLMatcher(client=None, consumption_cfops=["1556"])
    result = await matcher.match(xml, orders)

    assert result["tipo"] == TipoPedido.UNICO
    assert result["pedido"].pedido == "C00061596"


def test_cfop_normalization_removes_spaces_and_duplicates():
    assert normalize_consumption_cfops(" 1556, 25 56,1556 ") == ["1556", "2556"]


@pytest.mark.parametrize("value", ["155A", "155", "15566", "5102;"])
def test_invalid_cfop_is_rejected(value):
    with pytest.raises(InvalidConsumptionCfopError):
        normalize_consumption_cfops(f"1556,{value}")


@pytest.mark.anyio
async def test_configuration_is_read_from_repository_for_each_service(monkeypatch):
    stored = {"cfops": ["1556", "2556"]}

    class FakeRepository:
        def __init__(self, session):
            self.session = session

        async def list_consumption_cfops(self):
            return list(stored["cfops"])

        async def replace_consumption_cfops(self, cfops):
            stored["cfops"] = list(cfops)

    monkeypatch.setattr(
        settings_service,
        "ApplicationSettingsRepository",
        FakeRepository,
    )

    first_service = ApplicationSettingsService(session=SimpleNamespace())
    updated = await first_service.update_consumption_cfops("2556,1556, 2556")
    second_service = ApplicationSettingsService(session=SimpleNamespace())
    reloaded = await second_service.get_consumption_cfops()

    assert updated == ["1556", "2556"]
    assert reloaded == ["1556", "2556"]

    with pytest.raises(InvalidConsumptionCfopError):
        await second_service.update_consumption_cfops("1556,ABC")
    assert await second_service.get_consumption_cfops() == ["1556", "2556"]


def _money(value):
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@pytest.mark.anyio
async def test_update_order_is_idempotent_and_removes_original_after_insert(
    monkeypatch,
):
    items = consumption_items()
    xml_model = SimpleNamespace(
        id=5,
        tracking_id=10,
        status=XMLStatus.VALIDADO,
        codigo_fornecedor="FOR001",
        valor_total_nfe=Decimal("1500.00"),
        items=items,
    )
    purchase_order = SimpleNamespace(order="PO001")
    tracking = SimpleNamespace(
        id=10,
        tracking_code="DOC001",
        status=FiscalDocumentStatus.ORDER_FOUND,
        purchase_order=purchase_order,
    )
    generic = MatchExtra(
        nome="MATERIAL DIVERSO",
        quantidade=Decimal(1),
        valor_unitario=Decimal("1500.00"),
        linha=1000,
        item_referencia="GENERICO",
        codigo_fornecedor="FOR001",
    )
    x3_state = [generic]
    operations = []
    created_events = []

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

        async def update_line_for_item(self, item_id, linha):
            return None

    class FakeMatcher:
        async def match_itens(self, payload):
            return list(x3_state)

        def _valor_monetario(self, value):
            return _money(value)

    async def build_matcher(*args, **kwargs):
        return FakeMatcher()

    async def fake_process_item(item, *args, **kwargs):
        return ItemMatchResult(
            item_id=item.id,
            item_referencia=f"P{item.id}",
            nome=item.product_description,
            quantidade=item.quantity,
            valor_unitario=item.unit_price,
            codigo_fiscal="1556",
            variacao_codigo_fiscal=None,
            origem_icms=None,
            codigo_tributario_icms=None,
            codigo_tributario_ipi=None,
            codigo_tributario_pis=None,
            codigo_tributario_cofins=None,
            linha=None,
        )

    class FakeSOAPHandler:
        fail_send = False

        def __init__(self, client):
            pass

        def set_object_key(self, key, value):
            assert (key, value) == ("POHNUM", "PO001")

        def add_item(self, itmref, qty, price):
            operations.append(("add", itmref))
            x3_state.append(
                MatchExtra(
                    quantidade=qty,
                    valor_unitario=price,
                    linha=1000 * (len(x3_state) + 1),
                    item_referencia=itmref,
                    codigo_fornecedor="FOR001",
                )
            )

        async def send_request(self):
            if self.fail_send:
                raise RuntimeError("timeout ao inserir itens")
            return None

    class FakeRunHandler:
        def __init__(self, client):
            self.fields = {}

        def set_field(self, name, value):
            self.fields[name] = value

        async def send_request(self):
            linha = int(self.fields["NUMLIN"])
            operations.append(("remove", linha))
            x3_state[:] = [
                item for item in x3_state if int(item.linha) != linha
            ]

    class FakeSession:
        def add(self, model):
            pass

        async def commit(self):
            return None

    class FakeOutboxService:
        async def create(self, event):
            created_events.append(event)

    async def no_sleep(seconds):
        return None

    monkeypatch.setattr(jobs, "_build_matcher", build_matcher)
    monkeypatch.setattr(jobs, "XMLImportService", FakeXMLImportService)
    monkeypatch.setattr(jobs, "PurchaseOrderService", FakePurchaseOrderService)
    monkeypatch.setattr(jobs, "MatchResultService", FakeMatchResultService)
    monkeypatch.setattr(jobs, "process_item", fake_process_item)
    monkeypatch.setattr(jobs, "SageX3SOAPHandler", FakeSOAPHandler)
    monkeypatch.setattr(jobs, "SageX3RunHandler", FakeRunHandler)
    monkeypatch.setattr(jobs.asyncio, "sleep", no_sleep)

    event = SimpleNamespace(
        session=FakeSession(),
        x3_client=object(),
        event=SimpleNamespace(tracking_id=10),
        tracking_model=tracking,
        outbox_service=FakeOutboxService(),
    )

    await jobs.update_order.__wrapped__(event)

    assert len(x3_state) == 4
    assert [item.item_referencia for item in x3_state] == [
        f"P{item.id}" for item in items
    ]
    assert order_lines_total(x3_state) == Decimal("1500.00")
    assert operations == [
        ("add", f"P{item.id}") for item in items
    ] + [("remove", 1000)]
    assert len(created_events) == 1
    assert created_events[0].event_type == "receipt_created"
    assert tracking.status == FiscalDocumentStatus.ORDER_CREATED

    operations.clear()
    await jobs.update_order.__wrapped__(event)

    assert len(x3_state) == 4
    assert operations == []
    assert len(created_events) == 1

    x3_state[:] = [generic]
    tracking.status = FiscalDocumentStatus.ORDER_FOUND
    operations.clear()
    created_events.clear()
    FakeSOAPHandler.fail_send = True

    with pytest.raises(RuntimeError, match="timeout"):
        await jobs.update_order.__wrapped__(event)

    assert [operation[0] for operation in operations] == ["add"] * len(items)
    assert created_events == []

    FakeSOAPHandler.fail_send = False
    await jobs.update_order.__wrapped__(event)

    assert len(x3_state) == 4
    assert operations[-1] == ("remove", 1000)
    assert len(created_events) == 1


def test_reconciliation_does_not_reuse_order_lines():
    expected = [
        SimpleNamespace(
            item_referencia="P1",
            quantidade=Decimal(1),
            valor_unitario=Decimal(10),
        ),
        SimpleNamespace(
            item_referencia="P1",
            quantidade=Decimal(1),
            valor_unitario=Decimal(10),
        ),
    ]
    current = [
        MatchExtra(
            item_referencia="P1",
            quantidade=Decimal(1),
            valor_unitario=Decimal(10),
            linha=1000,
        )
    ]

    assignments, leftovers = reconcile_order_lines(expected, current)

    assert assignments == {0: 0}
    assert leftovers == []


@pytest.mark.anyio
async def test_find_purchase_order_enqueues_update_for_consumption_match(
    monkeypatch,
):
    created_events = []
    saved_orders = []
    xml_model = SimpleNamespace(
        id=5,
        cnpj_emissor="43338797000144",
        codigo_fornecedor="FOR001",
        status=XMLStatus.PENDENTE,
    )
    tracking = SimpleNamespace(
        id=10,
        tracking_code="DOC001",
        status=FiscalDocumentStatus.RECEIVED,
        purchase_order=None,
    )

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

        async def save_purchase_order(self, **kwargs):
            saved_orders.append(kwargs)

    class FakeMatcher:
        async def match(self, xml, orders):
            return {
                "tipo": TipoPedido.UNICO,
                "modo_associacao": TipoAssociacao.USO_CONSUMO,
                "pedido": make_order(),
                "motivo": "MATCH_USO_CONSUMO_VALOR_EXATO",
                "confianca": Decimal(1),
            }

    async def build_matcher(*args, **kwargs):
        return FakeMatcher()

    async def supplier_orders(*args, **kwargs):
        return [make_order()]

    class FakeSession:
        def add(self, model):
            pass

        async def commit(self):
            return None

    class FakeOutboxService:
        async def create(self, event):
            created_events.append(event)

    monkeypatch.setattr(jobs, "XMLImportService", FakeXMLImportService)
    monkeypatch.setattr(jobs, "PurchaseOrderService", FakePurchaseOrderService)
    monkeypatch.setattr(jobs, "_build_matcher", build_matcher)
    monkeypatch.setattr(
        jobs, "get_order_by_cnpj_fornecedor", supplier_orders
    )

    event = SimpleNamespace(
        event=SimpleNamespace(id=99, aggregate_id=5),
        session=FakeSession(),
        x3_client=None,
        tracking_model=tracking,
        outbox_service=FakeOutboxService(),
    )

    await jobs.find_purchase_order.__wrapped__(event)

    assert saved_orders[0]["purchase_order_data"] == "PO001"
    assert tracking.status == FiscalDocumentStatus.ORDER_FOUND
    assert len(created_events) == 1
    assert created_events[0].event_type == "update_order"
    assert created_events[0].payload.purchase_order == "PO001"


@pytest.mark.anyio
async def test_find_purchase_order_keeps_special_note_pending_without_exact_value(
    monkeypatch,
):
    created_events = []
    matcher_calls = []
    xml_model = SimpleNamespace(
        id=5,
        cnpj_emissor="43338797000144",
        codigo_fornecedor="FOR001",
        status=XMLStatus.PENDENTE,
    )
    tracking = SimpleNamespace(
        id=10,
        tracking_code="DOC001",
        status=FiscalDocumentStatus.RECEIVED,
        purchase_order=None,
        message=None,
    )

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
            matcher_calls.append(orders)
            return {
                "tipo": TipoPedido.DUVIDA,
                "motivo": "PEDIDO_USO_CONSUMO_SEM_VALOR_EXATO",
                "modo_associacao": TipoAssociacao.USO_CONSUMO,
                "confianca": Decimal(0),
                "margem": Decimal(0),
            }

    async def build_matcher(*args, **kwargs):
        return FakeMatcher()

    async def no_supplier_orders(*args, **kwargs):
        return []

    class FakeSession:
        def add(self, model):
            pass

        async def commit(self):
            return None

    class FakeOutboxService:
        async def create(self, event):
            created_events.append(event)

    monkeypatch.setattr(jobs, "XMLImportService", FakeXMLImportService)
    monkeypatch.setattr(jobs, "PurchaseOrderService", FakePurchaseOrderService)
    monkeypatch.setattr(jobs, "_build_matcher", build_matcher)
    monkeypatch.setattr(
        jobs,
        "get_order_by_cnpj_fornecedor",
        no_supplier_orders,
    )

    event = SimpleNamespace(
        event=SimpleNamespace(id=99, aggregate_id=5),
        session=FakeSession(),
        x3_client=None,
        tracking_model=tracking,
        outbox_service=FakeOutboxService(),
    )

    await jobs.find_purchase_order.__wrapped__(event)

    assert matcher_calls == [[]]
    assert tracking.status == FiscalDocumentStatus.ORDER_SELECTION_PENDING
    assert "Nenhum pedido do fornecedor possui valor total exatamente igual" in (
        tracking.message
    )
    assert created_events == []


@pytest.mark.anyio
async def test_build_matcher_reads_consumption_cfops_from_settings_service(
    monkeypatch,
):
    class FakeSettingsService:
        def __init__(self, session):
            pass

        async def get_consumption_cfops(self):
            return ["1407", "1556", "2556"]

    monkeypatch.setattr(
        jobs,
        "ApplicationSettingsService",
        FakeSettingsService,
    )

    matcher = await jobs._build_matcher(session=SimpleNamespace(), client=None)

    assert matcher.consumption_cfops == {"1407", "1556", "2556"}


@pytest.mark.anyio
async def test_settings_endpoints_return_and_save_normalized_value(monkeypatch):
    settings_api = __import__(
        "app.modules.application_settings.api", fromlist=["*"]
    )
    stored = {"cfops": ["1556", "2556"]}

    class FakeService:
        def __init__(self, session):
            pass

        async def get_consumption_cfops(self):
            return list(stored["cfops"])

        async def update_consumption_cfops(self, value):
            if "ABC" in value:
                raise InvalidConsumptionCfopError("CFOP inválido")
            stored["cfops"] = normalize_consumption_cfops(value)
            return list(stored["cfops"])

    class FakeSession:
        async def commit(self):
            return None

    monkeypatch.setattr(settings_api, "ApplicationSettingsService", FakeService)

    current = await settings_api.get_consumption_cfops(FakeSession())
    updated = await settings_api.update_consumption_cfops(
        settings_api.ConsumptionCfopUpdateSchema(cfops="2556, 1556, 2556"),
        FakeSession(),
    )

    assert current.value == "1556, 2556"
    assert updated.cfops == ["1556", "2556"]
    assert updated.value == "1556, 2556"

    with pytest.raises(HTTPException) as exc:
        await settings_api.update_consumption_cfops(
            settings_api.ConsumptionCfopUpdateSchema(cfops="1556,ABC"),
            FakeSession(),
        )
    assert exc.value.status_code == 422


def test_settings_page_and_header_link_are_available():
    from main import app

    with TestClient(app) as client:
        settings_page = client.get("/configuracoes")
        home_page = client.get("/")

    assert settings_page.status_code == 200
    assert "CFOPs de Uso e Consumo" in settings_page.text
    assert home_page.status_code == 200
    assert "Configurações" in home_page.text
    assert "/configuracoes" in home_page.text
