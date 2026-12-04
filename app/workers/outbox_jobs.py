from dataclasses import dataclass
from typing import Awaitable, Callable

from rq import Retry

from app.workers import JOBS
from app.workers.event_types import OutboxEventType

JobFn = Callable[[int], Awaitable[None]]


@dataclass(frozen=True)
class JobConfig:
    fn: JobFn
    retry: Retry
    timeout: int


JOB_REGISTRY: dict[OutboxEventType, JobConfig] = {
    OutboxEventType.FIND_PURCHASE_ORDER: JobConfig(
        fn=JOBS[OutboxEventType.FIND_PURCHASE_ORDER],
        retry=Retry(max=2, interval=[30, 120]),
        timeout=900,
    ),
    OutboxEventType.RECEIPT_CREATED: JobConfig(
        fn=JOBS[OutboxEventType.RECEIPT_CREATED],
        retry=Retry(max=2, interval=[30, 120]),
        timeout=900,
    ),
    OutboxEventType.CREATED_PRODUCT: JobConfig(
        fn=JOBS[OutboxEventType.CREATED_PRODUCT],
        retry=Retry(max=2, interval=[30, 120]),
        timeout=900,
    ),
    OutboxEventType.ORDER_CREATED: JobConfig(
        fn=JOBS[OutboxEventType.ORDER_CREATED],
        retry=Retry(max=2, interval=[30, 120]),
        timeout=900,
    ),
    OutboxEventType.BILLING_CREATED: JobConfig(
        fn=JOBS[OutboxEventType.BILLING_CREATED],
        retry=Retry(max=2, interval=[30, 120]),
        timeout=900,
    ),
    OutboxEventType.UPDATE_ORDER: JobConfig(
        fn=JOBS[OutboxEventType.UPDATE_ORDER],
        retry=Retry(max=2, interval=[30, 120]),
        timeout=900,
    ),
    OutboxEventType.VALIDATE_SELECTED_PURCHASE_ORDER: JobConfig(
        # Sem este registro o poller classifica o evento de seleção manual como
        # desconhecido e a associação global dos itens nunca é executada.
        fn=JOBS[OutboxEventType.VALIDATE_SELECTED_PURCHASE_ORDER],
        retry=Retry(max=2, interval=[30, 120]),
        timeout=900,
    ),
    OutboxEventType.ENSURE_PRODUCT_ESTABLISHMENT: JobConfig(
        fn=JOBS[OutboxEventType.ENSURE_PRODUCT_ESTABLISHMENT],
        retry=Retry(max=2, interval=[30, 120]),
        timeout=900,
    ),
}
