import re
from xml.etree import ElementTree as ET

from app.shared.types import SearchResultDict




def extract_last_number_from_message(root: ET.Element) -> str | None:
    for msg in root.iter("message"):
        text = msg.text or ""
        match = re.search(r"\b(\d+)\b$", text)
        if match:
            return match.group(1)

    return None


def get_itmref_from_soap(xml: str, product_name: str) -> SearchResultDict | None:
    """Pega o item quando o produto é criado.

    Arguments:
        xml -- XML de resposta.

    Returns:
        SearchResultDict | None
    """
    name: str = None
    cod: str = None
    try:
        root = ET.fromstring(xml)
        result_xml_el = root.find(".//{*}resultXml")
        if result_xml_el is None or not result_xml_el.text:
            artigo = extract_last_number_from_message(root)
            if artigo:
                return {"name": product_name, "code": artigo, "precision": 100}

            return None
        inner_root = ET.fromstring(result_xml_el.text)
        for fld in inner_root.findall(".//FLD"):
            if fld.attrib.get("NAME") == "ITMREF":
                cod = fld.text
            if fld.attrib.get("NAME") == "DES1AXX":
                name = fld.text

        return {"name": name, "code": cod, "precision": 100} if name and cod else None

    except ET.ParseError:
        return None


def parse_products_response(data: dict) -> list[dict]:
    resources = data.get("$resources", [])
    return [
        {
            "name": r.get("PLMITMREF"),
            "code": r.get("ITMREF"),
        }
        for r in resources
        if r.get("PLMITMREF") and r.get("ITMREF")
    ]


def extrair_pohnum(xml_str: str) -> str | None:
    try:
        # Parse do XML principal (SOAP)
        root = ET.fromstring(xml_str)
        # Pega o conteúdo do resultXml (CDATA)
        result_xml = root.find(".//resultXml").text

        if not result_xml:
            return None

        # Parse do XML interno (CDATA)
        inner_root = ET.fromstring(result_xml)

        # Procura o campo POHNUM
        for fld in inner_root.iter("FLD"):
            if fld.attrib.get("NAME") == "POHNUM":
                return fld.text

        return None

    except Exception as e:
        print(f"Erro ao extrair POHNUM: {e}")
        return None
    


def extrair_itens(xml_str: str) -> list[dict]:
    try:
        # Parse do XML principal
        root = ET.fromstring(xml_str)

        # Pega o XML interno (CDATA)
        result_xml = root.find(".//resultXml").text
        if not result_xml:
            return []

        # Parse do XML interno
        inner_root = ET.fromstring(result_xml)

        itens = []

        # Percorre todas as LIN (linhas)
        for lin in inner_root.iter("LIN"):
            item = {
                "NUM": lin.attrib.get("NUM")  # 👈 número da linha
            }

            for fld in lin.iter("FLD"):
                nome = fld.attrib.get("NAME")
                valor = fld.text
                item[nome] = valor

            itens.append(item)

        return itens

    except Exception as e:
        print(f"Erro ao extrair itens: {e}")
        return []