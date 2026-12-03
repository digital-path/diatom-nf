from enum import StrEnum


class FiscalDocumentStatus(StrEnum):
    RECEIVED = "RECEIVED"
    PARSED = "PARSED"
    ORDER_SEARCHING = "ORDER_SEARCHING"
    ORDER_FOUND = "ORDER_FOUND"
    ORDER_NOT_FOUND = "ORDER_NOT_FOUND"
    ORDER_SELECTION_PENDING = "ORDER_SELECTION_PENDING"
    ORDER_CREATED = "ORDER_CREATED"
    ORDER_READY = "ORDER_READY"
    RECEPTION_PENDING = "RECEPTION_PENDING"
    RECEPTION_PROCESSING = "RECEPTION_PROCESSING"
    RECEPTION_DONE = "RECEPTION_DONE"
    BILLING_PENDING = "BILLING_PENDING"
    BILLING_PROCESSING = "BILLING_PROCESSING"
    BILLING_DONE = "BILLING_DONE"
    PROCESS_COMPLETED = "PROCESS_COMPLETED"
    ERROR = "ERROR"
    PRODUCT_CREATE = "PRODUCT_CREATE"


STATUS_LABELS_PT = {
    "RECEIVED": "Recebemos seu documento",
    "PARSED": "Analisamos o documento",
    "ORDER_SEARCHING": "Pesquisando pedidos no ERP",
    "ORDER_FOUND": "Encontramos seu pedido",
    "ORDER_NOT_FOUND": "Não encontramos o pedido",
    "ORDER_SELECTION_PENDING": "Escolha de pedido necessária",
    "ORDER_CREATED": "Criamos o pedido",
    "ORDER_READY": "Pedido pronto",
    "RECEPTION_PENDING": "Aguardando Recepção",
    "RECEPTION_PROCESSING": "Estamos recebendo os itens",
    "RECEPTION_DONE": "Recepção concluído",
    "BILLING_PENDING": "Aguardando faturamento",
    "BILLING_PROCESSING": "Faturamento em andamento",
    "BILLING_DONE": "Faturamento concluído",
    "PROCESS_COMPLETED": "Tudo finalizado",
    "ERROR": "Ocorreu um problema",
    "PRODUCT_CREATE": "Cadastrando produto",
}
