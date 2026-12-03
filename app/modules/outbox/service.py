from datetime import datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.integrations.x3 import X3HttpClient
from app.modules.outbox.model import OutBoxEventModel
from app.modules.outbox.repository import OutBoxEventRepository
from app.modules.outbox.schemas.db_schema import OutboxEventCreate, OutboxEventRead
from app.shared.constants import OLDER_THAN_SECONDS
from app.shared.util import default_utc_now


class OutBoxService:
    def __init__(self, session: AsyncSession, x3_client: X3HttpClient):
        self.repository = OutBoxEventRepository(session=session)
        self.x3_client = x3_client

    async def create(
        self,
        event: OutboxEventCreate,
        locked_by: str = "poller",
        locked_at: datetime = None,
    ) -> OutboxEventRead:
        agora = default_utc_now()
        locked_at = locked_at or (agora + timedelta(seconds=OLDER_THAN_SECONDS))
        event.locked_by = locked_by
        event.locked_at = locked_at
        result = await self.repository.save(event)
        return OutboxEventRead.model_validate(result)

    async def list_by_event_id(self, event_id: int) -> OutboxEventRead:
        return await self.repository.list_by_event_id(event_id)

    async def count_by_group_key(self, group_key: str) -> int:
        return await self.repository.count_by_group_key(group_key=group_key)

    async def list_active_by_tracking(
        self,
        tracking_id: int,
        event_types: set[str],
    ) -> list[OutBoxEventModel]:
        return await self.repository.list_active_by_tracking(
            tracking_id=tracking_id,
            event_types=event_types,
        )

    async def list_by_tracking_ids(self, tracking_ids: list[int]):
        """Lista eventos para as notas informadas."""
        return await self.repository.list_by_tracking_ids(tracking_ids)

    async def mark_processed(self, event: OutBoxEventModel) -> OutboxEventRead:
        return await self.repository.mark_processed(event)

    async def mark_failed(
        self,
        event: OutBoxEventModel,
        next_retry_at: datetime,
        error: str | None = None,
    ) -> OutboxEventRead:
        return await self.repository.mark_failed(event, error, next_retry_at)

    async def abandon_event(
        self, event: OutBoxEventModel, error: str | None = None
    ) -> OutboxEventRead:
        result = await self.repository.abandon_event(event, error=error)
        return OutboxEventRead.model_validate(result)
