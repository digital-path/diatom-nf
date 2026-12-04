from lxml import etree
def extract_statret_msgret(xml: str):

    root = etree.fromstring(xml.encode())
    result_xml_str = root.xpath("//resultXml/text()")[0]
    result_root = etree.fromstring(result_xml_str.encode())

    statret = result_root.xpath("//FLD[@NAME='STATRET']/text()")[0]
    msgret = result_root.xpath("//FLD[@NAME='MSGRET']/text()")[0]

    return int(statret), msgret.strip()


def extract_x3_save_status(xml: str) -> tuple[int | None, list[str]]:
    """Extrai status funcional e mensagens de uma resposta SOAP de save/modify."""
    root = etree.fromstring(xml.encode())
    status_nodes = root.xpath(
        "//*[local-name()='saveReturn' or local-name()='modifyReturn']"
        "/*[local-name()='status']/text()"
    )
    messages = [
        str(message).strip()
        for message in root.xpath("//*[local-name()='message']/text()")
        if str(message).strip()
    ]
    status = int(status_nodes[0]) if status_nodes else None
    return status, messages
