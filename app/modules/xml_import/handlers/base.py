from abc import ABC, abstractmethod

from app.modules.xml_import.schemas.extract.base import BaseSchema


class BaseXMLHandler(ABC):
    def __init__(self, xml_bytes: bytes):
        self.xml_bytes = xml_bytes

    @abstractmethod
    def can_handle(self) -> bool:
        pass

    @abstractmethod
    def extract(self) -> type[BaseSchema]:
        pass
