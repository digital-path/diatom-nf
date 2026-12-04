# import asyncio
#
# from app.workers.jobs import (
#     billing_created,
#     create_product,
#     find_purchase_order,
#     order_created,
#     receipt_created,
#     update_order,
# )

# Execuções manuais ficam desabilitadas por padrão para evitar chamadas
# acidentais ao ERP. Descomente apenas o cenário que será diagnosticado.
# asyncio.run(find_purchase_order(1))
# asyncio.run(create_product(2))
# asyncio.run(order_created(3))
# asyncio.run(receipt_created(4))
# asyncio.run(update_order(2))
# asyncio.run(billing_created(7))
