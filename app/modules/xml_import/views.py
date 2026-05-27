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
        raise TypeError(f"Object of type {obj.__class__.__name__} is not JSON serializable")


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

    return templates.TemplateResponse("validacao.html", {"request": request})
