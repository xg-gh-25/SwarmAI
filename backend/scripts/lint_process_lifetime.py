#!/usr/bin/env python3
"""Lint: every child process the backend starts either dies with its owner or says why it need not.

A child that runs a command whose length is not bounded by itself, or that can start children of
its own (a test runner, a build tool, the claude CLI, an MCP server, a git hook, ``shell=True``,
any agent- or user-supplied command), starts in a process group of its own through
``core.process_group`` and is ended as a group on every exit path. A kill aimed at the command's
own pid reaches none of its children: a timed-out test left a shell loop spinning for seven hours,
and an alarm inside the command was cancelled by code that sets its own SIGALRM.

So every spawn in backend non-test code is one of:

- through ``core.process_group``: its helpers (``run``, ``spawn``, ``exec_async``, ...) are not
  spawn calls this lint sees, and a raw call that passes ``**NEW_GROUP`` (the group keyword from
  ``core.process_group``) counts as going through it;
- annotated on the call's first line with ``# lifetime: <why it is bounded>`` — a short one-shot
  that starts no children (``git rev-parse``, ``sw_vers``), or a process meant to outlive the
  daemon (an updater, a launchd/systemd handoff), saying which.

A spawn is a call of ``subprocess.Popen/run/call/check_output/check_call/getoutput/
getstatusoutput``, ``asyncio.create_subprocess_exec/_shell`` (also via ``asyncio.subprocess``),
an event loop's ``subprocess_exec/_shell`` (any object's method of that name),
``os.system/popen/spawn*/posix_spawn*``, ``pty.spawn``, or one of those functions passed as a value
(``asyncio.to_thread(subprocess.run, ...)``, ``functools.partial(subprocess.Popen, ...)``, a class
deriving from ``Popen``), however the module or name was imported (``import os.path`` binds
``os``; ``from subprocess import *`` binds every function). ``Popen`` read as a type (in an
annotation, or as the class ``isinstance`` / ``issubclass`` test against) is not a spawn. Text in
a string or a comment is not code and is ignored. ``**NEW_GROUP`` counts only when the name comes
from ``core.process_group``.

Known limits: a spawn function stored in a variable and called later is caught where it is read
(the reference), not where it is called; a spawn in a third-party library (the Claude Agent SDK's
own CLI spawn) is outside the tree.

Scope: every tracked and untracked-unignored ``.py`` under ``backend/`` except tests
(``backend/tests/``, any ``tests/`` folder, ``test_*.py``, ``*_test.py``, ``conftest.py``). A run
that reads zero files fails: a clean result over a tree the lint never opened is not clean.

Run (CI runs it from ``backend/``):
    python scripts/lint_process_lifetime.py            # findings, exit 1 when any
    python scripts/lint_process_lifetime.py --list     # every spawn site with its status

Exit code 0 = clean, 1 = a finding or nothing scanned.
"""
from __future__ import annotations

import ast
import io
import os
import subprocess
import sys
import tokenize
import warnings
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[2]
SCOPE = "backend"
MARK = "# lifetime:"
GROUP_KEYWORD = "NEW_GROUP"

SPAWN_FUNCS: "dict[str, frozenset[str]]" = {
    "subprocess": frozenset({"Popen", "run", "call", "check_output", "check_call",
                             "getoutput", "getstatusoutput"}),
    "asyncio": frozenset({"create_subprocess_exec", "create_subprocess_shell"}),
    "asyncio.subprocess": frozenset({"create_subprocess_exec", "create_subprocess_shell"}),
    "os": frozenset({"system", "popen", "spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv",
                     "spawnve", "spawnvp", "spawnvpe", "posix_spawn", "posix_spawnp"}),
    "pty": frozenset({"spawn"}),
}


def _is_test_path(rel: str) -> bool:
    parts = rel.split("/")
    name = parts[-1]
    return ("tests" in parts[:-1] or name.startswith("test_") or name.endswith("_test.py")
            or name == "conftest.py")


def _comments(src: str) -> "dict[int, str]":
    """Line number -> the comment text on that line (tokenize, so a ``#`` in a string is not one)."""
    out: "dict[int, str]" = {}
    try:
        for tok in tokenize.generate_tokens(io.StringIO(src).readline):
            if tok.type == tokenize.COMMENT:
                out[tok.start[0]] = tok.string
    except (tokenize.TokenError, IndentationError, SyntaxError):
        pass
    return out


def _has_mark(comment: str) -> bool:
    i = comment.find(MARK)
    return i >= 0 and len(comment[i + len(MARK):].strip()) >= 3


#: method names that start a process on any object (an asyncio event loop's)
LOOP_SPAWNS = frozenset({"subprocess_exec", "subprocess_shell"})

#: the module that owns ``NEW_GROUP``
GROUP_MODULE = "core.process_group"


def _typed_nodes(tree: ast.AST) -> "set[int]":
    """Ids of the nodes that are read as a type: annotations, and the class argument of
    ``isinstance`` / ``issubclass``."""
    roots: "list[ast.AST]" = []
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            a = node.args
            for arg in [*a.posonlyargs, *a.args, *a.kwonlyargs, a.vararg, a.kwarg]:
                if arg is not None and arg.annotation is not None:
                    roots.append(arg.annotation)
            if node.returns is not None:
                roots.append(node.returns)
        elif isinstance(node, ast.AnnAssign):
            roots.append(node.annotation)
        elif (isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
              and node.func.id in ("isinstance", "issubclass") and len(node.args) == 2):
            roots.append(node.args[1])
    return {id(n) for r in roots for n in ast.walk(r)}


class _Visitor(ast.NodeVisitor):
    def __init__(self, typed: "set[int] | None" = None, own_group: bool = False,
                 package: str = "") -> None:
        self.package = package                   # the file's package ("core"), for relative imports
        self.modules: "dict[str, str]" = {}      # local name -> module ("sp" -> "subprocess")
        self.names: "dict[str, str]" = {}        # local name -> "module.func"
        self.sites: "list[tuple[int, str, bool]]" = []   # (line, "module.func", via group)
        self._called: "set[int]" = set()
        self._typed = typed or set()
        # where NEW_GROUP may come from: names bound to it, and names bound to its module
        self.group_names: "set[str]" = {GROUP_KEYWORD} if own_group else set()
        self.group_modules: "set[str]" = set()

    # imports -----------------------------------------------------------------------------
    def visit_Import(self, node: ast.Import) -> None:
        for a in node.names:
            top = a.name.split(".")[0]
            if a.asname:
                if a.name in SPAWN_FUNCS:
                    self.modules[a.asname] = a.name
                if a.name == GROUP_MODULE:
                    self.group_modules.add(a.asname)
            else:
                if top in SPAWN_FUNCS:             # import os.path binds os
                    self.modules[top] = top
                if a.name == GROUP_MODULE:
                    self.group_modules.add(GROUP_MODULE)   # core.process_group.NEW_GROUP

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        mod = node.module or ""
        if node.level:                            # from . import process_group (in core/)
            base = self.package.split(".") if self.package else []
            base = base[:len(base) - (node.level - 1)] if node.level > 1 else base
            mod = ".".join(p for p in [*base, node.module or ""] if p)
        for a in node.names:
            local = a.asname or a.name
            if a.name == "*" and mod in SPAWN_FUNCS:
                for f in SPAWN_FUNCS[mod]:
                    self.names[f] = f"{mod}.{f}"
            elif mod in SPAWN_FUNCS and a.name in SPAWN_FUNCS[mod]:
                self.names[local] = f"{mod}.{a.name}"
            elif f"{mod}.{a.name}" in SPAWN_FUNCS:          # from asyncio import subprocess
                self.modules[local] = f"{mod}.{a.name}"
            if mod == GROUP_MODULE and a.name == GROUP_KEYWORD:
                self.group_names.add(local)
            elif f"{mod}.{a.name}" == GROUP_MODULE:        # from core import process_group
                self.group_modules.add(local)

    def _dotted(self, node: ast.AST) -> "str | None":
        if isinstance(node, ast.Name):
            return node.id
        if isinstance(node, ast.Attribute):
            base = self._dotted(node.value)
            return f"{base}.{node.attr}" if base else None
        return None

    def _is_group(self, node: ast.AST) -> bool:
        """Whether *node* is ``core.process_group.NEW_GROUP`` (by any name it was imported as)."""
        if isinstance(node, ast.Name):
            return node.id in self.group_names
        if isinstance(node, ast.Attribute) and node.attr == GROUP_KEYWORD:
            return self._dotted(node.value) in self.group_modules
        return False

    # resolution --------------------------------------------------------------------------
    def _module_of(self, node: ast.AST) -> "str | None":
        if isinstance(node, ast.Name):
            return self.modules.get(node.id)
        if isinstance(node, ast.Attribute):
            base = self._module_of(node.value)
            if base and f"{base}.{node.attr}" in SPAWN_FUNCS:
                return f"{base}.{node.attr}"
        return None

    def _spawn_name(self, node: ast.AST) -> "str | None":
        if isinstance(node, ast.Name):
            return self.names.get(node.id)
        if isinstance(node, ast.Attribute):
            mod = self._module_of(node.value)
            if mod and node.attr in SPAWN_FUNCS[mod]:
                return f"{mod}.{node.attr}"
        return None

    # sites -------------------------------------------------------------------------------
    def _loop_spawn(self, node: ast.AST) -> "str | None":
        if isinstance(node, ast.Attribute) and node.attr in LOOP_SPAWNS:
            return f"loop.{node.attr}"
        return None

    def visit_Call(self, node: ast.Call) -> None:
        name = self._spawn_name(node.func) or self._loop_spawn(node.func)
        if name:
            self._called.add(id(node.func))
            grouped = any(kw.arg is None and self._is_group(kw.value) for kw in node.keywords)
            self.sites.append((node.lineno, name, grouped))
        self.generic_visit(node)

    def _reference(self, node: ast.AST) -> None:
        if id(node) in self._called or not isinstance(getattr(node, "ctx", None), ast.Load):
            return
        name = self._spawn_name(node) or self._loop_spawn(node)
        # ``Popen`` read as a type (an annotation, isinstance's class) is not a spawn
        if name and not (name.endswith(".Popen") and id(node) in self._typed):
            self.sites.append((node.lineno, name, False))

    def visit_Attribute(self, node: ast.Attribute) -> None:
        self._reference(node)
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        self._reference(node)


def _package(rel: str) -> str:
    """The import package of a file under ``backend/`` (``backend/core/x.py`` -> ``core``)."""
    parts = rel.replace(os.sep, "/").split("/")
    if parts and parts[0] == SCOPE:
        parts = parts[1:]
    return ".".join(parts[:-1])


def _imports_first(tree: ast.AST, rel: str = "") -> "_Visitor":
    """Collect every import before resolving any call, so a function-local import counts too."""
    v = _Visitor(_typed_nodes(tree),
                 own_group=rel.endswith(GROUP_MODULE.replace(".", "/") + ".py"),
                 package=_package(rel))
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            v.visit_Import(node)
        elif isinstance(node, ast.ImportFrom):
            v.visit_ImportFrom(node)
    return v


def sites(src: str, rel: str) -> "list[tuple[str, int, str, str]]":
    """Every spawn site of one file: ``(rel, line, func, status)`` where status is ``group``,
    ``annotated`` or ``missing``; an unparsable file is one ``missing`` site at line 1."""
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")
            tree = ast.parse(src, filename=rel)
    except SyntaxError as exc:
        return [(rel, exc.lineno or 1, "<does not parse>", "missing")]
    v = _imports_first(tree, rel)
    v.visit(tree)
    comments = _comments(src)
    out = []
    for line, func, grouped in sorted(set(v.sites)):
        status = ("group" if grouped
                  else "annotated" if _has_mark(comments.get(line, "")) else "missing")
        out.append((rel, line, func, status))
    return out


def lint_source(src: str, rel: str) -> "list[str]":
    """Findings ``path:line: message`` for one file's source."""
    found = []
    for rel_, line, func, status in sites(src, rel):
        if status != "missing":
            continue
        if func == "<does not parse>":
            found.append(f"{rel_}:{line}: does not parse")
        else:
            found.append(f"{rel_}:{line}: {func} starts a process outside core.process_group "
                         f"with no '{MARK} <why it is bounded>' note on this line")
    return found


def _files(root: Path) -> "list[str]":
    try:
        out = subprocess.run(  # lifetime: git ls-files, a short one-shot that starts no children
            ["git", "ls-files", "--cached", "--others", "--exclude-standard", "--", SCOPE],
            cwd=root, capture_output=True, text=True, timeout=60, check=True).stdout
        rels = sorted(set(out.splitlines()))
    except (OSError, subprocess.SubprocessError):
        rels = []
        for dirpath, dirnames, filenames in os.walk(root / SCOPE):
            dirnames[:] = [d for d in dirnames
                           if d not in {".venv", "node_modules", "__pycache__", ".git"}]
            for f in filenames:
                rels.append(str((Path(dirpath) / f).relative_to(root)).replace(os.sep, "/"))
    return [r for r in rels if r.endswith(".py") and not _is_test_path(r)
            and (root / r).is_file()]


def scan(root: Path = _REPO_ROOT) -> "tuple[int, list[tuple[str, int, str, str]]]":
    files = _files(root)
    all_sites = []
    for rel in files:
        try:
            src = (root / rel).read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            all_sites.append((rel, 1, "<does not parse>", "missing"))
            continue
        all_sites.extend(sites(src, rel))
    return len(files), all_sites


def main(argv: "list[str]") -> int:
    n, all_sites = scan()
    if n == 0:
        print("lint_process_lifetime: no files scanned under backend/ — refusing to call that clean")
        return 1
    if "--list" in argv:
        for rel, line, func, status in all_sites:
            print(f"{status}\t{rel}:{line}\t{func}")
        return 0
    bad = [s for s in all_sites if s[3] == "missing"]
    for rel, line, func, _ in bad:
        if func == "<does not parse>":
            print(f"{rel}:{line}: does not parse")
        else:
            print(f"{rel}:{line}: {func} starts a process outside core.process_group with no "
                  f"'{MARK} <why it is bounded>' note on this line")
    if bad:
        print(f"\n{len(bad)} spawn site(s) without a lifetime. Start the command through "
              "core.process_group (run / spawn / exec_async, or **NEW_GROUP and kill_group on "
              f"every exit path), or add '{MARK} <why>' on the call line when it is a short "
              "one-shot that starts no children or is meant to outlive the daemon.")
        return 1
    print(f"lint_process_lifetime: {len(all_sites)} spawn site(s) in {n} file(s), all accounted for")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
