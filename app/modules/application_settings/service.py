from __future__ import annotations

import re
from collections.abc import Iterable

from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.application_settings.repository import (
    ApplicationSettingsRepository,
)
from app.shared.services.base import BaseService

CFOP_PATTERN = re.compile(r"^\d{4}$")


class InvalidConsumptionCfopError(ValueError):
    pass


def normalize_consumption_cfops(value: str | Iterable[str]) -> list[str]:
    """Normaliza uma lista de CFOPs, removendo espaços e duplicidades."""
    raw_values = value.split(",") if isinstance(value, str) else list(value)
    normalized: set[str] = set()

    for raw_value in raw_values:
        candidate = re.sub(r"\s+", "", str(raw_value))
        if not candidate:
            continue
        if not CFOP_PATTERN.fullmatch(candidate):
            raise InvalidConsumptionCfopError(
                f"CFOP inválido: {raw_value!r}. Informe exatamente quatro dígitos."
            )
        normalized.add(candidate)

    return sorted(normalized)


def format_consumption_cfops(cfops: Iterable[str]) -> str:
    return ", ".join(cfops)


class ApplicationSettingsService(BaseService):
    def __init__(self, session: AsyncSession, client=None):
        super().__init__(session, client)
        self.repo = ApplicationSettingsRepository(session)

    async def get_consumption_cfops(self) -> list[str]:
        return await self.repo.list_consumption_cfops()

    async def update_consumption_cfops(
        self, value: str | Iterable[str]
    ) -> list[str]:
        cfops = normalize_consumption_cfops(value)
        await self.repo.replace_consumption_cfops(cfops)
        return cfops
