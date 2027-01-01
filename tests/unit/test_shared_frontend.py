"""Unit tests for the shared page helpers and formatting calls."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from fbf.ui import __file__ as ui_file

PRESENTATION = Path(ui_file).parent / "presentation"
SHARED_HELPERS = (
    "show",
    "readErrorMessage",
    "fetchJson",
    "formatDateTime",
    "formatMoney",
    "formatMoneyShort",
    "formatDrawdown",
    "hasChart",
    "destroyChart",
    "makeCell",
    "parseDecimal",
    "normalizeInteger",
    "isPlainDecimal",
    "isPlainWholeNumber",
    "numericText",
    "shiftDecimalExact",
    "formatDecimal",
    "percentToFraction",
    "formatPercentFixed",
    "formatRoundedScaled",
    "formatPercentRounded",
    "formatPercentNumberRounded",
    "trimPercentBody",
    "trimRateBody",
    "formatPercentUpTo",
    "formatRatePercent",
    "formatRatePercentNumber",
    "formatPercentLimit",
)


def _sources() -> dict[str, str]:
    files = list((PRESENTATION / "static" / "js").glob("*.js"))
    files += list((PRESENTATION / "templates").rglob("*.html"))
    return {str(path.relative_to(PRESENTATION)): path.read_text() for path in files}


def _definitions(sources: dict[str, str], name: str) -> list[str]:
    pattern = re.compile(rf"\bfunction\s+{re.escape(name)}\s*\(")
    return [path for path, text in sources.items() if pattern.search(text)]


def test_shared_helpers_exist_once() -> None:
    sources = _sources()
    shared = sources["static/js/shared.js"]
    assert "function fetchJson(" in shared
    for name in SHARED_HELPERS:
        assert _definitions(sources, name) == ["static/js/shared.js"], name


def test_every_page_loads_shared_helpers_before_page_scripts(
    client: TestClient,
) -> None:
    for path in (
        "/",
        "/runs",
        "/runs/11111111-1111-4111-8111-111111111111",
        "/results/11111111-1111-4111-8111-111111111111",
        "/compare",
        "/optimize",
        "/study/edit",
    ):
        response = client.get(path)
        assert response.status_code == 200, path
        html = response.text
        shared = html.index('<script src="/static/js/shared.js"></script>')
        supervisor = html.index('<script src="/static/js/supervisor.js"></script>')
        assert shared < supervisor, path
