from datetime import datetime, timedelta

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.outbox.decorators import default_backoff_seconds
from app.modules.outbox.schemas.db_schema import OutboxEventCreate
from app.shared.constants import OLDER_THAN_SECONDS
from app.shared.util import default_utc_now

from .model import OutBoxEventModel, OutboxStatus


class OutBoxEventRepository:
    def __init__(self, session: AsyncSession, backoff_seconds=default_backoff_seconds):
        self.session = session
        self.backoff_seconds = backoff_seconds

    async def save(self, event: OutboxEventCreate) -> OutBoxEventModel:
        payload_dict = event.payload.model_dump(mode="json")

        agora = default_utc_now()
        locked_at = agora + timedelta(seconds=OLDER_THAN_SECONDS)

        model = OutBoxEventModel(
            aggregate_type=event.aggregate_type,
            aggregate_id=event.aggregate_id,
            tracking_id=event.tracking_id,
            event_type=event.event_type,
            payload=payload_dict,
            enqued_by=event.enqued_by,
            status=OutboxStatus.PENDING,
            error_message=None,
            processed_at=None,
            enqueued_at=None,
            next_retry_at=None,
            locked_by=event.locked_by,
            locked_at=locked_at,
            group_key=event.group_key,
        )
        self.session.add(model)
        await self.session.flush()
        return model

    async def get_pending(self, limit: int):
        stmt = (
            select(OutBoxEventModel)
            .where(
                OutBoxEventModel.status == OutboxStatus.PENDING,
            )
            .order_by(OutBoxEventModel.created_at)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        result = await self.session.execute(stmt)
        return result.scalars().all()

    async def mark_enqueued(self, event_id: int, locked_by: str | None = None) -> bool:
        agora = default_utc_now()
        locked_at = agora + timedelta(seconds=OLDER_THAN_SECONDS)
        stmt = (
            update(OutBoxEventModel)
            .where(OutBoxEventModel.id == event_id)
            .where(OutBoxEventModel.status == OutboxStatus.PENDING)
            .values(
                status=OutboxStatus.ENQUEUED,
                enqueued_at=agora,
                locked_by=locked_by,
                locked_at=locked_at,
                error_message=None,
            )
        )
        res = await self.session.execute(stmt)
        return (res.rowcount or 0) > 0

    async def list_by_event_id(self, event_id: int) -> list[OutBoxEventModel]:
        stmt = (
            select(OutBoxEventModel)
            .where(
                OutBoxEventModel.id == event_id,
            )
            .order_by(OutBoxEventModel.created_at.desc())
        )
        result = await self.session.execute(stmt)
        return result.scalars().all()

    async def count_by_group_key(self, group_key: str) -> int:
        stmt = select(func.count()).where(OutBoxEventModel.group_key == group_key)
        result = await self.session.execute(stmt)
        return result.scalar_one()

    async def list_active_by_tracking(
        self,
        tracking_id: int,
        event_types: set[str],
    ) -> list[OutBoxEventModel]:
        stmt = (
            select(OutBoxEventModel)
            .where(OutBoxEventModel.tracking_id == tracking_id)
            .where(OutBoxEventModel.event_type.in_(event_types))
            .where(
                OutBoxEventModel.status.in_(
                    (
                        OutboxStatus.PENDING,
                        OutboxStatus.ENQUEUED,
                        OutboxStatus.PROCESSING,
                    )
                )
            )
            .order_by(OutBoxEventModel.created_at)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def list_by_tracking_ids(
        self,
        tracking_ids: list[int],
    ) -> list[OutBoxEventModel]:
        """Retorna eventos das notas informadas em ordem cronológica reversa."""
        if not tracking_ids:
            return []
        stmt = (
            select(OutBoxEventModel)
            .where(OutBoxEventModel.tracking_id.in_(tracking_ids))
            .order_by(OutBoxEventModel.created_at.desc())
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def mark_processed(self, event: OutBoxEventModel) -> None:
        now = default_utc_now()
        event.status = OutboxStatus.PROCESSED
        event.processed_at = now
        event.error_message = None
        event.next_retry_at = None
        # libera lock
        event.locked_by = None
        event.locked_at = None
        self.session.add(event)

    async def mark_failed(
        self,
        event: OutBoxEventModel,
        error: str,
        next_retry_at: datetime,
    ) -> None:
        event.status = OutboxStatus.FAILED
        event.error_message = error
        event.processed_at = default_utc_now()
        event.next_retry_at = next_retry_at
        # libera lock (senão fica preso em ENQUEUED/locked)
        event.locked_by = None
        event.locked_at = None

        self.session.add(event)

    async def abandon_event(
        self,
        event: OutBoxEventModel,
        error: str | None = None,
    ) -> OutBoxEventModel:
        event.status = OutboxStatus.ABANDONED
        event.error_message = error
        event.processed_at = default_utc_now()
        event.next_retry_at = None
        event.locked_by = None
        event.locked_at = None
        self.session.add(event)
        return event

    async def reclaim_stuck_enqueued(
        self, older_than_seconds: int = OLDER_THAN_SECONDS
    ) -> int:
        """
        Recupera eventos presos em ENQUEUED há tempo demais.

        - Seleciona eventos ENQUEUED com locked_at antigo (<= cutoff)
        - Remove locks
        - Marca como FAILED
        - Define next_retry_at aplicando backoff com base na quantidade
        de eventos do mesmo group_key
        """
        now = default_utc_now()
        cutoff = now - timedelta(seconds=older_than_seconds)

        # 1) busca candidatos com group_key
        stmt_sel = (
            select(
                OutBoxEventModel.id,
                OutBoxEventModel.group_key,
                OutBoxEventModel.locked_at,
                OutBoxEventModel.status,
            )
            .where(
                OutBoxEventModel.status.in_(
                    (OutboxStatus.ENQUEUED, OutboxStatus.PROCESSING)
                )
            )
            .where(OutBoxEventModel.locked_at.is_not(None))
            .where(OutBoxEventModel.locked_at <= cutoff)
        )
        rows = (await self.session.execute(stmt_sel)).all()
        if not rows:
            return 0

        recovered = 0

        # 2) atualiza cada um aplicando backoff real com base no group_key
        for event_id, group_key, locked_at, status in rows:
            stmt_count = select(func.count()).where(
                OutBoxEventModel.group_key == group_key
            )
            count_result = await self.session.execute(stmt_count)
            count_result.scalar_one()

            stmt_upd = (
                update(OutBoxEventModel)
                .where(OutBoxEventModel.id == event_id)
                .values(
                    status=OutboxStatus.FAILED,
                    next_retry_at=None,
                    locked_by=None,
                    locked_at=None,
                    error_message=f"Evento preso em '{status.name}' por tempo demais. Tempo limite: '{locked_at.strftime('%d-%m-%Y %H:%M:%S')}'",
                )
            )
            await self.session.execute(stmt_upd)
            recovered += 1

        return recovered
