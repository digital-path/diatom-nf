import asyncio

from app.workers.jobs import find_purchase_order, receipt_created

asyncio.run(find_purchase_order(1))
asyncio.run(receipt_created(2))
# asyncio.run(order_created(3))
# asyncio.run(receipt_created(4))
