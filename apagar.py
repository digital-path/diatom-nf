import asyncio

from app.workers.jobs import find_purchase_order, receipt_created

asyncio.run(receipt_created(4))

