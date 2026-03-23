import json

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.integrations.x3 import X3HttpClient
from app.modules.tracking.schemas.respost import RecebidosRespostListSchema
from app.modules.tracking.service import TrackingService
from app.modules.xml_import.exceptions.exceptions import XMLInvalidException
from app.modules.xml_import.schemas.response_schema import ResponseSchema
from app.modules.xml_import.service import XMLImportService
from app.shared.deps.db import get_session
from app.shared.deps.http_client import get_x3_client

router = APIRouter(prefix="/api/v1/xml", tags=["XML API"])


@router.get("/list", response_model=RecebidosRespostListSchema)
async def list_xmls(
    session: AsyncSession = Depends(get_session),
    x3_client: X3HttpClient = Depends(get_x3_client),
):
    tracking_service = TrackingService(session, x3_client)

    return {"data": await tracking_service.xmls_list()}


@router.post("/import", response_model=ResponseSchema)
async def import_xml(
    file: UploadFile = File(...),
    metadata: str | None = Form(None),
    session: AsyncSession = Depends(get_session),
    x3_client: X3HttpClient = Depends(get_x3_client),
):
    async with session.begin():
        if not file.filename.lower().endswith(".xml"):
            raise XMLInvalidException("Arquivo não é XML")
        xml_import_service = XMLImportService(session, x3_client)
        tracking_service = TrackingService(session, x3_client)

        tracking_model = await tracking_service.create()

        xml_bytes = await file.read()

        schema = xml_import_service.read_xml(xml_bytes)
        success = False
        try:
            schema.tracking_id = tracking_model.id
            await xml_import_service.create_xml_import(schema)

            success = True
        except Exception as e:
            raise XMLInvalidException(str(e))
        return {
            "success": success,
            "message": f"XML {file.filename}",
            "filename": file.filename,
            "size": len(xml_bytes),
            "metadata": json.loads(metadata) if metadata else metadata,
            "warning": False,
        }
