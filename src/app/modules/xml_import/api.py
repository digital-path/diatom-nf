import json

from fastapi import APIRouter, File, Form, HTTPException, UploadFile
from fastapi.responses import JSONResponse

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


@router.post("/import")
async def import_xml(
    file: UploadFile = File(...),
    metadata: str | None = Form(None),
):
    if not file.filename.lower().endswith(".xml"):
        raise HTTPException(status_code=400, detail="Arquivo precisa ser XML")

    xml_bytes = await file.read()

    parsed_metadata = None
    if metadata:
        try:
            parsed_metadata = json.loads(metadata)
        except json.JSONDecodeError:
            raise HTTPException(status_code=400, detail="Metadata invalido")

    # Aqui entra sua regra real:
    # 1. parse do xml
    # 2. procurar pedido
    # 3. criar/associar pedido
    # 4. enfileirar recepcao e faturamento

    return JSONResponse(
        status_code=400,
        content={
            "success": False,
            "message": f"Erro ao processar XML {file.filename}",
            "warning": False,
        },
    )

    return {
        "success": False,
        "message": f"XML {file.filename}",
        "filename": file.filename,
        "size": len(xml_bytes),
        "metadata": parsed_metadata,
        "warning": False,
    }
