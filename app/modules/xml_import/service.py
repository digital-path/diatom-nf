from __future__ import annotations
import asyncio
import re
import unicodedata
from decimal import ROUND_HALF_UP, Decimal
from functools import lru_cache
from typing import Mapping

import numpy as np
from dateutil.parser import parse
from rapidfuzz.fuzz import token_set_ratio
from sentence_transformers import SentenceTransformer
from sqlalchemy.ext.asyncio import AsyncSession
from torch import TYPE_CHECKING

from app.core.config import settings
from app.core.enums.xml_import_status import FornecedorStatus
from app.core.enums.pedido import TipoPedido
from app.core.integrations.x3 import X3HttpClient
from app.core.logging import logger
from app.core.soap.envelope import create_xml_envelope
from app.core.types.types import SupplierType
from app.modules.supplier.integrations.x3.client import create_supplier
from app.modules.supplier.integrations.x3.mapper import parse_xml_supplier
from app.modules.xml_import.handlers.factory import XMLHandlerFactory
from app.modules.xml_import.exceptions.exceptions import (
    EstabelecimentoNotFoundException,
)
from app.modules.xml_import.integrations.parser import parser_suppliers_name_response
from app.modules.xml_import.integrations.x3.http.client import fetch_suppliers_client
from app.modules.xml_import.integrations.x3.http.query import get_order_by_order_number
from app.modules.xml_import.integrations.x3.http.urls import mount_supplier_url
from app.modules.xml_import.model import XMLImportItems, XMLImportModel
from app.modules.xml_import.repository import MatchResultRepository, XMLImportRepository
from app.modules.xml_import.schemas.nfe_55_schema import (
    NFeSchema,
    find_estabelecimento,
    tipo_estabelecimento,
)
from app.shared.clients.cnpj_search import search_cnpj
from app.shared.services.base import BaseService

if TYPE_CHECKING:
    from app.workers.schemas.match import MatchExtra


GENERIC_TERMS = {
    "MATERIAL",
    "MATERIAIS",
    "DESPESA",
    "DESPESAS",
    "PRODUTO",
    "PRODUTOS",
    "INSUMO",
    "INSUMOS",
    "DIVERSOS",
    "GERAL",
    "GERAIS",
    "CONSUMO",
    "LIMPEZA",
    "ESCRITORIO",
    "REFEITORIO",
    "COPA",
}


class XMLImportService(BaseService):
    def __init__(self, session: AsyncSession, client: X3HttpClient | None = None):
        super().__init__(session, client)
        self.repo = XMLImportRepository(session)

    def _normalizar_nf(self, xml):
        itens = []

        for item in xml.items:
            descricao = self._normalizar_texto(item.product_description or "")

            itens.append(
                {
                    "descricao": descricao,
                    "quantidade": Decimal(item.quantity or 0),
                    "generico": self._is_descricao_generica(descricao),
                }
            )

        return {
            "fornecedor": xml.codigo_fornecedor,
            "valor": Decimal(xml.valor_total_nfe),
            "data": xml.created_at,
            "itens": itens,
        }

    def _is_descricao_generica(self, texto: str) -> bool:
        texto_norm = self._normalizar_texto(texto)

        if not texto_norm:
            return True

        palavras = texto_norm.split()

        # 🔴 Muito curto → suspeito
        if len(palavras) <= 2:
            return True

        # 🔴 Alta proporção de termos genéricos
        genericas = [p for p in palavras if p in self.GENERIC_TERMS]

        if len(genericas) / len(palavras) > 0.5:
            return True

        return False

    def read_xml(self, xml_str: str) -> NFeSchema | None:
        handler = XMLHandlerFactory.get_handler(xml_str)
        return handler.extract() if handler else None

    async def create_xml_import(self, xml_import):
        return await self.repo.create(xml_import)

    async def ensure_estabelecimento(self, xml_import: XMLImportModel) -> str:
        if xml_import.estabelecimento:
            return xml_import.estabelecimento

        estabelecimento = tipo_estabelecimento(xml_import.cnpj_destinatario)
        if not estabelecimento:
            estabelecimento = await asyncio.to_thread(
                find_estabelecimento, xml_import.cnpj_destinatario
            )

        if not estabelecimento:
            raise EstabelecimentoNotFoundException(
                f"Estabelecimento não encontrado para o CNPJ {xml_import.cnpj_destinatario}"
            )

        xml_import.estabelecimento = estabelecimento
        self.session.add(xml_import)
        await self.session.flush()
        return estabelecimento

    async def ensure_supplier(self, xml_import: XMLImportModel) -> str:
        if xml_import.codigo_fornecedor:
            return xml_import.codigo_fornecedor

        supplier_response = await self.fetch_suppliers(xml_import.cnpj_emissor)
        supplier_code = supplier_response.get("code") if supplier_response else None

        if supplier_code:
            xml_import.codigo_fornecedor = supplier_code
            xml_import.fornecedor_status = FornecedorStatus.EXISTENTE
        else:
            supplier = await self.create_supplier(xml_import.cnpj_emissor)
            supplier_code = getattr(supplier, "code", None)
            if not supplier_code:
                raise ValueError(
                    f"Fornecedor não encontrado/criado para o CNPJ {xml_import.cnpj_emissor}"
                )
            xml_import.codigo_fornecedor = supplier_code
            xml_import.fornecedor_status = FornecedorStatus.CRIADO

        self.session.add(xml_import)
        await self.session.flush()
        return xml_import.codigo_fornecedor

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


class EmbeddingService:
    def __init__(self, model_name="all-MiniLM-L6-v2"):
        self.model = SentenceTransformer(model_name, cache_folder="./models")

    @lru_cache(maxsize=10000)
    def embed(self, text: str):
        return self.model.encode(text or "", normalize_embeddings=True)

    def _embed_cached(self, text):
        return self.embedding_service.embed(text)

    def similarity(self, a: str, b: str) -> Decimal:
        emb_a = self.embed(a)
        emb_b = self.embed(b)

        sim = float(np.dot(emb_a, emb_b))  # cosine similarity
        return Decimal(str(sim))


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
        score_minimo: Decimal | None = None,
        margem_minima: Decimal | None = None,
        max_combinacoes=3,
        max_concorrencia=5,
        embedding_service: EmbeddingService | None = None,
    ):
        self.embedding_service = embedding_service
        self.client = client
        self.peso_valor = peso_valor
        self.peso_itens = peso_itens
        self.peso_quantidade = peso_quantidade
        self.peso_data = peso_data
        self.score_minimo = (
            score_minimo
            if score_minimo is not None
            else settings.xml_match_confidence_threshold
        )
        self.margem_minima = (
            margem_minima
            if margem_minima is not None
            else settings.xml_match_min_margin
        )
        self.max_combinacoes = max_combinacoes
        self.semaphore = asyncio.Semaphore(max_concorrencia)

    # -------------------------
    # NORMALIZAÇÃO TEXTO
    # -------------------------

    def _similaridade_semantica(self, a, b):
        if not self.embedding_service:
            return Decimal(0)

        try:
            return self.embedding_service.similarity(a, b)
        except Exception as e:
            logger.error(f"Erro embedding: {e}")
            return Decimal(0)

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
                    "descricao": self._normalizar_texto(i.nome),
                    "quantidade": Decimal(i.quantidade),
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
        logger.info(
            f"Comparando valores: NF {nf_valor} vs Pedido {pedido_valor:.2f} (diff: {diff:.2%})"
        )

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
                # if diff > Decimal("0.3"):
                #     logger.info(
                #         f"Pedido {p['raw'].pedido} descartado por valor diferente (NF: {nf['valor']} vs Pedido: {p['valor']:.2f}) (diff: {diff:.2})"
                #     )
                #     continue
                try:
                    data_pedido = parse(str(p["data"]))
                    diff_dias = abs((nf["data"].date() - data_pedido.date()).days)

                    if diff_dias > 180:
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
        if not itens_nf or not itens_pedido:
            return False

        for i_nf in itens_nf:
            melhor_fuzzy = Decimal(0)
            melhor_semantico = Decimal(0)

            if isinstance(itens_pedido, dict):
                itens_pedido = [itens_pedido]

            for item in itens_pedido:
                sim_fuzzy = self._similaridade(
                    i_nf["descricao"],
                    item["descricao"],
                )
                melhor_fuzzy = max(melhor_fuzzy, sim_fuzzy)

                if sim_fuzzy > Decimal("0.4"):
                    sim_sem = self._similaridade_semantica(
                        i_nf["descricao"],
                        item["descricao"],
                    )
                    melhor_semantico = max(melhor_semantico, sim_sem)

                logger.info(
                    f"Item '{i_nf['descricao']}' → fuzzy: {melhor_fuzzy:.2%}, semântico: {melhor_semantico:.2%}"
                )

                # 🔥 early stop (performance)
                if melhor_fuzzy >= Decimal("0.7") or melhor_semantico >= Decimal(
                    "0.75"
                ):
                    break

            # decisão FINAL do item
            if melhor_fuzzy >= Decimal("0.7"):
                continue

            if melhor_semantico >= Decimal("0.75"):
                continue

            return False

        return True

    def _score_data(self, nf, pedido) -> Decimal:
        try:
            data_pedido = parse(str(pedido["data"]))
            diff_dias = abs((nf["data"].date() - data_pedido.date()).days)
        except Exception as e:
            logger.warning(f"Não foi possível comparar a data do pedido: {e}")
            return Decimal(0)

        return max(
            Decimal(0),
            Decimal(1) - (Decimal(diff_dias) / Decimal(180)),
        )

    def _score_itens(self, itens_nf, itens_pedido) -> tuple[Decimal, Decimal, bool]:
        if not itens_nf or not itens_pedido:
            return Decimal(0), Decimal(0), False

        itens_disponiveis = list(itens_pedido)
        scores_descricao = []
        scores_quantidade = []
        tem_descricao_generica = any(
            self.is_generic_description(item.get("descricao", ""))
            for item in [*itens_nf, *itens_pedido]
        )

        for item_nf in itens_nf:
            melhor_score = None
            melhor_indice = None
            melhor_descricao = Decimal(0)
            melhor_quantidade = Decimal(0)

            for indice, item_pedido in enumerate(itens_disponiveis):
                score_descricao = self._similaridade(
                    item_nf["descricao"], item_pedido["descricao"]
                )
                if score_descricao > Decimal("0.4"):
                    score_semantico = self._similaridade_semantica(
                        item_nf["descricao"], item_pedido["descricao"]
                    )
                    score_descricao = max(score_descricao, score_semantico)

                quantidade_nf = Decimal(item_nf.get("quantidade") or 0)
                quantidade_pedido = Decimal(item_pedido.get("quantidade") or 0)
                base_quantidade = max(
                    abs(quantidade_nf), abs(quantidade_pedido), Decimal(1)
                )
                score_quantidade = max(
                    Decimal(0),
                    Decimal(1)
                    - (abs(quantidade_nf - quantidade_pedido) / base_quantidade),
                )
                score = (score_descricao * Decimal("0.7")) + (
                    score_quantidade * Decimal("0.3")
                )

                if melhor_score is None or score > melhor_score:
                    melhor_score = score
                    melhor_indice = indice
                    melhor_descricao = score_descricao
                    melhor_quantidade = score_quantidade

            if melhor_indice is None:
                scores_descricao.append(Decimal(0))
                scores_quantidade.append(Decimal(0))
                continue

            itens_disponiveis.pop(melhor_indice)
            scores_descricao.append(melhor_descricao)
            scores_quantidade.append(melhor_quantidade)

        media_descricao = sum(scores_descricao, Decimal(0)) / Decimal(
            len(scores_descricao)
        )
        media_quantidade = sum(scores_quantidade, Decimal(0)) / Decimal(
            len(scores_quantidade)
        )

        if tem_descricao_generica:
            # Descrição genérica não permite afirmar que os itens são os mesmos.
            media_descricao = min(media_descricao, Decimal("0.25"))

        return media_descricao, media_quantidade, tem_descricao_generica

    def _score_candidates(self, nf, candidatos) -> list[dict]:
        peso_total = (
            self.peso_valor + self.peso_itens + self.peso_quantidade + self.peso_data
        )
        if peso_total <= 0:
            raise ValueError("Os pesos de correspondência devem ser positivos")

        resultados = []
        for candidato in candidatos:
            score_valor = self._score_valor(nf["valor"], candidato["valor"])
            score_itens, score_quantidade, generico = self._score_itens(
                nf["itens"], candidato["itens"]
            )
            score_data = self._score_data(nf, candidato)
            score = (
                score_valor * self.peso_valor
                + score_itens * self.peso_itens
                + score_quantidade * self.peso_quantidade
                + score_data * self.peso_data
            ) / peso_total

            resultados.append(
                {
                    **candidato,
                    "score": score,
                    "score_valor": score_valor,
                    "score_itens": score_itens,
                    "score_quantidade": score_quantidade,
                    "score_data": score_data,
                    "descricao_generica": generico,
                }
            )

        return sorted(
            resultados,
            key=lambda item: (item["score"], item["raw"].pedido),
            reverse=True,
        )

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

    def is_generic_description(self, description: str) -> bool:
        description_norm = self._normalizar_texto(description)
        if not description_norm:
            return True

        palavras = set(description_norm.split())
        genericas = palavras.intersection(GENERIC_TERMS)
        if len(genericas) / len(palavras) > 0.5:
            return True

        return False

    async def match(self, xml, pedidos):
        nf = self._normalizar_nf(xml)

        pedidos_filtrados = [
            p for p in pedidos if p.codigo_fornecedor == xml.codigo_fornecedor
        ]

        candidatos = await asyncio.gather(
            *[self._normalizar_pedido(p) for p in pedidos_filtrados]
        )

        candidatos = [c for c in candidatos if c]

        if not candidatos:
            return {
                "tipo": TipoPedido.NAO_ENCONTRADO,
                "motivo": "SEM_CANDIDATOS_DO_FORNECEDOR",
                "confianca": Decimal(0),
                "candidatos_avaliados": 0,
            }

        candidatos_avaliados = self._score_candidates(nf, candidatos)
        melhor = candidatos_avaliados[0]
        segundo_score = (
            candidatos_avaliados[1]["score"]
            if len(candidatos_avaliados) > 1
            else Decimal(0)
        )
        margem = melhor["score"] - segundo_score
        base_resultado = {
            "confianca": melhor["score"],
            "margem": margem,
            "candidatos_avaliados": len(candidatos_avaliados),
            "scores": {
                "valor": melhor["score_valor"],
                "itens": melhor["score_itens"],
                "quantidade": melhor["score_quantidade"],
                "data": melhor["score_data"],
            },
        }

        logger.info(
            "Correspondência de pedido: melhor={} score={:.4f} "
            "segundo={:.4f} margem={:.4f} candidatos={}".format(
                melhor["raw"].pedido,
                float(melhor["score"]),
                float(segundo_score),
                float(margem),
                len(candidatos_avaliados),
            )
        )

        if melhor["score"] < self.score_minimo:
            return {
                **base_resultado,
                "tipo": TipoPedido.DUVIDA,
                "motivo": "CONFIANCA_INSUFICIENTE",
            }

        if len(candidatos_avaliados) > 1 and margem < self.margem_minima:
            return {
                **base_resultado,
                "tipo": TipoPedido.DUVIDA,
                "motivo": "CANDIDATOS_MUITO_PROXIMOS",
            }

        if melhor["descricao_generica"]:
            return {
                **base_resultado,
                "tipo": TipoPedido.DUVIDA,
                "motivo": "DESCRICAO_GENERICA",
            }

        return {
            **base_resultado,
            "tipo": TipoPedido.UNICO,
            "pedido": melhor["raw"],
            "motivo": "MATCH_DIRETO_1X1"
            if self._match_direto_1x1(nf, melhor)
            else "MELHOR_CANDIDATO",
        }

    async def match_itens(self, resultado) -> list[MatchExtra]:
        pedido = resultado["pedido"]
        if isinstance(pedido, str):
            numero_pedido = pedido
        else:
            numero_pedido = pedido.pedido
        return await get_order_by_order_number(numero_pedido, client=self.client)

    def _match_direto_1x1(self, nf, pedido):
        # só entra se for 1 item em cada lado
        if len(nf["itens"]) != 1 or len(pedido["itens"]) != 1:
            return False

        item_nf = nf["itens"][0]
        item_pedido = pedido["itens"][0]

        if item_nf["quantidade"] == item_pedido["quantidade"]:
            return True  # match direto perfeito

        similaridade = self._itens_batem([item_nf], item_pedido)

        if similaridade:
            logger.info(f"Match direto 1x1, similaridade: {similaridade}")
            return True

        # valida quantidade (opcional mas recomendado)
        diff_qtd = abs(item_nf["quantidade"] - item_pedido["quantidade"])
        if diff_qtd > 1:
            return False

        return True


class MatchResultService(BaseService):
    def __init__(self, session: AsyncSession, client: X3HttpClient | None = None):
        super().__init__(session, client)
        self.repo = MatchResultRepository(session)

    async def save_match_result(self, item_id: int, data: MatchExtra):
        return await self.repo.save_match_result(item_id, data)

    async def update_lines(self, pohnum: str, item: MatchExtra) -> int:
        if int(item.linha) > 999:
            linha = int(item.linha / 1000)
        return await self.repo.update_lines(pohnum=pohnum, item=item, linha=linha)
