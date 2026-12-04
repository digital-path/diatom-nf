from lxml import etree
from lxml.etree import CDATA
from typing import Optional

from app.core.integrations.x3 import X3HttpClient
from app.modules.change.integrations.x3.parser import (
    extract_statret_msgret,
    extract_x3_save_status,
)
from app.modules.xml_import.exceptions.exceptions import (
    DefinitiveIntegrationException,
    ModificationAnotherCursorException,
)
from app.modules.xml_import.integrations.x3.util import to_text

from .xml import xml_update_template, xml_delete_num_1_template, xml_run_iva
from app.core.config import settings
from app.core.logging import logger


class SageX3SOAPHandler:
    def __init__(self, client: X3HttpClient):
        self.xml_str = xml_update_template
        self.client = client
        self.last_response_status = None
        self.last_response_messages = []
        self._internal_root = None
        self.parser = etree.XMLParser(recover=True, remove_blank_text=True)
        self.root = etree.fromstring(self.xml_str.encode(), parser=self.parser)

        self.namespaces = {
            "soapenv": "http://schemas.xmlsoap.org/soap/envelope/",
            "wss": "http://www.adonix.com/WSS",
            "xsd": "http://www.w3.org/2001/XMLSchema",
            "xsi": "http://www.w3.org/2001/XMLSchema-instance",
        }

    # -------------------------
    # SOAP (EXTERNO)
    # -------------------------

    def get_public_name(self) -> Optional[str]:
        node = self.root.find(".//wss:modify/publicName", self.namespaces)
        return node.text if node is not None else None

    def get_object_key(self) -> dict:
        result = {}
        items = self.root.findall(".//objectKeys/item", self.namespaces)

        for item in items:
            key = item.find("key")
            value = item.find("value")
            if key is not None and value is not None:
                result[key.text] = value.text

        return result

    def set_object_key(self, key_name: str, new_value: str):
        items = self.root.findall(".//objectKeys/item", self.namespaces)

        for item in items:
            key = item.find("key")
            value = item.find("value")
            if key is not None and key.text == key_name:
                value.text = new_value

    # -------------------------
    # XML INTERNO (CDATA)
    # -------------------------

    def _get_internal_xml_root(self):
        if self._internal_root is not None:
            return self._internal_root

        node = self.root.find(".//objectXml", self.namespaces)
        if node is None or not node.text:
            return None

        internal_xml = node.text.strip()
        self._internal_root = etree.fromstring(
            internal_xml.encode(), parser=self.parser
        )

        return self._internal_root

    def get_items(self):
        root = self._get_internal_xml_root()
        if root is None:
            return []

        items = []
        lines = root.findall(".//LIN")

        for lin in lines:
            item_data = {}
            for fld in lin.findall("FLD"):
                name = fld.get("NAME")
                value = fld.text
                item_data[name] = value

            items.append(item_data)

        return items

    def add_item(self, itmref: str, qty: str, price: str):
        root = self._get_internal_xml_root()

        tab = root.find(".//TAB")
        lin_count = len(tab.findall("LIN")) + 1

        new_lin = etree.Element("LIN", NUM=str(lin_count + 1))

        def create_fld(name, value):
            fld = etree.Element("FLD", NAME=name)
            fld.text = to_text(value)
            return fld

        new_lin.append(create_fld("ITMREF", itmref))
        new_lin.append(create_fld("QTYUOM", qty))
        new_lin.append(create_fld("GROPRI", price))

        tab.append(new_lin)

        self._update_internal_xml(root)

    def _update_internal_xml(self, new_root):
        self._internal_root = new_root  # mantém estado
        node = self.root.find(".//objectXml", self.namespaces)

        new_xml_str = etree.tostring(
            new_root, pretty_print=True, encoding="UTF-8"
        ).decode()

        node.text = CDATA(new_xml_str)

    # -------------------------
    # OUTPUT FINAL
    # -------------------------

    def to_string(self) -> str:
        return etree.tostring(self.root, pretty_print=True, encoding="UTF-8").decode()

    async def send_request(self):
        with open("request_update.xml", "w", encoding="utf-8") as f:
            f.write(self.to_string())
        response = await self.client.post(
            url=settings.x3_base_send_url, payload=self.to_string()
        )
        with open("response_update.xml", "w", encoding="utf-8") as f:
            f.write(response.text)
        status, messages = extract_x3_save_status(response.text)
        self.last_response_status = status
        self.last_response_messages = messages
        if status != 1:
            raise DefinitiveIntegrationException(
                f"O Sage X3 rejeitou a atualização do pedido. "
                f"status={status}, mensagens={messages}"
            )
        return response


class SageX3RunHandler:
    def __init__(self, client: X3HttpClient = None):
        self.xml_str = xml_delete_num_1_template
        self.client = client
        self.parser = etree.XMLParser(recover=True, remove_blank_text=True)
        self.root = etree.fromstring(self.xml_str.encode(), parser=self.parser)

        self.namespaces = {
            "soapenv": "http://schemas.xmlsoap.org/soap/envelope/",
            "wss": "http://www.adonix.com/WSS",
            "xsd": "http://www.w3.org/2001/XMLSchema",
            "xsi": "http://www.w3.org/2001/XMLSchema-instance",
        }

        self._internal_root = None  # cache

    # -------------------------
    # SOAP (EXTERNO)
    # -------------------------

    def get_public_name(self) -> Optional[str]:
        node = self.root.find(".//wss:run/publicName", self.namespaces)
        return node.text if node is not None else None

    def set_public_name(self, value: str):
        node = self.root.find(".//wss:run/publicName", self.namespaces)
        if node is not None:
            node.text = value

    def get_request_config(self) -> Optional[str]:
        node = self.root.find(".//requestConfig", self.namespaces)
        return node.text if node is not None else None

    # -------------------------
    # XML INTERNO (CDATA)
    # -------------------------

    def _get_internal_xml_root(self):
        if self._internal_root is not None:
            return self._internal_root

        node = self.root.find(".//inputXml", self.namespaces)
        if node is None or not node.text:
            return None

        internal_xml = node.text.strip()

        # segurança caso venha com CDATA como string
        if internal_xml.startswith("<![CDATA["):
            internal_xml = internal_xml.replace("<![CDATA[", "").replace("]]>", "")

        self._internal_root = etree.fromstring(
            internal_xml.encode(), parser=self.parser
        )

        return self._internal_root

    def get_fields(self) -> dict:
        root = self._get_internal_xml_root()
        if root is None:
            return {}

        result = {}
        for fld in root.findall(".//FLD"):
            name = fld.get("NAME")
            result[name] = fld.text

        return result

    def set_field(self, name: str, value: str):
        root = self._get_internal_xml_root()
        if root is None:
            return

        for fld in root.findall(".//FLD"):
            if fld.get("NAME") == name:
                fld.text = value
                self._update_internal_xml(root)  # 🔥 FALTAVA ISSO
                return

        # se não existir → cria
        grp = root.find(".//GRP")
        if grp is not None:
            new_fld = etree.Element("FLD", NAME=name)
            new_fld.text = value
            grp.append(new_fld)

        self._update_internal_xml(root)

    # -------------------------
    # UPDATE CDATA
    # -------------------------

    def _update_internal_xml(self, new_root):
        self._internal_root = new_root

        node = self.root.find(".//inputXml", self.namespaces)

        new_xml_str = etree.tostring(
            new_root, pretty_print=True, encoding="UTF-8"
        ).decode()

        node.text = CDATA(new_xml_str)

    # -------------------------
    # OUTPUT FINAL
    # -------------------------

    def to_string(self) -> str:
        return etree.tostring(self.root, pretty_print=True, encoding="UTF-8").decode()

    async def send_request(self):
        response = await self.client.post_run(
            url=settings.x3_base_send_url, payload=self.to_string()
        )
        statret, msgret = extract_statret_msgret(response.text)
        if statret != 2:
            logger.error(f"Erro na resposta do X3: STATRET={statret}, MSGRET={msgret}")
            if "curso num outro posto" in msgret.lower():
                raise ModificationAnotherCursorException(msgret)
            raise RuntimeError(
                f"X3 rejeitou a operação: STATRET={statret}, MSGRET={msgret}"
            )
        else:
            logger.info(f"Resposta do X3: STATRET={statret}, MSGRET={msgret}")
        with open("change_response.xml", "w", encoding="utf-8") as f:
            f.write(response.text)


class SageX3ValidateInvoiceHandler:
    def __init__(self, client: X3HttpClient = None):
        self.xml_str = xml_run_iva
        self.client = client

        self.parser = etree.XMLParser(
            recover=True,
            remove_blank_text=True,
        )

        self.root = etree.fromstring(
            self.xml_str.encode(),
            parser=self.parser,
        )

        self.namespaces = {
            "soapenv": "http://schemas.xmlsoap.org/soap/envelope/",
            "wss": "http://www.adonix.com/WSS",
            "xsd": "http://www.w3.org/2001/XMLSchema",
            "xsi": "http://www.w3.org/2001/XMLSchema-instance",
        }

        self._internal_root = None

    # -------------------------
    # SOAP (EXTERNO)
    # -------------------------

    def get_public_name(self) -> Optional[str]:
        node = self.root.find(
            ".//wss:run/publicName",
            self.namespaces,
        )

        return node.text if node is not None else None

    def set_public_name(self, value: str):
        node = self.root.find(
            ".//wss:run/publicName",
            self.namespaces,
        )

        if node is not None:
            node.text = value

    def get_request_config(self) -> Optional[str]:
        node = self.root.find(
            ".//requestConfig",
            self.namespaces,
        )

        return node.text if node is not None else None

    # -------------------------
    # XML INTERNO (CDATA)
    # -------------------------

    def _get_internal_xml_root(self):
        if self._internal_root is not None:
            return self._internal_root

        node = self.root.find(
            ".//inputXml",
            self.namespaces,
        )

        if node is None or not node.text:
            return None

        internal_xml = node.text.strip()

        # segurança para CDATA serializado como string
        if internal_xml.startswith("<![CDATA["):
            internal_xml = internal_xml.replace("<![CDATA[", "").replace("]]>", "")

        self._internal_root = etree.fromstring(
            internal_xml.encode(),
            parser=self.parser,
        )

        return self._internal_root

    def get_fields(self) -> dict:
        root = self._get_internal_xml_root()

        if root is None:
            return {}

        result = {}

        for fld in root.findall(".//FLD"):
            name = fld.get("NAME")
            result[name] = fld.text

        return result

    def get_field(self, name: str) -> Optional[str]:
        root = self._get_internal_xml_root()

        if root is None:
            return None

        for fld in root.findall(".//FLD"):
            if fld.get("NAME") == name:
                return fld.text

        return None

    def set_field(self, name: str, value: str):
        root = self._get_internal_xml_root()

        if root is None:
            return

        for fld in root.findall(".//FLD"):
            if fld.get("NAME") == name:
                fld.text = value
                self._update_internal_xml(root)
                return

        # cria caso não exista
        grp = root.find(".//GRP")

        if grp is not None:
            new_fld = etree.Element("FLD", NAME=name)
            new_fld.text = value
            grp.append(new_fld)

        self._update_internal_xml(root)

    def set_invoice(self, invoice_number: str):
        self.set_field("FATCOMPRA", invoice_number)

    def get_invoice(self) -> Optional[str]:
        return self.get_field("FATCOMPRA")

    # -------------------------
    # UPDATE CDATA
    # -------------------------

    def _update_internal_xml(self, new_root):
        self._internal_root = new_root

        node = self.root.find(
            ".//inputXml",
            self.namespaces,
        )

        new_xml_str = etree.tostring(
            new_root,
            pretty_print=True,
            encoding="UTF-8",
        ).decode()

        node.text = CDATA(new_xml_str)

    # -------------------------
    # OUTPUT FINAL
    # -------------------------

    def to_string(self) -> str:
    # garante que inputXml esteja em CDATA
        if self._internal_root is not None:
            self._update_internal_xml(self._internal_root)

        return etree.tostring(
            self.root,
            pretty_print=True,
            encoding="UTF-8",
        ).decode()

    async def send_request(self):

        payload = self.to_string()

        with open(
            "validate_invoice_request.xml",
            "w",
            encoding="utf-8",
        ) as f:
            f.write(payload)
        response = await self.client.post_run(
            url=settings.x3_base_send_url,
            payload=payload,
        )

        # statret, msgret = extract_statret_msgret(response.text)

        # if statret != 2:
        #     logger.error(
        #         f"Erro na resposta do X3: "
        #         f"STATRET={statret}, MSGRET={msgret}"
        #     )
        # else:
        #     logger.info(
        #         f"Resposta do X3: "
        #         f"STATRET={statret}, MSGRET={msgret}"
        #     )

        with open(
            "validate_invoice_response.xml",
            "w",
            encoding="utf-8",
        ) as f:
            f.write(response.text)

        return response
