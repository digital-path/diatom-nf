from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.application_settings.model import ConsumptionCfopModel


class ApplicationSettingsRepository:
    def __init__(self, session: AsyncSession):
        self.session = session

    async def list_consumption_cfops(self) -> list[str]:
        statement = select(ConsumptionCfopModel.cfop).order_by(
            ConsumptionCfopModel.cfop
        )
        result = await self.session.execute(statement)
        return list(result.scalars().all())

    async def replace_consumption_cfops(self, cfops: list[str]) -> None:
        await self.session.execute(delete(ConsumptionCfopModel))
        self.session.add_all(ConsumptionCfopModel(cfop=cfop) for cfop in cfops)
        await self.session.flush()
