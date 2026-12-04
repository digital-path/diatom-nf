from typing import TYPE_CHECKING, Mapping

from sqlalchemy import delete, select, update
from sqlalchemy.orm import selectinload

from app.core.enums.pedido import YitfStatus
from app.core.enums.xml_import_status import ERPStatus
from app.modules.purchase_order.model import PurchaseOrderModel
from app.modules.xml_import.exceptions.exceptions import XmlAlreadyExistsException
from app.modules.xml_import.model import (
    ItemMatchResult,
    XMLImportChangeModel,
    XMLImportItems,
    XMLImportModel,
)
from app.modules.xml_import.schemas.extract.base import BaseSchema
from app.modules.xml_import.schemas.nfe_55_schema import NFeSchema
from app.shared.models.tracking import DocumentTrackingModel
from app.shared.repositories.repository import BaseRepository
from app.shared.util import default_utc_now


def parser_linha_value(linha: str) -> int:
    """
    Converte o número de linha retornado pelo X3 para o formato local.

    Args:
        linha: Valor de ``POPLIN`` recebido do X3.

    Returns:
        int: Linha normalizada; valores acima de 999 são divididos por 1000.

    Observações:
        O X3 usa linhas como 1000, 2000 e 3000, enquanto o banco local guarda
        1, 2 e 3. A conversão inversa é feita ao montar a recepção.
    """
    if not linha:
        return None
    parsed = int(linha)
    if parsed > 999:
        return int(parsed / 1000)
    return parsed


if TYPE_CHECKING:
    from app.workers.schemas.match import MatchExtra


class XMLImportRepository(BaseRepository[XMLImportModel]):
    def __init__(self, session):
        """
        Inicializa o repositório de notas fiscais.

        Args:
            session: Sessão assíncrona do banco.
        """
        super().__init__(session, XMLImportModel)

    async def get_by_chave_nfe(self, chave_nfe: str) -> XMLImportModel | None:
        stmt = select(XMLImportModel).where(XMLImportModel.chave_nfe == chave_nfe)
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def create(self, xml_import: BaseSchema):
        model = await self.get_by_chave_nfe(xml_import.chave_nfe)
        if model:
            raise XmlAlreadyExistsException("XML já cadastrado.")

        model = XMLImportModel(
            chave_nfe=xml_import.chave_nfe,
            numero_nfe=xml_import.numero_nfe,
            serie_nfe=xml_import.serie_nfe,
            cnpj_emissor=xml_import.cnpj_emissor,
            razao_social_emissor=xml_import.razao_social_emissor,
            valor_total_nfe=xml_import.valor_total_nfe,
            data_emissao=getattr(xml_import, "data_emissao", None),
            razao_social_destinatario=xml_import.razao_social_destinatario,
            cnpj_destinatario=xml_import.cnpj_destinatario,
            tracking_id=xml_import.tracking_id,
            codigo_fornecedor=xml_import.codigo_fornecedor or "",
            same_uf=xml_import.same_uf,
            estabelecimento=xml_import.estabelecimento or "",
            fornecedor_status=xml_import.fornecedor_status,
        )

        self.session.add(model)
        await self.session.flush()
        return model

    async def create_items(self, itens: list[NFeSchema], xml_import_id: int) -> None:
        itens = [
            XMLImportItems.from_extracted_data(item, xml_import_id) for item in itens
        ]

        self.session.add_all(itens)
        await self.session.flush()

    async def find_by_tracking_id(self, tracking_id: str) -> XMLImportModel | None:
        stmt = select(XMLImportModel).where(XMLImportModel.tracking_id == tracking_id)
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def find_outbox_by_id(self, id: int) -> XMLImportModel | None:
        """
        Carrega uma nota pelo ID usado no evento Outbox.

        Args:
            id: ID do agregado da nota.

        Returns:
            XMLImportModel | None: Nota com itens carregados antecipadamente.

        Observações:
            O carregamento dos itens é essencial para o matcher não executar
            lazy-load fora de contexto assíncrono.
        """
        stmt = (
            select(XMLImportModel)
            .where(XMLImportModel.id == id)
            .options(
                selectinload(XMLImportModel.items).selectinload(
                    XMLImportItems.match_result
                )
            )
        )
        result = await self.session.execute(stmt)
        return result.scalars().first()

    async def update_lines(
        self,
        invoice_id: int,
        lines: Mapping[int, Mapping[str, str | None]],
    ) -> int:
        """
        Atualiza os dados fiscais dos itens de uma NF-e já existentes no banco,
        associando pelos campos:
        - invoice_id
        - linha

        Espera um dicionário no formato:
        {
            1000: {
                "XQCFOP": "1556",
                "XQORIGEMICMS": "0",
                "XQCSTICMS": "90",
                "XQCSTIPI": "03",
                "XQCSTPIS": "98",
                "XQCSTCOF": "98",
            },
            2000: {
                ...
            },
        }

        Regras:
        - só atualiza linhas existentes no banco;
        - só atualiza itens da invoice informada;
        - retorna a quantidade de registros efetivamente atualizados;
        """
        updated_count = 0

        for linha, impostos in lines.items():
            subquery = select(XMLImportItems.id).where(
                XMLImportItems.xml_import_id == invoice_id
            )
            stmt = (
                update(ItemMatchResult)
                .where(ItemMatchResult.item_id.in_(subquery))
                .where(ItemMatchResult.linha == linha)
                .values(
                    codigo_fiscal=impostos.get("XQCFOP"),
                    origem_icms=impostos.get("XQORIGEMICMS"),
                    codigo_tributario_icms=impostos.get("XQCSTICMS"),
                    codigo_tributario_ipi=impostos.get("XQCSTIPI"),
                    codigo_tributario_pis=impostos.get("XQCSTPIS"),
                    codigo_tributario_cofins=impostos.get("XQCSTCOF"),
                )
            )

            result = await self.session.execute(stmt)
            updated_count += result.rowcount or 0

        await self.session.flush()
        return updated_count

    async def delete_match_results(
        self,
        *,
        xml_import_id: int,
        item_ids: set[int] | None = None,
    ) -> int:
        """Invalida associações locais afetadas por uma edição administrativa."""
        item_subquery = select(XMLImportItems.id).where(
            XMLImportItems.xml_import_id == xml_import_id
        )
        if item_ids is not None:
            item_subquery = item_subquery.where(XMLImportItems.id.in_(item_ids))
        result = await self.session.execute(
            delete(ItemMatchResult).where(
                ItemMatchResult.item_id.in_(item_subquery)
            )
        )
        await self.session.flush()
        return result.rowcount or 0

    async def create_change_audit(
        self,
        *,
        xml_import_id: int,
        tracking_id: int,
        requested_by: str,
        reason: str | None,
        changed_fields: list[str],
        old_values: dict,
        new_values: dict,
    ) -> XMLImportChangeModel:
        """Registra valores anteriores e novos de uma correção administrativa."""
        model = XMLImportChangeModel(
            xml_import_id=xml_import_id,
            tracking_id=tracking_id,
            requested_by=requested_by,
            reason=reason,
            changed_fields=changed_fields,
            old_values=old_values,
            new_values=new_values,
        )
        self.session.add(model)
        await self.session.flush()
        return model

    async def list_change_audits(self, xml_import_id: int):
        """Lista as correções administrativas da nota em ordem cronológica."""
        stmt = (
            select(XMLImportChangeModel)
            .where(XMLImportChangeModel.xml_import_id == xml_import_id)
            .order_by(XMLImportChangeModel.created_at.desc())
        )
        return list((await self.session.execute(stmt)).scalars().all())


class MatchResultRepository(BaseRepository[ItemMatchResult]):
    def __init__(self, session):
        """
        Inicializa o repositório de associações item XML × linha X3.

        Args:
            session: Sessão assíncrona do banco.
        """
        super().__init__(session, ItemMatchResult)

    async def save_match_result(
        self, item_id: int, data: "MatchExtra"
    ) -> ItemMatchResult:
        """
        Persiste a linha X3 associada a um item da nota.

        Args:
            item_id: ID do item XML.
            data: Linha do X3 selecionada pelo matcher.

        Returns:
            ItemMatchResult: Registro existente ou recém-criado.

        Efeitos colaterais:
            Pode inserir um registro na sessão.

        Observações:
            A busca considera o item e o código de referência para manter o
            reprocessamento idempotente.
        """
        stmt = (
            select(ItemMatchResult)
            .where(ItemMatchResult.item_id == item_id)
            .where(ItemMatchResult.item_referencia == data.item_referencia)
        )
        with self.session.no_autoflush:
            result = await self.session.execute(stmt)
            item_match_result = result.scalars().first()

        data.linha = parser_linha_value(data.linha)
        values = data.model_dump(
            exclude={
                "codigo_fornecedor",
                "unidade",
                "valor_total",
                "valor_total_comparacao",
                "valor_total_visualizacao",
            }
        )
        values.pop("yitf_status", None)
        requested_status = values.pop("status", None)

        if item_match_result:
            for key, value in values.items():
                setattr(item_match_result, key, value)
            if requested_status is not None:
                item_match_result.status = requested_status
            elif item_match_result.status is None:
                item_match_result.status = ERPStatus.SEM_DIVERGENCIA
            if data.yitf_status is not None:
                item_match_result.yitf_status = data.yitf_status
                item_match_result.yitf_updated_at = default_utc_now()
                if data.yitf_status != YitfStatus.ERROR:
                    item_match_result.yitf_error = None
            self.session.add(item_match_result)
            return item_match_result

        obj = ItemMatchResult(
            item_id=item_id,
            status=requested_status or ERPStatus.SEM_DIVERGENCIA,
            **values,
        )
        if data.yitf_status is not None:
            obj.yitf_status = data.yitf_status
            obj.yitf_updated_at = default_utc_now()
        self.session.add(obj)
        return obj

    async def get_by_item(self, item_id: int) -> ItemMatchResult | None:
        """Busca o vínculo persistido de um único item da NF-e."""
        stmt = select(ItemMatchResult).where(ItemMatchResult.item_id == item_id)
        with self.session.no_autoflush:
            return (await self.session.execute(stmt)).scalars().first()

    async def save_yitm_product(
        self,
        *,
        item_id: int,
        item_reference: str,
        name: str,
        quantity,
        yitf_status: YitfStatus,
    ) -> ItemMatchResult:
        """
        Persiste imediatamente o ITMREF retornado pelo YITM.

        O registro é gravado antes do YITF para que um retry não dependa da
        consulta por NCM para reencontrar o artigo recém-criado.
        """
        model = await self.get_by_item(item_id)
        if model is None:
            model = ItemMatchResult(
                item_id=item_id,
                status=ERPStatus.SEM_DIVERGENCIA,
            )
            self.session.add(model)

        model.item_referencia = item_reference
        model.nome = name
        model.quantidade = quantity
        model.yitf_status = yitf_status
        model.yitf_error = None
        model.yitf_updated_at = default_utc_now()
        await self.session.flush()
        return model

    async def update_yitf_status(
        self,
        *,
        item_ids: list[int],
        status: YitfStatus,
        error: str | None = None,
    ) -> int:
        """Atualiza o estado YITF de um conjunto de itens em uma operação."""
        if not item_ids:
            return 0
        stmt = (
            update(ItemMatchResult)
            .where(ItemMatchResult.item_id.in_(item_ids))
            .values(
                yitf_status=status,
                yitf_error=error,
                yitf_updated_at=default_utc_now(),
            )
        )
        result = await self.session.execute(stmt)
        await self.session.flush()
        return result.rowcount or 0

    async def list_by_xml_import(self, xml_import_id: int) -> list[ItemMatchResult]:
        """
        Lista associações persistidas de todos os itens de uma nota.

        Args:
            xml_import_id: ID da nota fiscal.

        Returns:
            list[ItemMatchResult]: Associações locais ordenadas pelo item.
        """
        stmt = (
            select(ItemMatchResult)
            .options(selectinload(ItemMatchResult.item))
            .join(ItemMatchResult.item)
            .where(XMLImportItems.xml_import_id == xml_import_id)
            .order_by(ItemMatchResult.item_id)
        )
        result = await self.session.execute(stmt)
        return list(result.scalars().all())

    async def upsert_manual_assignment(
        self,
        *,
        item_id: int,
        data: "MatchExtra",
        linha: int,
    ) -> ItemMatchResult:
        """
        Insere ou atualiza uma associação escolhida manualmente.

        Args:
            item_id: ID do item XML.
            data: Dados objetivos copiados da linha selecionada do X3.
            linha: Número bruto da linha no X3.

        Returns:
            ItemMatchResult: Registro persistido.

        Efeitos colaterais:
            Cria ou atualiza registro e executa flush.

        Observações:
            Diferentemente de ``save_match_result``, uma nova escolha do usuário
            substitui a anterior mesmo quando o código do produto é o mesmo.
        """
        stmt = select(ItemMatchResult).where(ItemMatchResult.item_id == item_id)
        with self.session.no_autoflush:
            result = await self.session.execute(stmt)
            model = result.scalars().first()

        values = data.model_dump(
            exclude={
                "codigo_fornecedor",
                "unidade",
                "valor_total",
                "valor_total_comparacao",
                "valor_total_visualizacao",
            }
        )
        if values.get("status") is None:
            values.pop("status", None)
        values["linha"] = parser_linha_value(str(linha))
        if model:
            for key, value in values.items():
                setattr(model, key, value)
            if model.status is None:
                model.status = ERPStatus.SEM_DIVERGENCIA
        else:
            model = ItemMatchResult(
                item_id=item_id,
                status=values.pop("status", ERPStatus.SEM_DIVERGENCIA),
                **values,
            )
            self.session.add(model)

        await self.session.flush()
        return model

    async def find_match_result_by_api(
        self,
        pohnum: str,
        itmref: str,
    ):
        """
        Localiza a associação local pelo pedido e código de produto.

        Args:
            pohnum: Número do pedido.
            itmref: Código de referência do produto no X3.

        Returns:
            ItemMatchResult | None: Associação encontrada.

        Observações:
            Esta consulta é usada por fluxos legados de atualização. Quando
            vários itens do mesmo pedido repetem o código, o chamador deve
            preferir ``update_line_for_item`` para evitar ambiguidade.
        """
        stmt = (
            select(ItemMatchResult)
            .join(ItemMatchResult.item)
            .join(XMLImportItems.xml_import)
            .join(XMLImportModel.tracking)
            .join(DocumentTrackingModel.purchase_order)
            .where(
                PurchaseOrderModel.order == pohnum,
                ItemMatchResult.item_referencia == itmref,
            )
        )
        with self.session.no_autoflush:
            result = await self.session.execute(stmt)
            return result.scalar_one_or_none()

    async def update_lines(
        self,
        pohnum: str,
        item: MatchExtra,
        linha: int,
    ) -> None:
        """
        Atualiza o campo 'linha' de um ItemMatchResult.
        """

        model = await self.find_match_result_by_api(pohnum, item.item_referencia)
        if not model:
            raise ValueError("Item não encontrado")

        for key, value in item.model_dump(
            exclude={
                "codigo_fornecedor",
                "unidade",
                "valor_total",
                "valor_total_comparacao",
                "valor_total_visualizacao",
            }
        ).items():
            setattr(model, key, value)
        model.linha = linha
        return item

    async def update_line_for_item(self, item_id: int, linha: int) -> None:
        """
        Atualiza a linha X3 de um item XML pelo ID local.

        Args:
            item_id: ID único do item da nota.
            linha: Número ``POPLIN`` confirmado no pedido.

        Efeitos colaterais:
            Altera o registro e executa flush.

        Raises:
            ValueError: Quando a associação local do item não existe.

        Observações:
            Diferentemente da busca por código, este método não é ambíguo quando
            várias linhas do pedido usam o mesmo ``ITMREF``.
        """
        stmt = select(ItemMatchResult).where(ItemMatchResult.item_id == item_id)
        with self.session.no_autoflush:
            result = await self.session.execute(stmt)
            model = result.scalars().first()

        if not model:
            raise ValueError(
                f"Associação local não encontrada para o item XML {item_id}"
            )

        model.linha = parser_linha_value(str(linha))
        await self.session.flush()
