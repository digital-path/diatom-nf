from decimal import ROUND_HALF_UP, Decimal

from app.core.enums.pedido import TipoAssociacao, YitfStatus
from app.workers.schemas.app import ProductCreate, ProductRow

from app.modules.purchase_order.service import PurchaseOrderService

from app.modules.xml_import.service import (
    MatchResultService,
    XMLMatcher,
)
from app.modules.xml_import.model import ItemMatchResult, XMLImportItems

from app.core.logging import logger

from app.workers.schemas.match import MatchExtra


from aiolimiter import AsyncLimiter

limiter = AsyncLimiter(5, 1)  # 5 execuções por segundo


async def fetch_products(
    item: XMLImportItems, purchase_order_service: PurchaseOrderService
) -> ProductCreate | None:
    """
    Busca no X3 o produto correspondente ao código de material da nota.

    Args:
        item: Item da NF-e que fornece código de produto, quantidade e ID local.
        purchase_order_service: Serviço usado para consultar produtos no X3.

    Returns:
        ProductCreate | None: Primeiro produto encontrado ou ``None``.

    Efeitos colaterais:
        Executa consulta HTTP por meio do serviço de pedidos.

    Observações:
        Falhas de comunicação ou resposta inválida são propagadas. Somente uma
        consulta concluída sem resultados retorna ``None`` e permite o YITM.
    """
    product = await purchase_order_service.fetch_products(item.product_code)
    if product:
        product = product[0]
        return ProductCreate(
            id=item.id,
            quantity=item.quantity,
            name=product["name"],
            code=product["code"],
        )
    return None


async def create_product(
    item: XMLImportItems,
    purchase_order_service: PurchaseOrderService,
    *,
    tipo_associacao: TipoAssociacao = TipoAssociacao.CONVENCIONAL,
    estabelecimento: str | None = None,
) -> ProductCreate | None:
    """
    Cria no X3 o produto ausente informado pela nota.

    Args:
        item: Item da nota com descrição, quantidade, unidade e NCM.
        purchase_order_service: Serviço que executa o cadastro.

    Returns:
        ProductCreate | None: Produto criado com código X3.

    Raises:
        Exception: Repropaga falhas de criação após registrar o erro.

    Efeitos colaterais:
        Cria produto no ERP.
    """
    product_row = ProductRow(
        name=item.product_description,
        quantity=item.quantity,
        item_id=item.id,
        unidade=item.unit,
        ncm=item.product_code,
    )
    try:
        return await purchase_order_service.create_product(
            product_row,
            tipo_associacao=tipo_associacao,
            estabelecimento=estabelecimento,
        )

    except Exception as e:
        logger.error(f"Erro ao criar produto: {e}")
        raise e


def mount_match_extra(
    *,
    product: ProductCreate,
    item: XMLImportItems,
    linha: int = None,
    extra: MatchExtra = None,
):
    """
    Monta a linha X3 associada a um item da nota.

    Args:
        product: Produto existente ou recém-criado no X3.
        item: Item da NF-e com preço e quantidade.
        linha: Linha provisória usada durante atualização de pedido.
        extra: Dados fiscais auxiliares herdados do processamento.

    Returns:
        MatchExtra: Objeto usado para persistir a associação local.

    Observações:
        Quantidade e preço usados na associação vêm do item XML; nome e código
        vêm do produto cadastrado no X3.
    """
    return MatchExtra(
        nome=product.name,
        item_referencia=product.code,
        quantidade=product.quantity,
        valor_unitario=item.unit_price,
        linha=linha if linha else None,
        codigo_fiscal=extra.codigo_fiscal,
    )


async def process_item(
    item,
    purchase_order_service: PurchaseOrderService,
    match_result_service: MatchResultService,
    extra: MatchExtra = None,
    linha: int = None,
    save: bool = True,
    tipo_associacao: TipoAssociacao = TipoAssociacao.CONVENCIONAL,
    estabelecimento: str | None = None,
) -> ItemMatchResult:
    """
    Garante o produto no X3 e persiste a associação de um item da nota.

    Args:
        item: Item da NF-e a processar.
        purchase_order_service: Serviço de consulta e criação de produtos.
        match_result_service: Serviço que salva o vínculo local.
        extra: Dados fiscais auxiliares.
        linha: Linha provisória usada em atualização de pedido.
        save: Mantido por compatibilidade; o fluxo atual sempre persiste.
        tipo_associacao: Classificação persistida do pedido em processamento.
        estabelecimento: Código ``STOFCY`` usado no ``YITF``.

    Returns:
        ItemMatchResult: Registro persistido da associação.

    Efeitos colaterais:
        Pode consultar/criar produto no X3 e gravar no banco local.
        O limitador compartilhado restringe a cinco operações por segundo.

    Observações:
        Erros são registrados e o retorno pode ser ``None`` em falha, apesar da
        anotação legada.
    """
    async with limiter:
        try:
            logger.info(
                "Preparando artigo | nota={} descricao={!r} "
                "tipo_associacao={} estabelecimento={}".format(
                    getattr(item, "xml_import_id", None),
                    item.product_description,
                    tipo_associacao.value,
                    estabelecimento,
                )
            )
            get_existing = getattr(match_result_service, "get_by_item", None)
            existing_match = (
                await get_existing(item.id) if callable(get_existing) else None
            )
            if existing_match and existing_match.item_referencia:
                logger.info(
                    "Reutilizando ITMREF persistido | nota={} item={} itmref={}".format(
                        getattr(item, "xml_import_id", None),
                        item.id,
                        existing_match.item_referencia,
                    )
                )
                product = ProductCreate(
                    id=item.id,
                    name=getattr(existing_match, "nome", None)
                    or item.product_description,
                    code=existing_match.item_referencia,
                    quantity=existing_match.quantidade or item.quantity,
                )
            else:
                product = await fetch_products(item, purchase_order_service)
                if not product:
                    product = await create_product(
                        item,
                        purchase_order_service,
                        tipo_associacao=tipo_associacao,
                        estabelecimento=estabelecimento,
                    )

            yitf_status = (
                YitfStatus.DONE
                if existing_match
                and getattr(existing_match, "yitf_status", None) == YitfStatus.DONE
                else YitfStatus.PENDING
                if tipo_associacao == TipoAssociacao.USO_CONSUMO
                else YitfStatus.NOT_REQUIRED
            )
            extra = mount_match_extra(
                product=product, item=item, linha=linha, extra=extra
            )
            extra.yitf_status = yitf_status

            return await match_result_service.save_match_result(
                item_id=item.id, data=extra
            )

        except Exception as e:
            logger.exception(
                "Falha ao preparar item | item_id={} descricao={!r} "
                "ncm={} operacao={}: {}".format(
                    item.id,
                    item.product_description,
                    item.product_code,
                    tipo_associacao.value,
                    e,
                )
            )
            raise


def generic_item(items: list[MatchExtra]) -> MatchExtra | None:
    """
    Localiza linhas historicamente tratadas como produtos genéricos.

    Args:
        items: Linhas do pedido.

    Returns:
        MatchExtra | None: Primeira linha cujo código pertence à lista legada.

    Observações:
        A substituição atual de pedidos compara todas as linhas antigas e não
        depende exclusivamente desta lista.
    """
    GENERICOS = ["78001", "99045", "85001"]

    for item in items:
        if item.item_referencia in GENERICOS:
            return item
    return None


def _line_decimal(value) -> Decimal | None:
    """
    Normaliza valores usados na assinatura de uma linha do pedido.

    Args:
        value: Quantidade ou preço em qualquer representação numérica.

    Returns:
        Decimal | None: Valor com quatro casas ou ``None`` quando ausente.
    """
    if value in (None, ""):
        return None
    return Decimal(str(value)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def order_line_signature(item) -> tuple[str, Decimal | None, Decimal | None] | None:
    """
    Cria a assinatura usada para reconhecer uma linha do pedido.

    Args:
        item: Linha com código, quantidade e preço unitário.

    Returns:
        tuple | None: Código, quantidade e preço normalizados; ``None`` quando
        não existe código.

    Observações:
        A assinatura inclui preço justamente para distinguir linhas de mesmo
        código e quantidade, como no cenário de materiais repetidos.
    """
    item_reference = getattr(item, "item_referencia", None)
    if not item_reference:
        return None
    return (
        str(item_reference).strip(),
        _line_decimal(getattr(item, "quantidade", None)),
        _line_decimal(getattr(item, "valor_unitario", None)),
    )


def reconcile_order_lines(
    expected_items: list,
    current_lines: list[MatchExtra],
) -> tuple[dict[int, int], list[MatchExtra]]:
    """
    Reconcilia itens esperados com linhas atuais sem reutilizar candidatos.

    Args:
        expected_items: Itens que devem existir após a atualização.
        current_lines: Linhas consultadas atualmente no X3.

    Returns:
        tuple: Mapa ``expected_index -> current_index`` e linhas não
        consumidas.

    Observações:
        É usado na atualização de pedidos para tornar a operação repetível. Cada
        linha atual só pode ser consumida uma vez.
    """
    assignments, unmatched, _ = reconcile_order_lines_detailed(
        expected_items,
        current_lines,
    )
    return assignments, [item for _, item in unmatched]


def reconcile_order_lines_detailed(
    expected_items: list,
    current_lines: list[MatchExtra],
) -> tuple[dict[int, int], list[tuple[int, MatchExtra]], list[dict]]:
    """
    Reconcilia linhas e explica por que cada item esperado ficou sem par.

    A comparação continua determinística por ITMREF, quantidade e preço, com
    `Decimal` de quatro casas. Cada linha retornada pelo X3 só pode confirmar
    um item esperado.
    """
    unmatched = list(enumerate(current_lines))
    assignments: dict[int, int] = {}
    diagnostics: list[dict] = []

    for expected_index, expected in enumerate(expected_items):
        signature = order_line_signature(expected)
        if signature is None:
            diagnostics.append(
                {
                    "expected_index": expected_index,
                    "reason": "ITMREF_AUSENTE_NO_ESPERADO",
                }
            )
            continue

        match_position = None
        for position, (_, current) in enumerate(unmatched):
            if order_line_signature(current) == signature:
                match_position = position
                break
        if match_position is not None:
            current_index, _ = unmatched.pop(match_position)
            assignments[expected_index] = current_index
            continue

        expected_ref, expected_qty, expected_price = signature
        same_reference = [
            current
            for _, current in unmatched
            if str(getattr(current, "item_referencia", "")).strip() == expected_ref
        ]
        quantity_matches = [
            current
            for current in same_reference
            if _line_decimal(getattr(current, "quantidade", None)) == expected_qty
        ]
        price_matches = [
            current
            for current in same_reference
            if _line_decimal(getattr(current, "valor_unitario", None))
            == expected_price
        ]
        if not same_reference:
            reason = "REFERENCIA_AUSENTE_NO_RETORNO"
        elif not quantity_matches and not price_matches:
            reason = "QUANTIDADE_E_PRECO_DIVERGENTES"
        elif not quantity_matches:
            reason = "QUANTIDADE_DIVERGENTE"
        elif not price_matches:
            reason = "PRECO_DIVERGENTE"
        else:
            reason = "LINHA_NAO_DISPONIVEL_POR_EXCLUSIVIDADE"
        diagnostics.append(
            {
                "expected_index": expected_index,
                "reason": reason,
                "itmref": expected_ref,
                "expected_quantity": str(expected_qty),
                "expected_price": str(expected_price),
                "returned_candidates": [
                    {
                        "poplin": getattr(current, "linha", None),
                        "itmref": getattr(current, "item_referencia", None),
                        "quantity": str(getattr(current, "quantidade", None)),
                        "price": str(getattr(current, "valor_unitario", None)),
                    }
                    for current in same_reference
                ],
            }
        )

    return assignments, unmatched, diagnostics


def order_lines_total(items: list[MatchExtra]) -> Decimal:
    """
    Soma os valores das linhas do pedido em centavos.

    Args:
        items: Linhas com quantidade e preço unitário.

    Returns:
        Decimal: Total com duas casas; linhas sem dados completos são ignoradas.

    Observações:
        O total de cada linha é arredondado antes da soma para refletir valores
        financeiros individuais.
    """
    total = Decimal(0)
    for item in items:
        quantity = _line_decimal(getattr(item, "quantidade", None))
        unit_price = _line_decimal(getattr(item, "valor_unitario", None))
        if quantity is None or unit_price is None:
            continue
        line_total = (quantity * unit_price).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        total += line_total
    return total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def find_best_xml_item(
    result: MatchExtra, items: list[XMLImportItems], matcher: XMLMatcher
):
    """
    Encontra um único item XML para uma linha isolada do pedido.

    Args:
        result: Linha do X3.
        items: Candidatos da nota fiscal.
        matcher: Matcher que executa a atribuição global.

    Returns:
        XMLImportItems | None: Item inequívoco ou ``None`` em ausência ou
        ambiguidade.

    Observações:
        A atribuição é feita globalmente sobre todos os candidatos mesmo quando
        apenas uma linha do pedido é consultada.
    """
    assignment = matcher.assign_items(items, [result])
    if assignment["ambiguous"] or not assignment["assignments"]:
        return None

    matches = assignment["assignments"]
    if len(matches) != 1:
        return None
    return items[matches[0]["xml_index"]]


def match_xml_items_to_order(
    results: list[MatchExtra],
    items: list[XMLImportItems],
    matcher: XMLMatcher,
) -> tuple[dict[int, XMLImportItems], list[dict]]:
    """
    Associa todas as linhas do XML às linhas do pedido em uma única operação.

    Args:
        results: Linhas do pedido, preferencialmente ordenadas por ``linha``.
        items: Itens da nota fiscal.
        matcher: Matcher que resolve a matriz global e ambiguidades.

    Returns:
        tuple: Mapa ``order_index -> XMLImportItems`` e lista de problemas.

    Observações:
        O mapa usa o índice da lista de resultados recebida. O chamador deve
        ordenar ``results`` antes e percorrer a mesma ordem.
    """
    assignment = matcher.assign_items(items, results)
    assignments = {
        match["order_index"]: items[match["xml_index"]]
        for match in assignment["assignments"]
    }
    return assignments, assignment["issues"]
