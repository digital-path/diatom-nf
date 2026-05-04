import enum


class TipoPedido(str, enum.Enum):
    UNICO = "unico"
    COMBINADO = "multiplos_pedidos"
    NAO_ENCONTRADO = "nao_encontrado"
    DUVIDA = "duvida"
    GENERICO = "generico"
