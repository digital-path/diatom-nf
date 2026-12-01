import shutil
import subprocess
from pathlib import Path

import pytest


ROOT = Path(__file__).resolve().parents[1]


def test_order_detail_frontend_behaviors():
    node = shutil.which("node")
    if not node:
        pytest.skip("Node.js não está disponível")

    result = subprocess.run(
        [node, "test/validacao_frontend.test.js"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        timeout=30,
    )

    assert result.returncode == 0, result.stderr
    assert "validacao frontend: ok" in result.stdout


def test_order_selection_template_has_expandable_details_markup():
    template = (ROOT / "app/templates/validacao.html").read_text()
    javascript = (ROOT / "app/static/js/validacao.js").read_text()
    css = (ROOT / "app/static/css/validacao.css").read_text()

    assert "<th>Ações</th>" in template
    assert "orderSelectionBody" in template
    assert "/purchase-orders/" in javascript
    assert "/items" in javascript
    assert "orderItemsCache" in javascript
    assert "escapeHtml(description)" in javascript
    assert "order-items-loading" in javascript
    assert "Tentar novamente" in javascript
    assert "aria-expanded" in javascript
    assert "grid-template-columns: minmax(0, 1fr) minmax(0, 1fr)" in css
    assert "@media (max-width: 1024px)" in css
