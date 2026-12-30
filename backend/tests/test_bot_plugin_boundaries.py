"""Where the shared code ends and a Bot plugin begins (docs/design/2026-12-30-bots-as-plugins.md §3).

What is tested: the shared code imports no plugin (one module reads the list of their names); a
plugin imports only the shared modules listed here, and no other plugin; a manifest and the
packages' ``__init__`` import nothing, so a folder's rules are read whatever else is broken.
Method: the import statements are read (ast), nothing else: it is for honest mistakes, no parser
for tricks. What a module loads by name (``importlib``) is not looked at.
"""
from __future__ import annotations

import ast
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
PLUGINS = "bot_plugins"
#: the one module of the shared code that reads the list ``bot_plugins.PLUGINS``
READS_THE_LIST = "core/bots/plugins.py"

#: What a plugin may use of the shared code. A new line here is a decision: is this for every Bot?
SHARED = frozenset({
    "config",                       # where the workspace and the app's data are
    "core.artifact_thumbs",         # the environment of a browser without network
    "core.bots.dm",                 # a message to the person
    "core.bots.model_gate",         # waiting for a model that cannot be reached
    "core.bots.plugins",            # the contract
    "core.caller_identity",         # who asks: the person, their chat, someone else
    "core.cjk_index",               # words of a text without spaces
    "core.daemon_api",              # a command asks the running backend
    "core.data_safety",             # a file that cannot be read is set aside, never overwritten
    "core.executors",               # blocking work off the event loop
    "core.feature_map.runtime",     # the pinned Node and browser
    "core.inbox.prompts",           # strangers' text, fenced and cut
    "core.inbox.recent",            # the recent items of the feeds
    "core.process_group",           # a process that ends with the backend
    "core.unattended",              # a session nobody watches
    "jobs.bedrock",                 # one structured call to the model
    "utils.backend_bin",            # a file that ships with the app
})


def _imports(path: Path) -> list[tuple[int, str, list[str]]]:
    """``(line, module, names)`` of each import; a relative one with its whole name."""
    package = list(path.relative_to(BACKEND).with_suffix("").parts[:-1])
    out = []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            out += [(node.lineno, a.name, []) for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = package[:len(package) - node.level + 1] if node.level else []
            out.append((node.lineno, ".".join([*base, *filter(None, [node.module])]), [a.name for a in node.names]))
    return out


def _ours(module: str) -> bool:
    top = BACKEND / module.split(".")[0]
    return top.is_dir() or top.with_suffix(".py").is_file()


def shared_code_that_knows_a_plugin(path: Path) -> list[str]:
    rel, out = path.relative_to(BACKEND).as_posix(), []
    for line, module, names in _imports(path):
        if module.split(".")[0] == PLUGINS and not (rel == READS_THE_LIST and (module, names) == (PLUGINS, ["PLUGINS"])):
            out.append(f"{rel}:{line}: the shared code imports a Bot plugin ({module}); it is reached "
                       f"through core.bots.plugins")
    return out


def what_a_plugin_may_not_import(path: Path) -> list[str]:
    rel = path.relative_to(BACKEND)
    own, out = ".".join(rel.parts[:2]), []
    for line, module, names in _imports(path):
        if rel.name in ("manifest.py", "__init__.py"):
            if module != "__future__":
                out.append(f"{rel}:{line}: imports {module}; this file holds data only")
        elif module == own or module.startswith(f"{own}.") or not _ours(module) or module in SHARED:
            continue
        elif not names or not all(f"{module}.{n}" in SHARED or f"{module}.{n}" == own for n in names):
            out.append(f"{rel}:{line}: imports {module} ({', '.join(names)}), which a plugin may not use; the "
                       f"shared modules it may are SHARED in tests/test_bot_plugin_boundaries.py")
    return out


def _shared_files() -> list[Path]:
    skip = {PLUGINS, "tests", ".venv", "node_modules", "__pycache__", "build", "dist"}
    return [p for p in sorted(BACKEND.rglob("*.py")) if not skip & set(p.relative_to(BACKEND).parts)]


def test_the_shared_code_imports_no_plugin():
    files = _shared_files()
    assert BACKEND / "main.py" in files and BACKEND / READS_THE_LIST in files
    assert [hit for p in files for hit in shared_code_that_knows_a_plugin(p)] == []


def test_a_plugin_imports_only_what_is_listed():
    files = sorted((BACKEND / PLUGINS).rglob("*.py"))
    assert len(files) > 10
    assert [hit for p in files for hit in what_a_plugin_may_not_import(p)] == []


def test_nothing_is_listed_that_no_plugin_uses():
    used = {m for p in (BACKEND / PLUGINS).rglob("*.py") for _l, module, names in _imports(p)
            for m in (module, *(f"{module}.{n}" for n in names))}
    assert SHARED <= used


@pytest.mark.parametrize("where, code", [
    ("core/bots/roster.py", "from bot_plugins.publishing import service"),
    ("core/bots/roster.py", "from bot_plugins import publishing"),
    ("main.py", "def f():\n    import bot_plugins.publishing.store"),
    ("main.py", "from bot_plugins import PLUGINS"),
    (READS_THE_LIST, "from bot_plugins import PLUGINS, publishing"),
])
def test_a_shared_file_with_a_plugin_in_it_is_found(tmp_path, monkeypatch, where, code):
    assert shared_code_that_knows_a_plugin(_write(tmp_path, monkeypatch, where, code))


@pytest.mark.parametrize("where, code, fine", [
    ("bot_plugins/a/x.py", "import json\nfrom PIL import Image\nfrom core import executors\nfrom core.bots import dm", True),
    ("bot_plugins/a/x.py", "from bot_plugins.a import store\nfrom . import store\nfrom .store import S\nfrom bot_plugins import a", True),
    ("bot_plugins/a/x.py", "from core.inbox import store", False),
    ("bot_plugins/a/x.py", "from core.inbox.store import counts", False),
    ("bot_plugins/a/x.py", "from core import executors, session_unit", False),
    ("bot_plugins/a/x.py", "import core.session_unit", False),
    ("bot_plugins/a/x.py", "def f():\n    from database import db", False),
    ("bot_plugins/a/x.py", "from bot_plugins.b import store", False),
    ("bot_plugins/a/x.py", "from bot_plugins import b", False),
    ("bot_plugins/a/x.py", "from ..b import store", False),
    ("bot_plugins/a/x.py", "from .. import b", False),
    ("bot_plugins/a/manifest.py", "IDS = ('a',)", True),
    ("bot_plugins/a/manifest.py", "import json", False),
    ("bot_plugins/a/__init__.py", "from bot_plugins.a import service", False),
])
def test_what_a_plugin_may_import(tmp_path, monkeypatch, where, code, fine):
    assert bool(what_a_plugin_may_not_import(_write(tmp_path, monkeypatch, where, code))) is not fine


def _write(tmp_path: Path, monkeypatch, where: str, code: str) -> Path:
    path = tmp_path / where
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(code)
    for top in ("core", "database", "bot_plugins"):
        (tmp_path / top).mkdir(exist_ok=True)
    monkeypatch.setattr("tests.test_bot_plugin_boundaries.BACKEND", tmp_path)
    return path
