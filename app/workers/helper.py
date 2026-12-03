from decimal import ROUND_HALF_UP, Decimal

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
    try:
        product = await purchase_order_service.fetch_products(item.product_code)
        if product:
            product = product[0]
            product = ProductCreate(
                id=item.id,
                quantity=item.quantity,
                name=product["name"],
                code=product["code"],
            )
            return product
        return None
    except Exception as e:
        logger.error(f"Erro ao buscar produto: {e}")
        return None


async def create_product(
    item: XMLImportItems, purchase_order_service: PurchaseOrderService
) -> ProductCreate | None:
    product_row = ProductRow(
        name=item.product_description,
        quantity=item.quantity,
        unidade=item.unit,
        ncm=item.product_code,
    )
    try:
        return await purchase_order_service.create_product(product_row)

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
) -> ItemMatchResult:
    async with limiter:
        try:
            product = await fetch_products(item, purchase_order_service)
            if not product:
                product = await create_product(item, purchase_order_service)
            extra = mount_match_extra(
                product=product, item=item, linha=linha, extra=extra
            )

            return await match_result_service.save_match_result(
                item_id=item.id, data=extra
            )

        except Exception as e:
            logger.error(f"Erro ao processar item {item.id}: {e}")


def generic_item(items: list[MatchExtra]) -> MatchExtra | None:
    GENERICOS = ["78001", "99045", "85001"]

    for item in items:
        if item.item_referencia in GENERICOS:
            return item
    return None


def _line_decimal(value) -> Decimal | None:
    if value in (None, ""):
        return None
    return Decimal(str(value)).quantize(Decimal("0.0001"), rounding=ROUND_HALF_UP)


def order_line_signature(item) -> tuple[str, Decimal | None, Decimal | None] | None:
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
    """Associa, sem reutilizar linhas, os itens esperados às linhas atuais."""
    unmatched = list(enumerate(current_lines))
    assignments: dict[int, int] = {}

    for expected_index, expected in enumerate(expected_items):
        signature = order_line_signature(expected)
        if signature is None:
            continue

        for position, (current_index, current) in enumerate(unmatched):
            if order_line_signature(current) == signature:
                assignments[expected_index] = current_index
                unmatched.pop(position)
                break

    return assignments, [item for _, item in unmatched]


def order_lines_total(items: list[MatchExtra]) -> Decimal:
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
    """Associate all invoice lines to order lines in one global assignment."""
    assignment = matcher.assign_items(items, results)
    assignments = {
        match["order_index"]: items[match["xml_index"]]
        for match in assignment["assignments"]
    }
    return assignments, assignment["issues"]
