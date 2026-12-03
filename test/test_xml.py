from pathlib import Path

import pytest

# from app.modules.xml_import.handlers.nfe.handler import NFe55


from app.modules.billing.integrations.x3.mapper import extrair_codigo_faturamento


def test_extrair_codigo_faturamento():
    fixture = Path("response_billing.xml")
    if not fixture.exists():
        pytest.skip("response_billing.xml não está disponível no workspace")
    with fixture.open() as f:
        numero = extrair_codigo_faturamento(f.read())
        assert numero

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
