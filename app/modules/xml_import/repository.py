from typing import Mapping

from sqlalchemy import select, update
from sqlalchemy.orm import selectinload

from app.modules.purchase_order.model import PurchaseOrderModel
from app.modules.xml_import.exceptions.exceptions import XmlAlreadyExistsException
from app.modules.xml_import.model import ItemMatchResult, XMLImportItems, XMLImportModel
from app.modules.xml_import.schemas.extract.base import BaseSchema
from app.modules.xml_import.schemas.nfe_55_schema import NFeSchema
from app.shared.models.tracking import DocumentTrackingModel
from app.shared.repositories.repository import BaseRepository

from app.core.logging import logger


class XMLImportRepository(BaseRepository[XMLImportModel]):
    def __init__(self, session):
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
            razao_social_destinatario=xml_import.razao_social_destinatario,
            cnpj_destinatario=xml_import.cnpj_destinatario,
            tracking_id=xml_import.tracking_id,
            codigo_fornecedor=xml_import.codigo_fornecedor,
            same_uf=xml_import.same_uf,
            estabelecimento=xml_import.estabelecimento,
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
        stmt = (
            select(XMLImportModel)
            .where(XMLImportModel.id == id)
            .options(selectinload(XMLImportModel.items))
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


class MatchResultRepository(BaseRepository[ItemMatchResult]):
    def __init__(self, session):
        super().__init__(session, ItemMatchResult)

    async def save_match_result(self, item_id: int, data: dict) -> ItemMatchResult:
        data.pop("codigo_fornecedor", None)

        # with self.session.no_autoflush:
        #     select_stmt = select(ItemMatchResult).where(ItemMatchResult.item_id == item_id)
        #     result = await self.session.execute(select_stmt)
        #     existing = result.scalars().first()
        # if existing:
        #     logger.info(f"MatchResult for item_id {item_id} already exists")
        #     return existing

        # logger.info(f"Saving MatchResult for item_id {item_id}")

        obj = ItemMatchResult(item_id=item_id, **data)
        self.session.add(obj)

        return obj  # sem flush aqui

    async def find_match_result_by_api(
        self,
        pohnum: str,
        itmref: str,
    ):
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

        result = await self.session.execute(stmt)
        return result.scalar_one_or_none()

    async def update_lines(
        self,
        pohnum: str,
        itmref: str,
        linha: int,
    ) -> None:
        """
        Atualiza o campo 'linha' de um ItemMatchResult.

        :param session: sessão async do SQLAlchemy
        :param item_id: id do XMLImportItems
        :param nova_linha: novo valor da linha (ex: 1000, 2000...)
        :param item_referencia: opcional, para garantir unicidade
        """

        item = await self.find_match_result_by_api(pohnum, itmref)
        if not item:
            breakpoint()
            raise ValueError("Item não encontrado")

        item.linha = linha
        logger.info(
            f"Atualizando linha do ItemMatchResult itemref {itmref} para {linha}"
        )
        return item
