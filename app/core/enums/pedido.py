import enum


class TipoPedido(str, enum.Enum):
    UNICO = "unico"
    COMBINADO = "multiplos_pedidos"
    NAO_ENCONTRADO = "nao_encontrado"
    DUVIDA = "duvida"
    GENERICO = "generico"


class TipoAssociacao(str, enum.Enum):
    CONVENCIONAL = "convencional"
    USO_CONSUMO = "uso_consumo"


class YitfStatus(str, enum.Enum):
    NOT_REQUIRED = "not_required"
    PENDING = "pending"
    PROCESSING = "processing"
    DONE = "done"
    ERROR = "error"


class OrderSearchStatus(str, enum.Enum):
    AGUARDANDO_PESQUISA = "aguardando_pesquisa"
    PESQUISANDO = "pesquisando"
    NAO_ENCONTRADO = "nao_encontrado"
    SELECAO_MANUAL = "selecao_manual"
    ENCONTRADO = "encontrado"
