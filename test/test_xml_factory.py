import pytest

from app.modules.xml_import.handlers.factory import XMLHandlerFactory
from app.modules.xml_import.handlers.nfe.handler import NFe55


@pytest.fixture
def nota_55_file():
    with open("test/examples/APROFISSIONAL FERRAMENTAS.xml", "rb") as f:
        return f.read().decode("utf-8")


@pytest.fixture
def nota_nao_55_file():
    with open("test/examples/XML_NFCOM_FATURA_533534997_ID_13646_UF_PR.xml", "rb") as f:
        return f.read().decode("utf-8")


def test_se_pega_o_handler_correto(nota_55_file):
    handler = XMLHandlerFactory.get_handler(nota_55_file)
    assert handler.__class__ == NFe55
