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


def find_best_xml_item(
    result: MatchExtra, items: list[XMLImportItems], matcher: XMLMatcher
):
    assignment = matcher.assign_items(items, [result])
    if not assignment["assignments"]:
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
    blocking_issues = [
        issue
        for issue in assignment["issues"]
        if issue.get("motivo") != "LINHAS_AMBIGUAS"
    ]
    return assignments, blocking_issues
