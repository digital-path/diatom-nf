from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.core.enums.pedido import YitfStatus
from app.core.enums.xml_import_status import XMLStatus
from app.modules.outbox.model import OutboxStatus
from app.modules.xml_import import api as xml_api
from app.modules.xml_import.schemas.edit import (
    YitfCorrectionRequest,
    XMLImportDataEditRequest,
    XMLImportItemEditSchema,
)
from app.modules.xml_import.service import XMLImportService


def make_payload(**overrides):
    data = {
        "requested_by": "admin.teste",
        "reason": "Correção operacional",
        "numero_nfe": "123",
        "serie_nfe": "1",
        "data_emissao": datetime(2026, 12, 1, tzinfo=timezone.utc),
        "razao_social_emissor": "FORNECEDOR TESTE",
        "cnpj_emissor": "12345678000199",
        "valor_total_nfe": Decimal("20.00"),
        "items": [
            XMLImportItemEditSchema(
                id=1,
                product_code="789",
                product_description="PRODUTO CORRIGIDO",
                quantity=Decimal("2"),
                unit="UN",
                unit_price=Decimal("10"),
                total_price=Decimal("20"),
                codigo_cfop="5102",
            )
        ],
    }
    data.update(overrides)
    return XMLImportDataEditRequest(**data)


def make_models():
    item = SimpleNamespace(
        id=1,
        product_code="789",
        product_description="PRODUTO ORIGINAL",
        quantity=Decimal("1"),
        unit="UN",
        unit_price=Decimal("10"),
        total_price=Decimal("10"),
        codigo_cfop="5102",
    )
    xml_import = SimpleNamespace(
        id=5,
        numero_nfe="123",
        serie_nfe="1",
        data_emissao=datetime(2026, 12, 1, tzinfo=timezone.utc),
        razao_social_emissor="FORNECEDOR TESTE",
        cnpj_emissor="12345678000199",
        valor_total_nfe=Decimal("10"),
        codigo_fornecedor="FOR001",
        fornecedor_status=None,
        status=XMLStatus.VALIDADO,
        items=[item],
    )
    return xml_import, item


@pytest.mark.anyio
async def test_xml_edit_persists_items_invalidates_association_and_audits():
    xml_import, item = make_models()
    deleted = []
    audits = []

    class FakeRepo:
        async def delete_match_results(self, *, xml_import_id, item_ids):
            deleted.append((xml_import_id, item_ids))
            return 1

        async def create_change_audit(self, **kwargs):
            audits.append(kwargs)
            return SimpleNamespace(id=9)

    class FakeSession:
        def add(self, model):
            pass

    service = XMLImportService(FakeSession(), client=None)
    service.repo = FakeRepo()

    audit, changed_fields = await service.update_administrative_data(
        xml_import=xml_import,
        tracking_id=10,
        payload=make_payload(),
    )

    assert audit.id == 9
    assert item.product_description == "PRODUTO CORRIGIDO"
    assert item.quantity == Decimal("2")
    assert xml_import.valor_total_nfe == Decimal("20.00")
    assert xml_import.status == XMLStatus.PENDENTE
    assert deleted == [(5, None)]
    assert "items.1.product_description" in changed_fields
    assert audits[0]["old_values"]["items"]["1"]["product_description"] == (
        "PRODUTO ORIGINAL"
    )


@pytest.mark.anyio
async def test_xml_edit_rejects_inconsistent_item_total():
    xml_import, _ = make_models()
    service = XMLImportService(SimpleNamespace(), client=None)
    payload = make_payload(
        items=[
            XMLImportItemEditSchema(
                id=1,
                product_code="789",
                product_description="PRODUTO",
                quantity=Decimal("2"),
                unit="UN",
                unit_price=Decimal("10"),
                total_price=Decimal("19.99"),
                codigo_cfop="5102",
            )
        ]
    )

    with pytest.raises(ValueError, match="difere do total"):
        await service.update_administrative_data(
            xml_import=xml_import,
            tracking_id=10,
            payload=payload,
        )


@pytest.mark.anyio
async def test_xml_edit_blocks_when_processing_is_active(monkeypatch):
    tracking = SimpleNamespace(
        id=10,
        reception=None,
        billing=None,
        status=FiscalDocumentStatus.ORDER_FOUND,
        xml_import=SimpleNamespace(id=5, cnpj_emissor="123"),
    )

    async def get_tracking(**kwargs):
        return tracking

    class FakeEventRepository:
        def __init__(self, session):
            pass

        async def list_by_tracking_ids(self, ids):
            return [SimpleNamespace(status=OutboxStatus.PROCESSING)]

    class FakeSession:
        pass

    monkeypatch.setattr(xml_api, "_get_tracking", get_tracking)
    monkeypatch.setattr(xml_api, "OutBoxEventRepository", FakeEventRepository)

    with pytest.raises(HTTPException) as exc:
        await xml_api.update_xml_data(
            xml_id=10,
            payload=make_payload(),
            session=FakeSession(),
            x3_client=None,
            _admin=None,
        )

    assert exc.value.status_code == 409


@pytest.mark.anyio
async def test_xml_edit_endpoint_schedules_revalidation(monkeypatch):
    tracking = SimpleNamespace(
        id=10,
        tracking_code="DOC001",
        reception=None,
        billing=None,
        status=FiscalDocumentStatus.ORDER_SELECTION_PENDING,
        purchase_order=None,
        message=None,
        xml_import=SimpleNamespace(
            id=5,
            cnpj_emissor="12345678000199",
        ),
    )
    created = []

    async def get_tracking(**kwargs):
        return tracking

    class FakeEventRepository:
        def __init__(self, session):
            pass

        async def list_by_tracking_ids(self, ids):
            return []

    class FakeXMLImportService:
        def __init__(self, session, client):
            pass

        async def update_administrative_data(self, **kwargs):
            return SimpleNamespace(id=90), ["numero_nfe"]

    class FakeOutboxService:
        def __init__(self, session, client):
            pass

        async def create(self, event):
            created.append(event)
            return SimpleNamespace(id=91)

    class FakeSession:
        def add(self, model):
            pass

        async def commit(self):
            pass

    monkeypatch.setattr(xml_api, "_get_tracking", get_tracking)
    monkeypatch.setattr(xml_api, "OutBoxEventRepository", FakeEventRepository)
    monkeypatch.setattr(xml_api, "XMLImportService", FakeXMLImportService)
    monkeypatch.setattr(xml_api, "OutBoxService", FakeOutboxService)

    response = await xml_api.update_xml_data(
        xml_id=10,
        payload=make_payload(),
        session=FakeSession(),
        x3_client=None,
        _admin=None,
    )

    assert response.audit_id == 90
    assert response.revalidation_event_id == 91
    assert created[0].event_type == "find_purchase_order"
    assert created[0].payload.requested_by == "admin.teste"


@pytest.mark.anyio
async def test_yitf_correction_is_persisted_without_sending_to_erp(monkeypatch):
    match_result = SimpleNamespace(
        item_referencia="OLD001",
        nome="ARTIGO ANTIGO",
        yitf_status=YitfStatus.ERROR,
        yitf_error="falha",
        yitf_updated_at=None,
    )
    item = SimpleNamespace(id=1, product_description="ARTIGO")
    tracking = SimpleNamespace(
        id=10,
        status=FiscalDocumentStatus.ERROR,
        purchase_order=SimpleNamespace(was_created=False),
        message=None,
        xml_import=SimpleNamespace(
            id=5,
            estabelecimento="DM001",
            items=[item],
        ),
    )
    audits = []

    async def get_tracking(**kwargs):
        return tracking

    class FakeMatchResultService:
        def __init__(self, session):
            pass

        async def get_by_item(self, item_id):
            return match_result

    class FakeImportRepository:
        def __init__(self, session):
            pass

        async def create_change_audit(self, **kwargs):
            audits.append(kwargs)
            return SimpleNamespace(id=33)

    class FakeSession:
        def add(self, model):
            pass

        async def commit(self):
            pass

    monkeypatch.setattr(xml_api, "_get_tracking", get_tracking)
    monkeypatch.setattr(xml_api, "MatchResultService", FakeMatchResultService)
    monkeypatch.setattr(xml_api, "XMLImportRepository", FakeImportRepository)

    response = await xml_api.correct_yitf_data(
        xml_id=10,
        item_id=1,
        payload=YitfCorrectionRequest(
            requested_by="admin.teste",
            reason="Chave correta",
            itmref="10001",
            stofcy="DM001",
            description="ARTIGO CORRIGIDO",
        ),
        session=FakeSession(),
        x3_client=None,
        _admin=None,
    )

    assert response.audit_id == 33
    assert match_result.item_referencia == "10001"
    assert match_result.yitf_status == YitfStatus.PENDING
    assert match_result.yitf_error is None
    assert audits[0]["old_values"]["yitf"]["itmref"] == "OLD001"


def test_xml_editing_ui_exposes_items_edit_and_audit_history():
    from pathlib import Path

    template = Path("app/templates/validacao.html").read_text()
    javascript = Path("app/static/js/validacao.js").read_text()

    assert "xml-edit-items-table" in template
    assert "Editar dados" in template
    assert "xmlEditModalOverlay" in template
    assert "renderEditHistory" in javascript
    assert "submitXmlEdit" in javascript
