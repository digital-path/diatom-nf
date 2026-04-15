from enum import StrEnum


class XMLStatus(StrEnum):
    PENDENTE = "pendente"
    VALIDADO = "validado"
    DIVERGENTE = "divergente"
    REJEITADO = "rejeitado"
    PROCESSANDO = "processando"


class ERPStatus(StrEnum):
    PROCESSADO = "processado"
    DIVERGENCIA_VALOR = "divergencia_valor"
    DIVERGENCIA_QUANTIDADE = "divergencia_quantidade"
    SEM_DIVERGENCIA = "sem_divergencia"
    DIVERGENCIA_MULTIPLA = "divergencia_multipla"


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
