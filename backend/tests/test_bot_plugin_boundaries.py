"""Where the shared code ends and a Bot plugin begins (docs/design/2026-12-30-bots-as-plugins.md §3).

What is tested: the shared code imports no plugin (one module reads the list of their names) and compares
with no name a plugin declares; a
plugin imports only the shared modules listed here, and no other plugin; a manifest and the
packages' ``__init__`` import nothing, so a folder's rules are read whatever else is broken.
Method: the import statements and the comparisons are read (ast), nothing else: it is for honest mistakes, no parser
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
    "channels.egress_redactor",     # no secret in a text that leaves
    "config",                       # where the workspace and the app's data are
    "core.artifact_thumbs",         # the environment of a browser without network
    "core.bots.actions",            # what a Bot may do
    "core.bots.cards",              # what waits for the person, counted
    "core.bots.contract",           # the contract
    "core.bots.definition",         # a Bot's bot.yaml
    "core.bots.dm",                 # a message to the person
    "core.bots.drafts",             # a Bot the person has not enabled
    "core.bots.executor",           # the ledger's one writer
    "core.bots.inputs",             # what an input gives a Bot
    "core.bots.ledger",             # what a Bot did
    "core.bots.loops",              # what a Bot promised or waits for
    "core.bots.model_gate",         # waiting for a model that cannot be reached
    "core.bots.plugins",            # a Bot that did not start, as a route says it
    "core.bots.record_hashes",      # a choice's file, as the person's route wrote it (manifest.Choice.stops)
    "core.bots.research",           # a session that only reads, and what the Brains say
    "core.bots.runner",             # how a Bot stands now
    "core.bots.store",              # a Bot's protected records
    "core.bots.templates",          # a Bot made from a shipped template
    "core.bots.triggers",           # a hint that a Bot has work
    "core.caller_identity",         # who asks: the person, their chat, someone else
    "core.caller_policy",           # what a job may not do
    "core.cjk_index",               # words of a text without spaces
    "core.code_host_profiles",      # a command a toolkit declares
    "core.daemon_api",              # a command asks the running backend
    "core.data_safety",             # a file that cannot be read is set aside, never overwritten
    "core.executors",               # blocking work off the event loop
    "core.feature_map.runtime",     # the pinned Node and browser
    "core.http_client",             # the one client for addresses from outside
    "core.internal_toolkit",        # where a company's toolkit is
    "core.mcp_config_loader",       # which MCP servers are set up
    "core.mcp_stdio_client",        # one call of an MCP server
    "core.memory_index",            # how well texts match words
    "core.messages.agenda",         # when something falls due, and what is one thing to do
    "core.messages.answered",       # an item the person answered outside the app
    "core.messages.drafting",       # one draft of a reply
    "core.messages.feedback",       # what the person did with an item
    "core.messages.gh",             # one call of the GitHub CLI
    "core.messages.groups",         # the mark of a group's entry
    "core.messages.heat",           # how hot a feed item is
    "core.messages.models",         # a message, a thread, a source
    "core.messages.owners",         # whose a message is
    "core.messages.profile",        # the person's profile, for a model
    "core.messages.prompts",        # strangers' text, fenced and cut
    "core.messages.recent",         # the recent items of the feeds
    "core.messages.runner",         # collecting messages
    "core.messages.send",           # the one way a message goes out
    "core.messages.sources.base",   # what a message source is
    "core.messages.sources.common",  # the time and the tools of a source
    "core.messages.sources.mail",   # the server a mail source is reached through
    "core.messages.standing",       # how a Bot stands that only reads
    "core.messages.store",          # the messages kept
    "core.messages.to_person",      # what a Slack user id looks like
    "core.process_group",           # a process that ends with the backend
    "core.project_agent",           # the name of the General Brain
    "core.project_agent_ddd",       # what a Brain says may be shared
    "core.project_agent_session",   # where a Brain's folder is
    "core.resource_monitor",        # whether one more session fits this machine
    "core.session_registry",        # the sessions that run now
    "core.skill_manager",           # where the skills are
    "core.ui_language",             # a text in the person's language
    "core.unattended",              # a session nobody watches
    "database",                     # the rows of the messages, and what a plugin keeps with them
    "jobs.bedrock",                 # one structured call to the model
    "jobs.config_io",               # config.yaml, written by one path
    "jobs.models",                  # what config.yaml holds
    "jobs.paths",                   # where it is
    "routers.bots",                 # which Bots there are and who may change one
    "schemas.inbox",                # the shapes of a message
    "utils.backend_bin",            # a file that ships with the app
})

#: The files of a plugin that still stand in the shared folders: they move into it, and their line
#: goes then. Such a file may use its plugin, and only its plugin may use it but for what is
#: named with it.
STILL_OUTSIDE: dict[str, set[str]] = {}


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


def _module(path: Path) -> str:
    return ".".join(path.relative_to(BACKEND).with_suffix("").parts).removesuffix(".__init__")


def _named(module: str, names: list[str]) -> set[str]:
    return {module, *(f"{module}.{n}" for n in names)}


def shared_code_that_knows_a_plugin(path: Path) -> list[str]:
    rel, out = path.relative_to(BACKEND).as_posix(), []
    own = next((name for name, files in STILL_OUTSIDE.items() if _module(path) in files), "")
    theirs = set().union(*(files for name, files in STILL_OUTSIDE.items() if name != own))
    for line, module, names in _imports(path):
        if own and all(n.startswith(f"{PLUGINS}.{own}") for n in _named(module, names)):
            continue
        for used in sorted(_named(module, names) & theirs):
            out.append(f"{rel}:{line}: the shared code imports {used}, which is a Bot plugin's")
        if module.split(".")[0] == PLUGINS and not (rel == READS_THE_LIST and (module, names) == (PLUGINS, ["PLUGINS"])):
            out.append(f"{rel}:{line}: the shared code imports a Bot plugin ({module}); it is reached "
                       f"through core.bots.plugins")
    return out


def what_a_plugin_may_not_import(path: Path) -> list[str]:
    rel = path.relative_to(BACKEND)
    own, out = ".".join(rel.parts[:2]), []
    outside = STILL_OUTSIDE.get(rel.parts[1], set())
    for line, module, names in _imports(path):
        if rel.name == "manifest.py" or rel.name == "__init__.py" and len(rel.parts) <= 3:
            if module != "__future__":
                out.append(f"{rel}:{line}: imports {module}; this file holds data only")
        elif module == own or module.startswith(f"{own}.") or not _ours(module) or module in SHARED | outside:
            continue
        elif not names or not all(f"{module}.{n}" in SHARED | outside or f"{module}.{n}" == own for n in names):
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
    ("core/messages/runner.py", "def f():\n    from bot_plugins.inbox.auto_reply import engine"),
    ("core/bots/runner.py", "from bot_plugins.review import review"),
])
def test_a_shared_file_with_a_plugin_in_it_is_found(tmp_path, monkeypatch, where, code):
    assert shared_code_that_knows_a_plugin(_write(tmp_path, monkeypatch, where, code))


@pytest.mark.parametrize("where, code, fine", [
    ("bot_plugins/a/x.py", "import json\nfrom PIL import Image\nfrom core import executors\nfrom core.bots import dm", True),
    ("bot_plugins/a/x.py", "from bot_plugins.a import store\nfrom . import store\nfrom .store import S\nfrom bot_plugins import a", True),
    ("bot_plugins/a/x.py", "from core.messages import store", True),
    ("bot_plugins/a/x.py", "from core.messages import connect", False),
    ("bot_plugins/a/x.py", "from core.messages.submit import submit", False),
    ("bot_plugins/a/x.py", "from core import executors, session_unit", False),
    ("bot_plugins/a/x.py", "import core.session_unit", False),
    ("bot_plugins/a/x.py", "def f():\n    from core.bots import definition_io", False),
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


# ── the shared code asks no Bot who it is ──

#: the shared code of the Bots and the messages; the names a plugin declares are ordinary words elsewhere
ASKS = ("core/bots", "core/messages", "routers/bots.py", "routers/inbox.py", "schemas/inbox.py", "core/human_settings.py",
        "core/person_rows.py")
#: a comparison with a word that only looks like a plugin's name
OTHER_WORDS = {("core/messages/sources/mail.py", "auto_reply")}      # a value of the mail header Precedence


def _declared() -> set[str]:
    from core.bots import plugins
    out: set[str] = set()
    for m in plugins._manifests().values():
        out |= {m.plugin, *m.bots, *m.inputs, *m.sources, *m.actions, *m.choices, *m.sends, *m.records}
        out |= {word for i in m.inputs.values() for word in (i.work, *i.keys) if word}
    return out


def branches_on_a_bot(path: Path, names: set[str]) -> list[str]:
    """Comparisons of the file with a name a plugin declares."""
    rel, out = path.relative_to(BACKEND).as_posix(), []
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if not isinstance(node, ast.Compare):
            continue
        for side in (node.left, *node.comparators):
            for c in (side, *getattr(side, "elts", ())):
                if isinstance(c, ast.Constant) and isinstance(c.value, str) and c.value in names \
                        and (rel, c.value) not in OTHER_WORDS:
                    out.append(f"{rel}:{node.lineno}: {ast.unparse(node)}: what is special to {c.value!r} is said by its "
                               f"plugin (bot_plugins/)")
    return out


def test_the_shared_code_does_not_ask_which_bot_it_is():
    names, theirs = _declared(), set().union(*STILL_OUTSIDE.values())
    assert {"inbox", "code_review", "github", "signals", "publish", "publish_review"} <= names
    files = [p for top in ASKS for p in ([BACKEND / top] if top.endswith(".py") else sorted((BACKEND / top).rglob("*.py")))
             if _module(p) not in theirs]
    assert len(files) > 40
    assert [hit for p in files for hit in branches_on_a_bot(p, names)] == []


@pytest.mark.parametrize("code, found", [
    ("if bot_id == 'inbox':\n    pass", True), ("x = kind in ('a', 'github')", True), ("x = 'inbox'", False),
    ("x = kind == 'slack'", False)])
def test_a_branch_on_a_bot_is_found(tmp_path, monkeypatch, code, found):
    path = _write(tmp_path, monkeypatch, "core/bots/x.py", code)
    assert bool(branches_on_a_bot(path, {"inbox", "github"})) is found


def _write(tmp_path: Path, monkeypatch, where: str, code: str) -> Path:
    path = tmp_path / where
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(code)
    for top in ("core", "database", "bot_plugins"):
        (tmp_path / top).mkdir(exist_ok=True)
    monkeypatch.setattr("tests.test_bot_plugin_boundaries.BACKEND", tmp_path)
    return path
