import asyncio

from app.workers.jobs import receipt_created, order_created, create_product, billing_created, find_purchase_order

# asyncio.run(find_purchase_order(1))
asyncio.run(receipt_created(2))
# asyncio.run(order_created(3))
# asyncio.run(receipt_created(4))
