from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.modules.xml_import.exceptions.exceptions import \
    XmlAlreadyExistsException
from app.modules.xml_import.model import XMLImportItems, XMLImportModel
from app.modules.xml_import.schemas.extract.base import BaseSchema
from app.modules.xml_import.schemas.nfe_55_schema import NFeSchema
from app.shared.repositories.repository import BaseRepository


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
