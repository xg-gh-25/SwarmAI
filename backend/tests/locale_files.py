"""The desktop UI's strings, read from the files the app reads.

A language is a folder of JSON files under desktop/src/i18n/locales/<lang>/, and a file's
path is its key path (``ui/ChatPage.json`` holds ``ui.ChatPage.*``), as
desktop/src/i18n/locales/index.ts puts them together for the app.
"""
from __future__ import annotations

import json
from pathlib import Path

LOCALES = Path(__file__).resolve().parents[2] / "desktop" / "src" / "i18n" / "locales"


def strings(lang: str) -> dict:
    """Every string of *lang* as one tree. Raises when the folder holds none."""
    root, tree = LOCALES / lang, {}
    for path in sorted(root.rglob("*.json")):
        *parents, name = path.relative_to(root).with_suffix("").parts
        node = tree
        for key in parents:
            node = node.setdefault(key, {})
        node[name] = json.loads(path.read_text(encoding="utf-8"))
    if not tree:
        raise FileNotFoundError(f"no locale files in {root}")
    return tree
