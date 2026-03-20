from sqlalchemy.ext.asyncio import AsyncSession

from app.core.integrations.x3 import X3HttpClient


class BaseService:
    def __init__(
        self,
        session: AsyncSession,
        client: X3HttpClient | None = None,
    ):
        self.session = session
        self.client = client
