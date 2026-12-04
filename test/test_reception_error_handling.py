from types import SimpleNamespace

import pytest

from app.workers.jobs import (
    _is_duplicate_invoice_key_error,
    _reconcile_duplicate_reception,
)


def test_duplicate_invoice_key_error_is_classified_as_business_error():
    errors = [
        {"type": "3", "message": "Chave de acesso da NF-e já cadastrada"},
    ]

    assert _is_duplicate_invoice_key_error(errors) is True
    assert _is_duplicate_invoice_key_error(
        [{"type": "3", "message": "Modificação por outro usuário"}]
    ) is False


@pytest.mark.anyio
async def test_existing_reception_is_reused_only_when_key_and_order_match():
    tracking = SimpleNamespace(
        xml_import=SimpleNamespace(
            chave_nfe="1" * 44,
            numero_nfe="123",
        )
    )

    class FakeReceptionService:
        async def get_by_invoice_key(self, key):
            return SimpleNamespace(
                pthnum="REC001",
                chave_nfe="1" * 44,
                numero_nfe="123",
            )

        async def get_by_pohnum(self, pohnum):
            return SimpleNamespace(pthnum="REC001")

    reception = await _reconcile_duplicate_reception(
        tracking_model=tracking,
        order="PO001",
        reception_service=FakeReceptionService(),
    )

    assert reception.pthnum == "REC001"


@pytest.mark.anyio
async def test_existing_reception_with_wrong_invoice_is_not_reused():
    tracking = SimpleNamespace(
        xml_import=SimpleNamespace(
            chave_nfe="1" * 44,
            numero_nfe="123",
        )
    )

    class FakeReceptionService:
        async def get_by_invoice_key(self, key):
            return SimpleNamespace(
                pthnum="REC999",
                chave_nfe="2" * 44,
                numero_nfe="999",
            )

        async def get_by_pohnum(self, pohnum):
            return SimpleNamespace(pthnum="REC001")

    reception = await _reconcile_duplicate_reception(
        tracking_model=tracking,
        order="PO001",
        reception_service=FakeReceptionService(),
    )

    assert reception is None
