import ast
from pathlib import Path


def test_manager_routers_delegate_database_operations():
    routers = Path(__file__).resolve().parents[2] / "routers"
    # HTTP handlers may still roll back a failed request.
    db_methods = {
        "add", "add_all", "commit", "delete", "exec", "execute", "flush", "get",
        "refresh", "scalar", "scalars",
    }
    violations = []
    for path in sorted(routers.glob("manager*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if not isinstance(node, ast.Call):
                continue
            func = node.func
            if (isinstance(func, ast.Name) and func.id in {"async_session_maker", "select"}) or (
                isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id in {"db", "session"}
                and func.attr in db_methods
            ):
                violations.append(f"{path.name}:{node.lineno} {ast.unparse(func)}")
    assert not violations, violations


def test_order_service_does_not_raise_manager_http_errors():
    repo_root = Path(__file__).resolve().parents[2]
    source = (repo_root / "services" / "order_service.py").read_text()

    assert "manager_http_error" not in source
    assert "core.manager_error_codes" not in source
