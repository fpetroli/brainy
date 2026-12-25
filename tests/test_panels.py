import re

import pytest

from brainy.mcp import panels


def test_a_panel_is_one_page_that_loads_nothing_from_elsewhere() -> None:
    page = panels.load_panel("connection_status")

    assert panels.CLIENT_PLACEHOLDER not in page
    assert "globalThis.PanelClient={" in page
    assert ",App:" in page or "{App:" in page
    assert re.findall(r"""(?:src|href)\s*=\s*["'][^"']+["']""", _without_library(page)) == []


def test_a_library_without_its_exports_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(panels, "CLIENT_LIBRARY", "README.md")

    with pytest.raises(ValueError, match="exports"):
        panels.load_panel("connection_status")


def _without_library(page: str) -> str:
    return re.sub(r'<script type="module">var .*?</script>', "", page, flags=re.DOTALL)
