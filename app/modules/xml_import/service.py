from __future__ import annotations

import asyncio

import re

import unicodedata

from datetime import date, datetime

from decimal import ROUND_HALF_UP, Decimal

from functools import lru_cache

from typing import TYPE_CHECKING, Any, Mapping



from dateutil.parser import parse

from rapidfuzz.fuzz import token_set_ratio

from sqlalchemy.ext.asyncio import AsyncSession



from app.core.config import settings

from app.core.enums.xml_import_status import FornecedorStatus, XMLStatus

from app.core.enums.pedido import TipoAssociacao, TipoPedido

from app.core.integrations.x3 import X3HttpClient

from app.core.logging import logger

from app.core.soap.envelope import create_xml_envelope

from app.core.types.types import SupplierType

from app.modules.application_settings.service import normalize_consumption_cfops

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

from app.modules.xml_import.schemas.edit import XMLImportDataEditRequest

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





def _as_decimal(value: Any, default: Decimal | None = None) -> Decimal | None:

    if value is None or value == "":

        return default

    return Decimal(str(value))


def _json_compatible(value):
    """Converte datas e decimais para valores serializáveis em auditoria."""
    if isinstance(value, dict):
        return {key: _json_compatible(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_compatible(item) for item in value]
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value





def _as_date(value: Any) -> date | None:

    if value is None or value == "":

        return None

    if isinstance(value, datetime):

        return value.date()

    if isinstance(value, date):

        return value

    return parse(str(value)).date()





def _optimal_assignment(scores: list[list[Decimal]]) -> list[tuple[int, int]]:

    """Return the maximum-score one-to-one assignment for a rectangular matrix."""

    if not scores or not scores[0]:

        return []



    rows = len(scores)

    columns = len(scores[0])

    size = max(rows, columns)

    costs = [[0.0] * size for _ in range(size)]

    for row in range(rows):

        for column in range(columns):

            costs[row][column] = 1.0 - float(scores[row][column])



# Hungarian algorithm for a minimum-cost assignment. Dummy rows/columns

# have zero cost, so they are only used when a real pairing is a worse choice.

    u = [0.0] * (size + 1)

    v = [0.0] * (size + 1)

    matched_row = [0] * (size + 1)

    previous_column = [0] * (size + 1)



    for row in range(1, size + 1):

        matched_row[0] = row

        column0 = 0

        minimum = [float("inf")] * (size + 1)

        used = [False] * (size + 1)



        while True:

            used[column0] = True

            current_row = matched_row[column0]

            delta = float("inf")

            next_column = 0



            for column in range(1, size + 1):

                if used[column]:

                    continue

                current = (

                    costs[current_row - 1][column - 1] - u[current_row] - v[column]

                )

                if current < minimum[column]:

                    minimum[column] = current

                    previous_column[column] = column0

                if minimum[column] < delta:

                    delta = minimum[column]

                    next_column = column



            for column in range(size + 1):

                if used[column]:

                    u[matched_row[column]] += delta

                    v[column] -= delta

                else:

                    minimum[column] -= delta



            column0 = next_column

            if matched_row[column0] == 0:

                break



        while True:

            next_column = previous_column[column0]

            matched_row[column0] = matched_row[next_column]

            column0 = next_column

            if column0 == 0:

                break



    return [

        (matched_row[column] - 1, column - 1)

        for column in range(1, size + 1)

        if matched_row[column] <= rows and column <= columns

    ]





def _assignment_is_ambiguous(

    scores: list[list[Decimal]],

    selected: list[tuple[int, int]],

    tolerance: Decimal = Decimal("0.0001"),

) -> bool:

    """Detect swaps that leave the complete assignment with the same score."""

    if not scores or not scores[0]:

        return False



    rows = len(scores)

    columns = len(scores[0])

    if rows == 1:

        return any(

            abs(scores[0][column] - scores[0][selected[0][1]]) <= tolerance

            for column in range(columns)

            if column != selected[0][1]

        )

    if columns == 1:

        return any(

            abs(scores[row][0] - scores[selected[0][0]][0]) <= tolerance

            for row in range(rows)

            if row != selected[0][0]

        )

    if rows < 2 or columns < 2:

        return False



    for row, column in selected:

        for other_row in range(rows):

            if other_row == row:

                continue

            for other_column in range(columns):

                if other_column == column:

                    continue

                selected_score = scores[row][column] + scores[other_row][other_column]

                swapped_score = scores[row][other_column] + scores[other_row][column]

                if abs(selected_score - swapped_score) <= tolerance:

                    return True

    return False





class XMLImportService(BaseService):

    def __init__(self, session: AsyncSession, client: X3HttpClient | None = None):

        super().__init__(session, client)

        self.repo = XMLImportRepository(session)



    def _normalizar_texto(self, texto: str) -> str:

        texto = unicodedata.normalize("NFKD", (texto or "").upper())

        texto = texto.encode("ASCII", "ignore").decode("ASCII")

        return " ".join(re.sub(r"[^A-Z0-9\s]", " ", texto).split())



    def _normalizar_item_nf(self, item) -> dict:

        quantidade = _as_decimal(getattr(item, "quantity", None))

        preco_unitario = _as_decimal(getattr(item, "unit_price", None))

        valor_total = _as_decimal(getattr(item, "total_price", None))

        if (

            valor_total is None

            and quantidade is not None

            and preco_unitario is not None

        ):

            valor_total = quantidade * preco_unitario

        descricao = getattr(item, "product_description", None) or ""

        return {

            "descricao": self._normalizar_texto(descricao),

            "descricao_original": descricao,

            "quantidade": quantidade,

            "preco_unitario": preco_unitario,

            "valor_total": valor_total,

            "unidade": getattr(item, "unit", None),

            "generico": self._is_descricao_generica(descricao),

        }



    def _normalizar_nf(self, xml):

        itens = [self._normalizar_item_nf(item) for item in xml.items]



        return {

            "fornecedor": xml.codigo_fornecedor,

            "valor": _as_decimal(xml.valor_total_nfe, Decimal(0)),

            "data": getattr(xml, "data_emissao", None) or xml.created_at,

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



    async def update_administrative_data(

        self,

        *,

        xml_import: XMLImportModel,

        tracking_id: int,

        payload: XMLImportDataEditRequest,

    ):

        """

        Persiste correções administrativas e invalida associações afetadas.

        A chave da NF-e não integra o contrato e permanece imutável.

        """

        items_by_id = {item.id: item for item in xml_import.items}

        if set(items_by_id) != {item.id for item in payload.items}:

            raise ValueError("Todos os itens da nota devem ser informados")



        total_itens = sum(

            (item.total_price for item in payload.items), Decimal(0)

        ).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        total_nota = payload.valor_total_nfe.quantize(

            Decimal("0.01"), rounding=ROUND_HALF_UP

        )

        if total_itens != total_nota:

            raise ValueError(

                f"A soma dos itens ({total_itens}) difere do total da nota "

                f"({total_nota})"

            )

        for item in payload.items:

            calculated = (item.quantity * item.unit_price).quantize(

                Decimal("0.01"), rounding=ROUND_HALF_UP

            )

            if calculated != item.total_price.quantize(Decimal("0.01")):

                raise ValueError(

                    f"Quantidade x valor unitário difere do total do item {item.id}"

                )



        header_fields = (

            "numero_nfe",

            "serie_nfe",

            "data_emissao",

            "razao_social_emissor",

            "cnpj_emissor",

            "valor_total_nfe",

        )

        old_header = {field: getattr(xml_import, field) for field in header_fields}

        new_header = {field: getattr(payload, field) for field in header_fields}

        changed_fields = [

            field for field in header_fields if old_header[field] != new_header[field]

        ]



        item_fields = (

            "product_code",

            "product_description",

            "quantity",

            "unit",

            "unit_price",

            "total_price",

            "codigo_cfop",

        )

        old_items = {}

        new_items = {}

        changed_item_ids: set[int] = set()

        for item_payload in payload.items:

            item = items_by_id[item_payload.id]

            old_items[str(item.id)] = {

                field: getattr(item, field) for field in item_fields

            }

            new_items[str(item.id)] = {

                field: getattr(item_payload, field) for field in item_fields

            }

            for field in item_fields:

                if old_items[str(item.id)][field] != new_items[str(item.id)][field]:

                    changed_fields.append(f"items.{item.id}.{field}")

                    changed_item_ids.add(item.id)



        if not changed_fields:

            raise ValueError("Nenhum campo foi alterado")



        if "cnpj_emissor" in changed_fields:

            supplier = await self.fetch_suppliers(payload.cnpj_emissor)

            supplier_code = supplier.get("code") if supplier else None

            if not supplier_code:

                raise ValueError(

                    "O CNPJ informado não possui fornecedor correspondente no Sage X3"

                )

            xml_import.codigo_fornecedor = supplier_code

            xml_import.fornecedor_status = FornecedorStatus.EXISTENTE



        for field in header_fields:

            setattr(xml_import, field, new_header[field])



        for item_payload in payload.items:

            item = items_by_id[item_payload.id]

            for field in item_fields:

                setattr(item, field, getattr(item_payload, field))

            self.session.add(item)



        header_changed = any(field in header_fields for field in changed_fields)

        await self.repo.delete_match_results(

            xml_import_id=xml_import.id,

            item_ids=None if header_changed else changed_item_ids,

        )

        xml_import.status = XMLStatus.PENDENTE

        self.session.add(xml_import)



        audit = await self.repo.create_change_audit(

            xml_import_id=xml_import.id,

            tracking_id=tracking_id,

            requested_by=payload.requested_by,

            reason=payload.reason,

            changed_fields=changed_fields,

            old_values={

                "header": _json_compatible(old_header),

                "items": _json_compatible(old_items),

            },

            new_values={

                "header": _json_compatible(new_header),

                "items": _json_compatible(new_items),

            },

        )

        return audit, changed_fields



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

        from sentence_transformers import SentenceTransformer



        self.model = SentenceTransformer(model_name, cache_folder="./models")



    @lru_cache(maxsize=10000)

    def embed(self, text: str):

        return self.model.encode(text or "", normalize_embeddings=True)



    def _embed_cached(self, text):

        return self.embedding_service.embed(text)



    def similarity(self, a: str, b: str) -> Decimal:

        import numpy as np



        emb_a = self.embed(a)

        emb_b = self.embed(b)



        sim = float(np.dot(emb_a, emb_b))  # cosine similarity

        return Decimal(str(sim))





class XMLMatcher:

    """Select a purchase order from objective and verifiable evidence.



    Candidate weights: total value 30%, assigned item evidence 55%, row

    coverage 10%, date 3% and description 2%. Supplier equality is a hard

    filter. Exact value, price, quantity and line totals therefore score 0.95

    without using either date or description, while all weights remain

    configurable through the constructor.



    Item weights are price 45%, quantity 30%, line total 15% and unit 10%.

    Assigned item evidence must satisfy the 90% confidence threshold; date and

    description add confidence and can break ties but cannot block an exact

    objective match.

    """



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

        peso_valor=Decimal("0.30"),

        peso_itens=Decimal("0.55"),

        peso_linhas=Decimal("0.10"),

        peso_data=Decimal("0.03"),

        peso_descricao=Decimal("0.02"),

        peso_preco=Decimal("0.45"),

        peso_quantidade=Decimal("0.30"),

        peso_total_linha=Decimal("0.15"),

        peso_unidade=Decimal("0.10"),

        tolerancia_valor_total=Decimal("0.10"),

        tolerancia_maxima_valor_total=Decimal("0.30"),

        score_minimo: Decimal | None = None,

        margem_minima: Decimal | None = None,

        max_combinacoes=3,

        max_concorrencia=5,

        embedding_service: EmbeddingService | None = None,

        consumption_cfops=None,

    ):

        self.embedding_service = embedding_service

        self.client = client

        self.consumption_cfops = set(

            normalize_consumption_cfops(consumption_cfops or [])

        )

        self.peso_valor = peso_valor

        self.peso_itens = peso_itens

        self.peso_linhas = peso_linhas

        self.peso_quantidade = peso_quantidade

        self.peso_data = peso_data

        self.peso_descricao = peso_descricao

        self.peso_preco = peso_preco

        self.peso_total_linha = peso_total_linha

        self.peso_unidade = peso_unidade

        self.tolerancia_valor_total = tolerancia_valor_total

        self.tolerancia_maxima_valor_total = tolerancia_maxima_valor_total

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



        if (

self.peso_valor < 0

            or self.peso_itens < 0

            or self.peso_linhas < 0

            or self.peso_data < 0

            or self.peso_descricao < 0

            or self.peso_preco < 0

            or self.peso_quantidade < 0

            or self.peso_total_linha < 0

            or self.peso_unidade < 0

        ):

            raise ValueError("Os pesos de correspondência não podem ser negativos")

        if (

self.tolerancia_valor_total <= 0

            or self.tolerancia_maxima_valor_total <= self.tolerancia_valor_total

        ):

            raise ValueError(

                "A tolerância máxima do valor deve ser maior que a tolerância padrão"

            )



        self._peso_itens_componentes = (

            self.peso_preco

            + self.peso_quantidade

            + self.peso_total_linha

            + self.peso_unidade

        )

        if self._peso_itens_componentes <= 0:

            raise ValueError("Os pesos dos itens devem ser positivos")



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



    def _normalizar_unidade(self, unidade: str | None) -> str | None:

        if not unidade:

            return None

        unidade_norm = unicodedata.normalize("NFKD", str(unidade).upper())

        unidade_norm = (

            unidade_norm.encode("ASCII", "ignore").decode("ASCII").replace(" ", "")

        )

        unidade_norm = re.sub(r"[^A-Z0-9]", "", unidade_norm)

        aliases = {

            "UND": "UN",

            "UNID": "UN",

            "UNIDADE": "UN",

            "PCS": "PC",

            "KGS": "KG",

            "LTR": "L",

        }

        return aliases.get(unidade_norm, unidade_norm or None)



    def _derivar_valores_item(

        self,

        *,

        quantidade: Decimal | None,

        preco_unitario: Decimal | None,

        valor_total: Decimal | None,

    ) -> tuple[Decimal | None, Decimal | None, Decimal | None]:

        if (

            valor_total is None

            and quantidade is not None

            and preco_unitario is not None

        ):

            valor_total = quantidade * preco_unitario

        if (

            preco_unitario is None

            and quantidade is not None

            and quantidade != 0

            and valor_total is not None

        ):

            preco_unitario = valor_total / quantidade

        return quantidade, preco_unitario, valor_total



    def _normalizar_item_nf(self, item: XMLImportItems) -> dict:

        quantidade, preco_unitario, valor_total = self._derivar_valores_item(

            quantidade=_as_decimal(getattr(item, "quantity", None)),

            preco_unitario=_as_decimal(getattr(item, "unit_price", None)),

            valor_total=_as_decimal(getattr(item, "total_price", None)),

        )

        descricao = getattr(item, "product_description", None)

        descricao_norm = self._normalizar_texto(descricao or "")

        return {

            "item_id": getattr(item, "id", None),

            "descricao": descricao_norm,

            "descricao_original": descricao or "",

            "quantidade": quantidade,

            "preco_unitario": preco_unitario,

            "valor_total": valor_total,

            "unidade": self._normalizar_unidade(getattr(item, "unit", None)),

            "cfop": re.sub(

                r"\s+", "", str(getattr(item, "codigo_cfop", "") or "")

            ),

            "generico": self.is_generic_description(descricao_norm),

        }



    def _normalizar_item_pedido(self, item: "MatchExtra") -> dict:
        """Normaliza uma linha do pedido X3 e registra os valores de entrada.

        Os campos comparados são quantidade, valor unitário e total. O campo
        ``valor_total_comparacao`` é a fonte do total; quando estiver ausente,
        o total é derivado de quantidade × valor unitário.
        """
        def value(name: str):
            if isinstance(item, dict):
                return item.get(name)
            return getattr(item, name, None)

        quantidade_original = value("quantidade")
        preco_unitario_original = value("valor_unitario")
        valor_total_original = value("valor_total_comparacao")
        quantidade, preco_unitario, valor_total = self._derivar_valores_item(
            quantidade=_as_decimal(quantidade_original),
            preco_unitario=_as_decimal(preco_unitario_original),
            valor_total=_as_decimal(valor_total_original),
        )
        descricao = value("nome")
        descricao_norm = self._normalizar_texto(descricao or "")

        logger.info(
            "Normalização de item do pedido X3 | linha={} descricao={!r} | "
            "originais: quantidade={} valor_unitario={} valor_total_comparacao={} | "
            "normalizados: quantidade={} valor_unitario={} valor_total={}".format(
                value("linha"),
                descricao,
                quantidade_original,
                preco_unitario_original,
                valor_total_original,
                quantidade,
                preco_unitario,
                valor_total,
            )
        )
        return {
            "descricao": descricao_norm,
            "descricao_original": descricao or "",
            "quantidade": quantidade,
            "preco_unitario": preco_unitario,
            "valor_total": valor_total,
            "unidade": self._normalizar_unidade(value("unidade")),
            "cfop": re.sub(r"\s+", "", str(value("codigo_fiscal") or "")),
            "item_referencia": value("item_referencia"),
            "linha": value("linha"),
            "generico": self.is_generic_description(descricao_norm),
        }


    def _normalizar_nf(self, xml):

        return {

            "xml_import_id": getattr(xml, "id", None),

            "numero_nfe": getattr(xml, "numero_nfe", None),

            "cnpj_emissor": getattr(xml, "cnpj_emissor", None),

            "fornecedor": xml.codigo_fornecedor,

            "valor": _as_decimal(xml.valor_total_nfe, Decimal(0)),

            "data": getattr(xml, "data_emissao", None) or xml.created_at,

            "itens": [self._normalizar_item_nf(item) for item in xml.items],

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

            "valor": _as_decimal(pedido.valor, Decimal(0)),

            "data": pedido.data_recebimento,

            "itens": [self._normalizar_item_pedido(i) for i in data_orders],

            "raw": pedido,

        }



    def _score_valor(self, nf_valor, pedido_valor):

        nf_valor = _as_decimal(nf_valor, Decimal(0))

        pedido_valor = _as_decimal(pedido_valor, Decimal(0))

        if nf_valor == pedido_valor:

            return Decimal(1)

        if nf_valor <= 0:

            return Decimal(0)



        diff = abs(nf_valor - pedido_valor) / abs(nf_valor)

        if diff <= self.tolerancia_valor_total:

            return Decimal(1) - (diff / self.tolerancia_valor_total * Decimal("0.10"))

        if diff >= self.tolerancia_maxima_valor_total:

            return Decimal(0)



        faixa = self.tolerancia_maxima_valor_total - self.tolerancia_valor_total

        return Decimal("0.90") * (

            Decimal(1) - ((diff - self.tolerancia_valor_total) / faixa)

        )



    @staticmethod

    def _valor_monetario(value) -> Decimal:

        return _as_decimal(value, Decimal(0)).quantize(

            Decimal("0.01"), rounding=ROUND_HALF_UP

        )

    def _score_financeiro_uso_consumo(self, nf_valor, pedido_valor) -> Decimal:
        """
        Calcula compatibilidade financeira transparente para uso e consumo.

        Valor exato = 100%. Valores diferentes usam a diferença relativa sobre
        o maior total monetário, sem tolerâncias ocultas.
        """
        nf_total = self._valor_monetario(nf_valor)
        pedido_total = self._valor_monetario(pedido_valor)
        if nf_total == pedido_total:
            return Decimal(1)
        base = max(abs(nf_total), abs(pedido_total))
        if base == 0:
            return Decimal(0)
        return max(
            Decimal(0),
            Decimal(1) - (abs(nf_total - pedido_total) / base),
        )



    def classificar_uso_consumo(self, itens) -> TipoAssociacao:
        """
        Classifica um pedido pelos CFOPs de suas linhas no Sage X3.

        Args:
            itens: Linhas normalizadas do pedido ou objetos ``MatchExtra``.

        Returns:
            TipoAssociacao: ``USO_CONSUMO`` quando qualquer CFOP da linha está
            configurado como uso e consumo; caso contrário, ``CONVENCIONAL``.

        Observações:
            O CFOP dos itens da NF-e não é usado nesta decisão.
        """
        cfops_pedido = set()
        for item in itens or []:
            raw_cfop = (
                item.get("cfop")
                if isinstance(item, dict)
                else getattr(item, "codigo_fiscal", None)
            )
            cfop = re.sub(r"\s+", "", str(raw_cfop or ""))
            if cfop:
                cfops_pedido.add(cfop)

        if (
            cfops_pedido
            and self.consumption_cfops
            and cfops_pedido.intersection(self.consumption_cfops)
        ):
            return TipoAssociacao.USO_CONSUMO
        return TipoAssociacao.CONVENCIONAL



    def _pedido_usa_consumo(self, pedido: dict) -> bool:

        return self.classificar_uso_consumo(pedido.get("itens")) == (

            TipoAssociacao.USO_CONSUMO

        )



    def _log_pedido_consumption_diagnostic(
        self,
        nf: dict,
        pedido: dict,
    ) -> bool:
        """Registra os CFOPs do pedido; não os compara com o CFOP da nota."""
        cfops_por_item = [
            {
                "item_id": item.get("item_id"),
                "linha": item.get("linha"),
                "cfop": item.get("cfop") or None,
            }
            for item in pedido.get("itens", [])
        ]
        cfops_encontrados = {
            item["cfop"] for item in cfops_por_item if item["cfop"] is not None
        }
        cfops_configurados = sorted(
            cfops_encontrados.intersection(self.consumption_cfops)
        )
        usa_consumo = bool(cfops_configurados)
        raw_pedido = pedido.get("raw")
        numero_pedido = raw_pedido.pedido if raw_pedido else None

        log_diagnostic = logger.info if usa_consumo else logger.debug
        log_diagnostic(
            "Diagnóstico de uso e consumo por pedido | xml_id={} numero_nfe={} "
            "cnpj_emissor={} fornecedor_nota={} fornecedor_pedido={} "
            "pedido={} cfops_por_linha_pedido={} cfops_configurados={} "
            "cfops_consumo_encontrados={} pedido_tem_cfop_consumo_configurado={} "
            "cfop_do_xml_nao_e_criterio_de_igualdade=true "
            "pedido_permanece_elegivel_para_associacao_automatica=true "
            "valor_total_pedido={} valor_total_nfe={}".format(
                nf.get("xml_import_id"),
                nf.get("numero_nfe"),
                nf.get("cnpj_emissor"),
                nf.get("fornecedor"),
                pedido.get("fornecedor"),
                numero_pedido,
                cfops_por_item,
                sorted(self.consumption_cfops),
                cfops_configurados,
                usa_consumo,
                self._valor_monetario(pedido.get("valor")),
                self._valor_monetario(nf.get("valor")),
            )
        )
        return usa_consumo


    def _diagnosticar_uso_consumo(
        self,
        nf: dict,
        candidatos: list[dict],
    ) -> None:
        """Registra os CFOPs 1556/2556 sem bloquear a associação automática.

        O CFOP de uso e consumo é uma característica do pedido. Como os itens
        do XML podem usar CFOPs diferentes, encontrá-lo no pedido não deve
        devolver ``DUVIDA`` nem encerrar o fluxo antes da comparação de valores.
        O retorno ``None`` permite que ``match`` continue para ``_score_candidates``.
        """
        for candidato in candidatos:
            self._log_pedido_consumption_diagnostic(nf, candidato)
        return None


    def _similaridade(self, a, b):

        if not a or not b:

            return Decimal(0)



        return Decimal(token_set_ratio(a, b) / 100)



    def _score_proximidade(

        self,

        valor_a: Decimal | None,

        valor_b: Decimal | None,

        *,

        tolerancia_absoluta: Decimal,

    ) -> Decimal:

        if valor_a is None or valor_b is None:

            return Decimal("0.50")



        diferenca = abs(valor_a - valor_b)

        if diferenca <= tolerancia_absoluta:

            return Decimal(1)



        base = max(abs(valor_a), abs(valor_b), tolerancia_absoluta)

        return max(Decimal(0), Decimal(1) - (diferenca / base))



    def _score_unidade(

        self, unidade_nf: str | None, unidade_pedido: str | None

    ) -> Decimal:

        if not unidade_nf or not unidade_pedido:

            return Decimal("0.50")

        return Decimal(1) if unidade_nf == unidade_pedido else Decimal(0)



    def _score_pair(self, item_nf: dict, item_pedido: dict) -> dict:

        score_preco = self._score_proximidade(

            item_nf.get("preco_unitario"),

            item_pedido.get("preco_unitario"),

            tolerancia_absoluta=Decimal("0.01"),

        )

        score_quantidade = self._score_proximidade(

            item_nf.get("quantidade"),

            item_pedido.get("quantidade"),

            tolerancia_absoluta=Decimal("0.0001"),

        )

        score_total_linha = self._score_proximidade(

            item_nf.get("valor_total"),

            item_pedido.get("valor_total"),

            tolerancia_absoluta=Decimal("0.01"),

        )

        score_unidade = self._score_unidade(

            item_nf.get("unidade"), item_pedido.get("unidade")

        )



        score_objetivo = (

            score_preco * self.peso_preco

            + score_quantidade * self.peso_quantidade

            + score_total_linha * self.peso_total_linha

            + score_unidade * self.peso_unidade

        ) / self._peso_itens_componentes

        score_descricao = self._similaridade(

            item_nf.get("descricao", ""), item_pedido.get("descricao", "")

        )



# A descrição só desempata quando há semelhança forte. Similaridade

# fraca entre nomes comerciais distintos não deve criar um vencedor

# artificial em linhas objetivamente idênticas.

        score_desempate = (

            score_descricao if score_descricao >= Decimal("0.80") else Decimal(0)

        )

        score_final = score_objetivo * Decimal("0.97") + score_desempate * Decimal(

            "0.03"

        )

        return {

            "score": score_final,

            "score_objetivo": score_objetivo,

            "score_preco": score_preco,

            "score_quantidade": score_quantidade,

            "score_total_linha": score_total_linha,

            "score_unidade": score_unidade,

            "score_descricao": score_descricao,

        }



    def _build_item_matrix(
        self, itens_nf: list[dict], itens_pedido: list[dict]
    ) -> tuple[list[list[Decimal]], list[list[dict]]]:
        """Compara todos os pares XML × X3 e registra valores e pontuações."""
        details = []
        for xml_index, item_nf in enumerate(itens_nf):
            details_row = []
            for order_index, item_pedido in enumerate(itens_pedido):
                pair = self._score_pair(item_nf, item_pedido)
                logger.info(
                    "Comparação XML × X3 | xml_index={} xml_item_id={} "
                    "pedido_index={} pedido_linha={} | "
                    "XML: descricao={!r}, quantidade={}, unitario={}, total={}, unidade={}, cfop={} | "
                    "X3: descricao={!r}, quantidade={}, unitario={}, total={}, unidade={}, cfop={} | "
                    "scores: preco={:.4f}, quantidade={:.4f}, total={:.4f}, unidade={:.4f}, "
                    "objetivo={:.4f}, descricao={:.4f}, final={:.4f}".format(
                        xml_index,
                        item_nf.get("item_id"),
                        order_index,
                        item_pedido.get("linha"),
                        item_nf.get("descricao_original"),
                        item_nf.get("quantidade"),
                        item_nf.get("preco_unitario"),
                        item_nf.get("valor_total"),
                        item_nf.get("unidade"),
                        item_nf.get("cfop"),
                        item_pedido.get("descricao_original"),
                        item_pedido.get("quantidade"),
                        item_pedido.get("preco_unitario"),
                        item_pedido.get("valor_total"),
                        item_pedido.get("unidade"),
                        item_pedido.get("cfop"),
                        float(pair["score_preco"]),
                        float(pair["score_quantidade"]),
                        float(pair["score_total_linha"]),
                        float(pair["score_unidade"]),
                        float(pair["score_objetivo"]),
                        float(pair["score_descricao"]),
                        float(pair["score"]),
                    )
                )
                details_row.append(pair)
            details.append(details_row)

        scores = [[pair["score"] for pair in row] for row in details]
        logger.info(
            "Matriz de comparação de itens concluída | itens_xml={} linhas_pedido={} "
            "scores={}".format(len(itens_nf), len(itens_pedido), scores)
        )
        return scores, details


    def _assign_normalized_items(
        self,
        itens_nf: list[dict],
        itens_pedido: list[dict],
        *,
        minimum_pair_score: Decimal = Decimal("0.60"),
    ) -> dict:
        """Encontra a melhor atribuição global e explica associações rejeitadas."""
        if not itens_nf or not itens_pedido:
            logger.warning(
                "Associação de itens não executada | motivo=SEM_ITENS_PARA_COMPARAR "
                "itens_xml={} linhas_pedido={}".format(len(itens_nf), len(itens_pedido))
            )
            return {
                "assignments": [],
                "issues": [{"motivo": "SEM_ITENS_PARA_COMPARAR"}],
                "ambiguous": False,
            }

        logger.info(
            "Iniciando associação global de itens | itens_xml={} linhas_pedido={} "
            "score_minimo_por_par={}".format(
                len(itens_nf), len(itens_pedido), minimum_pair_score
            )
        )
        scores, details = self._build_item_matrix(itens_nf, itens_pedido)
        assignment = _optimal_assignment(scores)
        ambiguous = _assignment_is_ambiguous(scores, assignment)
        assignments = []
        issues = []
        rejected_order_indexes = set()

        for xml_index, order_index in assignment:
            pair = details[xml_index][order_index]
            if pair["score"] < minimum_pair_score:
                rejected_order_indexes.add(order_index)
                issues.append(
                    {
                        "motivo": "ITEM_SEM_EVIDENCIA_SUFICIENTE",
                        "xml_index": xml_index,
                        "order_index": order_index,
                        "score": pair["score"],
                    }
                )
                logger.warning(
                    "Item XML não associado | motivo=ITEM_SEM_EVIDENCIA_SUFICIENTE "
                    "xml_index={} pedido_linha={} score={} minimo={} | "
                    "XML: quantidade={} unitario={} total={} | "
                    "X3: quantidade={} unitario={} total={}".format(
                        xml_index,
                        itens_pedido[order_index].get("linha"),
                        pair["score"],
                        minimum_pair_score,
                        itens_nf[xml_index].get("quantidade"),
                        itens_nf[xml_index].get("preco_unitario"),
                        itens_nf[xml_index].get("valor_total"),
                        itens_pedido[order_index].get("quantidade"),
                        itens_pedido[order_index].get("preco_unitario"),
                        itens_pedido[order_index].get("valor_total"),
                    )
                )
                continue

            assignments.append(
                {
                    "xml_index": xml_index,
                    "order_index": order_index,
                    **pair,
                    "item_nf": itens_nf[xml_index],
                    "item_pedido": itens_pedido[order_index],
                }
            )
            logger.info(
                "Associação de item proposta | xml_index={} xml_item_id={} "
                "pedido_index={} pedido_linha={} score={} "
                "preco={} quantidade={} total={} unidade={}".format(
                    xml_index,
                    itens_nf[xml_index].get("item_id"),
                    order_index,
                    itens_pedido[order_index].get("linha"),
                    pair["score"],
                    pair["score_preco"],
                    pair["score_quantidade"],
                    pair["score_total_linha"],
                    pair["score_unidade"],
                )
            )

        assigned_xml = {item["xml_index"] for item in assignments}
        assigned_order = {item["order_index"] for item in assignments}
        for xml_index in range(len(itens_nf)):
            if xml_index not in assigned_xml and not any(
                issue.get("xml_index") == xml_index for issue in issues
            ):
                issues.append(
                    {
                        "motivo": "ITEM_XML_SEM_LINHA",
                        "xml_index": xml_index,
                    }
                )
                logger.warning(
                    "Item XML sem linha correspondente | xml_index={} item_id={} "
                    "descricao={!r} quantidade={} unitario={} total={}".format(
                        xml_index,
                        itens_nf[xml_index].get("item_id"),
                        itens_nf[xml_index].get("descricao_original"),
                        itens_nf[xml_index].get("quantidade"),
                        itens_nf[xml_index].get("preco_unitario"),
                        itens_nf[xml_index].get("valor_total"),
                    )
                )

        for order_index, item_pedido in enumerate(itens_pedido):
            if order_index not in assigned_order and order_index not in rejected_order_indexes:
                logger.info(
                    "Linha do pedido não utilizada na associação global | "
                    "pedido_index={} linha={} descricao={!r} quantidade={} "
                    "unitario={} total={}".format(
                        order_index,
                        item_pedido.get("linha"),
                        item_pedido.get("descricao_original"),
                        item_pedido.get("quantidade"),
                        item_pedido.get("preco_unitario"),
                        item_pedido.get("valor_total"),
                    )
                )

        if ambiguous:
            issues.append({"motivo": "LINHAS_AMBIGUAS"})
            logger.warning(
                "Associação global de itens ambígua | a combinação encontrada "
                "não será considerada segura para associação automática."
            )

        logger.info(
            "Resumo da associação global | associações_propostas={} "
            "problemas={} ambígua={}".format(
                len(assignments), issues, ambiguous
            )
        )
        return {
            "assignments": assignments,
            "issues": issues,
            "ambiguous": ambiguous,
        }


    def _score_itens(self, itens_nf, itens_pedido) -> dict:

        if not itens_nf or not itens_pedido:

            return {

                "score_itens": Decimal(0),

                "score_preco": Decimal(0),

                "score_quantidade": Decimal(0),

                "score_total_linha": Decimal(0),

                "score_unidade": Decimal(0),

                "score_descricao": Decimal(0),

                "score_linhas": Decimal(0),

                "linhas_ambiguas": False,

                "linhas_incompativeis": True,

                "tem_descricao_generica": False,

                "atribuicoes": [],

            }



        result = self._assign_normalized_items(itens_nf, itens_pedido)

        assignments = result["assignments"]

        matched = len(assignments)

        if matched == 0:

            return {

                "score_itens": Decimal(0),

                "score_preco": Decimal(0),

                "score_quantidade": Decimal(0),

                "score_total_linha": Decimal(0),

                "score_unidade": Decimal(0),

                "score_descricao": Decimal(0),

                "score_linhas": Decimal(0),

                "linhas_ambiguas": result["ambiguous"],

                "linhas_incompativeis": True,

                "tem_descricao_generica": False,

                "atribuicoes": [],

            }



        def media(campo: str) -> Decimal:

            return sum((item[campo] for item in assignments), Decimal(0)) / Decimal(

                matched

            )



        return {

            "score_itens": sum(

                (item["score_objetivo"] for item in assignments), Decimal(0)

            )

            / Decimal(len(itens_nf)),

            "score_preco": media("score_preco"),

            "score_quantidade": media("score_quantidade"),

            "score_total_linha": media("score_total_linha"),

            "score_unidade": media("score_unidade"),

            "score_descricao": media("score_descricao"),

            "score_linhas": Decimal(matched)

            / Decimal(max(len(itens_nf), len(itens_pedido))),

            "linhas_ambiguas": result["ambiguous"],

            "linhas_incompativeis": bool(result["issues"]),

            "tem_descricao_generica": any(

                item.get("generico", False) for item in [*itens_nf, *itens_pedido]

            ),

            "atribuicoes": assignments,

        }



    def _itens_batem(self, itens_nf, itens_pedido):

        if isinstance(itens_pedido, dict):

            itens_pedido = [itens_pedido]

        result = self._assign_normalized_items(itens_nf, itens_pedido)

        return not result["issues"] and len(result["assignments"]) == len(itens_nf)



    def _score_data(self, nf, pedido) -> Decimal:

        try:

            data_nf = _as_date(nf.get("data"))

            data_pedido = _as_date(pedido.get("data"))

        except Exception as e:

            logger.warning(f"Não foi possível comparar as datas: {e}")

            return Decimal(0)



        if not data_nf or not data_pedido:

            return Decimal(0)



        diff_dias = abs((data_nf - data_pedido).days)

        return max(Decimal(0), Decimal(1) - (Decimal(diff_dias) / Decimal(180)))



    def _filtrar_candidatos(self, nf, candidatos):

# A data é apenas complementar. Um corte por idade poderia impedir uma

# correspondência financeira e quantitativa exata.

        return [

            candidato

            for candidato in candidatos

            if nf.get("fornecedor")

            and candidato.get("fornecedor") == nf.get("fornecedor")

        ]



    @staticmethod
    def _tem_evidencia_objetiva_exata(candidato: dict) -> bool:
        """Indica se um pedido corresponde exatamente aos dados objetivos da NF.

        Considera valor total da nota, preço unitário, quantidade, total das
        linhas e cobertura das linhas. Não considera descrição nem unidade,
        pois o X3 pode retornar uma descrição genérica e não informar unidade.
        A associação também precisa estar livre de ambiguidades ou conflitos.
        """
        return (
            candidato.get("score_valor") == Decimal(1)
            and candidato.get("score_preco") == Decimal(1)
            and candidato.get("score_quantidade") == Decimal(1)
            and candidato.get("score_total_linha") == Decimal(1)
            and candidato.get("score_linhas") == Decimal(1)
            and not candidato.get("linhas_ambiguas", False)
            and not candidato.get("linhas_incompativeis", False)
        )

    def _tem_evidencia_forte(self, candidato: dict) -> bool:
        """Indica evidência suficiente para disputar a escolha automática."""
        if candidato.get("modo_associacao") == TipoAssociacao.USO_CONSUMO:
            return (
                candidato.get("score") >= self.score_minimo
                and candidato.get("score_valor") == Decimal(1)
                and not candidato.get("linhas_ambiguas", False)
            )
        return (
            candidato.get("score") >= self.score_minimo
            and candidato.get("score_valor") >= Decimal("0.95")
            and candidato.get("score_itens") >= Decimal("0.90")
            and not candidato.get("linhas_ambiguas", False)
            and not candidato.get("linhas_incompativeis", False)
        )

    def _score_candidates(self, nf, candidatos) -> list[dict]:

        peso_total = (

            self.peso_valor

            + self.peso_itens

            + self.peso_linhas

            + self.peso_data

            + self.peso_descricao

        )

        if peso_total <= 0:

            raise ValueError("Os pesos de correspondência devem ser positivos")



        resultados = []

        for candidato in candidatos:

            modo_associacao = (
                TipoAssociacao.USO_CONSUMO
                if self._pedido_usa_consumo(candidato)
                else TipoAssociacao.CONVENCIONAL
            )

            score_valor = (
                self._score_financeiro_uso_consumo(
                    nf["valor"],
                    candidato["valor"],
                )
                if modo_associacao == TipoAssociacao.USO_CONSUMO
                else self._score_valor(nf["valor"], candidato["valor"])
            )

            if modo_associacao == TipoAssociacao.USO_CONSUMO:
                itens = {
                    "score_itens": Decimal(0),
                    "score_preco": Decimal(0),
                    "score_quantidade": Decimal(0),
                    "score_total_linha": Decimal(0),
                    "score_unidade": Decimal(0),
                    "score_descricao": Decimal(0),
                    "score_linhas": Decimal(1),
                    "linhas_ambiguas": False,
                    "linhas_incompativeis": False,
                    "tem_descricao_generica": True,
                    "atribuicoes": [],
                    "compatibilidade_financeira": score_valor,
                }
            else:
                itens = self._score_itens(nf["itens"], candidato["itens"])

            score_data = self._score_data(nf, candidato)

            fornecedor_compativel = bool(nf.get("fornecedor")) and (

                nf.get("fornecedor") == candidato.get("fornecedor")

            )



            if fornecedor_compativel:

                score = (
                    score_valor
                    if modo_associacao == TipoAssociacao.USO_CONSUMO
                    else (

                        score_valor * self.peso_valor

                        + itens["score_itens"] * self.peso_itens

                        + itens["score_linhas"] * self.peso_linhas

                        + score_data * self.peso_data

                        + itens["score_descricao"] * self.peso_descricao

                    )
                    / peso_total
                )

            else:

                score = Decimal(0)



            pedido_numero = candidato["raw"].pedido

            diferenca_valor = (

                abs(nf["valor"] - candidato["valor"]) / nf["valor"]

                if nf["valor"] > 0

                else None

            )

            logger.info(

                "Pedido {} | fornecedor={} compatível={} | "

                "valor NF={} pedido={} diff={} | "

                "preços={:.4f} quantidades={:.4f} total_linha={:.4f} "

                "unidades={:.4f} linhas={:.4f} descrição(diagnóstico)={:.4f} "

                "datas={:.4f} score={:.4f}{}".format(

                    pedido_numero,

                    candidato.get("fornecedor"),

                    fornecedor_compativel,

                    nf["valor"],

                    candidato["valor"],

                    f"{diferenca_valor:.2%}" if diferenca_valor is not None else "N/A",

                    float(itens["score_preco"]),

                    float(itens["score_quantidade"]),

                    float(itens["score_total_linha"]),

                    float(itens["score_unidade"]),

                    float(itens["score_linhas"]),

                    float(itens["score_descricao"]),

                    float(score_data),

                    float(score),

                    (

                        " | LINHAS_AMBIGUAS"

                        if itens["linhas_ambiguas"]

                        else " | LINHAS_INCOMPATIVEIS"

                        if itens["linhas_incompativeis"]

                        else ""

                    ),

                )

            )



            resultados.append(

                {

                    **candidato,

                    "score": score,

                    "score_valor": score_valor,

                    "score_itens": itens["score_itens"],

                    "score_preco": itens["score_preco"],

                    "score_quantidade": itens["score_quantidade"],

                    "score_total_linha": itens["score_total_linha"],

                    "score_unidade": itens["score_unidade"],

                    "score_linhas": itens["score_linhas"],

                    "score_descricao": itens["score_descricao"],

                    "score_data": score_data,

                    "descricao_generica": itens["tem_descricao_generica"],

                    "linhas_ambiguas": itens["linhas_ambiguas"],

                    "linhas_incompativeis": itens["linhas_incompativeis"],

                    "atribuicoes": itens["atribuicoes"],

                    "fornecedor_compativel": fornecedor_compativel,

                    "modo_associacao": modo_associacao,

                    "compatibilidade_financeira": itens.get(
                        "compatibilidade_financeira",
                        score_valor,
                    ),

                }

            )



        return sorted(

            resultados,

            key=lambda item: (item["score"], item["raw"].pedido),

            reverse=True,

        )



    def assign_items(

        self,

        xml_items: list[XMLImportItems],

        order_items: list["MatchExtra"],

        *,

        minimum_pair_score: Decimal = Decimal("0.60"),

    ) -> dict:

        itens_nf = [self._normalizar_item_nf(item) for item in xml_items]

        itens_pedido = [self._normalizar_item_pedido(item) for item in order_items]

        return self._assign_normalized_items(

            itens_nf,

            itens_pedido,

            minimum_pair_score=minimum_pair_score,

        )



    def same_item(

        self, *, result: dict, item: XMLImportItems, threshold=Decimal("0.8")

    ):

        _result = self._normalizar_texto(result.get("nome") or "")

        _item = self._normalizar_texto(item.product_description or "")

        _match_1 = self._similaridade(_result, _item)

        _match_2 = self._similaridade(_item, _result)

        return max(_match_1, _match_2) > threshold



    def same_value(

        self, *, result: dict, item: XMLImportItems, threshold=Decimal("0.5")

    ):

        valor_item = _as_decimal(item.unit_price)

        valor_result = _as_decimal(result.get("valor_unitario"))

        if valor_item is None or valor_result is None:

            return False

        valor_item = valor_item.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        valor_result = valor_result.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

        return abs(valor_item - valor_result) <= Decimal(str(threshold))



    def same_quantity(

        self,

        *,

        result: dict,

        item: XMLImportItems,

        threshold: Decimal = Decimal("1"),

    ):

        quantidade_item = _as_decimal(item.quantity)

        quantidade_result = _as_decimal(result.get("quantidade"))

        if quantidade_item is None or quantidade_result is None:

            return False

        return abs(quantidade_item - quantidade_result) <= Decimal(str(threshold))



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

        fornecedores_ignorados = [

            p.pedido for p in pedidos if p.codigo_fornecedor != xml.codigo_fornecedor

        ]

        if fornecedores_ignorados:

            logger.info(

                f"Pedidos ignorados por fornecedor diferente de "

                f"{xml.codigo_fornecedor}: {fornecedores_ignorados}"

            )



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



        # CFOP de uso e consumo é apenas uma característica do pedido.
        # Ele não bloqueia o match nem precisa coincidir com o CFOP do XML.
        self._diagnosticar_uso_consumo(nf, candidatos)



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

                "itens": melhor.get("score_itens", Decimal(0)),

                "preco": melhor.get("score_preco", Decimal(0)),

                "quantidade": melhor.get("score_quantidade", Decimal(0)),

                "total_linha": melhor.get("score_total_linha", Decimal(0)),

                "unidade": melhor.get("score_unidade", Decimal(0)),

                "linhas": melhor.get("score_linhas", Decimal(0)),

                "descricao_diagnostico": melhor.get(
                    "score_descricao", Decimal(0)
                ),

                "data": melhor.get("score_data", Decimal(0)),

            },

        }



        segundo = candidatos_avaliados[1] if len(candidatos_avaliados) > 1 else None
        logger.info(
            "Correspondência de pedido: melhor={} score={:.4f} data={:.4f} "
            "segundo={} score_segundo={} data_segundo={} margem={:.4f} "
            "margem_minima={} candidatos={}".format(
                melhor["raw"].pedido,
                float(melhor["score"]),
                float(melhor.get("score_data", Decimal(0))),
                segundo["raw"].pedido if segundo else None,
                f"{float(segundo['score']):.4f}" if segundo else "N/A",
                f"{float(segundo.get('score_data', Decimal(0))):.4f}"
                if segundo
                else "N/A",
                float(margem),
                float(self.margem_minima),
                len(candidatos_avaliados),
            )
        )



        if melhor["score"] < self.score_minimo:

            logger.warning(

                f"Pedido {melhor['raw'].pedido} rejeitado: "

                f"CONFIANCA_INSUFICIENTE "

                f"(score={melhor['score']}, mínimo={self.score_minimo})"

            )

            return {

                **base_resultado,

                "tipo": TipoPedido.DUVIDA,

                "motivo": "CONFIANCA_INSUFICIENTE",

            }



        if len(candidatos_avaliados) > 1 and margem < self.margem_minima:
            candidatos_proximos = [
                candidato
                for candidato in candidatos_avaliados[1:]
                if melhor["score"] - candidato["score"] < self.margem_minima
            ]
            concorrentes_fortes = [
                candidato
                for candidato in candidatos_proximos
                if self._tem_evidencia_forte(candidato)
            ]
            melhor_tem_evidencia_exata = self._tem_evidencia_objetiva_exata(melhor)
            concorrentes_sao_equivalentes = bool(candidatos_proximos) and all(
                self._tem_evidencia_objetiva_exata(candidato)
                for candidato in candidatos_proximos
            )
            margem_baixa_com_pedidos_equivalentes = (
                melhor_tem_evidencia_exata and concorrentes_sao_equivalentes
            )

            if (
                melhor["modo_associacao"] == TipoAssociacao.USO_CONSUMO
                and concorrentes_fortes
            ):
                return {
                    **base_resultado,
                    "tipo": TipoPedido.DUVIDA,
                    "motivo": "USO_CONSUMO_FINANCEIRO_AMBIGUO",
                    "modo_associacao": TipoAssociacao.USO_CONSUMO,
                }

            melhor_tem_evidencia_forte = self._tem_evidencia_forte(melhor)
            if (
                concorrentes_fortes
                and not margem_baixa_com_pedidos_equivalentes
            ) or (
                not melhor_tem_evidencia_forte
                and not margem_baixa_com_pedidos_equivalentes
            ):
                logger.warning(
                    f"Pedido {melhor['raw'].pedido} rejeitado: "
                    f"CANDIDATOS_MUITO_PROXIMOS "
                    f"(margem={margem}, mínima={self.margem_minima}); "
                    "os pedidos próximos não possuem evidências objetivas "
                    "igualmente exatas."
                )
                return {
                    **base_resultado,
                    "tipo": TipoPedido.DUVIDA,
                    "motivo": "CANDIDATOS_MUITO_PROXIMOS",
                }

            logger.warning(
                "Margem entre pedidos abaixo do mínimo, mas a seleção "
                "automática será permitida: pedido escolhido={} e pedidos "
                "equivalentes={}. Todos possuem valor total, preços, "
                "quantidades, totais das linhas e cobertura exatamente "
                "compatíveis com a NF. Qualquer um desses pedidos atende "
                "a esta nota; a ordem de classificação escolheu o primeiro.".format(
                    melhor["raw"].pedido,
                    [candidato["raw"].pedido for candidato in candidatos_proximos],
                )
            )



        if melhor["linhas_incompativeis"]:

            motivo = (

                "LINHAS_AMBIGUAS"

                if melhor["linhas_ambiguas"]

                else "LINHAS_INCOMPATIVEIS"

            )

            logger.warning(f"Pedido {melhor['raw'].pedido} rejeitado: {motivo}")

            return {

                **base_resultado,

                "tipo": TipoPedido.DUVIDA,

                "motivo": motivo,

            }



        logger.info(f"Pedido {melhor['raw'].pedido} selecionado automaticamente")

        return {

            **base_resultado,

            "tipo": TipoPedido.UNICO,

            "pedido": melhor["raw"],

            "modo_associacao": (
                TipoAssociacao.USO_CONSUMO
                if self._pedido_usa_consumo(melhor)
                else TipoAssociacao.CONVENCIONAL
            ),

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



        pair = self._score_pair(item_nf, item_pedido)

        return pair["score_objetivo"] >= Decimal("0.90")





class MatchResultService(BaseService):

    def __init__(self, session: AsyncSession, client: X3HttpClient | None = None):

        super().__init__(session, client)

        self.repo = MatchResultRepository(session)



    async def save_match_result(self, item_id: int, data: MatchExtra):

        return await self.repo.save_match_result(item_id, data)

    async def get_by_item(self, item_id: int):
        """Retorna o vínculo persistido de um item, quando existir."""
        return await self.repo.get_by_item(item_id)

    async def save_yitm_product(
        self,
        *,
        item_id: int,
        item_reference: str,
        name: str,
        quantity,
        yitf_status,
    ):
        """Persiste o ITMREF do YITM antes de qualquer nova chamada de integração."""
        return await self.repo.save_yitm_product(
            item_id=item_id,
            item_reference=item_reference,
            name=name,
            quantity=quantity,
            yitf_status=yitf_status,
        )

    async def update_yitf_status(
        self,
        *,
        item_ids: list[int],
        status,
        error: str | None = None,
    ) -> int:
        """Atualiza em lote o estado da associação dos itens ao estabelecimento."""
        return await self.repo.update_yitf_status(
            item_ids=item_ids,
            status=status,
            error=error,
        )

    async def list_by_xml_import(self, xml_import_id: int):
        """
        Lista as associações manuais ou automáticas já persistidas.

        Args:
            xml_import_id: ID da nota fiscal.

        Returns:
            list[ItemMatchResult]: Associações encontradas.
        """
        return await self.repo.list_by_xml_import(xml_import_id)

    async def save_manual_assignment(
        self,
        *,
        item_id: int,
        data: MatchExtra,
        linha: int,
    ):
        """
        Persiste uma associação escolhida pelo usuário.

        Args:
            item_id: ID do item XML.
            data: Dados objetivos da linha X3.
            linha: Número bruto ``POPLIN``.

        Returns:
            ItemMatchResult: Registro atualizado.

        Efeitos colaterais:
            Grava no banco local.
        """
        return await self.repo.upsert_manual_assignment(
            item_id=item_id,
            data=data,
            linha=linha,
        )



    async def update_lines(self, pohnum: str, item: MatchExtra) -> int:

        if int(item.linha) > 999:

            linha = int(item.linha / 1000)

        return await self.repo.update_lines(pohnum=pohnum, item=item, linha=linha)



    async def update_line_for_item(self, item_id: int, linha: int) -> None:

        await self.repo.update_line_for_item(item_id=item_id, linha=linha)
