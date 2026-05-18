import asyncio
import datetime

from app.core.logging import logger
from app.db import models  # noqa: F401
from app.db.session import SessionProd
from app.modules.outbox.repository import OutBoxEventRepository
from app.workers.constants import (
    POLLER_BACKOFF_SECONDS,
    POLLER_MAX_ATTEMPTS,
    POLLER_SAMPLE_RATE,
)
from app.workers.event_types import OutboxEventType
from app.workers.outbox_jobs import JOB_REGISTRY, JobConfig

from .queue import domain_queue


def _pick_job_by_event_type(event_type: str) -> JobConfig | None:
    try:
        logger.info(f"event_type: {event_type}")
        et = OutboxEventType(event_type)
    except ValueError:
        logger.warning(f"Invalid event_type: {event_type}")
        return None
    logger.info(f"Mapped event_type '{event_type}' to enum: {et}")
    return JOB_REGISTRY.get(et)


async def check_outbox():
    """
    Verifica e processa eventos pendentes da outbox, garantindo consistência e
    tolerância a falhas no processo de enfileiramento.

    Esta função executa o ciclo de polling da outbox com as seguintes etapas:
    1. Recupera eventos que ficaram presos no estado ENQUEUED por tempo excessivo,
       normalmente devido à falha ou interrupção de um worker, marcando-os como
       FAILED e liberando seus locks.
    2. Busca eventos pendentes prontos para serem reenfileirados.
    3. Para cada evento:
       - Identifica o job correspondente ao seu tipo (event_type).
       - Realiza o claim do evento para evitar processamento concorrente.
       - Confirma o claim no banco de dados antes de enfileirar o job.
       - Enfileira o job no sistema de filas com política de retry e timeout
         configuradas.

    O commit explícito após o claim é fundamental para garantir que, em caso de
    falha do processo após o enqueue, o estado do evento permaneça consistente e
    não seja processado simultaneamente por múltiplos pollers.

    Esta função deve ser executada periodicamente por um worker/poller dedicado.

    Returns:
        None
    """
    async with SessionProd() as session:
        logger.info("Checking outbox...")
        repo = OutBoxEventRepository(session)

        reclaimed = await repo.reclaim_stuck_enqueued()
        if reclaimed:
            logger.warning(f"Reclaimed {reclaimed} stuck ENQUEUED events")
            await session.commit()

        events = await repo.get_pending(limit=20)
        logger.info(f"Found {len(events)} events to re-enqueue")

        for event in events:
            logger.info(f"Re-enqueueing event '{event.id}' (type={event.event_type})")

            job_cfg = _pick_job_by_event_type(event.event_type)
            if not job_cfg:
                logger.warning(
                    f"Evento '{event.id}' com event_type desconhecido: '{event.event_type}'"
                )
                continue

            claimed = await repo.mark_enqueued(event.id, locked_by="poller-1")
            if not claimed:
                continue

            logger.info(f"Claimed event '{event.id}' (type={event.event_type})")
            # ✅ commit do claim ANTES de enfileirar
            await session.commit()

            domain_queue.enqueue(
                job_cfg.fn,
                event.id,
                retry=job_cfg.retry,
                job_timeout=job_cfg.timeout,
            )


async def run_poller():
    logger.info("Starting outbox poller...")
    count = 0

    while True:
        try:
            await check_outbox()

            next_check = datetime.datetime.now() + datetime.timedelta(
                seconds=POLLER_SAMPLE_RATE
            )

            logger.info(
                f"Next check at {next_check.strftime('%d/%m/%Y %H:%M:%S')}"
            )

            await asyncio.sleep(POLLER_SAMPLE_RATE)

            count = 0

        except KeyboardInterrupt:
            logger.info("Poller interrupted by user. Exiting...")
            break

        except Exception as e:
            count += 1

            logger.error(f"Error in poller loop: {e}")

            await asyncio.sleep(POLLER_BACKOFF_SECONDS)

            if count >= POLLER_MAX_ATTEMPTS:
                logger.critical(
                    "Poller has encountered multiple errors. Exiting..."
                )
                break


if __name__ == "__main__":
    asyncio.run(run_poller())