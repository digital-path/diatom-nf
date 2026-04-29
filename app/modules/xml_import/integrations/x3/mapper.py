from __future__ import annotations

import datetime
from xml.etree.ElementTree import Element, SubElement, tostring

from app.core.soap.envelope import create_xml_envelope
from app.modules.purchase_order.model import PurchaseOrderModel
from app.modules.xml_import.model import XMLImportItems, XMLImportModel


def build_ypth_from_purchase_orders(
    *,
    items: XMLImportItems,
    xml_import: XMLImportModel,
    purchase_order: PurchaseOrderModel,
    codpf: str,
    prhfcy: str = "DM001",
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
    SubElement(param, "FLD", NAME="PRHFCY").text = prhfcy
    SubElement(param, "FLD", NAME="BPSNUM").text = xml_import.codigo_fornecedor

    # Usa a data do primeiro pedido

    SubElement(param, "FLD", NAME="RCPDAT").text = datetime.datetime.now().strftime(
        "%Y%m%d"
    )

    # CODOPF → normalmente igual em todas as linhas
    first_line = codpf
    SubElement(param, "FLD", NAME="CODOPF").text = str(first_line)

    SubElement(param, "FLD", NAME="NUMNFE").text = xml_import.numero_nfe
    SubElement(param, "FLD", NAME="SERNFE").text = xml_import.serie_nfe
    SubElement(param, "FLD", NAME="CHAVENFE").text = xml_import.chave_nfe
    SubElement(param, "FLD", NAME="CUR").text = cur

    # Tabela
    tab = SubElement(param, "TAB", ID="PTH1_2")

    for item in items:
        lin = SubElement(tab, "LIN", NUM=str(item.match_result.linha))

        SubElement(lin, "FLD", NAME="POHNUM").text = purchase_order.order
        SubElement(lin, "FLD", NAME="POPLIN").text = str(item.match_result.linha * 1000)
        SubElement(lin, "FLD", NAME="XQCFOP").text = str(
            item.match_result.codigo_fiscal
        )
        SubElement(lin, "FLD", NAME="XQCSTICMS").text = str(
            item.match_result.codigo_tributario_icms
        )
        SubElement(lin, "FLD", NAME="XQCSTPIS").text = str(
            item.match_result.codigo_tributario_pis
        )
        SubElement(lin, "FLD", NAME="XQCSTCOF").text = str(
            item.match_result.codigo_tributario_cofins
        )
        SubElement(lin, "FLD", NAME="XQORIGEMICMS").text = str(
            item.match_result.origem_icms
        )
        SubElement(lin, "FLD", NAME="XQVARCFOP").text = str(
            item.match_result.variacao_codigo_fiscal
        )
        SubElement(lin, "FLD", NAME="QTYUOM").text = str(
            item.match_result.quantidade
        )

    SubElement(param, "FLD", NAME="OBSADIC").text = obsadic

    return tostring(param, encoding="utf-8", xml_declaration=False).decode()


def map_purchase_order_to_x3_xml(object_xml: str, public_name: str) -> str:
    return create_xml_envelope(
        data_xml=object_xml, public_name=public_name, environment="WSPOOLHOM"
    )
