import re
import unicodedata
from xml.etree import ElementTree as ET

from app.shared.types import SearchResultDict


def extract_last_number_from_message(root: ET.Element) -> str | None:
    for msg in root.iter("message"):
        text = msg.text or ""
        match = re.search(r"\b(\d+)\b$", text)
        if match:
            return match.group(1)

    return None


def _extract_soap_status(root: ET.Element) -> str | None:
    """Extrai o status funcional da resposta SOAP do X3."""
    status_element = root.find(".//{*}saveReturn/{*}status")
    if status_element is None:
        status_element = root.find(".//{*}status")
    if status_element is None:
        return None
    return (status_element.text or "").strip() or None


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
        status = _extract_soap_status(root)
        if status is not None and status != "1":
            return None

        result_xml_el = root.find(".//{*}resultXml")
        if result_xml_el is None or not result_xml_el.text:
            artigo = extract_last_number_from_message(root)
            if artigo:
                return {"name": product_name, "code": artigo, "precision": 100}

            return None
        inner_root = ET.fromstring(result_xml_el.text)
        for fld in inner_root.findall(".//FLD"):
            if fld.attrib.get("NAME") == "ITMREF":
                cod = (fld.text or "").strip()
            if fld.attrib.get("NAME") == "DES1AXX":
                name = (fld.text or "").strip()

        return {"name": name, "code": cod, "precision": 100} if name and cod else None

    except ET.ParseError:
        return None


def parse_yitf_response(
    xml: str,
    *,
    itmref: str | None = None,
    stofcy: str | None = None,
) -> dict:
    """
    Interpreta a resposta SOAP do ``YITF``.

    O X3 retorna ``status=1`` quando a gravação foi concluída. A resposta de
    artigo já associado ao mesmo estabelecimento é aceita somente quando a
    mensagem cita explicitamente que o cadastro já existe.

    Args:
        xml: Resposta SOAP completa.

    Returns:
        dict: ``success``, ``already_registered``, ``status`` e ``messages``.

    Observações:
        Qualquer resposta sem sucesso explícito resulta em ``success=False``.
        Isso permite que o chamador interrompa o processamento e tente novamente.
    """
    try:
        root = ET.fromstring(xml)
    except ET.ParseError:
        return {
            "success": False,
            "already_registered": False,
            "status": None,
            "messages": ["Resposta SOAP do YITF inválida"],
        }

    status = _extract_soap_status(root)
    messages = [
        (message.text or "").strip()
        for message in root.findall(".//{*}message")
        if (message.text or "").strip()
    ]
    already_registered = _is_already_registered_message(
        messages,
        itmref=itmref,
        stofcy=stofcy,
    )

    return {
        "success": status == "1" or already_registered,
        "already_registered": already_registered,
        "status": status,
        "messages": messages,
    }


def _normalize_message(message: str) -> str:
    normalized = unicodedata.normalize("NFKD", message)
    normalized = normalized.encode("ascii", "ignore").decode("ascii")
    return re.sub(r"\s+", " ", normalized).strip().lower()


def _is_already_registered_message(
    messages: list[str],
    *,
    itmref: str | None,
    stofcy: str | None,
) -> bool:
    """
    Reconhece mensagens inequívocas de artigo já cadastrado no estabelecimento.

    Args:
        messages: Mensagens funcionais retornadas pelo X3.

    Returns:
        bool: ``True`` somente quando a mesma mensagem contém a indicação de
        existência e de estabelecimento/local.
    """
    item_code = str(itmref or "").strip().upper()
    site_code = str(stofcy or "").strip().upper()
    if not item_code or not site_code:
        return False
    expected_key = f"{item_code} {site_code}"

    for message in messages:
        normalized = _normalize_message(message)
        if "ficha ja existente" not in normalized:
            continue
        if "itmfacilit" not in normalized or "[itf]" not in normalized:
            continue
        key_match = re.search(r"chave\s*:\s*([^|]+)", normalized)
        if not key_match:
            continue
        returned_key = key_match.group(1).strip().upper()
        if returned_key == expected_key:
            return True
    return False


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
