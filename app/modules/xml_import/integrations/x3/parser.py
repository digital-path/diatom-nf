from __future__ import annotations

from decimal import Decimal
from xml.etree import ElementTree as ET

from typing import TYPE_CHECKING
from urllib.parse import parse_qs, urlparse

from pydantic import BaseModel


if TYPE_CHECKING:
    from app.workers.schemas.match import MatchExtra


class Pedidos(BaseModel):
    codigo_fornecedor: str
    pedido: str
    valor: Decimal
    data_recebimento: str
    operacao_fiscal: str | None = None


def parser_x3_to_bpsnum(
    payload: dict[str, list[dict[str, str]]],
) -> list[dict[str, str | None]] | None:
    """
    Converte recursos ``YVSPYT2`` em resumos de pedidos.

    Args:
        payload: Resposta JSON da listagem de pedidos do fornecedor.

    Returns:
        list[Pedidos] | None: Pedidos ordenados por número decrescente.

    Observações:
        O valor total usado pela associação vem de ``TTNFE`` e é convertido para
        ``Decimal`` pelo schema ``Pedidos``.
    """
    data: list[dict[str, str]] | None = payload.get("$resources")
    if not data:
        return None
    result = [
        Pedidos(
            codigo_fornecedor=d.get("BPSNUM"),
            pedido=d.get("POHNUM"),
            valor=d.get("TTNFE"),
            data_recebimento=d.get("ORDDAT"),
            operacao_fiscal=str(d.get("CODOPF")),
        )
        for d in data
    ]

    return sorted(result, key=lambda k: k.pedido, reverse=True)


def parser_next_cursor(payload: dict) -> str | None:
    """
    Extrai o cursor da próxima página da resposta X3.

    Args:
        payload: Resposta JSON contendo ``$links.$next.$url``.

    Returns:
        str | None: Parâmetro ``key`` da próxima URL ou ``None`` no fim.
    """
    links = payload.get("$links") or {}
    next_link = links.get("$next") or {}
    next_url = next_link.get("$url")
    if not next_url:
        return None

    return parse_qs(urlparse(next_url).query).get("key", [None])[0]


def parser_total_results(payload: dict) -> int | None:
    """
    Extrai o total de resultados informado pelo X3.

    Args:
        payload: Resposta JSON da consulta.

    Returns:
        int | None: Total convertido ou ``None`` quando ausente/inválido.
    """
    total = payload.get("$totalResults")
    try:
        return int(total) if total is not None else None
    except TypeError, ValueError:
        return None


def parser_x3_to_product(
    payload: dict[str, list[dict[str, str]]],
) -> list["MatchExtra"] | None:
    """
    Converte recursos ``YVSPYT5`` em linhas comparáveis do pedido.

    Args:
        payload: Resposta JSON com as linhas do pedido.

    Returns:
        list[MatchExtra] | None: Linhas com código, quantidade, preço, unidade,
        CFOP e fornecedor.

    Observações:
        O código do produto é preservado, mas a associação XML × pedido não usa
        esse campo isoladamente, pois várias linhas podem repetir o mesmo
        código.
    """
    from app.workers.schemas.match import MatchExtra

    data: list[dict[str, str]] | None = payload.get("$resources")

    if not data:
        return None

    return [
        MatchExtra(
            linha=d["POPLIN"],
            item_referencia=d.get("ITMREF"),
            nome=d.get("PLMITMREF"),
            quantidade=d.get("QTYUOM"),
            valor_unitario=d.get("GROPRI"),
            unidade=d.get("STU") or d.get("UOM") or d.get("UOMSTU"),
            codigo_fiscal=d.get("XQCFOP"),
            codigo_fornecedor=d.get("BPSNUM"),
            variacao_codigo_fiscal=d.get("XQVARCFOP"),
            codigo_tributario_icms=d.get("XQCSTICMS"),
            codigo_tributario_pis=d.get("XQCSTPIS"),
            codigo_tributario_cofins=d.get("XQCSTCOF"),
            origem_icms=d.get("XQORIGEMICMS"),
            codigo_tributario_ipi=d.get("XQCSTIPI"),
        )
        # {
        #     "linha": d["POPLIN"],
        #     "item_referencia": d.get("ITMREF"),
        #     "nome": d.get("PLMITMREF"),
        #     "quantidade": d.get("QTYUOM"),
        #     "valor_unitario": d.get("GROPRI"),
        #     "codigo_fiscal": d.get("XQCFOP"),
        #     "codigo_fornecedor": d.get("BPSNUM"),
        #     "variacao_codigo_fiscal": d.get("XQVARCFOP"),
        #     "codigo_tributario_icms": d.get("XQCSTICMS"),
        #     "codigo_tributario_pis": d.get("XQCSTPIS"),
        #     "codigo_tributario_cofins": d.get("XQCSTCOF"),
        #     "origem_icms": d.get("XQORIGEMICMS"),
        #     "codigo_tributario_ipi": d.get("XQCSTIPI"),
        # }
        for d in data
    ]


def extrair_pthnum_e_impostos_por_poplin(soap_xml: str) -> dict[str, str] | None:
    """
    Extrai da resposta SOAP do X3:

    - PTHNUM
    - Para cada linha da TAB PTH1_2, associa o POPLIN com:
        - XQCFOP
        - XQORIGEMICMS
        - XQCSTICMS
        - XQCSTIPI
        - XQCSTPIS
        - XQCSTCOF

    Retorno:
    {
        "pthnum": "DM0012603REC00000010",
        "linhas": {
            1000: {
                "XQCFOP": "1556",
                "XQORIGEMICMS": "0",
                "XQCSTICMS": "90",
                "XQCSTIPI": "03",
                "XQCSTPIS": "98",
                "XQCSTCOF": "98",
            },
            ...
        }
    }

    Retorna None se não conseguir encontrar o XML interno.
    """

    root = ET.fromstring(soap_xml)

    ns = {
        "soapenv": "http://schemas.xmlsoap.org/soap/envelope/",
        "wss": "http://www.adonix.com/WSS",
        "xsd": "http://www.w3.org/2001/XMLSchema",
    }

    result_xml_el = root.find(".//resultXml", ns)
    if result_xml_el is None or not result_xml_el.text:
        return None

    result_root = ET.fromstring(result_xml_el.text)

    pthnum = None
    for fld in result_root.findall(".//FLD"):
        if fld.attrib.get("NAME") == "PTHNUM":
            pthnum = fld.text
            break

    campos_desejados = {
        "XQCFOP",
        "XQORIGEMICMS",
        "XQCSTICMS",
        "XQCSTIPI",
        "XQCSTPIS",
        "XQCSTCOF",
    }

    linhas: dict[int, dict[str, str | None]] = {}

    for lin in result_root.findall('.//TAB[@ID="PTH1_2"]/LIN'):
        valores: dict[str, str | None] = {}
        poplin: int | None = None

        for fld in lin.findall("./FLD"):
            name = fld.attrib.get("NAME")
            text = fld.text

            if name == "POPLIN":
                try:
                    poplin = int(text) if text is not None and text != "" else None
                except ValueError:
                    poplin = None

            elif name in campos_desejados:
                valores[name] = text

        if poplin is not None:
            linhas[poplin] = {
                "XQCFOP": valores.get("XQCFOP"),
                "XQORIGEMICMS": valores.get("XQORIGEMICMS"),
                "XQCSTICMS": valores.get("XQCSTICMS"),
                "XQCSTIPI": valores.get("XQCSTIPI"),
                "XQCSTPIS": valores.get("XQCSTPIS"),
                "XQCSTCOF": valores.get("XQCSTCOF"),
            }

    return {
        "pthnum": pthnum,
        "linhas": linhas,
    }


def parser_estabelecimento(data: dict) -> str:
    """Realiza o parser do response para pegar o codigo do estabelecimento

    Arguments:
        data -- Dados do json do response

    Returns:
        codigo do estabelecimento
    """
    resources = data.get("$resources")
    if not resources:
        return
    return resources[0].get("FCY")
