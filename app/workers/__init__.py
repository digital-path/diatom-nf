from .jobs import (
    find_purchase_order,
    receipt_created,
    order_created,
    create_product,
    billing_created,
)


JOBS = {
    job.__name__: job
    for job in [
        find_purchase_order,
        receipt_created,
        order_created,
        create_product,
        billing_created,
    ]
}
__all__ = [
    "find_purchase_order",
    "receipt_created",
    "billing_created",
    "order_created",
    "create_product",
]
