from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.integrations.x3 import X3HttpClient
from app.core.templates import templates
from app.shared.deps.db import get_session
from app.shared.deps.http_client import get_x3_client

router = APIRouter(tags=["XML Views"])


def convert_decimal(obj):
    if isinstance(obj, Decimal):
        return str(obj)
    if isinstance(obj, datetime):
        return obj.isoformat()
    else:
        breakpoint()


@router.get("/")
async def index(request: Request):
    return templates.TemplateResponse("base.html", {"request": request})


@router.get("/upload")
async def upload(request: Request):
    return templates.TemplateResponse("upload.html", {"request": request})


@router.get("/validacao")
async def list(
    request: Request,
    id: int = 0,
    session: AsyncSession = Depends(get_session),
    x3_client: X3HttpClient = Depends(get_x3_client),
):
    data = {
        "xml": {
            "numero": "NF-2024-001234",
            "serie": "1",
            "dataEmissao": "15/03/2024",
            "fornecedor": "Distribuidora ABC Ltda",
            "cnpj": "12.345.678/0001-90",
            "pedidoRef": "PED-2024-5678",
            "itens": [
                {
                    "codigo": "LAMP001",
                    "descricao": "Lampada LED 12W",
                    "quantidade": 5,
                    "valorUnitario": 15.90,
                },
                {
                    "codigo": "CAN002",
                    "descricao": "Caneta Esferografica Azul",
                    "quantidade": 4,
                    "valorUnitario": 2.50,
                },
            ],
        },
        "erp": {
            "numero": "PED-2024-5678",
            "dataCriacao": "10/03/2024",
            "status": "Aguardando Faturamento",
            "cliente": "Empresa XYZ S.A.",
            "vendedor": "Joao Silva",
            "itens": [
                {
                    "codigo": "LAMP001",
                    "descricao": "Lampada LED 12W",
                    "quantidade": 5,
                    "valorUnitario": 15.90,
                },
                {
                    "codigo": "CAN002",
                    "descricao": "Caneta Esferografica Azul",
                    "quantidade": 4,
                    "valorUnitario": 2.50,
                },
            ],
        },
        "found": True,
    }
    return templates.TemplateResponse(
        "validacao.html", {"request": request, "xml_id": data}
    )
