from enum import StrEnum


class OutboxEventType(StrEnum):
    FIND_PURCHASE_ORDER = "find_purchase_order"
    VALIDATE_SELECTED_PURCHASE_ORDER = "validate_selected_purchase_order"
    RECEIPT_CREATED = "receipt_created"
    BILLING_CREATED = "billing_created"
    ORDER_CREATED = "order_created"
    CREATED_PRODUCT = "create_product"
    UPDATE_ORDER = "update_order"
    ENSURE_PRODUCT_ESTABLISHMENT = "ensure_product_establishment"
