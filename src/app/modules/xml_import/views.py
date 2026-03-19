from fastapi import APIRouter, Request

from src.app.core.templates import templates

router = APIRouter(tags=["XML Views"])


@router.get("/")
async def index(request: Request):
    return templates.TemplateResponse("base.html", {"request": request})


@router.get("/upload")
async def upload(request: Request):
    return templates.TemplateResponse("upload.html", {"request": request})
