from __future__ import annotations

import time
from dataclasses import dataclass
from datetime import timedelta
from functools import wraps
from typing import TYPE_CHECKING, Awaitable, Callable, Optional, ParamSpec, TypeVar

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.enums.fiscal_status import FiscalDocumentStatus
from app.core.integrations.x3 import X3HttpClient
from app.core.logging import logger
from app.modules.integration_monitoring.diagnostics import (
    reset_x3_context,
    start_x3_context,
    update_x3_context,
)
from app.db import models  # noqa F401
from app.db.session import SessionProd
from app.modules.outbox.model import OutBoxEventModel, OutboxStatus
from app.modules.outbox.schemas.db_schema import OutboxEventCreate, OutBoxPayload
from app.modules.tracking.service import TrackingService
from app.modules.xml_import.exceptions.exceptions import (
    DefinitiveIntegrationException,
)
from app.shared.constants import POLLER_MAX_ATTEMPTS, POLLER_SAMPLE_RATE
from app.shared.deps.http_client import http_client
from app.shared.util import default_utc_now

if TYPE_CHECKING:
    from app.modules.outbox.service import OutBoxService
    from app.shared.models.tracking import DocumentTrackingModel

P = ParamSpec("P")
R = TypeVar("R")


def default_backoff_seconds(retry_count: int) -> int:
    # ajuste conforme seu _backoff_seconds
    return min(60 * 10, 2**retry_count)


@dataclass
class OutboxContext:
    session: AsyncSession
    x3_client: X3HttpClient
    outbox_service: "OutBoxService"
    event: OutBoxEventModel
    tracking_model: "DocumentTrackingModel"


def outbox_job(
    *,
    backoff_seconds: Callable[[int], int] = default_backoff_seconds,
    mark_processed_on_success: bool = True,
    exceptions_accepted: Optional[tuple[type[Exception], ...]] = None,
) -> Callable[
    [Callable[..., Awaitable[R]]],
    Callable[..., Awaitable[Optional[R]]],
]:
    """
    Decorator para execução segura de jobs baseados em eventos do Outbox.

    Esse decorator encapsula toda a infraestrutura necessária para processar
    um evento armazenado na tabela de Outbox, incluindo:

    - Criação automática de sessão de banco (AsyncSession)
    - Criação de cliente HTTP para integração com o X3
    - Recuperação do evento pelo ID
    - Controle de status do evento (PENDING, PROCESSED, FAILED, ABANDONED)
    - Controle de retry com backoff exponencial
    - Tratamento padronizado de exceções
    - Commit automático ao final da execução

    O job decorado deve receber como primeiro argumento um `OutboxContext`,
    que fornece acesso ao:
        - session: AsyncSession
        - x3_client: X3HttpClient
        - outbox_service: OutBoxService
        - event: OutBoxEventModel

    Parâmetros:
        backoff_seconds:
            Função responsável por calcular o tempo de espera antes do próximo retry,
            baseada no retry_count do evento. Por padrão utiliza backoff exponencial
            limitado a 10 minutos.

        mark_processed_on_success:
            Se True, marca automaticamente o evento como PROCESSED após
            execução bem-sucedida do job.

        exceptions_accepted:
            Tupla de exceções consideradas "aceitáveis". Se uma dessas exceções
            for lançada durante a execução, o evento será marcado como processado
            (caso mark_processed_on_success=True) e o erro não será propagado.

    Comportamento em caso de erro:
        - Se a exceção NÃO estiver em exceptions_accepted:
            - Incrementa retry_count
            - Marca como FAILED
            - Caso ultrapasse 5 tentativas, marca como ABANDONED
            - Re-lança a exceção

    Retorno:
        Retorna o valor retornado pela função decorada.
        Caso o evento não exista ou já esteja processado, retorna None.

    Exemplo de uso:

        @outbox_job()
        async def process_quote(ctx: OutboxContext):
            # lógica do job aqui
            ...

    """

    if exceptions_accepted is None:
        exceptions_accepted = ()

    def decorator(fn: Callable[[OutboxContext, P], Awaitable[R]]):
        @wraps(fn)
        async def wrapper(
            event_id: int, *args: P.args, **kwargs: P.kwargs
        ) -> Optional[R]:

            from app.modules.outbox.service import OutBoxService

            async with SessionProd() as session, http_client() as client:
                x3_client = X3HttpClient(client=client)
                outbox_service = OutBoxService(session=session, x3_client=x3_client)
                tracking_service = TrackingService(client=x3_client, session=session)

                logger.info(f"Processando evento '{event_id}'")

                events = await outbox_service.list_by_event_id(event_id)

                if not events:
                    logger.info("Evento não encontrado.")
                    return None

                if any([event.status == OutboxStatus.PROCESSED for event in events]):
                    logger.info("Evento já processado.")
                    return None

                event = events[0]
                event.status = OutboxStatus.PROCESSING
                session.add(event)
                await session.commit()
                logger.info(f"Processando grupo: '{event.group_key}'")

                tracking_model = await tracking_service.get_by_id(id=event.tracking_id)

                ctx = OutboxContext(
                    session=session,
                    x3_client=x3_client,
                    outbox_service=outbox_service,
                    event=event,
                    tracking_model=tracking_model,
                )
                context_token = start_x3_context(
                    tracking_id=event.tracking_id,
                    outbox_event_id=event.id,
                    operation=event.event_type,
                )
                if tracking_model and tracking_model.purchase_order:
                    update_x3_context(
                        order_number=tracking_model.purchase_order.order
                    )

                try:
                    start_time = time.time()
                    result = await fn(ctx, *args, **kwargs)
                    end_time = time.time()
                    duration = end_time - start_time
                    logger.info(
                        f"Evento '{event_id}' processado em {duration} segundos."
                    )

                    if mark_processed_on_success:
                        await outbox_service.mark_processed(event=event)

                    logger.success(f"Evento '{event_id}' processado com sucesso.")
                    return result

                except Exception as e:
                    if isinstance(e, DefinitiveIntegrationException):
                        logger.error(f"Erro definitivo de integração: {e}")
                        if tracking_model:
                            tracking_model.status = FiscalDocumentStatus.ERROR
                            tracking_model.message = str(e)
                            session.add(tracking_model)
                        await outbox_service.abandon_event(event, error=str(e))
                        await session.commit()
                        return None
                    next_retry_at = default_utc_now() + timedelta(
                        seconds=POLLER_SAMPLE_RATE
                    )
                    if exceptions_accepted and isinstance(e, exceptions_accepted):
                        logger.warning(
                            f"Erro esperado ao processar evento {event_id}: {e}"
                        )
                        if mark_processed_on_success:
                            await outbox_service.mark_processed(event=event)
                        return None

                    logger.exception(f"Erro ao processar evento {event_id}: {e}")

                    count_events = await outbox_service.count_by_group_key(
                        event.group_key
                    )
                    logger.info(
                        f"Quantidade de eventos que falharam no grupo:{event.group_key}: {count_events}"
                    )

                    if count_events >= POLLER_MAX_ATTEMPTS:
                        # Marca como ABANDONED quando atingir o limite de tentativas
                        error = (
                            f"Evento '{event_id}' do grupo '{event.group_key}' atingiu o limite de retries. "
                            f"Abandonando. Último erro: {e}"
                        )
                        # Coloca o motivo do abandono no campo de erro para facilitar o diagnóstico.
                        tracking_model.message = error
                        tracking_model.status = FiscalDocumentStatus.ERROR
                        session.add(tracking_model)
                        logger.error(error)
                        await outbox_service.abandon_event(
                            event=event,
                            error=error,
                        )

                        return None

                    retry_event = OutboxEventCreate(
                        aggregate_type=event.aggregate_type,
                        aggregate_id=event.aggregate_id,
                        tracking_id=event.tracking_id,
                        enqued_by=event.enqued_by,
                        event_type=event.event_type,
                        payload=OutBoxPayload(
                            quotation_id=event.aggregate_id,
                            quotation_number=None,
                        ),
                        group_key=event.group_key,
                    )
                    await outbox_service.create(retry_event)

                    await outbox_service.mark_failed(
                        event=event,
                        error=str(e),
                        next_retry_at=next_retry_at,
                    )

                    return

                finally:
                    try:
                        await session.commit()
                    except Exception as e:
                        if "unique constraint failed" in str(e).lower():
                            logger.error(
                                f"Erro ao commitar transação (unique constraint failed): {e}"
                            )

                        logger.error(f"Erro ao commitar transação: {e}")
                    finally:
                        reset_x3_context(context_token)

        return wrapper

    return decorator
