from enum import StrEnum


class XMLStatus(StrEnum):
    PENDENTE = "pendente"
    VALIDADO = "validado"
    DIVERGENTE = "divergente"
    REJEITADO = "rejeitado"
    PROCESSANDO = "processando"

class ERPStatus(StrEnum):
    DIVERGENCIA_VALOR = "divergencia_valor"
    DIVERGENCIA_QUANTIDADE = "divergencia_quantidade"
    SEM_DIVERGENCIA = "sem_divergencia"
    DIVERGENCIA_MULTIPLA = "divergencia_multipla"