import asyncio
import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from typing import Mapping

from dateutil.parser import parse
from rapidfuzz.fuzz import token_set_ratio
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.enums.pedido import TipoPedido
from app.core.integrations.x3 import X3HttpClient
from app.core.logging import logger
from app.core.soap.envelope import create_xml_envelope
from app.core.types.types import SupplierType
from app.modules.supplier.integrations.x3.client import create_supplier
from app.modules.supplier.integrations.x3.mapper import parse_xml_supplier
from app.modules.xml_import.handlers.factory import XMLHandlerFactory
from app.modules.xml_import.integrations.parser import parser_suppliers_name_response
from app.modules.xml_import.integrations.x3.http.client import fetch_suppliers_client
from app.modules.xml_import.integrations.x3.http.query import get_order_by_order_number
from app.modules.xml_import.integrations.x3.http.urls import mount_supplier_url
from app.modules.xml_import.model import XMLImportItems, XMLImportModel
from app.modules.xml_import.repository import XMLImportRepository
from app.modules.xml_import.schemas.nfe_55_schema import NFeSchema
from app.shared.clients.cnpj_search import search_cnpj
from app.shared.services.base import BaseService


class XMLImportService(BaseService):
    def __init__(self, session: AsyncSession, client: X3HttpClient | None = None):
        super().__init__(session, client)
        self.repo = XMLImportRepository(session)

    def read_xml(self, xml_str: str) -> NFeSchema | None:
        handler = XMLHandlerFactory.get_handler(xml_str)
        return handler.extract() if handler else None

    async def create_xml_import(self, xml_import):
        return await self.repo.create(xml_import)

    async def search_cnpj_in_receita(self, cnpj: str) -> dict[str, str]:
        response = await search_cnpj(cnpj)
        return response.json()

    async def fetch_suppliers(self, cnpj: str) -> type[SupplierType] | None:
        url = mount_supplier_url(cnpj)
        response = await fetch_suppliers_client(self.client, url)
        return parser_suppliers_name_response(response.json())

    async def create_supplier(self, cnpj: str):
        url_create = settings.x3_base_send_url
        cnpj_data = await self.search_cnpj_in_receita(cnpj)
        data_xml = parse_xml_supplier(cnpj_data)
        xml_complet = create_xml_envelope(
            data_xml=data_xml, public_name="YBPS", environment="WSPOOLHOM"
        )
        return await create_supplier(
            url=url_create, payload=xml_complet, x3_client=self.client
        )

    async def create_xml_import_items(
        self, xml_import: list[NFeSchema], xml_import_id: int
    ):
        return await self.repo.create_items(xml_import, xml_import_id)

    async def find_by_tracking_id(self, tracking_id: str) -> XMLImportModel | None:
        return await self.repo.find_by_tracking_id(tracking_id)

    async def find_outbox_by_id(self, id: int) -> XMLImportModel | None:
        return await self.repo.find_outbox_by_id(id)

    async def create_receipt_in_x3(self, xml: str):
        return await self.client.post(settings.x3_base_send_url, xml)

    async def update_lines(
        self, invoice_id: int, lines: Mapping[str, str | None]
    ) -> int:
        return await self.repo.update_lines(invoice_id, lines)


class XMLMatcher:
    STOPWORDS = {
        "LTDA",
        "EIRELI",
        "ME",
        "EPP",
        "S/A",
        "SA",
        "UN",
        "UND",
        "UNIDADE",
        "KG",
        "KILO",
        "CX",
        "CAIXA",
        "PACOTE",
        "PCT",
        "ML",
        "L",
        "LT",
        "DE",
        "DA",
        "DO",
        "E",
        "COM",
        "SEM",
    }

    def __init__(
        self,
        client,
        peso_valor=Decimal("0.5"),
        peso_itens=Decimal("0.25"),
        peso_quantidade=Decimal("0.15"),
        peso_data=Decimal("0.10"),
        score_minimo=Decimal("0.65"),
        max_combinacoes=3,
        max_concorrencia=5,
    ):
        self.client = client
        self.peso_valor = peso_valor
        self.peso_itens = peso_itens
        self.peso_quantidade = peso_quantidade
        self.peso_data = peso_data
        self.score_minimo = score_minimo
        self.max_combinacoes = max_combinacoes
        self.semaphore = asyncio.Semaphore(max_concorrencia)

    # -------------------------
    # NORMALIZAÇÃO TEXTO
    # -------------------------

    def _normalizar_texto(self, texto: str) -> str:
        if not texto:
            return ""

        texto = texto.upper()

        # remove acento
        texto = unicodedata.normalize("NFKD", texto)
        texto = texto.encode("ASCII", "ignore").decode("ASCII")

        texto = re.sub(r"[^A-Z0-9\s]", " ", texto)

        palavras = texto.split()
        palavras = [p for p in palavras if p not in self.STOPWORDS and len(p) > 2]

        return " ".join(palavras)

    # -------------------------
    # NORMALIZAÇÃO NF
    # -------------------------

    def _normalizar_nf(self, xml):
        return {
            "fornecedor": xml.codigo_fornecedor,
            "valor": Decimal(xml.valor_total_nfe),
            "data": xml.created_at,
            "itens": [
                {
                    "descricao": self._normalizar_texto(item.product_description or ""),
                    "quantidade": Decimal(item.quantity or 0),
                }
                for item in xml.items
            ],
        }

    async def _normalizar_pedido(self, pedido):
        async with self.semaphore:
            data_orders = await get_order_by_order_number(
                pedido.pedido, client=self.client
            )

        if not data_orders:
            return None

        return {
            "fornecedor": pedido.codigo_fornecedor,
            "valor": Decimal(pedido.valor),
            "data": pedido.data_recebimento,
            "itens": [
                {
                    "descricao": self._normalizar_texto(i["nome"]),
                    "quantidade": Decimal(i["quantidade"]),
                }
                for i in data_orders
            ],
            "raw": pedido,
        }

    def _score_valor(self, nf_valor, pedido_valor):
        if nf_valor == 0:
            logger.info("NF sem valor")
            return Decimal(0)

        diff = abs(nf_valor - pedido_valor) / nf_valor

        # 🔥 corte agressivo
        if diff > Decimal("0.3"):  # mais de 30% diferente
            logger.info(
                f"Valor muito diferente (NF: {nf_valor} vs Pedido: {pedido_valor:.2f}) (diff: {diff:.2%})"
            )
            return Decimal(0)
        logger.info(
            f"Valor dentro do esperado (NF: {nf_valor} vs Pedido: {pedido_valor:.2f}) (diff: {diff:.2%})"
        )
        return max(Decimal(0), Decimal(1) - diff)

    def _similaridade(self, a, b):
        if not a or not b:
            logger.info(f"{a} ou {b} nao tem itens para comparar")
            return Decimal(0)
        
        logger.info(f"Comparando '{a}' com '{b}'")
        return Decimal(token_set_ratio(a, b) / 100)

    def _filtrar_candidatos(self, nf, candidatos):
        filtrados = []

        for p in candidatos:
            if nf["valor"] > 0:
                diff = abs(nf["valor"] - p["valor"]) / nf["valor"]
                if diff > Decimal("0.3"):
                    logger.info(
                        f"Pedido {p['raw'].pedido} descartado por valor diferente (NF: {nf['valor']} vs Pedido: {p['valor']:.2f}) (diff: {diff:.2})"
                    )
                    continue
                try:
                    data_pedido = parse(str(p["data"]))
                    diff_dias = abs((nf["data"] - data_pedido).days)

                    if diff_dias > 90:
                        logger.info(
                            f"Pedido {p['raw'].pedido} descartado por ser muito antigo ({diff_dias} dias)"
                        )
                        continue

                except Exception as e:
                    logger.error(f"Erro ao processar data do pedido: {e}")
                    continue
                logger.info(
                    f"Pedido {p['raw'].pedido} passou na filtragem (diff valor: {diff:.2%}, diff dias: {diff_dias} dias)"
                )

                filtrados.append(p)

        return filtrados

    def _itens_batem(self, itens_nf, itens_pedido):
        for i_nf in itens_nf:
            logger.info(f"Verificando item NF '{i_nf['descricao']}' com itens do pedido")
            melhor = max(
                self._similaridade(i_nf["descricao"], i_p["descricao"])
                for i_p in itens_pedido
            )
            logger.info(f"Melhor similaridade para item '{i_nf['descricao']}': {melhor:.2%}")

            if melhor < Decimal("0.7"):
                return False

        return True

    def same_item(
        self, *, result: dict, item: XMLImportItems, threshold=Decimal("0.8")
    ):
        _result = self._normalizar_texto(result["nome"])
        _item = self._normalizar_texto(item.product_description)
        _match_1 = self._similaridade(_result, _item)
        _match_2 = self._similaridade(_item, _result)
        return max(_match_1, _match_2) > threshold

    def same_value(
        self, *, result: dict, item: XMLImportItems, threshold=Decimal("0.5")
    ):
        valor_item = item.unit_price.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
        valor_result = Decimal(result["valor_unitario"]).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )
        if abs(valor_item - valor_result) > threshold:
            return False
        return True

    def same_quantity(self, *, result: dict, item: XMLImportItems, threshold=1):
        quantidade_item = int(item.quantity)
        quantidade_result = int(result["quantidade"])
        if abs(quantidade_item - quantidade_result) > threshold:
            return False
        return True

    async def match(self, xml, pedidos):
        nf = self._normalizar_nf(xml)

        pedidos_filtrados = [
            p for p in pedidos if p.codigo_fornecedor == xml.codigo_fornecedor
        ]

        candidatos = await asyncio.gather(
            *[self._normalizar_pedido(p) for p in pedidos_filtrados]
        )

        candidatos = [c for c in candidatos if c]

        candidatos = self._filtrar_candidatos(nf, candidatos)
        for p in candidatos:
            s_valor = self._score_valor(nf["valor"], p["valor"])

            if s_valor < Decimal("0.95"):
                continue  # ❌ valor não bate → ignora
            if not self._itens_batem(nf["itens"], p["itens"]):
                return {
                    "tipo": TipoPedido.NAO_ENCONTRADO,
                    "motivo": "VALOR_OK_ITENS_DIVERGENTES",
                    "confianca": Decimal(0),
                }
            return {
                "tipo": TipoPedido.UNICO,
                "pedido": p["raw"],
                "confianca": Decimal(1),
            }

    async def match_itens(self, resultado):
        pedido = resultado["pedido"]
        return await get_order_by_order_number(pedido.pedido, client=self.client)
