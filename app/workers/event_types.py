from enum import StrEnum


class OutboxEventType(StrEnum):
    FIND_PURCHASE_ORDER = "find_purchase_order"
    RECEIPT_CREATED = "receipt_created"
    BILLING_CREATED = "billing_created"
