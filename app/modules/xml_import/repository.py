from app.modules.xml_import.model import XMLImportModel
from app.modules.xml_import.schemas.extract.base import BaseSchema
from app.shared.repositories.repository import BaseRepository


class XMLImportRepository(BaseRepository[XMLImportModel]):
    def __init__(self, session):
        super().__init__(session, XMLImportModel)

    async def create(self, xml_import: BaseSchema):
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
        )
        self.session.add(model)
        await self.session.flush()
        return model
