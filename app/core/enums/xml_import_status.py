from enum import StrEnum

from app.core.enums.fiscal_status import FiscalDocumentStatus


class FrontStatus(StrEnum):
    PENDENTE = "pendente"
    PROCESSANDO = "processando"
    VALIDADO = "validado"
    DIVERGENTE = "divergente"
    REJEITADO = "rejeitado"
    FINALIZADO = "finalizado"
    COMPLETO = "completo"
    ERRO = "erro"
    PENDENTE_AVALIACAO = "pendente_avaliacao"


class XMLStatus(StrEnum):
    PENDENTE = "pendente"
    VALIDADO = "validado"
    DIVERGENTE = "divergente"
    REJEITADO = "rejeitado"
    PROCESSANDO = "processando"
    FINALIZADO = "finalizado"
    PENDENTE_AVALIACAO = "pendente_avaliacao"


class ERPStatus(StrEnum):
    PROCESSADO = "processado"
    DIVERGENCIA_VALOR = "divergencia_valor"
    DIVERGENCIA_QUANTIDADE = "divergencia_quantidade"
    SEM_DIVERGENCIA = "sem_divergencia"
    DIVERGENCIA_MULTIPLA = "divergencia_multipla"
    ENTREGA_PARCIAL_VALOR = "entrega_parcial_valor"
    ENTREGA_PARCIAL_QUANTIDADE = "entrega_parcial_quantidade"
    VALOR_MAIOR = "valor_maior"
    QUANTIDADE_MAIOR = "quantidade_maior"


class TipoAcao(StrEnum):
    ACCEPT = "accept"
    REJECT = "reject"
    PENDING = "pending"
    PARTIAL_ACCEPT = "partial_accept"
    ACCEPT_WITH_DIFF = "accept_with_diff"
    ACCEPT_NEW_VALUES = "accept_new_values"
    CREATE_ORDER = "create_order"
    REQUEST_REVIEW = "request_review"
    NEGOTIATE = "negotiate"
    SEARCH_MANUAL = "search_manual"
    UNLINK_ORDER = "unlink_order"
    UPDATE_ALL_ITEMS = "update_all_items"


PIPELINE_TO_FRONT = {
    "RECEIVED": FrontStatus.PENDENTE,
    "PARSED": FrontStatus.PROCESSANDO,
    "ORDER_SEARCHING": FrontStatus.PROCESSANDO,
    "ORDER_FOUND": FrontStatus.PROCESSANDO,
    "ORDER_NOT_FOUND": FrontStatus.DIVERGENTE,
    "ORDER_SELECTION_PENDING": FrontStatus.PENDENTE,
    "ORDER_CREATED": FrontStatus.PROCESSANDO,
    "ORDER_READY": FrontStatus.PROCESSANDO,
    "RECEPTION_PENDING": FrontStatus.PENDENTE,
    "RECEPTION_PROCESSING": FrontStatus.PROCESSANDO,
    "RECEPTION_DONE": FrontStatus.PROCESSANDO,
    "BILLING_PENDING": FrontStatus.PENDENTE,
    "BILLING_PROCESSING": FrontStatus.PROCESSANDO,
    "BILLING_DONE": FrontStatus.FINALIZADO,
    "PROCESS_COMPLETED": FrontStatus.COMPLETO,
    "ERROR": FrontStatus.REJEITADO,
    "PRODUCT_CREATE": FrontStatus.PROCESSANDO,
    "PENDENTE_AVALIACAO": FrontStatus.PENDENTE_AVALIACAO,
}

XML_TO_FRONT = {
    XMLStatus.PENDENTE: FrontStatus.PENDENTE,
    XMLStatus.PROCESSANDO: FrontStatus.PROCESSANDO,
    XMLStatus.VALIDADO: FrontStatus.VALIDADO,
    XMLStatus.DIVERGENTE: FrontStatus.DIVERGENTE,
    XMLStatus.REJEITADO: FrontStatus.REJEITADO,
    XMLStatus.FINALIZADO: FrontStatus.FINALIZADO,
    XMLStatus.PENDENTE_AVALIACAO: FrontStatus.PENDENTE_AVALIACAO,
}

FINAL_PIPELINE_STATUSES = {
    FiscalDocumentStatus.PROCESS_COMPLETED,
    FiscalDocumentStatus.ERROR,
}


def resolve_front_status(
    pipeline_status: str | None,
    xml_status: XMLStatus | None,
) -> FrontStatus:
    if pipeline_status and pipeline_status in FINAL_PIPELINE_STATUSES:
        return PIPELINE_TO_FRONT.get(pipeline_status, FrontStatus.PENDENTE)

    if xml_status:
        return XML_TO_FRONT.get(xml_status, FrontStatus.PENDENTE)

    if pipeline_status:
        return PIPELINE_TO_FRONT.get(pipeline_status, FrontStatus.PENDENTE)

    return FrontStatus.PENDENTE


class FornecedorStatus(StrEnum):
    PENDENTE_VERIFICACAO = "pendente_verificacao"  # Ainda não verificou
    EXISTENTE = "existente"  # Já estava cadastrado
    CRIADO = "criado"  # Foi criado pela automação
    ERRO_CADASTRO = "erro_cadastro"  # Tentou criar mas falhou
