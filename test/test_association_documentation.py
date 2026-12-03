import ast
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DOCUMENTED_MODULES = [
    ROOT / "app/modules/xml_import/service.py",
    ROOT / "app/workers/helper.py",
    ROOT / "app/workers/jobs.py",
    ROOT / "app/modules/xml_import/integrations/x3/parser.py",
    ROOT / "app/modules/xml_import/integrations/x3/http/query.py",
    ROOT / "app/modules/xml_import/integrations/x3/http/urls.py",
    ROOT / "app/modules/purchase_order/divergence_engine.py",
]


def test_all_functions_in_association_flow_have_docstrings():
    missing = []
    for path in DOCUMENTED_MODULES:
        tree = ast.parse(path.read_text())
        for node in ast.walk(tree):
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            if ast.get_docstring(node) is None:
                missing.append(f"{path.relative_to(ROOT)}:{node.lineno} {node.name}")

    assert missing == []


def test_critical_assignment_functions_document_contract():
    tree = ast.parse(
        (ROOT / "app/modules/xml_import/service.py").read_text()
    )
    functions = {
        node.name: ast.get_docstring(node) or ""
        for node in ast.walk(tree)
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
    }

    for name in [
        "_optimal_assignment",
        "_assignment_is_ambiguous",
        "_score_pair",
        "_build_item_matrix",
        "_assign_normalized_items",
        "assign_items",
        "match_xml_items_to_order",
    ]:
        if name == "match_xml_items_to_order":
            helper_tree = ast.parse(
                (ROOT / "app/workers/helper.py").read_text()
            )
            doc = next(
                (
                    ast.get_docstring(node)
                    for node in ast.walk(helper_tree)
                    if isinstance(node, ast.FunctionDef) and node.name == name
                ),
                "",
            )
        else:
            doc = functions[name]
        assert "Args:" in doc
        assert "Returns:" in doc
