from enum import StrEnum


class OutboxEventType(StrEnum):
    FIND_PURCHASE_ORDER = "find_purchase_order"
