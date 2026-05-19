from decimal import Decimal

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
        product = await purchase_order_service.fetch_products(item.product_description)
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
        return None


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
    GENERICOS = [78001, 99045, 85001]

    for item in items:
        if int(item.item_referencia) in GENERICOS:
            return item
    return None


def find_best_xml_item(
    result: MatchExtra, items: list[XMLImportItems], matcher: XMLMatcher
):
    best_item = None
    best_score = 0
    result_data = result.model_dump().copy()

    for item in items:
        score = 0

        try:
            if matcher.same_item(
                result=result_data, item=item, threshold=Decimal("0.65")
            ):
                score += 4
        except Exception:
            pass

        try:
            if matcher.same_value(result=result_data, item=item):
                score += 2
        except Exception:
            pass

        try:
            if matcher.same_quantity(result=result_data, item=item):
                score += 2
        except Exception:
            pass

        if score > best_score:
            best_item = item
            best_score = score

    return best_item if best_score else None
