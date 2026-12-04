from contextlib import nullcontext
from types import SimpleNamespace

import pytest

from app.core.enums.xml_import_status import ERPStatus
from app.modules.xml_import.repository import MatchResultRepository
from app.workers.schemas.match import MatchExtra


class ScalarResult:
    def __init__(self, model):
        self.model = model

    def scalars(self):
        return self

    def first(self):
        return self.model


class FakeSession:
    def __init__(self, model):
        self.model = model
        self.added = []

    @property
    def no_autoflush(self):
        return nullcontext()

    async def execute(self, statement):
        return ScalarResult(self.model)

    def add(self, model):
        self.added.append(model)

    async def flush(self):
        pass


@pytest.mark.anyio
async def test_save_match_result_does_not_overwrite_non_nullable_status_with_none():
    existing = SimpleNamespace(
        status=None,
        item_referencia="ART001",
    )
    repository = MatchResultRepository.__new__(MatchResultRepository)
    repository.session = FakeSession(existing)
    data = MatchExtra(
        nome="ARTIGO",
        item_referencia="ART001",
        quantidade=1,
        valor_unitario=10,
        status=None,
    )

    result = await repository.save_match_result(item_id=1, data=data)

    assert result.status == ERPStatus.SEM_DIVERGENCIA


@pytest.mark.anyio
async def test_manual_assignment_preserves_non_nullable_status():
    existing = SimpleNamespace(
        status=None,
        item_referencia="OLD",
    )
    repository = MatchResultRepository.__new__(MatchResultRepository)
    repository.session = FakeSession(existing)
    data = MatchExtra(
        nome="ARTIGO",
        item_referencia="ART001",
        quantidade=1,
        valor_unitario=10,
        status=None,
    )

    result = await repository.upsert_manual_assignment(
        item_id=1,
        data=data,
        linha=1000,
    )

    assert result.status == ERPStatus.SEM_DIVERGENCIA
