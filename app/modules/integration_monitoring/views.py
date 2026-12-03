from fastapi import APIRouter, Request

from app.core.templates import templates

router = APIRouter(tags=["Monitoramento X3"])


@router.get("/monitoramento-x3")
async def integration_monitoring_page(request: Request):
    """Renderiza a área administrativa de monitoramento das integrações X3."""
    return templates.TemplateResponse("monitoramento_x3.html", {"request": request})
