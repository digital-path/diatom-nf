from datetime import datetime
from decimal import Decimal
from typing import Mapping

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.integrations.x3 import X3HttpClient
from app.modules.purchase_order.integrations.x3.clients import create_product
from app.modules.purchase_order.integrations.x3.mapper import (
    build_ypoh_object_xml,
    map_purchase_order_to_x3_xml,
)
from app.modules.purchase_order.integrations.x3.parser import (
    extrair_itens,
    extrair_pohnum,
    get_itmref_from_soap,
    parse_products_response,
)
from app.modules.purchase_order.integrations.x3.units.normalizer import normalize_unit
from app.modules.purchase_order.integrations.x3.urls import mount_product_url
from app.modules.purchase_order.model import PurchaseOrderModel
from app.modules.purchase_order.repository import PurchaseOrderRepository
from app.modules.xml_import.model import XMLImportItems
from app.shared.services.base import BaseService
from app.workers.schemas.app import ProductCreate, ProductRow
from app.core.logging import logger
from app.core.config import settings


def is_fracao(valor: Decimal) -> bool:
    if not isinstance(valor, Decimal):
        return False

    return valor != valor.to_integral_value()


class PurchaseOrderService(BaseService):
    def __init__(self, session: AsyncSession, client: X3HttpClient | None = None):
        super().__init__(session=session, client=client)
        self.repo = PurchaseOrderRepository(session)

    async def save_purchase_order(
        self,
        purchase_order_data: str,
        tracking_id: int,
        operacao_fiscal: str,
        # order_date: datetime,
        was_created: bool = False,
    ) -> PurchaseOrderModel:
        return await self.repo.create(
            purchase_order_data=purchase_order_data,
            tracking_id=tracking_id,
            operacao_fiscal=operacao_fiscal,
            # order_date=order_date,
            was_created=was_created,
        )

    async def create_product(self, product: ProductRow) -> ProductCreate:
        logger.info(f"Criando produto {product.name}")
        normalized_unit = normalize_unit(
            product.unidade, context={"descricao": product.name}
        )
        logger.info(f"Unidade: {product.name} normalizada: {normalized_unit}")
        result = await create_product(
            product.name, x3_client=self.client, tipo_produto=normalized_unit
        )

        _product = get_itmref_from_soap(result.text, product.name)
        return ProductCreate(**_product, quantity=product.quantity)

    async def fetch_products(self, product_name: str) -> list[dict]:
        logger.info(f"Buscando produto {product_name}")
        url = mount_product_url(product_name)
        response = await self.client.get(url)
        return parse_products_response(response.json())

    async def create_order(
        self, items: list[XMLImportItems], codigo_fornecedor: str
    ) -> tuple[str, list[dict]]:
        object_xml = build_ypoh_object_xml(
            bpsnum=codigo_fornecedor,
            lines=items,
        )
        soap_xml = map_purchase_order_to_x3_xml(object_xml)
        logger.info(f"Enviando XML para X3: {codigo_fornecedor}")
        response = await self.client.post(
            url=settings.x3_base_send_url, payload=soap_xml
        )
        logger.success(f"X3 respondeu: {codigo_fornecedor}")
        return extrair_pohnum(response.text), extrair_itens(response.text)

    async def update_lines(self, tracking_id: int, lines: Mapping[str, str | None]):
        return await self.repo.update_lines(tracking_id, lines)
