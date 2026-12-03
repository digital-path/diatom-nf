"""
Serviços de importação e associação entre notas fiscais e pedidos do Sage X3.

Fluxo principal de associação:

1. A nota e os itens são normalizados para ``Decimal`` e descrições sem acentos.
2. Candidatos de outros fornecedores são descartados.
3. As linhas de cada pedido são consultadas no X3 e normalizadas.
4. Pedidos com CFOP de uso e consumo nas próprias linhas exigem seleção manual.
5. Para os demais, todos os pares XML × pedido são pontuados.
6. ``_optimal_assignment`` resolve a matriz inteira com exclusividade global.
7. Pares abaixo da confiança mínima ou ambíguos não são confirmados.
8. O pedido escolhido é validado e os itens são persistidos pelo worker.

O CFOP do XML é mantido para diagnóstico e processamento fiscal, mas não
determina a modalidade de uso e consumo nem impede a associação de itens.
"""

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
from app.core.enums.xml_import_status import FornecedorStatus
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
    """
    Converte um valor arbitrário em ``Decimal`` com fallback opcional.

    Centraliza a conversão monetária e evita que chamadas espalhadas pelo
    matcher usem ``float``. Strings, inteiros e ``Decimal`` são convertidos via
    ``str(value)`` para preservar a representação recebida.

    Args:
        value: Valor a converter. ``None`` e string vazia são considerados
            ausentes.
        default: Valor devolvido quando ``value`` está ausente.

    Returns:
        Decimal | None: Valor convertido ou o fallback informado.

    Observações:
        Não valida escala ou faixa monetária; normalizações específicas devem
        ser feitas pelo chamador.
    """
    if value is None or value == "":
        return default
    return Decimal(str(value))


def _as_date(value: Any) -> date | None:
    """
    Converte datas do XML, X3 ou banco para ``date``.

    É usada pelo cálculo complementar de proximidade entre a emissão da nota e
    a data do pedido.

    Args:
        value: Objeto ``datetime``, ``date``, string ISO/X3 ou valor ausente.

    Returns:
        date | None: Data normalizada ou ``None`` quando não há valor.

    Observações:
        Formatos não reconhecidos pelo ``dateutil`` podem levantar exceção; o
        chamador principal captura esse erro e atribui pontuação zero.
    """
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    return parse(str(value)).date()


def _optimal_assignment(scores: list[list[Decimal]]) -> list[tuple[int, int]]:
    """
    Encontra a atribuição global de maior pontuação entre XML e pedido.

    A matriz pode ser retangular. O algoritmo Húngaro é resolvido como um
    problema de custo mínimo, usando ``1 - score`` como custo. Linhas ou colunas
    fictícias de custo zero permitem que itens sem correspondência segura
    permaneçam fora da atribuição.

    Args:
        scores: Matriz em que ``scores[xml_index][order_index]`` é a pontuação
            do par. Cada linha representa um item do XML e cada coluna um item
            do X3.

    Returns:
        list[tuple[int, int]]: Pares ``(xml_index, order_index)`` escolhidos
        globalmente. Cada índice aparece no máximo uma vez.

    Efeitos colaterais:
        Nenhum.

    Observações:
        A decisão considera a matriz inteira; não usa ordem, código do produto
        nem consumo sequencial de candidatos.
    """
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
    """
    Detecta empates que tornam a associação global não determinística.

    A função verifica se trocar dois pares escolhidos mantém a soma total das
    pontuações. Para matrizes de uma linha ou uma coluna, procura candidatos
    com pontuação equivalente ao escolhido.

    Args:
        scores: Matriz de pontuação entre itens XML e pedido.
        selected: Pares atualmente escolhidos por ``_optimal_assignment``.
        tolerance: Diferença máxima para considerar duas pontuações iguais.

    Returns:
        bool: ``True`` quando existe empate que impede uma escolha segura.

    Efeitos colaterais:
        Nenhum.

    Observações:
        Ambiguidade não escolhe outro par automaticamente. O chamador mantém os
        itens para seleção ou revisão manual quando necessário.
    """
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
    """Orquestra importação, fornecedor e dados auxiliares usados pelo matcher."""

    def __init__(self, session: AsyncSession, client: X3HttpClient | None = None):
        """
        Inicializa o serviço de importação e seu repositório.

        Args:
            session: Sessão assíncrona usada em consultas e persistência.
            client: Cliente opcional do X3 para chamadas HTTP.

        Observações:
            Não executa I/O até que um método seja chamado.
        """
        super().__init__(session, client)
        self.repo = XMLImportRepository(session)

    def _normalizar_texto(self, texto: str) -> str:
        """
        Normaliza texto para comparações tolerantes a caixa e acentuação.

        Args:
            texto: Descrição ou nome comercial.

        Returns:
            str: Texto sem acentos, pontuação ou espaços redundantes.
        """
        texto = unicodedata.normalize("NFKD", (texto or "").upper())
        texto = texto.encode("ASCII", "ignore").decode("ASCII")
        return " ".join(re.sub(r"[^A-Z0-9\s]", " ", texto).split())

    def _normalizar_item_nf(self, item) -> dict:
        """
        Converte um item persistido da NF em dados comparáveis.

        Args:
            item: Instância de item XML com quantidade, preço, total, unidade e
                descrição.

        Returns:
            dict: Valores convertidos para ``Decimal``, descrição normalizada e
            indicador de descrição genérica.
        """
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
        """
        Monta a representação normalizada completa da nota fiscal.

        Args:
            xml: Modelo de importação com fornecedor, valor, data e itens.

        Returns:
            dict: Estrutura consumida pelos cálculos de pontuação.
        """
        itens = [self._normalizar_item_nf(item) for item in xml.items]

        return {
            "fornecedor": xml.codigo_fornecedor,
            "valor": _as_decimal(xml.valor_total_nfe, Decimal(0)),
            "data": getattr(xml, "data_emissao", None) or xml.created_at,
            "itens": itens,
        }

    def _is_descricao_generica(self, texto: str) -> bool:
        """
        Identifica descrições que provavelmente não distinguem produtos.

        Args:
            texto: Descrição original do produto.

        Returns:
            bool: ``True`` para texto vazio, muito curto ou dominado por termos
            genéricos como ``MATERIAL`` e ``PRODUTO``.
        """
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
        """
        Seleciona o handler adequado e extrai os dados da NF-e.

        Args:
            xml_str: Conteúdo XML recebido.

        Returns:
            NFeSchema | None: Schema extraído ou ``None`` se nenhum handler
            reconhecer o documento.

        Efeitos colaterais:
            Executa o parser XML em memória.
        """
        handler = XMLHandlerFactory.get_handler(xml_str)
        return handler.extract() if handler else None

    async def create_xml_import(self, xml_import):
        """
        Persiste o cabeçalho da nota fiscal importada.

        Args:
            xml_import: Schema extraído do XML.

        Returns:
            XMLImportModel: Modelo criado pelo repositório.

        Efeitos colaterais:
            Insere dados na sessão e executa flush no banco.
        """
        return await self.repo.create(xml_import)

    async def ensure_estabelecimento(self, xml_import: XMLImportModel) -> str:
        """
        Garante que o estabelecimento destinatário possua código no X3.

        Args:
            xml_import: Modelo da nota que pode já conter o estabelecimento.

        Returns:
            str: Código do estabelecimento.

        Raises:
            EstabelecimentoNotFoundException: Quando o CNPJ não pode ser
            resolvido.

        Efeitos colaterais:
            Pode consultar o X3, alterar ``xml_import`` e executar flush.
        """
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
        """
        Garante que o fornecedor da nota exista e devolva seu código X3.

        Args:
            xml_import: Modelo da nota importada.

        Returns:
            str: Código ``BPSNUM`` do fornecedor.

        Raises:
            ValueError: Quando o fornecedor não existe e também não pode ser
            criado.

        Efeitos colaterais:
            Pode consultar o X3, criar fornecedor, atualizar o modelo e executar
            flush.
        """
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
        """
        Consulta dados cadastrais do CNPJ em serviço externo.

        Args:
            cnpj: CNPJ sem ou com formatação aceita pelo serviço.

        Returns:
            dict[str, str]: Resposta JSON do cadastro.

        Efeitos colaterais:
            Executa chamada HTTP externa.
        """
        response = await search_cnpj(cnpj)
        return response.json()

    async def fetch_suppliers(self, cnpj: str) -> type[SupplierType] | None:
        """
        Busca um fornecedor no X3 pelo CNPJ.

        Args:
            cnpj: CNPJ do emissor da nota.

        Returns:
            type[SupplierType] | None: Dados normalizados do fornecedor.

        Efeitos colaterais:
            Executa chamada HTTP no X3.
        """
        url = mount_supplier_url(cnpj)
        response = await fetch_suppliers_client(self.client, url)
        return parser_suppliers_name_response(response.json())

    async def create_supplier(self, cnpj: str):
        """
        Cria o fornecedor no X3 a partir dos dados da Receita.

        Args:
            cnpj: CNPJ que será consultado e cadastrado.

        Returns:
            Resposta da integração de criação de fornecedor.

        Efeitos colaterais:
            Consulta serviço externo e envia cadastro ao X3.
        """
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
        """
        Persiste os itens extraídos da nota.

        Args:
            xml_import: Itens do schema da NF-e.
            xml_import_id: Chave do cabeçalho recém-criado.

        Returns:
            Resultado do repositório após inserir e executar flush.
        """
        return await self.repo.create_items(xml_import, xml_import_id)

    async def find_by_tracking_id(self, tracking_id: str) -> XMLImportModel | None:
        """
        Localiza a nota pelo identificador de acompanhamento.

        Args:
            tracking_id: ID do documento no fluxo.

        Returns:
            XMLImportModel | None: Nota encontrada.
        """
        return await self.repo.find_by_tracking_id(tracking_id)

    async def find_outbox_by_id(self, id: int) -> XMLImportModel | None:
        """
        Carrega a nota associada ao identificador usado pelo Outbox.

        Args:
            id: ID da nota no agregado do evento.

        Returns:
            XMLImportModel | None: Nota com itens pré-carregados quando existe.
        """
        return await self.repo.find_outbox_by_id(id)

    async def create_receipt_in_x3(self, xml: str):
        """
        Envia ao X3 o XML de criação de recepção.

        Args:
            xml: Envelope SOAP já montado.

        Returns:
            Resposta HTTP do X3.

        Efeitos colaterais:
            Cria operação externa de recepção no ERP.
        """
        return await self.client.post(settings.x3_base_send_url, xml)

    async def update_lines(
        self, invoice_id: int, lines: Mapping[str, str | None]
    ) -> int:
        """
        Atualiza os tributos e CFOP das linhas locais da nota.

        Args:
            invoice_id: ID da nota fiscal.
            lines: Dados fiscais indexados pela linha retornada na recepção.

        Returns:
            int: Quantidade de registros locais atualizados.

        Efeitos colaterais:
            Executa ``UPDATE`` e flush no banco.
        """
        return await self.repo.update_lines(invoice_id, lines)


class EmbeddingService:
    """Calcula similaridade semântica opcional entre descrições."""

    def __init__(self, model_name="all-MiniLM-L6-v2"):
        """
        Carrega o modelo de embeddings usado em comparações semânticas.

        Args:
            model_name: Nome do modelo do ``sentence-transformers``.

        Efeitos colaterais:
            Pode baixar ou carregar arquivos do modelo do disco.
        """
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(model_name, cache_folder="./models")

    @lru_cache(maxsize=10000)
    def embed(self, text: str):
        """
        Gera um embedding normalizado para o texto.

        Args:
            text: Texto que será vetorizado.

        Returns:
            Vetor NumPy produzido pelo modelo.

        Observações:
            O cache evita recalcular embeddings para o mesmo texto.
        """
        return self.model.encode(text or "", normalize_embeddings=True)

    def _embed_cached(self, text):
        """
        Recupera embedding por uma instância de serviço já configurada.

        Args:
            text: Texto para vetorização.

        Returns:
            Vetor cacheado.

        Observações:
            Método auxiliar legado; depende de ``embedding_service`` no objeto
            que o chama.
        """
        return self.embedding_service.embed(text)

    def similarity(self, a: str, b: str) -> Decimal:
        """
        Calcula similaridade de cosseno entre duas descrições.

        Args:
            a: Primeiro texto.
            b: Segundo texto.

        Returns:
            Decimal: Similaridade entre 0 e 1, representada como ``Decimal``.

        Efeitos colaterais:
            Gera embeddings em memória para os dois textos.
        """
        import numpy as np

        emb_a = self.embed(a)
        emb_b = self.embed(b)

        sim = float(np.dot(emb_a, emb_b))  # cosine similarity
        return Decimal(str(sim))


class XMLMatcher:
    """Seleciona pedidos e associa itens XML às linhas do Sage X3.

    O valor total do pedido identifica candidatos, mas a confirmação das linhas
    usa uma matriz global formada por todos os pares possíveis. Os pesos
    padrão do pedido são valor total 30%, evidência dos itens 55%, cobertura de
    linhas 10%, data 3% e descrição 2%. Igualdade de fornecedor é obrigatória.

    Na pontuação de um par, preço representa 45%, quantidade 30%, total da
    linha 15% e unidade 10%. A unidade ausente recebe valor neutro. Código do
    produto não é critério isolado, pois o X3 pode repetir o mesmo código em
    várias linhas. CFOP, quantidade e descrição não são obrigatórios para
    confirmar um item quando preço e total distinguem o par.

    ``_optimal_assignment`` garante exclusividade global: cada item XML e cada
    linha X3 aparecem no máximo uma vez. ``_assignment_is_ambiguous`` impede
    escolhas arbitrárias quando existem empates.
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
        """
        Configura pesos, tolerâncias e regras do matcher.

        Args:
            client: Cliente X3 usado para buscar linhas dos pedidos.
            peso_valor: Peso do valor total do pedido na decisão.
            peso_itens: Peso da qualidade da associação global dos itens.
            peso_linhas: Peso da cobertura de linhas.
            peso_data: Peso da proximidade entre as datas.
            peso_descricao: Peso da similaridade textual no score do pedido.
            peso_preco: Peso do valor unitário na pontuação de um par.
            peso_quantidade: Peso da quantidade no par.
            peso_total_linha: Peso do total da linha no par.
            peso_unidade: Peso da unidade no par.
            tolerancia_valor_total: Faixa percentual de tolerância financeira.
            tolerancia_maxima_valor_total: Limite no qual o score financeiro
                chega a zero.
            score_minimo: Confiança mínima para associação automática.
            margem_minima: Distância mínima entre primeiro e segundo candidato.
            max_combinacoes: Mantido para compatibilidade com o construtor.
            max_concorrencia: Máximo de consultas simultâneas ao X3.
            embedding_service: Serviço opcional de similaridade semântica.
            consumption_cfops: CFOPs configurados como uso e consumo. A regra é
                avaliada nas linhas do pedido, não no XML.

        Raises:
            ValueError: Quando pesos ou tolerâncias configuradas são inválidos.

        Efeitos colaterais:
            Cria um semáforo assíncrono para controlar chamadas X3.
        """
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
        """
        Calcula similaridade semântica opcional entre descrições.

        Args:
            a: Primeiro texto.
            b: Segundo texto.

        Returns:
            Decimal: Similaridade entre 0 e 1 ou zero se o embedding não estiver
            disponível ou falhar.

        Observações:
            Falhas são registradas e não interrompem a associação.
        """
        if not self.embedding_service:
            return Decimal(0)

        try:
            return self.embedding_service.similarity(a, b)
        except Exception as e:
            logger.error(f"Erro embedding: {e}")
            return Decimal(0)

    def _normalizar_texto(self, texto: str) -> str:
        """
        Normaliza descrições para comparação textual.

        Args:
            texto: Nome ou descrição comercial.

        Returns:
            str: Texto em caixa alta, sem acentos, pontuação e stopwords.

        Observações:
            Códigos do produto não participam da matriz geométrica; texto serve
            apenas como critério complementar de desempate.
        """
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
        """
        Normaliza abreviações de unidade para comparação.

        Args:
            unidade: Unidade original do XML ou X3.

        Returns:
            str | None: Alias padronizado, como ``UND`` para ``UN``, ou ``None``.
        """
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
        """
        Completa valores ausentes de um item quando há dados suficientes.

        Args:
            quantidade: Quantidade normalizada.
            preco_unitario: Preço unitário normalizado.
            valor_total: Total da linha normalizado.

        Returns:
            tuple: Quantidade, preço e total após derivações.

        Observações:
            ``total = quantidade * preço`` e ``preço = total / quantidade`` são
            usados apenas quando o campo correspondente está ausente.
        """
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
        """
        Normaliza um item da nota para a matriz de associação.

        Args:
            item: Item persistido da NF-e.

        Returns:
            dict: ID, descrição, quantidade, preço, total, unidade, CFOP e
            indicador de descrição genérica.

        Observações:
            O CFOP do XML é preservado para diagnóstico, mas não é usado para
            confirmar a associação de itens.
        """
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
        """
        Normaliza um item de pedido retornado pelo X3.

        Args:
            item: ``MatchExtra`` ou dicionário equivalente.

        Returns:
            dict: Dados objetivos do item, incluindo linha, CFOP e valores
            convertidos para ``Decimal``.

        Observações:
            A ausência de unidade não impede a associação; nesse caso a
            comparação de unidade recebe pontuação neutra.
        """
        def value(name: str):
            """
            Lê um campo de ``MatchExtra`` ou de dicionário.

            Args:
                name: Nome do campo.

            Returns:
                Valor encontrado ou ``None``.
            """
            if isinstance(item, dict):
                return item.get(name)
            return getattr(item, name, None)

        quantidade, preco_unitario, valor_total = self._derivar_valores_item(
            quantidade=_as_decimal(value("quantidade")),
            preco_unitario=_as_decimal(value("valor_unitario")),
            valor_total=_as_decimal(value("valor_total_comparacao")),
        )
        descricao = value("nome")
        descricao_norm = self._normalizar_texto(descricao or "")
        return {
            "descricao": descricao_norm,
            "descricao_original": descricao or "",
            "quantidade": quantidade,
            "preco_unitario": preco_unitario,
            "valor_total": valor_total,
            "unidade": self._normalizar_unidade(value("unidade")),
            "cfop": re.sub(r"\s+", "", str(value("codigo_fiscal") or "")),
            "linha": value("linha"),
            "generico": self.is_generic_description(descricao_norm),
        }

    # -------------------------
    # NORMALIZAÇÃO NF
    # -------------------------

    def _normalizar_nf(self, xml):
        """
        Normaliza o cabeçalho e os itens da nota para o matcher.

        Args:
            xml: Modelo da nota fiscal.

        Returns:
            dict: Metadados, fornecedor, valor, data e itens normalizados.
        """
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
        """
        Consulta as linhas de um pedido e monta sua representação normalizada.

        Args:
            pedido: Resumo do pedido retornado pela listagem X3.

        Returns:
            dict | None: Pedido normalizado ou ``None`` quando não há linhas.

        Efeitos colaterais:
            Executa uma chamada HTTP por pedido, limitada pelo semáforo.
        """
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
        """
        Calcula a proximidade percentual entre os totais da nota e do pedido.

        Args:
            nf_valor: Total da NF-e.
            pedido_valor: Total do pedido no X3.

        Returns:
            Decimal: Pontuação entre zero e um.

        Observações:
            A pontuação é apenas parte do score do pedido. Ela não autoriza a
            associação de itens nem substitui a atribuição global.
        """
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
        """
        Normaliza um valor monetário para duas casas decimais.

        Args:
            value: Valor numérico, string ou ``Decimal``.

        Returns:
            Decimal: Valor quantizado com ``ROUND_HALF_UP``.
        """
        return _as_decimal(value, Decimal(0)).quantize(
            Decimal("0.01"), rounding=ROUND_HALF_UP
        )

    def _pedido_usa_consumo(self, pedido: dict) -> bool:
        """
        Verifica se as linhas do pedido contêm CFOP de uso e consumo.

        Args:
            pedido: Pedido normalizado com itens e seus CFOPs.

        Returns:
            bool: ``True`` se ao menos um CFOP da linha estiver configurado.

        Observações:
            CFOPs misturados também retornam ``True`` para manter a postura
            conservadora de seleção manual.
        """
        if not self.consumption_cfops or not pedido.get("itens"):
            return False

        cfops_pedido = {
            item.get("cfop")
            for item in pedido["itens"]
            if item.get("cfop")
        }
        return bool(cfops_pedido.intersection(self.consumption_cfops))

    def _log_pedido_consumption_diagnostic(
        self,
        nf: dict,
        pedido: dict,
    ) -> bool:
        """
        Registra o diagnóstico de uso e consumo de um pedido candidato.

        Args:
            nf: Nota normalizada, usada para contexto de log.
            pedido: Pedido normalizado com CFOPs por linha.

        Returns:
            bool: ``True`` quando o pedido exige seleção manual pela regra de
            uso e consumo.

        Efeitos colaterais:
            Produz log em nível ``INFO`` para pedidos elegíveis e ``DEBUG`` para
            os demais, evitando excesso de linhas no log de produção.

        Observações:
            A elegibilidade é determinada exclusivamente pelos CFOPs das linhas
            do pedido.
        """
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
        numero_pedido = pedido.get("raw").pedido if pedido.get("raw") else None

        log_diagnostic = logger.info if usa_consumo else logger.debug
        log_diagnostic(
            "Diagnóstico de uso e consumo por pedido | xml_id={} numero_nfe={} "
            "cnpj_emissor={} fornecedor_nota={} fornecedor_pedido={} "
            "pedido={} cfops_por_linha_pedido={} cfops_configurados={} "
            "cfops_consumo_encontrados={} pedido_exige_selecao_manual={} "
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

    def _match_uso_consumo(
        self,
        nf: dict,
        candidatos: list[dict],
    ) -> dict | None:
        """
        Interrompe a associação automática se qualquer candidato for de uso e
        consumo.

        Args:
            nf: Nota normalizada.
            candidatos: Pedidos do fornecedor já normalizados.

        Returns:
            dict | None: Resultado ``DUVIDA`` explícito quando há pedido de uso e
            consumo; ``None`` quando o fluxo convencional pode continuar.

        Efeitos colaterais:
            Emite logs diagnósticos por candidato.

        Observações:
            Valor total, quantidade e descrição não podem converter esse
            resultado em associação automática.
        """
        pedidos_uso_consumo = [
            candidato
            for candidato in candidatos
            if self._log_pedido_consumption_diagnostic(nf, candidato)
        ]
        if not pedidos_uso_consumo:
            return None

        numeros = [
            candidato["raw"].pedido
            for candidato in pedidos_uso_consumo
            if candidato.get("raw")
        ]
        logger.warning(
            "PEDIDO_USO_CONSUMO_SELECAO_MANUAL | nota={} pedidos={} | "
            "O CFOP configurado foi encontrado nas linhas do pedido; "
            "associação automática bloqueada.".format(
                nf.get("numero_nfe"), numeros
            )
        )
        return {
            "tipo": TipoPedido.DUVIDA,
            "motivo": "PEDIDO_USO_CONSUMO_SELECAO_MANUAL",
            "modo_associacao": TipoAssociacao.USO_CONSUMO,
            "confianca": Decimal(0),
            "margem": Decimal(0),
            "candidatos_avaliados": len(candidatos),
            "pedidos_uso_consumo": numeros,
        }

    def _similaridade(self, a, b):
        """
        Calcula similaridade textual pelo ``token_set_ratio``.

        Args:
            a: Primeiro texto normalizado.
            b: Segundo texto normalizado.

        Returns:
            Decimal: Similaridade entre zero e um.
        """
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
        """
        Calcula proximidade relativa entre dois valores numéricos.

        Args:
            valor_a: Primeiro valor.
            valor_b: Segundo valor.
            tolerancia_absoluta: Diferença tratada como igualdade exata.

        Returns:
            Decimal: Um para igualdade dentro da tolerância, zero para a maior
            diferença relativa e valor intermediário nos demais casos.

        Observações:
            Quando um dos lados não existe, devolve ``0.5`` para não bloquear
            associações por dados opcionais, como unidade.
        """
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
        """
        Compara unidades normalizadas de XML e pedido.

        Args:
            unidade_nf: Unidade da nota.
            unidade_pedido: Unidade do X3.

        Returns:
            Decimal: ``1`` para igualdade, ``0`` para divergência e ``0.5``
            quando algum lado não informa unidade.
        """
        if not unidade_nf or not unidade_pedido:
            return Decimal("0.50")
        return Decimal(1) if unidade_nf == unidade_pedido else Decimal(0)

    def _score_pair(self, item_nf: dict, item_pedido: dict) -> dict:
        """
        Calcula a pontuação de um possível par XML × linha do pedido.

        Args:
            item_nf: Item normalizado da nota.
            item_pedido: Item normalizado do pedido X3.

        Returns:
            dict: Score final e componentes de preço, quantidade, total, unidade
            e descrição.

        Observações:
            Preço, quantidade e total são os critérios objetivos principais.
            Código e CFOP não participam desta pontuação. Descrição só desempata
            quando a similaridade é forte.
        """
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
        """
        Constrói as matrizes de score e detalhes para todos os pares possíveis.

        Args:
            itens_nf: Itens normalizados da nota.
            itens_pedido: Itens normalizados do pedido.

        Returns:
            tuple: Matriz de scores e matriz com os componentes detalhados de
            cada par.

        Observações:
            Nenhum item é consumido nesta etapa; todos os pares são avaliados
            antes da otimização global.
        """
        details = [
            [self._score_pair(item_nf, item_pedido) for item_pedido in itens_pedido]
            for item_nf in itens_nf
        ]
        scores = [[pair["score"] for pair in item_details] for item_details in details]
        return scores, details

    def _assign_normalized_items(
        self,
        itens_nf: list[dict],
        itens_pedido: list[dict],
        *,
        minimum_pair_score: Decimal = Decimal("0.60"),
    ) -> dict:
        """
        Resolve globalmente a associação exclusiva entre XML e pedido.

        Args:
            itens_nf: Itens normalizados da nota.
            itens_pedido: Itens normalizados do pedido.
            minimum_pair_score: Score mínimo aceito para confirmar um par.

        Returns:
            dict: ``assignments`` confirmados, ``issues`` encontrados e
            indicador ``ambiguous``.

        Observações:
            A matriz completa é resolvida antes de confirmar pares. Itens abaixo
            do mínimo ou não cobertos permanecem sem associação segura. Cada
            índice aparece no máximo uma vez.
        """
        if not itens_nf or not itens_pedido:
            return {
                "assignments": [],
                "issues": [{"motivo": "SEM_ITENS_PARA_COMPARAR"}],
                "ambiguous": False,
            }

        scores, details = self._build_item_matrix(itens_nf, itens_pedido)
        assignment = _optimal_assignment(scores)
        ambiguous = _assignment_is_ambiguous(scores, assignment)
        assignments = []
        issues = []

        for xml_index, order_index in assignment:
            pair = details[xml_index][order_index]
            if pair["score"] < minimum_pair_score:
                issues.append(
                    {
                        "motivo": "ITEM_SEM_EVIDENCIA_SUFICIENTE",
                        "xml_index": xml_index,
                        "order_index": order_index,
                        "score": pair["score"],
                    }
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

        assigned_xml = {item["xml_index"] for item in assignments}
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

        if ambiguous:
            issues.append({"motivo": "LINHAS_AMBIGUAS"})

        return {
            "assignments": assignments,
            "issues": issues,
            "ambiguous": ambiguous,
        }

    def _score_itens(self, itens_nf, itens_pedido) -> dict:
        """
        Resume a qualidade da associação global de itens de um pedido.

        Args:
            itens_nf: Itens normalizados da nota.
            itens_pedido: Itens normalizados do pedido.

        Returns:
            dict: Scores médios, cobertura de linhas, ambiguidade,
            incompatibilidades e atribuições detalhadas.
        """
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
            """
            Calcula a média de um componente apenas sobre pares confirmados.

            Args:
                campo: Nome do componente no dicionário de atribuição.

            Returns:
                Decimal: Média do componente.
            """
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
        """
        Indica se todos os itens XML possuem pares sem problemas.

        Args:
            itens_nf: Itens normalizados da nota.
            itens_pedido: Item ou lista de itens do pedido.

        Returns:
            bool: ``True`` somente quando todos os itens são associados sem
            issues.
        """
        if isinstance(itens_pedido, dict):
            itens_pedido = [itens_pedido]
        result = self._assign_normalized_items(itens_nf, itens_pedido)
        return not result["issues"] and len(result["assignments"]) == len(itens_nf)

    def _score_data(self, nf, pedido) -> Decimal:
        """
        Calcula proximidade complementar entre datas de nota e pedido.

        Args:
            nf: Nota normalizada.
            pedido: Pedido normalizado.

        Returns:
            Decimal: Um para mesma data, decaindo linearmente até zero em 180
            dias.

        Observações:
            A data não substitui evidência financeira e não bloqueia sozinha um
            par objetivo.
        """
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
        """
        Mantém apenas candidatos do mesmo fornecedor.

        Args:
            nf: Nota normalizada.
            candidatos: Pedidos normalizados.

        Returns:
            list: Candidatos com fornecedor idêntico.

        Observações:
            Não aplica corte por idade, pois isso poderia ocultar um pedido com
            dados financeiros exatos.
        """
        # A data é apenas complementar. Um corte por idade poderia impedir uma
        # correspondência financeira e quantitativa exata.
        return [
            candidato
            for candidato in candidatos
            if nf.get("fornecedor")
            and candidato.get("fornecedor") == nf.get("fornecedor")
        ]

    def _score_candidates(self, nf, candidatos) -> list[dict]:
        """
        Calcula o score final de todos os pedidos candidatos.

        Args:
            nf: Nota normalizada.
            candidatos: Pedidos normalizados após filtro de fornecedor.

        Returns:
            list[dict]: Candidatos com scores e diagnósticos, ordenados do maior
            score para o menor.

        Efeitos colaterais:
            Registra o diagnóstico de cada candidato no log.
        """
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
            score_valor = self._score_valor(nf["valor"], candidato["valor"])
            itens = self._score_itens(nf["itens"], candidato["itens"])
            score_data = self._score_data(nf, candidato)
            fornecedor_compativel = bool(nf.get("fornecedor")) and (
                nf.get("fornecedor") == candidato.get("fornecedor")
            )

            if fornecedor_compativel:
                score = (
                    score_valor * self.peso_valor
                    + itens["score_itens"] * self.peso_itens
                    + itens["score_linhas"] * self.peso_linhas
                    + score_data * self.peso_data
                    + itens["score_descricao"] * self.peso_descricao
                ) / peso_total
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
        """
        Expõe a associação global usando item de banco e item do X3.

        Args:
            xml_items: Itens persistidos da nota fiscal.
            order_items: Linhas ``MatchExtra`` retornadas pelo X3.
            minimum_pair_score: Score mínimo para confirmar um par.

        Returns:
            dict: Resultado de ``_assign_normalized_items``.

        Observações:
            Este é o ponto principal usado pelo worker de validação para mapear
            itens XML às linhas reais do pedido.
        """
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
        """
        Compara descrições por similaridade textual bidirecional.

        Args:
            result: Linha do pedido em formato de dicionário.
            item: Item da nota fiscal.
            threshold: Similaridade mínima para retornar verdadeiro.

        Returns:
            bool: ``True`` quando a maior similaridade supera o limite.

        Observações:
            Método auxiliar legado; a associação atual não exige descrição.
        """
        _result = self._normalizar_texto(result.get("nome") or "")
        _item = self._normalizar_texto(item.product_description or "")
        _match_1 = self._similaridade(_result, _item)
        _match_2 = self._similaridade(_item, _result)
        return max(_match_1, _match_2) > threshold

    def same_value(
        self, *, result: dict, item: XMLImportItems, threshold=Decimal("0.5")
    ):
        """
        Compara valores unitários com tolerância monetária parametrizável.

        Args:
            result: Linha do pedido.
            item: Item da nota.
            threshold: Diferença máxima aceita.

        Returns:
            bool: ``True`` quando ambos os valores existem e estão dentro da
            tolerância.
        """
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
        """
        Compara quantidades dentro de uma tolerância explícita.

        Args:
            result: Linha do pedido.
            item: Item da nota.
            threshold: Diferença absoluta máxima.

        Returns:
            bool: ``True`` quando ambos os valores existem e são compatíveis.
        """
        quantidade_item = _as_decimal(item.quantity)
        quantidade_result = _as_decimal(result.get("quantidade"))
        if quantidade_item is None or quantidade_result is None:
            return False
        return abs(quantidade_item - quantidade_result) <= Decimal(str(threshold))

    def is_generic_description(self, description: str) -> bool:
        """
        Detecta descrições genéricas após normalização.

        Args:
            description: Texto descritivo.

        Returns:
            bool: ``True`` quando mais de metade das palavras são termos
            genéricos ou quando não há texto útil.
        """
        description_norm = self._normalizar_texto(description)
        if not description_norm:
            return True

        palavras = set(description_norm.split())
        genericas = palavras.intersection(GENERIC_TERMS)
        if len(genericas) / len(palavras) > 0.5:
            return True

        return False

    async def match(self, xml, pedidos):
        """
        Seleciona um pedido para a nota fiscal.

        Args:
            xml: Nota fiscal com itens e fornecedor.
            pedidos: Candidatos do fornecedor retornados pelo X3.

        Returns:
            dict: Resultado tipado como único, dúvida ou não encontrado, com
            score, motivo, margem, pedido e diagnóstico.

        Efeitos colaterais:
            Consulta linhas dos candidatos no X3, limitada pelo semáforo, e
            registra logs diagnósticos.

        Observações:
            Pedidos com CFOP configurado nas próprias linhas são encaminhados
            para seleção manual antes do cálculo convencional. A associação de
            itens é resolvida globalmente dentro do score de cada pedido.
        """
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

        resultado_uso_consumo = self._match_uso_consumo(nf, candidatos)
        if resultado_uso_consumo:
            return resultado_uso_consumo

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
                "preco": melhor["score_preco"],
                "quantidade": melhor["score_quantidade"],
                "total_linha": melhor["score_total_linha"],
                "unidade": melhor["score_unidade"],
                "linhas": melhor["score_linhas"],
                "descricao_diagnostico": melhor["score_descricao"],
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
            logger.warning(
                f"Pedido {melhor['raw'].pedido} rejeitado: "
                f"CANDIDATOS_MUITO_PROXIMOS "
                f"(margem={margem}, mínima={self.margem_minima})"
            )
            return {
                **base_resultado,
                "tipo": TipoPedido.DUVIDA,
                "motivo": "CANDIDATOS_MUITO_PROXIMOS",
            }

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
            "modo_associacao": TipoAssociacao.CONVENCIONAL,
            "motivo": "MATCH_DIRETO_1X1"
            if self._match_direto_1x1(nf, melhor)
            else "MELHOR_CANDIDATO",
        }

    async def match_itens(self, resultado) -> list[MatchExtra]:
        """
        Consulta as linhas de um pedido selecionado.

        Args:
            resultado: Resultado do matcher contendo um objeto ou número de
                pedido.

        Returns:
            list[MatchExtra]: Linhas disponíveis do pedido no X3.

        Efeitos colaterais:
            Executa chamada HTTP ao X3.
        """
        pedido = resultado["pedido"]
        if isinstance(pedido, str):
            numero_pedido = pedido
        else:
            numero_pedido = pedido.pedido
        return await get_order_by_order_number(numero_pedido, client=self.client)

    def _match_direto_1x1(self, nf, pedido):
        """
        Identifica um match objetivo direto de uma única linha para uma única
        linha.

        Args:
            nf: Nota normalizada.
            pedido: Pedido normalizado.

        Returns:
            bool: ``True`` quando ambos possuem um item e o score objetivo é no
            mínimo ``0.90``.
        """
        # só entra se for 1 item em cada lado
        if len(nf["itens"]) != 1 or len(pedido["itens"]) != 1:
            return False

        item_nf = nf["itens"][0]
        item_pedido = pedido["itens"][0]

        pair = self._score_pair(item_nf, item_pedido)
        return pair["score_objetivo"] >= Decimal("0.90")


class MatchResultService(BaseService):
    """Persiste e atualiza os vínculos entre itens XML e linhas do pedido."""

    def __init__(self, session: AsyncSession, client: X3HttpClient | None = None):
        """
        Inicializa o serviço e seu repositório de resultados.

        Args:
            session: Sessão assíncrona do banco.
            client: Cliente opcional do X3.
        """
        super().__init__(session, client)
        self.repo = MatchResultRepository(session)

    async def save_match_result(self, item_id: int, data: MatchExtra):
        """
        Salva ou recupera a associação persistida de um item XML.

        Args:
            item_id: ID do item da nota.
            data: Linha do X3 associada.

        Returns:
            ItemMatchResult: Registro local da associação.

        Efeitos colaterais:
            Pode inserir e executar flush no banco.
        """
        return await self.repo.save_match_result(item_id, data)

    async def update_lines(self, pohnum: str, item: MatchExtra) -> int:
        """
        Atualiza a linha local de um item já associado ao pedido.

        Args:
            pohnum: Número do pedido.
            item: Linha atual do X3 com o novo número de linha.

        Returns:
            Resultado do repositório após atualizar os campos.

        Efeitos colaterais:
            Executa alteração no banco local.
        """
        if int(item.linha) > 999:
            linha = int(item.linha / 1000)
        return await self.repo.update_lines(pohnum=pohnum, item=item, linha=linha)

    async def update_line_for_item(self, item_id: int, linha: int) -> None:
        """
        Atualiza diretamente a linha X3 de um item XML específico.

        Args:
            item_id: ID único do item da nota.
            linha: Número retornado pelo pedido no X3.

        Efeitos colaterais:
            Executa alteração e flush no banco.
        """
        await self.repo.update_line_for_item(item_id=item_id, linha=linha)
