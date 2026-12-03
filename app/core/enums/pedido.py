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
