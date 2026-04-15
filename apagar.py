import asyncio

from app.workers.jobs import find_purchase_order, receipt_created, order_created, create_product

# asyncio.run(find_purchase_order(1))
# asyncio.run(create_product(2))
# asyncio.run(order_created(3))
asyncio.run(receipt_created(4))
