from sqlalchemy.ext.asyncio import AsyncSession

from app.core.integrations.x3 import X3HttpClient
from app.modules.xml_import.handlers.factory import XMLHandlerFactory
from app.modules.xml_import.repository import XMLImportRepository
from app.modules.xml_import.schemas.extract.base import BaseSchema
from app.shared.services.base import BaseService


class XMLImportService(BaseService):
    def __init__(self, session: AsyncSession, client: X3HttpClient | None = None):
        super().__init__(session, client)
        self.repo = XMLImportRepository(session)

    def read_xml(self, xml_str: str) -> BaseSchema | None:
        handler = XMLHandlerFactory.get_handler(xml_str)
        return handler.extract() if handler else None

    def create_xml_import(self, xml_import):
        return self.repo.create(xml_import)
