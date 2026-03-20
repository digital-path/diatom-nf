import json

from fastapi import APIRouter, Depends, File, Form, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.integrations.x3 import X3HttpClient
from app.modules.xml_import.exceptions.exceptions import XMLInvalidException
from app.modules.xml_import.schemas.response_schema import ResponseSchema
from app.modules.xml_import.service import XMLImportService
from app.shared.deps.db import get_session
from app.shared.deps.http_client import get_x3_client

router = APIRouter(prefix="/api/v1/xml", tags=["XML API"])


@router.get("/list")
async def list_xmls():
    return [
        {
            "id": 1,
            "numero": "NF-2024-001234",
            "serie": "1",
            "chave": "35240312345678000190550010000012341234567890",
            "pedido_erp": "PED-2024-5678",
            "pedido_encontrado": True,
            "fornecedor": "Distribuidora ABC Ltda",
            "cnpj": "12.345.678/0001-90",
            "valor_total": 15750.00,
            "data_recebimento": "2026-03-19T14:30:00",
            "status": "divergente",
        },
        {
            "id": 2,
            "numero": "NF-2026-001234",
            "serie": "1",
            "chave": "35240314345678000190550010000012341234567890",
            "pedido_erp": None,
            "pedido_encontrado": True,
            "fornecedor": "Distribuidora ABC Ltda",
            "cnpj": "12.345.678/0001-90",
            "valor_total": 15750.00,
            "data_recebimento": "2026-03-19T14:30:00",
            "status": "rejeitado",
        },
    ]


@router.post("/import", response_model=ResponseSchema)
async def import_xml(
    file: UploadFile = File(...),
    metadata: str | None = Form(None),
    session: AsyncSession = Depends(get_session),
    x3_client: X3HttpClient = Depends(get_x3_client),
):
    if not file.filename.lower().endswith(".xml"):
        raise XMLInvalidException("Arquivo não é XML")
    xml_import_service = XMLImportService(session, x3_client)

    xml_bytes = await file.read()

    schema = xml_import_service.read_xml(xml_bytes)
    success = False
    try:
        await xml_import_service.create_xml_import(schema)

        await session.commit()
        success = True
    except Exception as e:
        await session.rollback()
        raise XMLInvalidException(str(e))
    return {
        "success": success,
        "message": f"XML {file.filename}",
        "filename": file.filename,
        "size": len(xml_bytes),
        "metadata": json.loads(metadata) if metadata else metadata,
        "warning": False,
    }
