from __future__ import annotations

import datetime
from typing import Any
from xml.etree.ElementTree import Element, SubElement, tostring

from app.core.soap.envelope import create_xml_envelope
from app.modules.purchase_order.model import PurchaseOrderModel
from app.modules.xml_import.integrations.x3.util import to_text
from app.modules.xml_import.model import XMLImportItems, XMLImportModel
from app.shared.util import brazil_now


def transform_xml(value: Any) -> str:
    # Implementação de transformação, se necessário
    if value is None:
        return ""
    return str(value).strip()


def build_ypth_from_purchase_orders(
    *,
    items: XMLImportItems,
    xml_import: XMLImportModel,
    purchase_order: PurchaseOrderModel,
    codpf: str,
    estabelecimento: str,
    cur: str = "BRL",
    obsadic: str = "",
) -> str:
    """
    Gera  o objectXml da recepção (PARAM) do YPTH a partir de PurchaseOrderModel + lines.

    Espera que cada PurchaseOrderModel tenha:
      - numero_pedido
      - created_at
      - lines[] com:
          - numero_linha
          - codigo_operacao
          - codigo_cfop
          - codigo_icms
    """

    param = Element("PARAM")

    # Cabeçalho
    SubElement(param, "FLD", NAME="PRHFCY").text = estabelecimento
    SubElement(param, "FLD", NAME="BPSNUM").text = xml_import.codigo_fornecedor

    # Usa a data do primeiro pedido

    SubElement(param, "FLD", NAME="RCPDAT").text = brazil_now().strftime("%Y%m%d")

    # CODOPF → normalmente igual em todas as linhas
    first_line = codpf
    SubElement(param, "FLD", NAME="CODOPF").text = str(first_line)

    SubElement(param, "FLD", NAME="NUMNFE").text = transform_xml(xml_import.numero_nfe)
    SubElement(param, "FLD", NAME="SERNFE").text = transform_xml(xml_import.serie_nfe)
    SubElement(param, "FLD", NAME="CHAVENFE").text = transform_xml(xml_import.chave_nfe)
    SubElement(param, "FLD", NAME="CUR").text = transform_xml(cur)

    # Tabela
    tab = SubElement(param, "TAB", ID="PTH1_2")

    for i, item in enumerate(items):
        lin = SubElement(tab, "LIN", NUM=str(i + 1))

        SubElement(lin, "FLD", NAME="POHNUM").text = transform_xml(purchase_order.order)
        SubElement(lin, "FLD", NAME="POPLIN").text = transform_xml(
            item.match_result.linha * 1000
        )  # Ajuste para multiplicar a linha por 1000
        SubElement(lin, "FLD", NAME="XQCFOP").text = transform_xml(
            item.match_result.codigo_fiscal
        )
        SubElement(lin, "FLD", NAME="XQCSTICMS").text = transform_xml(
            item.match_result.codigo_tributario_icms
        )
        SubElement(lin, "FLD", NAME="XQCSTPIS").text = transform_xml(
            item.match_result.codigo_tributario_pis
        )
        SubElement(lin, "FLD", NAME="XQCSTCOF").text = transform_xml(
            item.match_result.codigo_tributario_cofins
        )
        SubElement(lin, "FLD", NAME="XQORIGEMICMS").text = transform_xml(
            item.match_result.origem_icms or "0"
        )
        SubElement(lin, "FLD", NAME="XQVARCFOP").text = transform_xml(
            item.match_result.variacao_codigo_fiscal
        )
        SubElement(lin, "FLD", NAME="QTYUOM").text = transform_xml(
            to_text(item.quantity)
        )

    SubElement(param, "FLD", NAME="OBSADIC").text = obsadic

    return tostring(param, encoding="utf-8", xml_declaration=False).decode()


def map_purchase_order_to_x3_xml(object_xml: str, public_name: str) -> str:
    return create_xml_envelope(
        data_xml=object_xml, public_name=public_name, environment="WSPOOLHOM"
    )
