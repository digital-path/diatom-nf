from app.modules.xml_import.handlers.base import BaseXMLHandler
from app.modules.xml_import.handlers.nfe.handler import NFe55


class XMLHandlerFactory:
    handlers = [NFe55]

    @classmethod
    def get_handler(cls, xml_str: str) -> BaseXMLHandler | None:
        for handler_cls in cls.handlers:
            handler = handler_cls(xml_str)
            if handler.can_handle():
                return handler
        return None
