from datetime import datetime
from decimal import Decimal
from xml.etree.ElementTree import Element, SubElement, tostring

from app.core.soap.envelope import create_xml_envelope
from app.modules.purchase_order.integrations.x3.util import to_text
from app.modules.purchase_order.schemas.x3 import ProductX3Schema
from app.modules.xml_import.model import XMLImportItems
from app.shared.util import brazil_now


def mount_xml(product_name: ProductX3Schema, tipo_produto: str) -> str:
    param = Element("PARAM")
    SubElement(param, "FLD", NAME="TCLCOD").text = product_name.registro_material
    SubElement(param, "FLD", NAME="DES1AXX").text = product_name.descricao
    SubElement(param, "FLD", NAME="ACCCOD").text = product_name.codigo_conta
    SubElement(param, "FLD", NAME="PLMITMREF").text = product_name.item_referencia
    SubElement(param, "FLD", NAME="XQOICMSC").text = product_name.icms_st
    SubElement(param, "FLD", NAME="STU").text = tipo_produto
    SubElement(param, "FLD", NAME="PUU").text = tipo_produto
    SubElement(param, "FLD", NAME="SAU").text = tipo_produto
    SubElement(param, "FLD", NAME="SSU").text = tipo_produto
    SubElement(param, "FLD", NAME="EEU").text = tipo_produto
    SubElement(param, "FLD", NAME="XQNCMCOD").text = product_name.ncm

    return tostring(param, encoding="utf-8", xml_declaration=False).decode()


def build_ypoh_object_xml(
    *,
    bpsnum: str,
    lines: list[XMLImportItems],
    codopf: str,
    fcy: str,
    yreq: str = "TI",
    obsadic: str = "",
) -> str:
    param = Element("PARAM")

    SubElement(param, "FLD", NAME="POHFCY").text = fcy
    SubElement(param, "FLD", NAME="ORDDAT").text = brazil_now().strftime("%Y%m%d")
    SubElement(param, "FLD", NAME="BPSNUM").text = bpsnum
    SubElement(param, "FLD", NAME="XQCODOPF").text = codopf
    SubElement(param, "FLD", NAME="YREQ").text = yreq

    tab = SubElement(param, "TAB", ID="POH2_1")

    for idx, line in enumerate(lines, start=1):
        lin = SubElement(tab, "LIN", NUM=str(idx))

        try:
            quantidade = line.match_result.quantidade
            if isinstance(quantidade, Decimal):
                quantidade = f"{quantidade:.2f}"
        except AttributeError:
            raise ValueError(
                f"Quantidade inválida para o item {line.product_description}"
            )

        SubElement(lin, "FLD", NAME="ITMREF").text = str(
            line.match_result.item_referencia
        )
        SubElement(lin, "FLD", NAME="QTYUOM").text = str(quantidade)

        price = line.match_result.valor_unitario
        if isinstance(price, Decimal):
            price = f"{price:.2f}"

        SubElement(lin, "FLD", NAME="GROPRI").text = str(price)

    SubElement(param, "FLD", NAME="OBSADIC").text = obsadic

    return tostring(param, encoding="utf-8", xml_declaration=True).decode()


def map_purchase_order_to_x3_xml(object_xml: str) -> str:
    return create_xml_envelope(
        data_xml=object_xml, public_name="YPOH", environment="WSPOOLHOM"
    )


def build_ygerapedc_object_xml(
    *,
    pedido: str,
) -> str:
    param = Element("PARAM")
    SubElement(param, "FLD", NAME="ENCCOMPRA").text = pedido
    return tostring(param, encoding="utf-8", xml_declaration=True).decode()


def map_get_purchase_order_to_x3_xml(object_xml: str) -> str:
    return create_xml_envelope(
        data_xml=object_xml, public_name="YGERAPEDC", environment="WSPOOLHOM"
    )


def build_ypih_from_invoice(
    *,
    invoice,
    estabelecimento: str,
    codigo_operacao: str,
    tipo: str = "2",
    tipo_fatura: str = "NFE",
    obsadic: str = "",
) -> str:
    param = Element("PARAM")

    SubElement(param, "FLD", NAME="FCY").text = estabelecimento
    SubElement(param, "FLD", NAME="PIVTYP").text = tipo_fatura
    SubElement(param, "FLD", NAME="ACCDAT").text = datetime.now().strftime("%Y%m%d")
    SubElement(param, "FLD", NAME="BPR").text = invoice.supplier.code
    SubElement(param, "FLD", NAME="CODOPF").text = codigo_operacao
    SubElement(param, "FLD", NAME="NUMNFE").text = invoice.xml_invoices[0].num_nfe
    SubElement(param, "FLD", NAME="CHAVENFE").text = invoice.xml_invoices[0].chave_nfe
    SubElement(param, "FLD", NAME="SERNFE").text = (
        invoice.xml_invoices[0].ser_nfe or "UN"
    )
    SubElement(param, "FLD", NAME="BPRVCR").text = invoice.xml_invoices[0].num_nfe

    tab = SubElement(param, "TAB", ID="PIH3_2")

    for item in invoice.lines:
        lin = SubElement(tab, "LIN", NUM=str(int(item.numero_linha)))
        SubElement(lin, "FLD", NAME="TYPORI").text = to_text(tipo)
        SubElement(lin, "FLD", NAME="NUMORI").text = to_text(invoice.receipt.pthnum)
        SubElement(lin, "FLD", NAME="LINORI").text = to_text(item.numero_linha * 1000)
        SubElement(lin, "FLD", NAME="XQCFOP").text = to_text(item.codigo_cfop)
        SubElement(lin, "FLD", NAME="XQCSTICMS").text = to_text(item.codigo_icms)
        SubElement(lin, "FLD", NAME="XQORIGEMICMS").text = to_text(item.origem_icms)
        SubElement(lin, "FLD", NAME="XQCSTIPI").text = to_text(
            item.codigo_tributario_ipi
        )
        SubElement(lin, "FLD", NAME="XQCSTPIS").text = to_text(
            item.codigo_tributario_pis
        )
        SubElement(lin, "FLD", NAME="XQCSTCOF").text = to_text(
            item.codigo_tributario_cofins
        )

    SubElement(param, "FLD", NAME="OBSADIC").text = obsadic

    return tostring(param, encoding="utf-8", xml_declaration=False).decode()


def product_to_x3_param_xml(product_name: ProductX3Schema, tipo_produto: str) -> str:
    """Cria o XML de envio do produto para o X3"""
    xml_paramns = mount_xml(product_name, tipo_produto=tipo_produto)
    return create_xml_envelope(
        data_xml=xml_paramns,
        public_name="YITM",
    )


def build_yitf_object_xml(*, itmref: str, stofcy: str) -> str:
    """
    Monta o ``objectXml`` que associa um artigo ao estabelecimento no X3.

    Args:
        itmref: Código do artigo retornado pela consulta/YITM.
        stofcy: Código do estabelecimento da NF-e.

    Returns:
        str: XML ``PARAM`` aceito pela representação ``YITF``.

    Raises:
        ValueError: Quando o artigo ou o estabelecimento está vazio.
    """
    item_code = str(itmref or "").strip()
    site_code = str(stofcy or "").strip()
    if not item_code:
        raise ValueError("YITF exige um ITMREF válido")
    if not site_code:
        raise ValueError("YITF exige um STOFCY válido")

    param = Element("PARAM")
    SubElement(param, "FLD", NAME="ITMREF").text = item_code
    SubElement(param, "FLD", NAME="STOFCY").text = site_code

    return tostring(param, encoding="utf-8", xml_declaration=False).decode()


def product_to_yitf_param_xml(*, itmref: str, stofcy: str) -> str:
    """
    Monta o envelope SOAP da associação de artigo ao estabelecimento.

    Args:
        itmref: Código do artigo no X3.
        stofcy: Código do estabelecimento no X3.

    Returns:
        str: Envelope completo para a representação ``YITF``.
    """
    object_xml = build_yitf_object_xml(itmref=itmref, stofcy=stofcy)
    return create_xml_envelope(data_xml=object_xml, public_name="YITF")
