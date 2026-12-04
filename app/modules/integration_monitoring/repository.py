from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.integration_monitoring.model import X3IntegrationLogModel
from app.modules.outbox.model import OutBoxEventModel
from app.modules.xml_import.model import XMLImportModel


class X3IntegrationRepository:
    def __init__(self, session: AsyncSession):
        """Inicializa o repositório com a sessão assíncrona."""
        self.session = session

    def _filters(
        self,
        *,
        tracking_id: int | None,
        invoice_number: str | None,
        order_number: str | None,
        operation: str | None,
        date_from: datetime | None,
        date_to: datetime | None,
        only_errors: bool,
    ):
        """Monta as condições SQL dos filtros do monitoramento."""
        conditions = []
        if tracking_id is not None:
            conditions.append(X3IntegrationLogModel.tracking_id == tracking_id)
        if invoice_number:
            conditions.append(
                X3IntegrationLogModel.tracking_id.in_(
                    select(XMLImportModel.tracking_id).where(
                        XMLImportModel.numero_nfe.ilike(f"%{invoice_number}%")
                    )
                )
            )
        if order_number:
            conditions.append(
                X3IntegrationLogModel.order_number.ilike(f"%{order_number}%")
            )
        if operation:
            conditions.append(X3IntegrationLogModel.operation == operation)
        if date_from:
            conditions.append(X3IntegrationLogModel.occurred_at >= date_from)
        if date_to:
            conditions.append(X3IntegrationLogModel.occurred_at <= date_to)
        if only_errors:
            conditions.append(
                (X3IntegrationLogModel.http_status >= 400)
                | (X3IntegrationLogModel.http_status.is_(None))
                | X3IntegrationLogModel.exception.is_not(None)
                | (X3IntegrationLogModel.functional_success.is_(False))
                | (
                    X3IntegrationLogModel.functional_success.is_(None)
                    & X3IntegrationLogModel.response_payload.ilike("%<status>0</status>%")
                )
                | (
                    X3IntegrationLogModel.functional_success.is_(None)
                    & X3IntegrationLogModel.response_payload.ilike('%"success":false%')
                )
            )
        return conditions

    async def list(
        self,
        *,
        tracking_id: int | None = None,
        invoice_number: str | None = None,
        order_number: str | None = None,
        operation: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        only_errors: bool = False,
        limit: int = 100,
        offset: int = 0,
    ) -> tuple[list[X3IntegrationLogModel], int]:
        """Lista comunicações filtradas e devolve o total para paginação."""
        conditions = self._filters(
            tracking_id=tracking_id,
            invoice_number=invoice_number,
            order_number=order_number,
            operation=operation,
            date_from=date_from,
            date_to=date_to,
            only_errors=only_errors,
        )
        stmt = (
            select(X3IntegrationLogModel)
            .where(*conditions)
            .order_by(X3IntegrationLogModel.occurred_at.desc())
            .limit(limit)
            .offset(offset)
        )
        total_stmt = select(func.count()).select_from(X3IntegrationLogModel).where(
            *conditions
        )
        rows = list((await self.session.execute(stmt)).scalars().all())
        total = (await self.session.execute(total_stmt)).scalar_one()
        return rows, total

    async def get(self, communication_id: str) -> X3IntegrationLogModel | None:
        """Busca uma comunicação pelo identificador único."""
        stmt = select(X3IntegrationLogModel).where(
            X3IntegrationLogModel.id == communication_id
        )
        return (await self.session.execute(stmt)).scalar_one_or_none()

    async def list_for_tracking(
        self,
        tracking_id: int,
        limit: int = 200,
    ) -> list[X3IntegrationLogModel]:
        """Lista as comunicações vinculadas a uma nota fiscal."""
        stmt = (
            select(X3IntegrationLogModel)
            .where(X3IntegrationLogModel.tracking_id == tracking_id)
            .order_by(X3IntegrationLogModel.occurred_at.desc())
            .limit(limit)
        )
        return list((await self.session.execute(stmt)).scalars().all())

    async def get_events_by_ids(
        self,
        event_ids: set[int],
    ) -> dict[int, OutBoxEventModel]:
        """Carrega os eventos Outbox usados como contexto das chamadas X3."""
        if not event_ids:
            return {}
        stmt = select(OutBoxEventModel).where(OutBoxEventModel.id.in_(event_ids))
        rows = (await self.session.execute(stmt)).scalars().all()
        return {row.id: row for row in rows}
