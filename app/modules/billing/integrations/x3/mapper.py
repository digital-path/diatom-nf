from __future__ import annotations

import datetime
from xml.etree.ElementTree import Element, SubElement, tostring

from app.core.soap.envelope import create_xml_envelope
from app.modules.xml_import.integrations.x3.util import to_text
from app.modules.xml_import.model import XMLImportItems, XMLImportModel

from xml.etree import ElementTree as ET


def extrair_codigo_faturamento(soap_xml: str) -> dict[str, str] | None:
    """
    Extrai da resposta SOAP do X3:

    - PTHNUM

    Retorna None se não conseguir encontrar o XML interno.
    """

    root = ET.fromstring(soap_xml)

    ns = {
        "soapenv": "http://schemas.xmlsoap.org/soap/envelope/",
        "wss": "http://www.adonix.com/WSS",
        "xsd": "http://www.w3.org/2001/XMLSchema",
    }

    result_xml_el = root.find(".//resultXml", ns)
    if result_xml_el is None or not result_xml_el.text:
        return None

    result_root = ET.fromstring(result_xml_el.text)

    for fld in result_root.findall(".//FLD"):
        if fld.attrib.get("NAME") == "NUM":
            return fld.text


def build_ypih_from_invoice(
    *,
    invoice: XMLImportModel,
    items: list[XMLImportItems],
    codigo_recepcao: str,
    estabelecimento: str = "DM001",
    tipo: str = "2",
    tipo_fatura: str = "NFE",
    codigo_operacao: str = "131",
    obsadic: str = "",
) -> str:
    param = Element("PARAM")

    SubElement(param, "FLD", NAME="FCY").text = estabelecimento
    SubElement(param, "FLD", NAME="PIVTYP").text = tipo_fatura
    SubElement(param, "FLD", NAME="ACCDAT").text = datetime.datetime.now().strftime(
        "%Y%m%d"
    )
    SubElement(param, "FLD", NAME="BPR").text = invoice.codigo_fornecedor
    SubElement(param, "FLD", NAME="CODOPF").text = codigo_operacao
    SubElement(param, "FLD", NAME="NUMNFE").text = invoice.numero_nfe
    SubElement(param, "FLD", NAME="CHAVENFE").text = invoice.chave_nfe
    SubElement(param, "FLD", NAME="SERNFE").text = invoice.serie_nfe or "UN"
    SubElement(param, "FLD", NAME="BPRVCR").text = invoice.numero_nfe

    tab = SubElement(param, "TAB", ID="PIH3_2")

    for item in items:
        lin = SubElement(tab, "LIN", NUM=str(int(item.match_result.linha)))
        SubElement(lin, "FLD", NAME="TYPORI").text = to_text(tipo)
        SubElement(lin, "FLD", NAME="NUMORI").text = to_text(codigo_recepcao)
        SubElement(lin, "FLD", NAME="LINORI").text = to_text(int(item.match_result.linha) * 1000)
        SubElement(lin, "FLD", NAME="XQCFOP").text = to_text(item.match_result.codigo_fiscal)
        SubElement(lin, "FLD", NAME="XQCSTICMS").text = to_text(
            item.match_result.codigo_tributario_icms
        )
        SubElement(lin, "FLD", NAME="XQORIGEMICMS").text = to_text(item.match_result.origem_icms)
        SubElement(lin, "FLD", NAME="XQCSTIPI").text = to_text(
            item.match_result.codigo_tributario_ipi
        )
        SubElement(lin, "FLD", NAME="XQCSTPIS").text = to_text(
            item.match_result.codigo_tributario_pis
        )
        SubElement(lin, "FLD", NAME="XQCSTCOF").text = to_text(
            item.match_result.codigo_tributario_cofins
        )

    SubElement(param, "FLD", NAME="OBSADIC").text = obsadic

    return tostring(param, encoding="utf-8", xml_declaration=False).decode()


def map_purchase_order_to_x3_xml(object_xml: str, public_name: str) -> str:
    return create_xml_envelope(
        data_xml=object_xml, public_name=public_name, environment="WSPOOLHOM"
    )
