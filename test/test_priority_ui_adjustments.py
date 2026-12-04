from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_navigation_has_single_upload_and_settings_entries():
    base = (ROOT / "app/templates/base.html").read_text()
    nav = (ROOT / "app/templates/partials/app_nav.html").read_text()

    assert nav.count(">Configurações</a>") == 1
    assert nav.count(">Enviar XMLs</a>") == 1
    assert "url_for('settings_page')" not in base
    assert "url_for('upload')" not in base
    assert "btnRefresh" in base


def test_processing_panel_is_collapsible_and_user_friendly():
    base = (ROOT / "app/templates/base.html").read_text()
    javascript = (ROOT / "app/static/js/xmls.js").read_text()

    assert "Processamento automático" in base
    assert "backgroundToggle" in base
    assert "background-processing collapsed" in base
    assert "Outbox" not in base
    assert "backgroundToggle" in javascript


def test_dashboard_cards_and_page_size_filters_are_wired():
    base = (ROOT / "app/templates/base.html").read_text()
    javascript = (ROOT / "app/static/js/xmls.js").read_text()

    assert base.count("data-dashboard-filter=") == 5
    for size in ("5", "10", "25", "50", "100"):
        assert f'<option value="{size}"' in base
    assert "getDashboardCategory" in javascript
    assert "itemsPerPage = Number" in javascript


def test_validation_removes_primary_select_and_shows_partial_erp_data():
    javascript = (ROOT / "app/static/js/validacao.js").read_text()

    assert "'Selecionar</button>'" not in javascript
    assert "Associe todos os itens da nota antes de salvar" in javascript
    assert "Ainda não criada" in javascript
    assert "Itens ainda não disponíveis" in javascript
    assert "flowSection.parentNode.insertBefore" in javascript
    assert "Validação Concluída com Sucesso" not in javascript
    assert "renderStatus" not in javascript
