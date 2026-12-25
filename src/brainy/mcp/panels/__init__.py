"""The interactive panels an assistant can show in the conversation (MCP Apps).

A panel is one HTML page with no external resources. `load_panel` puts the client library
into the page, where the page's own script finds it as `PanelClient`.
"""

import re
from importlib.resources import files

CLIENT_LIBRARY = "ext-apps-2.2.0.js"
CLIENT_PLACEHOLDER = "<!-- panel client -->"

_EXPORTS = re.compile(r"export\{([^{}]*)\};?\s*$")


def load_panel(name: str) -> str:
    page = (files(__name__) / f"{name}.html").read_text(encoding="utf-8")
    if page.count(CLIENT_PLACEHOLDER) != 1:
        raise ValueError(f"panel {name!r} must contain {CLIENT_PLACEHOLDER!r} exactly once")
    library = (files(__name__) / "vendor" / CLIENT_LIBRARY).read_text(encoding="utf-8")
    script = f'<script type="module">{_as_global(library)}</script>'
    return page.replace(CLIENT_PLACEHOLDER, script)


def _as_global(library: str) -> str:
    """The library exports its names as a module, which an inline script cannot import: publish
    them as `globalThis.PanelClient` instead."""
    match = _EXPORTS.search(library)
    if match is None:
        raise ValueError(f"{CLIENT_LIBRARY} does not end with its exports")
    names: list[str] = []
    for item in match.group(1).split(","):
        local, _, exported = item.strip().partition(" as ")
        names.append(f"{exported or local}:{local}")
    return f"{library[: match.start()]}globalThis.PanelClient={{{','.join(names)}}};"
