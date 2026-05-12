xml_update_template = """
<soapenv:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:wss="http://www.adonix.com/WSS" xmlns:soapenc="http://schemas.xmlsoap.org/soap/encoding/">
<soapenv:Header/>
<soapenv:Body>
<wss:modify soapenv:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">
<callContext xsi:type="wss:CAdxCallContext">
<codeLang xsi:type="xsd:string">POR</codeLang>
<poolAlias xsi:type="xsd:string">WSPOOLHOM</poolAlias>
<poolId xsi:type="xsd:string"></poolId>
<requestConfig xsi:type="xsd:string"></requestConfig>
</callContext>
<publicName xsi:type="xsd:string">YPOH</publicName>
<objectKeys xsi:type="wss:ArrayOfCAdxParamKeyValue" soapenc:arrayType="wss:CAdxParamKeyValue[]">
<item>
<key>POHNUM</key><value>NUMERO_PEDIDO</value>
</item>
</objectKeys>
<objectXml xsi:type="xsd:string">
<![CDATA[<?xml version="1.0" encoding="UTF-8"?>
<PARAM>    
<TAB ID="POH2_1">
               </TAB>
</PARAM>
        ]]>
</objectXml>
</wss:modify>
</soapenv:Body>
</soapenv:Envelope>
"""

xml_delete_num_1_template = """
<soapenv:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" xmlns:xsd="http://www.w3.org/2001/XMLSchema" xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/" xmlns:wss="http://www.adonix.com/WSS">

   <soapenv:Header/>

   <soapenv:Body>

      <wss:run soapenv:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">

         <callContext xsi:type="wss:CAdxCallContext">

            <codeLang xsi:type="xsd:string">POR</codeLang>

            <poolAlias xsi:type="xsd:string">WSPOOLHOM</poolAlias>

            <poolId xsi:type="xsd:string"></poolId>

            <requestConfig xsi:type="xsd:string">adxwss.optreturn=JSON&adxwss.beautify=true</requestConfig>

         </callContext>

         <publicName xsi:type="xsd:string">YEXCENCPOH</publicName>

         <inputXml xsi:type="xsd:string">

         <![CDATA[<?xml version="1.0" encoding="UTF-8"?>

         <PARAM>

          <GRP ID="GRP1">

              <FLD NAME="NUMENC"></FLD>

              <FLD NAME="NUMLIN">1</FLD>

         </GRP>

         </PARAM>]]>

         </inputXml>

      </wss:run>

   </soapenv:Body>

</soapenv:Envelope>
"""


xml_run_iva = """

<soapenv:Envelope xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
	xmlns:xsd="http://www.w3.org/2001/XMLSchema"
	xmlns:soapenv="http://schemas.xmlsoap.org/soap/envelope/"
	xmlns:wss="http://www.adonix.com/WSS">

	<soapenv:Header/>

	<soapenv:Body>

		<wss:run soapenv:encodingStyle="http://schemas.xmlsoap.org/soap/encoding/">

			<callContext xsi:type="wss:CAdxCallContext">

				<codeLang xsi:type="xsd:string">POR</codeLang>

				<poolAlias xsi:type="xsd:string">WSPOOLHOM</poolAlias>

				<poolId xsi:type="xsd:string"></poolId>

				<requestConfig xsi:type="xsd:string">adxwss.optreturn=JSON&adxwss.beautify=true</requestConfig>

			</callContext>

			<publicName xsi:type="xsd:string">YVALIDFAT</publicName>

			<inputXml xsi:type="xsd:string">

				<![CDATA[<?xml version="1.0" encoding="UTF-8"?>
 
         <PARAM>
 
          <GRP ID="GRP1">
 
              <FLD NAME="FATCOMPRA">FATURA</FLD>
 
 
         </GRP>
 
         </PARAM>]]>

			</inputXml>

		</wss:run>

	</soapenv:Body>

</soapenv:Envelope>
"""
