from xml.etree import ElementTree as ET

from app.modules.reception.schemas.domain import (
    ReceiptModelX3Base,
    ReceiptModelX3FindKeyResponse,
    ReceiptModelX3GetResponse,
)


def parse_pohnum_response(
    data: dict, model: ReceiptModelX3Base
) -> ReceiptModelX3GetResponse:
    resources = data.get("$resources", [])
    if not resources:
        return []
    return [model(**r) for r in resources][0]


def parse_pthnum_response(
    data: dict, model: ReceiptModelX3FindKeyResponse = ReceiptModelX3FindKeyResponse
) -> ReceiptModelX3FindKeyResponse:
    resources = data.get("$resources", [])
    if not resources:
        return []
    return [model(**r) for r in resources][0]


def extrair_pthnum(soap_xml: str) -> str | None:
    """
    Extrai o PTHNUM de uma resposta SOAP do X3 (saveResponse).
    Retorna None se não encontrar.
    """

    # 1️⃣ Parse do SOAP
    root = ET.fromstring(soap_xml)

    # Namespace do SOAP
    ns = {
        "soapenv": "http://schemas.xmlsoap.org/soap/envelope/",
        "wss": "http://www.adonix.com/WSS",
        "xsd": "http://www.w3.org/2001/XMLSchema",
    }

    # 2️⃣ Pega o conteúdo do resultXml (CDATA)
    result_xml_el = root.find(".//resultXml", ns)
    if result_xml_el is None or not result_xml_el.text:
        return None

    # 3️⃣ Parse do XML interno (RESULT)
    result_root = ET.fromstring(result_xml_el.text)

    # 4️⃣ Busca o FLD NAME="PTHNUM"
    for fld in result_root.findall(".//FLD"):
        if fld.attrib.get("NAME") == "PTHNUM":
            return fld.text

    return None


def extrair_messages_x3(soap_xml: str) -> list[dict[str, str]]:
    """
    Extrai todas as mensagens (multiRef) de uma resposta SOAP do X3.

    Retorna lista de dicts:
    [
        {"type": "3", "message": "texto"},
        ...
    ]
    """

    root = ET.fromstring(soap_xml)

    mensagens = []

    # 🔎 Todos os multiRef (onde o X3 guarda os erros)
    for multiref in root.findall(".//multiRef"):
        msg_type = multiref.findtext("type")
        msg_text = multiref.findtext("message")

        if msg_text:
            mensagens.append(
                {
                    "type": msg_type,
                    "message": msg_text.strip(),
                }
            )

    return mensagens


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
