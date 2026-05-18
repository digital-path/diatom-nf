import asyncio

from app.workers.jobs import find_purchase_order, update_order, receipt_created, billing_created, create_product, order_created

# asyncio.run(find_purchase_order(1))
# asyncio.run(create_product(24))
# asyncio.run(order_created(30))
# asyncio.run(receipt_created(54))
# asyncio.run(update_order(2))
# asyncio.run(billing_created(55))
