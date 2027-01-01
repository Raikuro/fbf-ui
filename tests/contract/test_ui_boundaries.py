"""Boundary contract tests for fbf-ui.

Enforces architectural rules:
1. fbf.ui must not import fbf.cli or legacy modules.
2. fbf.ui and its tests must not import fbf-core.
3. fbf.ui presentation layer must not access SQLite directly.
4. No machine-specific absolute paths in src/ or tests/.
5. fbf-core must not import fbf.ui.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

# Paths
UI_SRC = Path(__file__).parents[2] / "src" / "fbf" / "ui"
UI_TESTS = Path(__file__).parents[2] / "tests"
CORE_SRC = Path(__file__).parents[3] / "fbf-core" / "src" / "fbf" / "core"


def _get_python_files(path: Path) -> list[Path]:
    """Recursively collect all .py files under a path."""
    return list(path.glob("**/*.py"))


def test_ui_does_not_import_cli() -> None:
    """Verify fbf.ui never imports from fbf.cli."""
    for py_file in _get_python_files(UI_SRC):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("fbf.cli"), (
                        f"Forbidden CLI import '{alias.name}' in {py_file}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("fbf.cli"), (
                    f"Forbidden CLI import from '{node.module}' in {py_file}"
                )


def _core_imports(source: str) -> set[str]:
    names: set[str] = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0:
            names.update(f"{node.module}.{alias.name}" for alias in node.names)
    return {name for name in names if f"{name}.".startswith("fbf.core.")}


def test_core_is_not_imported() -> None:
    """Verify fbf.ui and its tests do not import Core: the service reads the studies."""
    assert _core_imports("from fbf import core") == {"fbf.core"}
    assert _core_imports("import fbf.core.study") == {"fbf.core.study"}
    files = _get_python_files(UI_SRC) + _get_python_files(UI_TESTS)
    offenders = {
        f"{path.name}: {name}"
        for path in files
        for name in _core_imports(path.read_text(encoding="utf-8"))
    }
    assert offenders == set()


def test_the_pages_load_nothing_from_another_server() -> None:
    """Verify the UI works without internet."""
    for page in (UI_SRC / "presentation").rglob("*.html"):
        addresses = re.findall(
            r"""<(?:script|link|img)\b[^>]*?\b(?:src|href)=["']([^"']*)""", page.read_text()
        )
        for address in addresses:
            assert address.startswith("/static/"), f"{page}: {address}"
            assert (UI_SRC / "presentation" / address[1:]).is_file(), f"{page}: {address}"
    for style in (UI_SRC / "presentation").rglob("*.css"):
        assert not re.search(r"@import|url\(", style.read_text()), style


def test_presentation_does_not_access_sqlite() -> None:
    """Verify presentation modules do not import sqlite3 directly."""
    presentation_path = UI_SRC / "presentation"
    for py_file in _get_python_files(presentation_path):
        content = py_file.read_text(encoding="utf-8")
        assert "sqlite3" not in content, f"Direct sqlite3 reference in presentation file {py_file}"


def test_api_does_not_access_sqlite() -> None:
    """Verify API modules do not import sqlite3 directly."""
    api_path = UI_SRC / "api"
    for py_file in _get_python_files(api_path):
        content = py_file.read_text(encoding="utf-8")
        assert "sqlite3" not in content, f"Direct sqlite3 reference in API file {py_file}"


def test_no_machine_specific_absolute_paths() -> None:
    """Verify no hardcoded machine-specific absolute paths exist in source or tests."""
    forbidden = ("/" + "tmp/", "/" + "home/", "/" + "Users/", "C:" + "\\")
    all_files = [
        f for f in _get_python_files(UI_SRC) + _get_python_files(UI_TESTS)
        if f.name != "test_ui_boundaries.py"
    ]

    for py_file in all_files:
        content = py_file.read_text(encoding="utf-8")
        for prefix in forbidden:
            assert prefix not in content, (
                f"Machine-specific absolute path '{prefix}' found in {py_file}"
            )


def test_core_does_not_import_ui() -> None:
    """Verify fbf-core never imports from fbf.ui."""
    if not CORE_SRC.exists():
        return
    for py_file in _get_python_files(CORE_SRC):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    assert not alias.name.startswith("fbf.ui"), (
                        f"Forbidden Core->UI import '{alias.name}' in {py_file}"
                    )
            elif isinstance(node, ast.ImportFrom) and node.module:
                assert not node.module.startswith("fbf.ui"), (
                    f"Forbidden Core->UI import from '{node.module}' in {py_file}"
                )


def test_ui_does_not_use_removed_backends() -> None:
    """Verify the UI never opens a database or uses threads."""
    forbidden = (
        "sqlite3",
        "concurrent.futures",
        "threading",
    )
    for py_file in _get_python_files(UI_SRC):
        tree = ast.parse(py_file.read_text(encoding="utf-8"), filename=str(py_file))
        for node in ast.walk(tree):
            modules: list[str] = []
            if isinstance(node, ast.Import):
                modules = [alias.name for alias in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                modules = [node.module]
            for module_name in modules:
                for prefix in forbidden:
                    assert not f"{module_name}.".startswith(f"{prefix}."), (
                        f"Forbidden import '{module_name}' in {py_file}"
                    )
