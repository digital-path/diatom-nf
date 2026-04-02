from xml.sax.saxutils import escape

xml_base = """
    <soapenv:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
    xmlns:xsd="http://www.w3.org/2001/XMLSchema"
    xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"
    xmlns:wss="http://www.adonix.com/WSS">
    <soapenv:Header/>
    <soapenv:Body>
        <wss:save soapenv:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">
            <callContext xsi:type="wss:CAdxCallContext">
                <codeLang xsi:type="xsd:string">POR</codeLang>
                <poolAlias xsi:type="xsd:string">{environment}</poolAlias>
                <poolId xsi:type="xsd:string"></poolId>
                <requestConfig xsi:type="xsd:string">
                </requestConfig>
            </callContext>
            <publicName xsi:type="xsd:string">{public_name}</publicName>
            <objectXml xsi:type="xsd:string">
                <![CDATA[<?xml version="1.0" encoding="UTF-8"?>
                {data_xml}
            ]]>
                </objectXml>
            </wss:save>
        </soapenv:Body>
    </soapenv:Envelope>
"""


def create_xml_envelope(
    data_xml: str,
    public_name: str,
    environment: str = "WSPOOLHOM",
) -> str:
    """
    Cria o XML SOAP para envio ao X3.
    Escapa corretamente apenas os campos que NÃO estão em CDATA.
    """

    safe_environment = escape(environment)
    safe_public_name = escape(public_name)

    return xml_base.format(
        environment=safe_environment,
        public_name=safe_public_name,
        data_xml=data_xml,
    )
