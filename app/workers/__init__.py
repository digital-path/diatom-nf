from .jobs import (
    billing_created,
    create_product,
    ensure_product_establishment,
    find_purchase_order,
    order_created,
    receipt_created,
    update_order,
    validate_selected_purchase_order,
)

JOBS = {
    job.__name__: job
    for job in [
        find_purchase_order,
        receipt_created,
        order_created,
        create_product,
        billing_created,
        update_order,
        validate_selected_purchase_order,
        ensure_product_establishment,
    ]
}
__all__ = [
    "find_purchase_order",
    "receipt_created",
    "billing_created",
    "order_created",
    "create_product",
    "update_order",
    "validate_selected_purchase_order",
    "ensure_product_establishment",
]
