from __future__ import annotations

from typing import TYPE_CHECKING

import datetime
import re
from xml.etree.ElementTree import Element, SubElement, tostring

from app.core.soap.envelope import create_xml_envelope
from app.modules.xml_import.integrations.x3.util import to_text

from xml.etree import ElementTree as ET

from app.shared.util import brazil_now

if TYPE_CHECKING:
    from app.modules.xml_import.model import XMLImportItems, XMLImportModel


def extrair_codigo_faturamento(soap_xml: str) -> str | None:
    """
    Extrai o número da fatura da resposta SOAP do X3.

    Tenta:
    1. resultXml -> FLD NAME="NUM"
    2. messages -> texto (ex: "fatura NFFDM0012605/000021")
    """

    root = ET.fromstring(soap_xml)

    ns = {
        "soapenv": "http://schemas.xmlsoap.org/soap/envelope/",
        "wss": "http://www.adonix.com/WSS",
        "xsd": "http://www.w3.org/2001/XMLSchema",
    }

    # -------------------------------
    # 1. Tentativa padrão (resultXml)
    # -------------------------------
    result_xml_el = root.find(".//resultXml", ns)

    if result_xml_el is not None and result_xml_el.text:
        try:
            result_root = ET.fromstring(result_xml_el.text)

            for fld in result_root.findall(".//FLD"):
                if fld.attrib.get("NAME") == "NUM":
                    return fld.text
        except ET.ParseError:
            pass

    # --------------------------------------
    # 2. Fallback: buscar nos <message>
    # --------------------------------------
    messages = root.findall(".//message")

    for msg in messages:
        if not msg.text:
            continue

        # Exemplo: "Ref. registrada sobre fatura NFFDM0012605/000021"
        match = re.search(r"fatura\s+([A-Z0-9]+/\d+)", msg.text, re.IGNORECASE)
        if match:
            return match.group(1)

    return None


def build_ypih_from_invoice(
    *,
    invoice: "XMLImportModel",
    items: list["XMLImportItems"],
    codigo_recepcao: str,
    estabelecimento: str,
    tipo: str = "2",
    tipo_fatura: str = "NFE",
    codigo_operacao: str,
    obsadic: str = "",
) -> str:
    param = Element("PARAM")

    SubElement(param, "FLD", NAME="FCY").text = estabelecimento
    SubElement(param, "FLD", NAME="PIVTYP").text = tipo_fatura
    SubElement(param, "FLD", NAME="ACCDAT").text = brazil_now().strftime("%Y%m%d")
    SubElement(param, "FLD", NAME="BPR").text = invoice.codigo_fornecedor
    SubElement(param, "FLD", NAME="CODOPF").text = codigo_operacao
    SubElement(param, "FLD", NAME="NUMNFE").text = invoice.numero_nfe
    SubElement(param, "FLD", NAME="CHAVENFE").text = invoice.chave_nfe
    SubElement(param, "FLD", NAME="SERNFE").text = invoice.serie_nfe or "UN"
    SubElement(param, "FLD", NAME="BPRVCR").text = invoice.numero_nfe

    tab = SubElement(param, "TAB", ID="PIH3_2")

    for i, item in enumerate(items, start=1):
        lin = SubElement(tab, "LIN", NUM=str(i))
        SubElement(lin, "FLD", NAME="TYPORI").text = to_text(tipo)
        SubElement(lin, "FLD", NAME="NUMORI").text = to_text(codigo_recepcao)
        # SubElement(lin, "FLD", NAME="LINORI").text = to_text(item.match_result.linha)
        SubElement(lin, "FLD", NAME="LINORI").text = to_text(i * 1000)
        SubElement(lin, "FLD", NAME="XQCFOP").text = to_text(
            item.match_result.codigo_fiscal
        )
        SubElement(lin, "FLD", NAME="XQVARCFOP").text = to_text(
            item.match_result.variacao_codigo_fiscal
        )
        SubElement(lin, "FLD", NAME="XQCSTICMS").text = to_text(
            item.match_result.codigo_tributario_icms
        )
        SubElement(lin, "FLD", NAME="XQORIGEMICMS").text = (
            to_text(item.match_result.origem_icms)
            if item.match_result.origem_icms
            else "0"
        )
        SubElement(lin, "FLD", NAME="XQCSTIPI").text = to_text(
            item.match_result.codigo_tributario_ipi
        )
        SubElement(lin, "FLD", NAME="XQCSTPIS").text = to_text(
            item.match_result.codigo_tributario_pis
        )
        SubElement(lin, "FLD", NAME="XQCSTCOF").text = to_text(
            item.match_result.codigo_tributario_cofins
        )

    # grp = SubElement(param, "GRP", ID="PIH4_5") # Não está funcionando quando manda

    # SubElement(grp, "FLD", NAME="TOTLINAMT").text = to_text(item.total_price)
    SubElement(param, "FLD", NAME="OBSADIC").text = obsadic

    return tostring(param, encoding="utf-8", xml_declaration=False).decode()


def map_purchase_order_to_x3_xml(object_xml: str, public_name: str) -> str:
    return create_xml_envelope(
        data_xml=object_xml, public_name=public_name, environment="WSPOOLHOM"
    )
