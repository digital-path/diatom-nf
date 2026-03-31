import asyncio

from app.workers.jobs import find_purchase_order

asyncio.run(find_purchase_order(1))
