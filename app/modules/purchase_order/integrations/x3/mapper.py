from datetime import datetime
from decimal import Decimal
from xml.etree.ElementTree import Element, SubElement, tostring

from app.core.soap.envelope import create_xml_envelope
from app.modules.purchase_order.integrations.x3.util import to_text
from app.modules.purchase_order.schemas.x3 import ProductX3Schema
from app.modules.xml_import.model import XMLImportItems


def mount_xml(product_name: ProductX3Schema, is_fraction: bool) -> str:    
    xml_data = f"""
    <PARAM>
    <FLD NAME="TCLCOD">{product_name.registro_material}</FLD>
    <FLD NAME="DES1AXX">{product_name.descricao}</FLD>
    <FLD NAME="ACCCOD">{product_name.codigo_conta}</FLD>
    <FLD NAME="PLMITMREF">{product_name.item_referencia}</FLD>
    <FLD NAME="XQOICMSC">{product_name.icms_st}</FLD>
    {'<FLD NAME="STU">KG</FLD>' if is_fraction else ""}
    {'<FLD NAME="PUU">KG</FLD>' if is_fraction else ""}
    {'<FLD NAME="SAU">KG</FLD>' if is_fraction else ""}
    {'<FLD NAME="SSU">KG</FLD>' if is_fraction else ""}
    {'<FLD NAME="EEU">KG</FLD>' if is_fraction else ""}
    </PARAM>    
    """

    return xml_data


def build_ypoh_object_xml(
    *,
    bpsnum: str,
    lines: list[XMLImportItems],
    fcy: str = "DM001",
    codopf: str = "131",
    yreq: str = "TI",
    obsadic: str = "",
) -> str:
    param = Element("PARAM")

    SubElement(param, "FLD", NAME="POHFCY").text = fcy
    SubElement(param, "FLD", NAME="ORDDAT").text = datetime.now().strftime("%Y%m%d")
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
            breakpoint()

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
    estabelecimento: str = "DM001",
    tipo: str = "2",
    tipo_fatura: str = "NFE",
    codigo_operacao: str = "131",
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
        breakpoint()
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


def product_to_x3_param_xml(
    product_name: ProductX3Schema, is_fraction: bool = False
) -> str:
    xml_paramns = mount_xml(product_name, is_fraction=is_fraction)
    return create_xml_envelope(
        data_xml=xml_paramns,
        public_name="YITM",
    )






