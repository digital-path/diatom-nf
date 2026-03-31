from fastapi import UploadFile

from app.modules.xml_import.handlers.factory import XMLHandlerFactory
from app.modules.xml_import.schemas.nfe_55_schema import NFeSchema


async def file_extract(file: UploadFile) -> NFeSchema | None:
    xml_bytes = await file.read()
    handler = XMLHandlerFactory.get_handler(xml_bytes)
    return handler.extract() if handler else None
