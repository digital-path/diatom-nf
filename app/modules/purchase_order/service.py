from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession
from pydantic import TypeAdapter

from app.core.config import settings
from app.core.enums.pedido import TipoAssociacao, YitfStatus
from app.core.integrations.x3 import X3HttpClient
from app.core.logging import logger
from app.modules.purchase_order.integrations.x3.clients import (
    create_product,
    ensure_product_in_establishment as send_yitf,
)
from app.modules.purchase_order.integrations.x3.mapper import (
    build_ypoh_object_xml,
    map_purchase_order_to_x3_xml,
)
from app.modules.purchase_order.integrations.x3.parser import (
    extrair_itens,
    extrair_pohnum,
    get_itmref_from_soap,
    parse_yitf_response,
    parse_products_response,
)
from app.modules.purchase_order.integrations.x3.units.normalizer import normalize_unit
from app.modules.purchase_order.integrations.x3.urls import mount_product_url
from app.modules.purchase_order.model import PurchaseOrderModel
from app.modules.purchase_order.repository import PurchaseOrderRepository
from app.modules.purchase_order.schemas.x3 import ERPItemSchema
from app.modules.xml_import.model import XMLImportItems
from app.shared.services.base import BaseService
from app.workers.schemas.app import ProductCreate, ProductRow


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
        tipo_associacao: TipoAssociacao = TipoAssociacao.CONVENCIONAL,
    ) -> PurchaseOrderModel:
        return await self.repo.create(
            purchase_order_data=purchase_order_data,
            tracking_id=tracking_id,
            operacao_fiscal=operacao_fiscal,
            # order_date=order_date,
            was_created=was_created,
            tipo_associacao=tipo_associacao,
        )

    async def create_product(
        self,
        product: ProductRow,
        *,
        tipo_associacao: TipoAssociacao = TipoAssociacao.CONVENCIONAL,
        estabelecimento: str | None = None,
    ) -> ProductCreate:
        """
        Cria um artigo e preserva o ITMREF retornado pelo X3.

        Args:
            product: Dados do artigo extraídos da NF-e.
            tipo_associacao: Classificação do pedido que originou o artigo.
            estabelecimento: Código ``STOFCY`` usado pelo ``YITF``.

        Returns:
            ProductCreate: Artigo com o ``ITMREF`` confirmado pelo X3.

        Raises:
            ValueError: Quando o X3 não retorna um ``ITMREF`` válido.
        Efeitos colaterais:
            Envia ``YITM`` e persiste o vínculo pendente para as próximas etapas.

        Observações:
            O YITF é executado depois, pelo job de preparação de artigos, para
            que o ITMREF sobreviva a uma falha e não exija novo YITM no retry.
        """
        logger.info(f"Criando produto {product.name}")
        normalized_unit = normalize_unit(
            product.unidade, context={"descricao": product.name}
        )
        logger.info(f"Unidade: {product.name} normalizada: {normalized_unit}")

        result = await create_product(
            product.name, x3_client=self.client, tipo_produto=normalized_unit, ncm=product.ncm
        )

        _product = get_itmref_from_soap(result.text, product.name)
        if not _product or not str(_product.get("code") or "").strip():
            raise ValueError(
                f"O X3 não retornou um ITMREF válido para o artigo {product.name}"
            )

        created_product = ProductCreate(**_product, quantity=product.quantity)
        if product.item_id is not None:
            from app.modules.xml_import.service import MatchResultService

            await MatchResultService(session=self.session).save_yitm_product(
                item_id=product.item_id,
                item_reference=created_product.code,
                name=created_product.name,
                quantity=created_product.quantity,
                yitf_status=(
                    YitfStatus.PENDING
                    if tipo_associacao == TipoAssociacao.USO_CONSUMO
                    else YitfStatus.NOT_REQUIRED
                ),
            )
        return created_product

    async def ensure_product_in_establishment(
        self,
        *,
        itmref: str,
        estabelecimento: str | None,
        product_description: str | None = None,
    ) -> None:
        """
        Garante o cadastro do artigo no estabelecimento via ``YITF``.

        Args:
            itmref: Código do artigo no X3.
            estabelecimento: Código do estabelecimento da NF-e.
            product_description: Descrição usada nos logs operacionais.

        Raises:
            ValueError: Quando ``ITMREF`` ou ``STOFCY`` está vazio.
            RuntimeError: Quando o X3 não confirma a gravação nem informa que o
                artigo já está cadastrado no estabelecimento.

        Efeitos colaterais:
            Envia uma requisição SOAP ``YITF``.
        """
        item_code = str(itmref or "").strip()
        site_code = str(estabelecimento or "").strip()
        if not item_code:
            raise ValueError("Não é permitido executar YITF sem ITMREF")
        if not site_code:
            raise ValueError("Não é permitido executar YITF sem STOFCY")

        response = await send_yitf(
            itmref=item_code,
            stofcy=site_code,
            x3_client=self.client,
        )
        result = parse_yitf_response(
            response.text,
            itmref=item_code,
            stofcy=site_code,
        )
        if not result["success"]:
            logger.error(
                "YITF não confirmado | produto={!r} itmref={} stofcy={} "
                "status={} mensagens={}".format(
                    product_description,
                    item_code,
                    site_code,
                    result["status"],
                    result["messages"],
                )
            )
            raise RuntimeError(
                "O X3 não confirmou a associação do artigo "
                f"{item_code} ao estabelecimento {site_code}: "
                f"{result['messages']}"
            )

        logger.info(
            "YITF confirmado | produto={!r} itmref={} stofcy={} "
            "ja_cadastrado={} mensagens={}".format(
                product_description,
                item_code,
                site_code,
                result["already_registered"],
                result["messages"],
            )
        )

    async def fetch_products(self, ncm: str) -> list[dict]:
        logger.info(f"Buscando produto {ncm}")
        url = mount_product_url(ncm)
        response = await self.client.get(url)
        return parse_products_response(response.json())

    async def create_order(
        self,
        items: list[XMLImportItems],
        codigo_fornecedor: str,
        operacao_fiscal: str,
        estabelecimento: str,
    ) -> tuple[str, list[ERPItemSchema]]:
        """
        Cria o pedido de compra no X3 com os itens da nota.

        Args:
            items: Itens XML previamente processados em ``ItemMatchResult``.
            codigo_fornecedor: Código ``BPSNUM`` do fornecedor.
            operacao_fiscal: Operação fiscal aplicada ao pedido.
            estabelecimento: Estabelecimento ``POHFCY``.

        Returns:
            tuple: Número retornado pelo X3 e linhas criadas.

        Efeitos colaterais:
            Envia o pedido ao X3 e grava arquivos locais de requisição/resposta.

        Observações:
            Este é o único fluxo de criação de pedido utilizado pelo worker.
        """
        object_xml = build_ypoh_object_xml(
            bpsnum=codigo_fornecedor,
            lines=items,
            codopf=operacao_fiscal,
            fcy=estabelecimento,
        )
        soap_xml = map_purchase_order_to_x3_xml(object_xml)
        logger.info(f"Enviando XML para X3: {codigo_fornecedor}")
        with open("request_order.xml", "w") as f:
            f.write(soap_xml)
        response = await self.client.post(
            url=settings.x3_base_send_url, payload=soap_xml
        )
        with open("response_order.xml", "w") as f:
            f.write(response.text)
        logger.success(f"X3 respondeu: {codigo_fornecedor}")
        linha_erp = extrair_itens(response.text)
        adapter = TypeAdapter(list[ERPItemSchema])

        linha = adapter.validate_python(linha_erp)
        return extrair_pohnum(response.text), linha

    async def update_lines(
        self,
        xml_import_id: int,
        lines: list[ERPItemSchema],
    ) -> int:
        """
        Atualiza os vínculos locais com as linhas retornadas na criação.

        Args:
            xml_import_id: ID da nota cujos itens serão vinculados.
            lines: Linhas confirmadas na resposta do X3.

        Returns:
            int: Quantidade de vínculos atualizados.

        Efeitos colaterais:
            Atualiza ``ItemMatchResult`` no banco local.

        Observações:
            O vínculo é feito pela ordem dos itens XML enviada na criação, não
            apenas pelo código, pois o mesmo produto pode repetir em várias
            linhas.
        """
        return await self.repo.update_lines(xml_import_id, lines)

    async def delete_by_tracking_id(self, tracking_id: int) -> int:
        return await self.repo.delete_by_tracking_id(tracking_id)
