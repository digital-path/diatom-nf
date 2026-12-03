from fastapi import APIRouter, Request

from app.core.templates import templates

router = APIRouter(tags=["Configurações"])


@router.get("/configuracoes")
async def settings_page(request: Request):
    return templates.TemplateResponse("configuracoes.html", {"request": request})
