from sqlalchemy.ext.asyncio import AsyncSession

from app.core.integrations.x3 import X3HttpClient
from app.shared.repositories.document_repository import \
    DocumentCounterRepository


class DocumentCounterService:
    def __init__(self, session: AsyncSession, client: X3HttpClient | None = None):
        self.session = session
        self.client = client
        self.repo = DocumentCounterRepository(session)

    async def generate_quotation_code(self):
        return await self.repo.generate_quotation_code()
