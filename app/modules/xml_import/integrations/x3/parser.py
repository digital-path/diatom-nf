from pydantic import BaseModel


class Pedidos(BaseModel):
    codigo_fornecedor: str
    pedido: str
    valor: float
    data_recebimento: str


def parser_x3_to_bpsnum(
    payload: dict[str, list[dict[str, str]]],
) -> list[dict[str, str | None]] | None:
    data: list[dict[str, str]] | None = payload.get("$resources")
    if not data:
        return None
    result = [
        Pedidos(
            codigo_fornecedor=d.get("BPSNUM"),
            pedido=d.get("POHNUM"),
            valor=d.get("TTNFE"),
            data_recebimento=d.get("ORDDAT"),
        )
        for d in data
    ]

    return sorted(result, key=lambda k: k.pedido, reverse=True)


def parser_x3_to_product(
    payload: dict[str, list[dict[str, str]]],
) -> list[dict[str, str | None]] | None:
    data: list[dict[str, str]] | None = payload.get("$resources")

    if not data:
        return None
    return [
        {
            "linha": d["POPLIN"],
            "item_referencia": d.get("ITMREF"),
            "nome": d.get("PLMITMREF"),
            "quantidade": d.get("QTYUOM"),
            "valor_unitario": d.get("GROPRI"),
            "codigo_fiscal": d.get("XQCFOP"),
            "codigo_tributario": d.get("XQCSTICMS"),
        }
        for d in data
    ]
