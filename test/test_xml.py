from io import BytesIO
from pathlib import Path
from types import SimpleNamespace

import pytest
from starlette.datastructures import UploadFile

# from app.modules.xml_import.handlers.nfe.handler import NFe55


from app.modules.billing.integrations.x3.mapper import extrair_codigo_faturamento
from app.modules.xml_import import api as xml_api
from app.modules.xml_import.exceptions.exceptions import XmlAlreadyExistsException


def test_extrair_codigo_faturamento():
    fixture = Path("response_billing.xml")
    if not fixture.exists():
        pytest.skip("response_billing.xml não está disponível no workspace")
    with fixture.open() as f:
        numero = extrair_codigo_faturamento(f.read())
        assert numero


@pytest.mark.anyio
async def test_duplicate_xml_returns_simple_user_message(monkeypatch):
    duplicate_name = "35261144669141000177550010000839511853794753.xml"
    file = UploadFile(
        filename=duplicate_name,
        file=BytesIO(b"<nfeProc/>"),
        headers={"content-type": "application/xml"},
    )

    class FakeTrackingService:
        def __init__(self, session, client):
            pass

        async def create(self, method_payment):
            return SimpleNamespace(id=1, tracking_code="DOC001")

    class FakeXMLImportService:
        def __init__(self, session, client):
            pass

        async def create_xml_import(self, schema):
            raise XmlAlreadyExistsException("XML já cadastrado.")

    class FakeSession:
        async def commit(self):
            pass

    monkeypatch.setattr(xml_api, "TrackingService", FakeTrackingService)
    monkeypatch.setattr(xml_api, "XMLImportService", FakeXMLImportService)

    result = await xml_api.import_xml(
        file=file,
        metadata='{"nome":"nota.xml","dados_xml":{"chave":"123"}}',
        pago_cartao_credito="false",
        session=FakeSession(),
        x3_client=None,
        schema=SimpleNamespace(tracking_id=None),
    )

    assert result == {
        "success": False,
        "message": "Esta nota fiscal já está cadastrada no sistema.",
        "filename": duplicate_name,
        "metadata": {},
        "warning": True,
    }

# @pytest.fixture
# def nota_55_file():
#     with open("test/examples/APROFISSIONAL FERRAMENTAS.xml", "rb") as f:
#         return f.read().decode("utf-8")


# @pytest.fixture
# def nota_nao_55_file():
#     with open("test/examples/XML_NFCOM_FATURA_533534997_ID_13646_UF_PR.xml", "rb") as f:
#         return f.read().decode("utf-8")


# def test_se_pode_lidar_com_nfe_tipo_55(nota_55_file):
#     handler = NFe55(nota_55_file)
#     assert handler.can_handle()


# def test_se_da_erro_quando_nao_pode_lidar_com_nfe_tipo_55(nota_nao_55_file):
#     handler = NFe55(nota_nao_55_file)
#     assert not handler.can_handle()


# def test_extrair_dados_nfe_55(nota_55_file):
#     handler = NFe55(nota_55_file)
#     dados = handler.extract()
#     assert dados


# def test_raise_erro_quando_nao_pode_extrair_dados_nfe_55(nota_nao_55_file):
#     handler = NFe55(nota_nao_55_file)
#     with pytest.raises(ValueError):
#         handler.extract()
