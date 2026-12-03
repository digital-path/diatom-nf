from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.application_settings.schemas import (
    ConsumptionCfopResponseSchema,
    ConsumptionCfopUpdateSchema,
)
from app.modules.application_settings.service import (
    ApplicationSettingsService,
    InvalidConsumptionCfopError,
    format_consumption_cfops,
)
from app.shared.deps.db import get_session

router = APIRouter(prefix="/api/v1/settings", tags=["Configurações"])


def _response(cfops: list[str]) -> ConsumptionCfopResponseSchema:
    return ConsumptionCfopResponseSchema(
        cfops=cfops,
        value=format_consumption_cfops(cfops),
    )


@router.get("/consumption-cfops", response_model=ConsumptionCfopResponseSchema)
async def get_consumption_cfops(
    session: AsyncSession = Depends(get_session),
):
    service = ApplicationSettingsService(session)
    return _response(await service.get_consumption_cfops())


@router.put("/consumption-cfops", response_model=ConsumptionCfopResponseSchema)
async def update_consumption_cfops(
    payload: ConsumptionCfopUpdateSchema,
    session: AsyncSession = Depends(get_session),
):
    service = ApplicationSettingsService(session)
    try:
        cfops = await service.update_consumption_cfops(payload.cfops)
    except InvalidConsumptionCfopError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    await session.commit()
    return _response(cfops)
