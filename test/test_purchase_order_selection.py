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
    get_purchase_orders_page,
)
from app.modules.xml_import.integrations.x3.parser import (
    Pedidos,
    parser_x3_to_product,
)
from app.modules.xml_import.repository import XMLImportRepository
from app.modules.xml_import.rules import map_xml_items
from app.modules.xml_import.schemas.nfe_55_schema import ActionRequest, NFeItemSchema
from app.modules.xml_import.service import XMLMatcher
from app.workers import jobs
from app.workers.helper import match_xml_items_to_order
from app.workers.schemas.match import MatchExtra


class EmptySettingsService:
    def __init__(self, *args, **kwargs):
        pass

    async def get_consumption_cfops(self):
        return []


def make_xml_item(
    description="PARAFUSO SEXTAVADO ACO INOX",
    quantity=10,
    unit_price=10,
    total_price=None,
    unit="UN",
):
    quantity = Decimal(str(quantity))
    unit_price = Decimal(str(unit_price))
    total_price = (
        Decimal(str(total_price)) if total_price is not None else quantity * unit_price
    )
    item = SimpleNamespace(
        product_description=description,
        quantity=quantity,
        unit_price=unit_price,
        total_price=total_price,
        unit=unit,
    )
    return item


def make_xml(
    description="PARAFUSO SEXTAVADO ACO INOX",
    quantity=10,
    unit_price=10,
    total_price=None,
    unit="UN",
    value_total=None,
    data_emissao=None,
):
    item = make_xml_item(
        description=description,
        quantity=quantity,
        unit_price=unit_price,
        total_price=total_price,
        unit=unit,
    )
    return SimpleNamespace(
        codigo_fornecedor="FOR001",
        valor_total_nfe=Decimal(str(value_total))
        if value_total is not None
        else item.total_price,
        data_emissao=data_emissao,
        created_at=datetime(2026, 10, 20, tzinfo=timezone.utc),
        items=[item],
    )


def make_order(number="PO001", valor=100, supplier="FOR001"):
    return Pedidos(
        codigo_fornecedor=supplier,
        pedido=number,
        valor=valor,
        data_recebimento="20261019",
        operacao_fiscal="133",
    )


def normalized_order_item(
    description="PARAFUSO SEXTAVADO ACO INOX",
    quantity=10,
    unit_price=10,
    total_price=None,
    unit="UN",
):
    quantity = Decimal(str(quantity))
    unit_price = Decimal(str(unit_price))
    return {
        "descricao": description,
        "quantidade": quantity,
        "preco_unitario": unit_price,
        "valor_total": Decimal(str(total_price))
        if total_price is not None
        else quantity * unit_price,
        "unidade": unit,
    }


def normalized_order(
    number="PO001",
    description="PARAFUSO SEXTAVADO ACO INOX",
    value=100,
    quantity=10,
    unit_price=10,
    total_price=None,
    unit="UN",
    items=None,
):
    return {
        "fornecedor": "FOR001",
        "valor": Decimal(str(value)),
        "data": datetime(2026, 10, 19, tzinfo=timezone.utc),
        "itens": items
        or [
            normalized_order_item(
                description=description,
                quantity=quantity,
                unit_price=unit_price,
                total_price=total_price,
                unit=unit,
            )
        ],
        "raw": make_order(number, valor=value),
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
async def test_close_margin_keeps_strong_best_when_second_is_weak(monkeypatch):
    matcher = XMLMatcher(client=None, embedding_service=None)
    orders = [make_order("PO001"), make_order("PO002")]

    def candidates(nf, normalized):
        return [
            {
                "raw": orders[0],
                "score": Decimal("0.969"),
                "score_valor": Decimal(1),
                "score_itens": Decimal("0.98"),
                "itens": [],
                "linhas_ambiguas": False,
                "linhas_incompativeis": False,
                "modo_associacao": "convencional",
            },
            {
                "raw": orders[1],
                "score": Decimal("0.94"),
                "score_valor": Decimal(1),
                "score_itens": Decimal("0.55"),
                "itens": [],
                "linhas_ambiguas": False,
                "linhas_incompativeis": True,
                "modo_associacao": "convencional",
            },
        ]

    async def normalize(order):
        return normalized_order(order.pedido)

    monkeypatch.setattr(matcher, "_normalizar_pedido", normalize)
    monkeypatch.setattr(matcher, "_score_candidates", candidates)

    result = await matcher.match(make_xml(), orders)

    assert result["tipo"] == TipoPedido.UNICO
    assert result["pedido"].pedido == "PO001"


@pytest.mark.anyio
async def test_close_margin_with_two_strong_candidates_requires_selection(
    monkeypatch,
):
    matcher = XMLMatcher(client=None, embedding_service=None)
    orders = [make_order("PO001"), make_order("PO002")]

    def candidates(nf, normalized):
        return [
            {
                "raw": orders[0],
                "score": Decimal("0.969"),
                "score_valor": Decimal(1),
                "score_itens": Decimal("0.96"),
                "itens": [],
                "linhas_ambiguas": False,
                "linhas_incompativeis": False,
                "modo_associacao": "convencional",
            },
            {
                "raw": orders[1],
                "score": Decimal("0.94"),
                "score_valor": Decimal(1),
                "score_itens": Decimal("0.93"),
                "itens": [],
                "linhas_ambiguas": False,
                "linhas_incompativeis": False,
                "modo_associacao": "convencional",
            },
        ]

    async def normalize(order):
        return normalized_order(order.pedido)

    monkeypatch.setattr(matcher, "_normalizar_pedido", normalize)
    monkeypatch.setattr(matcher, "_score_candidates", candidates)

    result = await matcher.match(make_xml(), orders)

    assert result["tipo"] == TipoPedido.DUVIDA
    assert result["motivo"] == "CANDIDATOS_MUITO_PROXIMOS"


@pytest.mark.anyio
async def test_objectively_equivalent_candidates_allow_automatic_selection(monkeypatch):
    matcher = XMLMatcher(client=None, embedding_service=None)

    async def normalize(order):
        return normalized_order(order.pedido)

    monkeypatch.setattr(matcher, "_normalizar_pedido", normalize)

    result = await matcher.match(make_xml(), [make_order("PO001"), make_order("PO002")])

    assert result["tipo"].value == "unico"
    assert result["pedido"].pedido in {"PO001", "PO002"}


@pytest.mark.anyio
async def test_financial_divergence_requires_manual_selection(monkeypatch):
    matcher = XMLMatcher(client=None, embedding_service=None)

    async def normalize(order):
        return normalized_order(
            order.pedido,
            description="PRODUTO COMPLETAMENTE DIFERENTE",
            value=160,
            unit_price=16,
        )

    monkeypatch.setattr(matcher, "_normalizar_pedido", normalize)

    result = await matcher.match(make_xml(), [make_order()])

    assert result["tipo"].value == "duvida"
    assert result["motivo"] == "CONFIANCA_INSUFICIENTE"
    assert "pedido" not in result


@pytest.mark.anyio
async def test_generic_description_does_not_block_exact_objective_match(
    monkeypatch,
):
    matcher = XMLMatcher(client=None, embedding_service=None)

    async def normalize(order):
        return normalized_order(
            order.pedido,
            description="MATERIAL DE LIMPEZA",
        )

    monkeypatch.setattr(matcher, "_normalizar_pedido", normalize)

    result = await matcher.match(
        make_xml(
            description="MATERIAL DE LIMPEZA",
            unit_price=10,
            quantity=10,
        ),
        [make_order()],
    )

    assert result["tipo"].value == "unico"
    assert result["confianca"] >= Decimal("0.90")


@pytest.mark.anyio
async def test_completely_different_names_with_exact_financial_data_match(
    monkeypatch,
):
    matcher = XMLMatcher(client=None, embedding_service=None)

    async def normalize(order):
        return normalized_order(
            order.pedido,
            description="PECAS PARA VEICULO DE CARGA",
            value=250,
            quantity=10,
            unit_price=25,
        )

    monkeypatch.setattr(matcher, "_normalizar_pedido", normalize)

    result = await matcher.match(
        make_xml(
            description="TUBO PVC ESGOTO 150MM",
            quantity=10,
            unit_price=25,
            value_total=250,
        ),
        [make_order(valor=250)],
    )

    assert result["tipo"].value == "unico"
    assert result["pedido"].pedido == "PO001"
    assert result["scores"]["preco"] == Decimal("1")
    assert result["scores"]["quantidade"] == Decimal("1")
    assert result["scores"]["descricao_diagnostico"] < Decimal("0.5")


@pytest.mark.parametrize("total_field", ["NETTOT", "LINAMT", "AMT", "TOTLIN"])
def test_unconfirmed_x3_total_fields_do_not_reach_matcher(total_field):
    parsed = parser_x3_to_product(
        {
            "$resources": [
                {
                    "POPLIN": "1000",
                    "ITMREF": "P1",
                    "PLMITMREF": "PECAS PARA VEICULO",
                    "QTYUOM": "10",
                    "GROPRI": "25",
                    total_field: "9999",
                    "STU": "UN",
                    "BPSNUM": "FOR001",
                }
            ]
        }
    )

    item = parsed[0]
    assert item.quantidade == Decimal("10")
    assert item.valor_unitario == Decimal("25")
    assert item.valor_total is None
    assert item.valor_total_comparacao is None
    assert item.valor_total_visualizacao is None


@pytest.mark.anyio
async def test_visualization_total_does_not_change_score_or_decision(monkeypatch):
    matcher = XMLMatcher(client=None, embedding_service=None)
    xml = make_xml(
        description="TUBO PVC ESGOTO 150MM",
        quantity=10,
        unit_price=25,
        value_total=250,
    )
    base_item = MatchExtra(
        nome="PECAS PARA VEICULO DE CARGA",
        quantidade=Decimal("10"),
        valor_unitario=Decimal("25"),
        unidade="UN",
    )
    visual_item = base_item.model_copy(
        update={
            "valor_total": Decimal("999"),
            "valor_total_visualizacao": Decimal("999"),
        }
    )

    async def normalize_base(order):
        return {
            "fornecedor": order.codigo_fornecedor,
            "valor": Decimal(str(order.valor)),
            "data": order.data_recebimento,
            "itens": [matcher._normalizar_item_pedido(base_item)],
            "raw": order,
        }

    async def normalize_visual(order):
        return {
            "fornecedor": order.codigo_fornecedor,
            "valor": Decimal(str(order.valor)),
            "data": order.data_recebimento,
            "itens": [matcher._normalizar_item_pedido(visual_item)],
            "raw": order,
        }

    monkeypatch.setattr(matcher, "_normalizar_pedido", normalize_base)
    base_result = await matcher.match(xml, [make_order(valor=250)])

    monkeypatch.setattr(matcher, "_normalizar_pedido", normalize_visual)
    visual_result = await matcher.match(xml, [make_order(valor=250)])

    assert base_result["tipo"] == visual_result["tipo"] == TipoPedido.UNICO
    assert base_result["confianca"] == visual_result["confianca"]
    assert base_result["pedido"].pedido == visual_result["pedido"].pedido


@pytest.mark.anyio
async def test_similar_names_with_exact_financial_data_match(monkeypatch):
    matcher = XMLMatcher(client=None, embedding_service=None)

    async def normalize(order):
        return normalized_order(
            order.pedido,
            description="PARAFUSO SEXTAVADO ZINCADO",
            value=100,
            quantity=10,
            unit_price=10,
        )

    monkeypatch.setattr(matcher, "_normalizar_pedido", normalize)

    result = await matcher.match(
        make_xml(description="PARAFUSO SEXTAVADO"),
        [make_order()],
    )

    assert result["tipo"].value == "unico"
    assert result["scores"]["descricao_diagnostico"] > Decimal("0.5")


@pytest.mark.anyio
async def test_multiple_different_names_match_by_global_item_evidence(
    monkeypatch,
):
    matcher = XMLMatcher(client=None, embedding_service=None)
    xml = SimpleNamespace(
        codigo_fornecedor="FOR001",
        valor_total_nfe=Decimal("70"),
        data_emissao=None,
        created_at=datetime(2026, 10, 20, tzinfo=timezone.utc),
        items=[
            make_xml_item("TUBO PVC", quantity="2.5", unit_price=20, unit="M"),
            make_xml_item("CONEXAO", quantity=2, unit_price=10, unit="UN"),
        ],
    )

    async def normalize(order):
        return normalized_order(
            order.pedido,
            items=[
                normalized_order_item(
                    "MATERIAL HIDRAULICO",
                    quantity="2.5",
                    unit_price=20,
                    unit="M",
                ),
                normalized_order_item(
                    "PECA INDUSTRIAL",
                    quantity=2,
                    unit_price=10,
                    unit="UN",
                ),
            ],
            value=70,
        )

    monkeypatch.setattr(matcher, "_normalizar_pedido", normalize)

    result = await matcher.match(xml, [make_order(valor=70)])

    assert result["tipo"].value == "unico"
    assert result["scores"]["linhas"] == Decimal("1")


@pytest.mark.anyio
async def test_duplicate_objective_lines_require_manual_selection(monkeypatch):
    matcher = XMLMatcher(client=None, embedding_service=None)
    xml = SimpleNamespace(
        codigo_fornecedor="FOR001",
        valor_total_nfe=Decimal("20"),
        data_emissao=None,
        created_at=datetime(2026, 10, 20, tzinfo=timezone.utc),
        items=[
            make_xml_item("PRODUTO", quantity=1, unit_price=10),
            make_xml_item("PRODUTO", quantity=1, unit_price=10),
        ],
    )

    async def normalize(order):
        return normalized_order(
            order.pedido,
            items=[
                normalized_order_item("PRODUTO", quantity=1, unit_price=10),
                normalized_order_item("PRODUTO", quantity=1, unit_price=10),
            ],
            value=20,
        )

    monkeypatch.setattr(matcher, "_normalizar_pedido", normalize)

    result = await matcher.match(xml, [make_order(valor=20)])

    assert result["tipo"].value == "duvida"
    assert result["motivo"] == "LINHAS_AMBIGUAS"
    assert "pedido" not in result


@pytest.mark.anyio
async def test_fractional_quantities_are_compared_without_int_cast(monkeypatch):
    matcher = XMLMatcher(client=None, embedding_service=None)

    async def normalize(order):
        return normalized_order(
            order.pedido,
            value="8.75",
            quantity="2.5",
            unit_price="3.5",
        )

    monkeypatch.setattr(matcher, "_normalizar_pedido", normalize)
    xml = make_xml(quantity="2.5", unit_price="3.5", value_total="8.75")

    result = await matcher.match(xml, [make_order(valor="8.75")])

    assert result["tipo"].value == "unico"
    assert matcher.same_quantity(
        result={"quantidade": Decimal("2.5")},
        item=xml.items[0],
        threshold=Decimal("0.0001"),
    )


@pytest.mark.anyio
async def test_supplier_is_a_hard_match_constraint(monkeypatch):
    matcher = XMLMatcher(client=None, embedding_service=None)
    normalized_calls = []

    async def normalize(order):
        normalized_calls.append(order.pedido)
        return normalized_order(order.pedido)

    monkeypatch.setattr(matcher, "_normalizar_pedido", normalize)

    result = await matcher.match(
        make_xml(),
        [make_order(supplier="OTHER")],
    )

    assert result["tipo"].value == "nao_encontrado"
    assert result["motivo"] == "SEM_CANDIDATOS_DO_FORNECEDOR"
    assert normalized_calls == []


@pytest.mark.anyio
async def test_global_assignment_uses_objective_values_not_input_order():
    matcher = XMLMatcher(client=None, embedding_service=None)
    xml_ten = make_xml_item("PRODUTO A", quantity=1, unit_price=10)
    xml_twenty = make_xml_item("PRODUTO B", quantity=1, unit_price=20)
    order_twenty = MatchExtra(
        nome="DESCRICAO X",
        quantidade=1,
        valor_unitario=20,
        unidade="UN",
        linha=2000,
        item_referencia="P2",
    )
    order_ten = MatchExtra(
        nome="DESCRICAO Y",
        quantidade=1,
        valor_unitario=10,
        unidade="UN",
        linha=1000,
        item_referencia="P1",
    )

    assignments, issues = match_xml_items_to_order(
        [order_twenty, order_ten],
        [xml_ten, xml_twenty],
        matcher,
    )

    assert issues == []
    assert assignments[0] is xml_twenty
    assert assignments[1] is xml_ten


def test_identical_order_lines_block_ambiguous_xml_association():
    matcher = XMLMatcher(client=None, embedding_service=None)
    item = make_xml_item("PRODUTO", quantity=1, unit_price=10)
    results = [
        MatchExtra(
            nome="DESCRICAO GENERICA",
            quantidade=1,
            valor_unitario=10,
            unidade="UN",
            linha=1000,
            item_referencia="P1",
        ),
        MatchExtra(
            nome="DESCRICAO GENERICA",
            quantidade=1,
            valor_unitario=10,
            unidade="UN",
            linha=2000,
            item_referencia="P2",
        ),
    ]

    assignment = matcher.assign_items([item], results)
    assignments, issues = match_xml_items_to_order(results, [item], matcher)

    assert assignment["ambiguous"] is True
    assert assignments
    assert {issue["motivo"] for issue in issues} == {"LINHAS_AMBIGUAS"}


def test_issue_date_is_preferred_over_record_creation_date():
    matcher = XMLMatcher(client=None, embedding_service=None)
    emission_date = datetime(2026, 9, 1, 10, 30, tzinfo=timezone.utc)

    normalized = matcher._normalizar_nf(make_xml(data_emissao=emission_date))

    assert normalized["data"] == emission_date
    assert matcher._normalizar_nf(make_xml())["data"] == datetime(
        2026, 10, 20, tzinfo=timezone.utc
    )


def test_xml_item_schema_preserves_decimal_quantities():
    item = NFeItemSchema.from_extracted_data(
        {
            "codigo": "123",
            "descricao": "MATERIAL",
            "quantidade": "2.7500",
            "valor_unitario": "3.3333",
            "valor_total": "9.166575",
        }
    )

    assert item.quantidade == Decimal("2.7500")
    assert isinstance(item.quantidade, Decimal)


@pytest.mark.anyio
async def test_repository_persists_xml_issue_date(monkeypatch):
    class RepositorySession:
        def add(self, model):
            self.model = model

        async def flush(self):
            pass

    session = RepositorySession()
    repository = XMLImportRepository(session)
    emission_date = datetime(2026, 9, 1, 10, 30, tzinfo=timezone.utc)

    async def no_existing_xml(chave_nfe):
        return None

    monkeypatch.setattr(repository, "get_by_chave_nfe", no_existing_xml)
    schema = SimpleNamespace(
        chave_nfe="1" * 44,
        numero_nfe="123",
        serie_nfe="1",
        cnpj_emissor="43338797000144",
        razao_social_emissor="FORNECEDOR",
        valor_total_nfe=Decimal("100"),
        data_emissao=emission_date,
        razao_social_destinatario="DESTINATARIO",
        cnpj_destinatario="21373906634",
        tracking_id=1,
        codigo_fornecedor="FOR001",
        same_uf=True,
        estabelecimento="DM001",
        fornecedor_status="EXISTENTE",
    )

    model = await repository.create(schema)

    assert model.data_emissao == emission_date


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
        return [make_order()]

    monkeypatch.setattr(api, "get_order_by_cnpj_fornecedor", fake_page)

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
        return []

    monkeypatch.setattr(api, "get_order_by_cnpj_fornecedor", empty_page)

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
async def test_order_items_endpoint_returns_purchase_and_xml_fields(monkeypatch):
    api = __import__("app.modules.xml_import.api", fromlist=["*"])
    tracking = make_tracking()
    tracking.xml_import.items = [
        SimpleNamespace(
            product_code="789",
            product_description="TUBO PVC ESGOTO 150MM",
            quantity=Decimal("10"),
            unit="UN",
            unit_price=Decimal("25"),
            total_price=Decimal("250"),
            codigo_cfop="5102",
        )
    ]

    monkeypatch.setattr(
        api, "TrackingService", lambda session, client: FakeTrackingService(tracking)
    )

    async def correct_summary(cnpj, order_number, client):
        return make_order(order_number, valor=250)

    async def order_items(order_number, client):
        return [
            MatchExtra(
                nome="PECAS PARA VEICULO DE CARGA",
                quantidade=Decimal("10"),
                unidade="UN",
                valor_unitario=Decimal("25"),
                linha=1000,
                item_referencia="P1",
                codigo_fornecedor="FOR001",
                codigo_fiscal="5102",
            )
        ]

    monkeypatch.setattr(api, "get_order_summary_for_supplier", correct_summary)
    monkeypatch.setattr(api, "get_order_by_order_number", order_items)

    response = await api.get_purchase_order_items(
        xml_id=10,
        numero_pedido="PO001",
        session=FakeSession(),
        x3_client=None,
    )

    assert response.numero_pedido == "PO001"
    assert response.items[0].descricao == "PECAS PARA VEICULO DE CARGA"
    assert response.items[0].quantidade == Decimal("10")
    assert response.items[0].unidade == "UN"
    assert response.items[0].valor_unitario == Decimal("25")
    assert response.items[0].valor_total == Decimal("250")
    assert response.items[0].valor_total_calculado is True

    xml_items = map_xml_items(tracking.xml_import)
    assert xml_items[0].unidade == "UN"
    assert xml_items[0].valorTotal == 250
    assert xml_items[0].cfop == "5102"


@pytest.mark.anyio
async def test_order_items_endpoint_rejects_other_supplier(monkeypatch):
    api = __import__("app.modules.xml_import.api", fromlist=["*"])
    tracking = make_tracking()

    monkeypatch.setattr(
        api, "TrackingService", lambda session, client: FakeTrackingService(tracking)
    )

    async def wrong_summary(cnpj, order_number, client):
        return make_order(order_number, supplier="OTHER")

    monkeypatch.setattr(api, "get_order_summary_for_supplier", wrong_summary)

    with pytest.raises(HTTPException) as exc:
        await api.get_purchase_order_items(
            xml_id=10,
            numero_pedido="PO001",
            session=FakeSession(),
            x3_client=None,
        )

    assert exc.value.status_code == 404


@pytest.mark.anyio
async def test_order_items_endpoint_rejects_items_from_other_supplier(monkeypatch):
    api = __import__("app.modules.xml_import.api", fromlist=["*"])
    tracking = make_tracking()

    monkeypatch.setattr(
        api, "TrackingService", lambda session, client: FakeTrackingService(tracking)
    )

    async def correct_summary(cnpj, order_number, client):
        return make_order(order_number)

    async def wrong_items(order_number, client):
        return [
            MatchExtra(
                nome="PRODUTO",
                quantidade=Decimal("1"),
                valor_unitario=Decimal("10"),
                linha=1000,
                item_referencia="P1",
                codigo_fornecedor="OTHER",
            )
        ]

    monkeypatch.setattr(api, "get_order_summary_for_supplier", correct_summary)
    monkeypatch.setattr(api, "get_order_by_order_number", wrong_items)

    with pytest.raises(HTTPException) as exc:
        await api.get_purchase_order_items(
            xml_id=10,
            numero_pedido="PO001",
            session=FakeSession(),
            x3_client=None,
        )

    assert exc.value.status_code == 422


@pytest.mark.anyio
async def test_order_items_endpoint_handles_empty_order(monkeypatch):
    api = __import__("app.modules.xml_import.api", fromlist=["*"])
    tracking = make_tracking()

    monkeypatch.setattr(
        api, "TrackingService", lambda session, client: FakeTrackingService(tracking)
    )

    async def correct_summary(cnpj, order_number, client):
        return make_order(order_number)

    async def empty_items(order_number, client):
        return None

    monkeypatch.setattr(api, "get_order_summary_for_supplier", correct_summary)
    monkeypatch.setattr(api, "get_order_by_order_number", empty_items)

    with pytest.raises(HTTPException) as exc:
        await api.get_purchase_order_items(
            xml_id=10,
            numero_pedido="PO001",
            session=FakeSession(),
            x3_client=None,
        )

    assert exc.value.status_code == 404
    assert "não possui itens" in exc.value.detail


@pytest.mark.anyio
async def test_order_items_endpoint_handles_erp_timeout(monkeypatch):
    api = __import__("app.modules.xml_import.api", fromlist=["*"])
    tracking = make_tracking()

    monkeypatch.setattr(
        api, "TrackingService", lambda session, client: FakeTrackingService(tracking)
    )

    async def timeout(cnpj, order_number, client):
        raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(api, "get_order_summary_for_supplier", timeout)

    with pytest.raises(HTTPException) as exc:
        await api.get_purchase_order_items(
            xml_id=10,
            numero_pedido="PO001",
            session=FakeSession(),
            x3_client=None,
        )

    assert exc.value.status_code == 503


@pytest.mark.anyio
async def test_order_items_endpoint_requires_order_selection_status(monkeypatch):
    api = __import__("app.modules.xml_import.api", fromlist=["*"])
    tracking = make_tracking()
    tracking.status = FiscalDocumentStatus.ORDER_FOUND

    monkeypatch.setattr(
        api, "TrackingService", lambda session, client: FakeTrackingService(tracking)
    )

    with pytest.raises(HTTPException) as exc:
        await api.get_purchase_order_items(
            xml_id=10,
            numero_pedido="PO001",
            session=FakeSession(),
            x3_client=None,
        )

    assert exc.value.status_code == 409


@pytest.mark.anyio
async def test_order_items_endpoint_rejects_invalid_order_number(monkeypatch):
    api = __import__("app.modules.xml_import.api", fromlist=["*"])
    tracking = make_tracking()

    monkeypatch.setattr(
        api, "TrackingService", lambda session, client: FakeTrackingService(tracking)
    )

    with pytest.raises(HTTPException) as exc:
        await api.get_purchase_order_items(
            xml_id=10,
            numero_pedido="../outro-pedido",
            session=FakeSession(),
            x3_client=None,
        )

    assert exc.value.status_code == 422


def test_x3_item_parser_does_not_use_unconfirmed_total_fields_for_matching():
    items = parser_x3_to_product(
        {
            "$resources": [
                {
                    "POPLIN": "1000",
                    "ITMREF": "P1",
                    "PLMITMREF": "PECAS PARA VEICULO",
                    "QTYUOM": "2.5",
                    "GROPRI": "4",
                    "NETTOT": "10",
                    "STU": "UN",
                    "BPSNUM": "FOR001",
                }
            ]
        }
    )

    assert items[0].valor_total is None
    assert items[0].valor_total_visualizacao is None
    assert items[0].valor_total_comparacao is None
    assert items[0].quantidade == Decimal("2.5")


def test_purchase_order_view_uses_only_validated_visualization_total():
    api = __import__("app.modules.xml_import.api", fromlist=["*"])
    item = MatchExtra(
        nome="PRODUTO",
        quantidade=Decimal("10"),
        valor_unitario=Decimal("25"),
        valor_total=Decimal("999"),
        valor_total_visualizacao=Decimal("250"),
    )

    mapped = api._map_purchase_order_item(item)

    assert mapped.valor_total == Decimal("250")
    assert mapped.valor_total_calculado is False


@pytest.mark.anyio
async def test_erp_timeout_returns_service_unavailable(monkeypatch):
    api = __import__("app.modules.xml_import.api", fromlist=["*"])
    tracking = make_tracking()

    monkeypatch.setattr(
        api, "TrackingService", lambda session, client: FakeTrackingService(tracking)
    )

    async def timeout(**kwargs):
        raise httpx.ReadTimeout("timeout")

    monkeypatch.setattr(api, "get_order_by_cnpj_fornecedor", timeout)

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
    tracking.xml_import.items = [SimpleNamespace(id=1)]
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
    monkeypatch.setattr(api, "ApplicationSettingsService", EmptySettingsService)
    class CompleteManualAssociations:
        def __init__(self, session):
            pass

        async def list_by_xml_import(self, xml_import_id):
            return [SimpleNamespace(linha=1000)]

    monkeypatch.setattr(api, "MatchResultService", CompleteManualAssociations)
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
    assert tracking.automatic_order_match_blocked is True
    assert saved_orders[0]["purchase_order_data"] == "PO001"
    assert len(created_events) == 1
    assert created_events[0].event_type == "validate_selected_purchase_order"
    assert created_events[0].payload.purchase_order == "PO001"


@pytest.mark.anyio
async def test_manual_selection_rejects_missing_item_associations(monkeypatch):
    api = __import__("app.modules.xml_import.api", fromlist=["*"])
    tracking = make_tracking()
    tracking.xml_import.items = [SimpleNamespace(id=1)]

    monkeypatch.setattr(
        api, "TrackingService", lambda session, client: FakeTrackingService(tracking)
    )
    monkeypatch.setattr(api, "OutBoxService", FakeOutboxService)
    monkeypatch.setattr(api, "ApplicationSettingsService", EmptySettingsService)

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

    class IncompleteAssociations:
        def __init__(self, session):
            pass

        async def list_by_xml_import(self, xml_import_id):
            return []

    monkeypatch.setattr(api, "MatchResultService", IncompleteAssociations)
    monkeypatch.setattr(api, "get_order_summary_for_supplier", correct_summary)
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
    assert "Associe e salve todos os itens" in exc.value.detail


@pytest.mark.anyio
async def test_manual_selection_of_consumption_order_skips_item_associations(
    monkeypatch,
):
    api = __import__("app.modules.xml_import.api", fromlist=["*"])
    tracking = make_tracking()
    tracking.xml_import.items = [SimpleNamespace(id=1)]
    created_events = []
    saved_orders = []

    monkeypatch.setattr(
        api, "TrackingService", lambda session, client: FakeTrackingService(tracking)
    )

    class ConsumptionSettings:
        def __init__(self, session):
            pass

        async def get_consumption_cfops(self):
            return ["1556"]

    class FakeOutbox:
        def __init__(self, *args, **kwargs):
            pass

        async def create(self, event):
            created_events.append(event)

    class FakeOrderService:
        def __init__(self, *args, **kwargs):
            pass

        async def save_purchase_order(self, **kwargs):
            saved_orders.append(kwargs)

    class AssociationsMustNotRun:
        def __init__(self, session):
            raise AssertionError("Uso e consumo não exige associação individual")

    async def correct_summary(cnpj, order_number, client):
        return make_order(order_number)

    async def order_items(order_number, client):
        return [
            MatchExtra(
                nome="DESPESAS COPA",
                quantidade=1,
                valor_unitario=100,
                linha=1000,
                item_referencia="GENERICO",
                codigo_fornecedor="FOR001",
                codigo_fiscal="1556",
            )
        ]

    monkeypatch.setattr(api, "ApplicationSettingsService", ConsumptionSettings)
    monkeypatch.setattr(api, "OutBoxService", FakeOutbox)
    monkeypatch.setattr(api, "MatchResultService", AssociationsMustNotRun)
    monkeypatch.setattr(api, "get_order_summary_for_supplier", correct_summary)
    monkeypatch.setattr(api, "get_order_by_order_number", order_items)
    monkeypatch.setattr(
        "app.modules.purchase_order.service.PurchaseOrderService",
        FakeOrderService,
    )

    class FakeSession:
        def add(self, model):
            pass

        async def commit(self):
            pass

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
    assert saved_orders[0]["tipo_associacao"].value == "uso_consumo"
    assert created_events[0].event_type == "validate_selected_purchase_order"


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
async def test_order_candidates_are_ranked_globally_before_pagination(monkeypatch):
    api = __import__("app.modules.xml_import.api", fromlist=["*"])
    tracking = make_tracking()
    tracking.xml_import.items = [object(), object()]
    low = make_order("PO-LOW", valor=100)
    high = make_order("PO-HIGH", valor=200)

    monkeypatch.setattr(
        api, "TrackingService", lambda session, client: FakeTrackingService(tracking)
    )
    monkeypatch.setattr(api, "OutBoxService", FakeOutboxService)

    class FakeSettingsService:
        def __init__(self, session):
            pass

        async def get_consumption_cfops(self):
            return ["1556"]

    class FakeMatcher:
        score_minimo = Decimal("0.90")

        def __init__(self, *args, **kwargs):
            pass

        def _normalizar_nf(self, xml):
            return {}

        async def _normalizar_pedido(self, order):
            return {"raw": order, "itens": [{}]}

        def _score_candidates(self, nf, candidates):
            return [
                {
                    "raw": high,
                    "score": Decimal("0.95"),
                    "atribuicoes": [1, 2],
                    "itens": [{}, {}],
                    "linhas_incompativeis": False,
                },
                {
                    "raw": low,
                    "score": Decimal("0.40"),
                    "atribuicoes": [1],
                    "itens": [{}, {}],
                    "linhas_incompativeis": True,
                },
            ]

    async def supplier_orders(**kwargs):
        return [low, high]

    monkeypatch.setattr(api, "ApplicationSettingsService", FakeSettingsService)
    monkeypatch.setattr(api, "XMLMatcher", FakeMatcher)
    monkeypatch.setattr(api, "get_order_by_cnpj_fornecedor", supplier_orders)

    response = await api.list_purchase_orders(
        xml_id=10,
        page=1,
        page_size=1,
        cursor=None,
        session=FakeSession(),
        x3_client=None,
    )

    assert response.orders[0].numero == "PO-HIGH"
    assert response.orders[0].is_best_match is True
    assert response.has_more is True


@pytest.mark.anyio
async def test_consumption_financial_tie_marks_first_ranked_as_best(monkeypatch):
    api = __import__("app.modules.xml_import.api", fromlist=["*"])
    tracking = make_tracking()
    tracking.xml_import.items = [object()]
    first = make_order("PO002", valor=100)
    second = make_order("PO001", valor=100)

    monkeypatch.setattr(
        api, "TrackingService", lambda session, client: FakeTrackingService(tracking)
    )

    class FakeSettingsService:
        def __init__(self, session):
            pass

        async def get_consumption_cfops(self):
            return ["1556"]

    class FakeMatcher:
        score_minimo = Decimal("0.90")

        def __init__(self, *args, **kwargs):
            pass

        def _normalizar_nf(self, xml):
            return {}

        async def _normalizar_pedido(self, order):
            return {"raw": order, "itens": [{}]}

        def _score_candidates(self, nf, candidates):
            return [
                {
                    "raw": first,
                    "score": Decimal(1),
                    "score_valor": Decimal(1),
                    "atribuicoes": [],
                    "itens": [{}],
                    "linhas_incompativeis": False,
                    "modo_associacao": "uso_consumo",
                },
                {
                    "raw": second,
                    "score": Decimal(1),
                    "score_valor": Decimal(1),
                    "atribuicoes": [],
                    "itens": [{}],
                    "linhas_incompativeis": False,
                    "modo_associacao": "uso_consumo",
                },
            ]

    async def supplier_orders(**kwargs):
        return [second, first]

    monkeypatch.setattr(api, "ApplicationSettingsService", FakeSettingsService)
    monkeypatch.setattr(api, "XMLMatcher", FakeMatcher)
    monkeypatch.setattr(api, "get_order_by_cnpj_fornecedor", supplier_orders)

    response = await api.list_purchase_orders(
        xml_id=10,
        page=1,
        page_size=2,
        cursor=None,
        session=FakeSession(),
        x3_client=None,
    )

    assert response.orders[0].numero == "PO002"
    assert response.orders[0].is_best_match is True
    assert response.orders[0].match_status == "compatible"
    assert response.orders[0].modo_associacao == "uso_consumo"


def test_purchase_order_items_endpoint_is_available_via_http(monkeypatch):
    api = __import__("app.modules.xml_import.api", fromlist=["*"])
    tracking = make_tracking()
    app = FastAPI()
    app.include_router(api.router)

    app.dependency_overrides[api.get_session] = lambda: FakeSession()
    app.dependency_overrides[api.get_x3_client] = lambda: None
    monkeypatch.setattr(
        api, "TrackingService", lambda session, client: FakeTrackingService(tracking)
    )

    async def correct_summary(cnpj, order_number, client):
        return make_order(order_number)

    async def order_items(order_number, client):
        return [
            MatchExtra(
                nome="PECAS PARA VEICULO",
                quantidade=Decimal("10"),
                unidade="UN",
                valor_unitario=Decimal("10"),
                linha=1000,
                item_referencia="P1",
                codigo_fornecedor="FOR001",
            )
        ]

    monkeypatch.setattr(api, "get_order_summary_for_supplier", correct_summary)
    monkeypatch.setattr(api, "get_order_by_order_number", order_items)

    with TestClient(app) as client:
        response = client.get("/api/v1/xml/validacao/10/purchase-orders/PO001/items")

    assert response.status_code == 200
    payload = response.json()
    assert payload["numero_pedido"] == "PO001"
    assert payload["items"][0]["valor_total"] == "100"
    assert payload["items"][0]["valor_total_calculado"] is True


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

    monkeypatch.setattr(
        jobs,
        "match_xml_items_to_order",
        lambda *args: ({0: item}, []),
    )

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
async def test_identical_lines_stop_at_purchase_order_validation(monkeypatch):
    saved_matches = []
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
            saved_matches.append(kwargs)

    class FakeOutboxService:
        async def create(self, event):
            created_events.append(event)

    monkeypatch.setattr(jobs, "PurchaseOrderService", FakePurchaseOrderService)
    monkeypatch.setattr(jobs, "MatchResultService", FakeMatchResultService)

    xml_items = []
    for item_id in (1, 2):
        item = make_xml_item("PRODUTO", quantity=1, unit_price=10)
        item.id = item_id
        xml_items.append(item)

    xml_model = SimpleNamespace(id=5, status=None, items=xml_items)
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

    order_items = [
        MatchExtra(
            nome="PRODUTO",
            quantidade=1,
            valor_unitario=10,
            unidade="UN",
            linha=linha,
            item_referencia=f"P{index}",
            codigo_fornecedor="FOR001",
        )
        for index, linha in enumerate((1000, 2000), start=1)
    ]
    matcher = XMLMatcher(client=None, embedding_service=None)

    async def match_itens(payload):
        return order_items

    monkeypatch.setattr(matcher, "match_itens", match_itens)

    await jobs._validate_purchase_order(
        event=event,
        xml_import_model=xml_model,
        order="PO001",
        operacao_fiscal="133",
        matcher=matcher,
    )

    assert tracking.status == FiscalDocumentStatus.ORDER_SELECTION_PENDING
    assert saved_matches == []
    assert created_events == []


@pytest.mark.anyio
async def test_ambiguous_line_assignment_stops_before_side_effects(monkeypatch):
    saved_orders = []
    saved_matches = []
    created_events = []

    class FakePurchaseOrderService:
        def __init__(self, *args, **kwargs):
            pass

        async def save_purchase_order(self, **kwargs):
            saved_orders.append(kwargs)

    class FakeMatchResultService:
        def __init__(self, *args, **kwargs):
            pass

        async def save_match_result(self, **kwargs):
            saved_matches.append(kwargs)

    class FakeOutboxService:
        async def create(self, event):
            created_events.append(event)

    class FakeMatcher:
        async def match_itens(self, payload):
            return [
                MatchExtra(
                    nome="PRODUTO",
                    quantidade=Decimal("1"),
                    valor_unitario=Decimal("10"),
                    unidade="UN",
                    linha=1000,
                    item_referencia="P1",
                    codigo_fornecedor="FOR001",
                )
            ]

    monkeypatch.setattr(jobs, "PurchaseOrderService", FakePurchaseOrderService)
    monkeypatch.setattr(jobs, "MatchResultService", FakeMatchResultService)
    monkeypatch.setattr(
        jobs,
        "match_xml_items_to_order",
        lambda *args: ({}, [{"motivo": "LINHAS_AMBIGUAS"}]),
    )

    tracking = SimpleNamespace(
        id=10,
        status=None,
        tracking_code="DOC001",
        message=None,
    )
    xml_model = SimpleNamespace(
        id=5,
        status=None,
        items=[make_xml_item("PRODUTO", quantity=1, unit_price=10)],
    )
    event = SimpleNamespace(
        session=FakeSession(),
        tracking_model=tracking,
        x3_client=None,
        outbox_service=FakeOutboxService(),
    )

    await jobs._validate_purchase_order(
        event=event,
        xml_import_model=xml_model,
        order="PO001",
        operacao_fiscal="133",
        matcher=FakeMatcher(),
    )

    assert tracking.status == FiscalDocumentStatus.ORDER_SELECTION_PENDING
    assert saved_orders == []
    assert saved_matches == []
    assert created_events == []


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
    monkeypatch.setattr(jobs, "XMLMatcher", FakeMatcher)

    async def build_matcher(*args, **kwargs):
        return FakeMatcher()

    monkeypatch.setattr(jobs, "_build_matcher", build_matcher)

    async def supplier_orders(*args, **kwargs):
        return [make_order()]

    monkeypatch.setattr(jobs, "get_order_by_cnpj_fornecedor", supplier_orders)

    await jobs.find_purchase_order.__wrapped__(event)

    assert tracking.status == FiscalDocumentStatus.ORDER_SELECTION_PENDING
    assert created_events == []
