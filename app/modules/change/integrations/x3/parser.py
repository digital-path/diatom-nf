from lxml import etree
def extract_statret_msgret(xml: str):

    root = etree.fromstring(xml.encode())
    result_xml_str = root.xpath("//resultXml/text()")[0]
    result_root = etree.fromstring(result_xml_str.encode())

    statret = result_root.xpath("//FLD[@NAME='STATRET']/text()")[0]
    msgret = result_root.xpath("//FLD[@NAME='MSGRET']/text()")[0]

    return int(statret), msgret.strip()