from enum import Enum


class XMLStatus(str, Enum):
    PENDENTE = "pendente"
    VALIDADO = "validado"
    DIVERGENTE = "divergente"
    REJEITADO = "rejeitado"
    PROCESSANDO = "processando"
