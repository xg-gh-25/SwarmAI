"""This repository declares every path outside desktop/ that desktop's checks read.

A Hive task runs a work-order check declared in ``desktop`` only when the change touches
``desktop/`` or a path ``.swarmai/pipeline.toml`` ``[checks.reads]`` declares for it
(scripts/task_checks ``_not_affected``). A desktop contract test that reads a backend file
nobody declared would be reported "not affected" when only that file changes. This test
is the repository's own guard (SOUL P7: the product reads only the declaration; how a
repository keeps it complete is the repository's):

- every path a desktop source or test file resolves outside ``desktop/`` is covered by a
  declared entry (the entry itself, or a directory above it);
- every declared entry exists, so a stale entry does not make the check run on every change;
- the scan itself finds the forms these files use (a negative fixture for each).

The scan resolves, statically, the path forms JavaScript/TypeScript files here use to name
a file: a string literal starting with ``../`` (an import, or a path relative to the file),
and ``join`` / ``resolve`` calls whose parts are string literals, ``__dirname``,
``dirname(fileURLToPath(import.meta.url))``, ``process.cwd()`` (vitest's root: desktop/)
or a constant built from those earlier in the same file. A path built any other way is not
seen: write a new cross-directory read in one of these forms.
"""
from __future__ import annotations

import posixpath
import re
from pathlib import Path

from core import repo_pipeline_config as rpc

ROOT = Path(__file__).resolve().parents[2]
CHECK_DIR = "desktop"
EXTS = {".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs", ".mts", ".cts"}
#: never source: installed packages, build output, generated files
SKIP_DIRS = {"node_modules", "dist", "build", "coverage", "target", "gen", ".vite"}

#: what the bases are rewritten to before parsing: plain identifiers
_FILE_DIR, _CWD = "__SCAN_FILE_DIR__", "__SCAN_CWD__"
_BASES = [
    (re.compile(r"(?:path\.)?dirname\(\s*fileURLToPath\(\s*import\.meta\.url\s*\)\s*\)"), _FILE_DIR),
    (re.compile(r"\b__dirname\b"), _FILE_DIR),
    (re.compile(r"\bprocess\.cwd\(\s*\)"), _CWD),
]
_LIT = re.compile(r"""'((?:[^'\\\n]|\\.)*)'|"((?:[^"\\\n]|\\.)*)"|`((?:[^`\\$]|\\.|\$(?!\{))*)`""")
_QUOTED = re.compile(r"'(?:[^'\\\n]|\\.)*'" + r'|"(?:[^"\\\n]|\\.)*"')
_CALL = re.compile(r"\b(?:path\.)?(join|resolve)\(")
_CONST = re.compile(r"\b(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=\s*")


class _At(str):
    """A repo-relative location (a base, or a path resolved from one), as opposed to a
    relative part."""


def _lit(m: re.Match) -> str:
    return next(g for g in m.groups() if g is not None)


#: after these a ``/`` starts a regular expression literal, not a division
#: (``<`` is left out: in a .tsx file ``</`` closes a JSX tag)
_REGEX_AFTER = set("(,=:[!&|?{};+-*%>~^")
_REGEX_WORDS = {"return", "typeof", "case", "do", "else", "in", "of", "new", "delete", "void",
                "throw", "yield", "await", "instanceof"}


#: ``//`` right after one of these is a URL (in JSX text), not a comment
_URL_SCHEME = re.compile(r"(?<![\w$])(?:https?|wss?|ftp|file):$")


def _regex_here(out: list[str]) -> bool:
    tail = "".join(out[-40:]).rstrip()
    if tail.endswith(("++", "--")):
        return False                                # ``a++ / 2``: a division
    if not tail or tail[-1] in _REGEX_AFTER:
        return True
    word = re.search(r"[\w$]+$", tail)
    return bool(word) and word.group(0) in _REGEX_WORDS


def _mask(text: str) -> str:
    """*text* as the scan reads it: comments and regular expression literals blanked, a
    template with ``${...}`` reduced to its expressions (its text names no fixed path),
    plain string literals and templates without one kept."""
    return _lex(text, 0, False)[0]


def _lex(text: str, i: int, in_expr: bool) -> tuple[str, int]:
    out: list[str] = []
    depth, n = 0, len(text)
    while i < n:
        c = text[i]
        if in_expr and c == "{":
            depth += 1
        elif in_expr and c == "}":
            if depth == 0:
                return "".join(out), i              # the ``}`` closing ``${``
            depth -= 1
        if c in "'\"":
            m = _QUOTED.match(text, i)
            out.append(m.group(0) if m else c)
            i = m.end() if m else i + 1
        elif c == "`":
            j, buf, exprs = i + 1, [], []
            while j < n and text[j] != "`":
                if text[j] == "\\":
                    buf.append(text[j:j + 2])
                    j += 2
                elif text.startswith("${", j):
                    inner, j = _lex(text, j + 2, True)
                    exprs.append(inner)
                    j += 1
                else:
                    buf.append(text[j])
                    j += 1
            out.append(" " + " ; ".join(exprs) + " " if exprs else "`" + "".join(buf) + "`")
            i = j + 1
        elif text.startswith("//", i) and not _URL_SCHEME.search(text, max(0, i - 7), i):
            j = text.find("\n", i)
            i = n if j < 0 else j
        elif text.startswith("/*", i):
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
        elif c == "/" and _regex_here(out):
            j, in_class = i + 1, False
            while j < n and text[j] != "\n":
                if text[j] == "\\":
                    j += 2
                    continue
                if text[j] == "[":
                    in_class = True
                elif text[j] == "]":
                    in_class = False
                elif text[j] == "/" and not in_class:
                    j += 1
                    break
                j += 1
            while j < n and text[j].isalpha():
                j += 1
            out.append(" ")
            i = j
        else:
            out.append(c)
            i += 1
    return "".join(out), i


def _args(text: str, start: int) -> tuple[list[str], int]:
    """The top-level comma-separated arguments of the call whose ``(`` is at *start*,
    and the index after its ``)``."""
    depth, i, cur, args = 0, start, [], []
    while i < len(text):
        c = text[i]
        if c in "'\"`":
            m = _LIT.match(text, i)
            j = m.end() if m else i + 1
            cur.append(text[i:j])
            i = j
            continue
        if c in "([{":
            depth += 1
            if depth > 1:
                cur.append(c)
        elif c in ")]}":
            depth -= 1
            if depth == 0:
                args.append("".join(cur).strip())
                return [a for a in args if a], i + 1
            cur.append(c)
        elif c == "," and depth == 1:
            args.append("".join(cur).strip())
            cur = []
        else:
            cur.append(c)
        i += 1
    return [], len(text)


def _evaluate(kind: str, args: list[str], consts: dict[str, _At], file_dir: str) -> _At | None:
    """The repo-relative location a ``join`` / ``resolve`` call names, or None when a part
    is unknown or (``join`` of relative parts only) it names no location."""
    bases = {_FILE_DIR: _At(file_dir), _CWD: _At(CHECK_DIR), **consts}
    parts: list[str] = []
    for a in args:
        m = _LIT.fullmatch(a)
        if m:
            parts.append(_lit(m))
        elif a in bases:
            parts.append(bases[a])
        else:
            return None
    if not parts or (kind == "join" and not isinstance(parts[0], _At)):
        return None
    cur = CHECK_DIR                                     # resolve: relative to vitest's root
    for p in parts:
        cur = p if isinstance(p, _At) else posixpath.join(cur, p)
    return _At(posixpath.normpath(cur))


def reads_outside(rel_file: str, text: str) -> set[str]:
    """The repo-relative paths outside ``desktop/`` that the file *rel_file* (its *text*)
    names, as far as the forms in the module doc go."""
    file_dir = posixpath.dirname(rel_file)
    text = _mask(text)
    for pat, token in _BASES:
        text = pat.sub(token, text)
    consts: dict[str, _At] = {}
    found: set[str] = set()
    resolved: list[tuple[int, int]] = []           # spans of the calls that named a location
    rhs: dict[int, str] = {}                        # where a constant's value starts -> its name
    for m in _CONST.finditer(text):
        rhs[m.end()] = m.group(1)
        word = re.match(r"[\w$]+", text[m.end():])
        if word and word.group(0) in (_FILE_DIR, _CWD):
            consts[m.group(1)] = _At(file_dir if word.group(0) == _FILE_DIR else CHECK_DIR)
    for m in _CALL.finditer(text):
        args, end = _args(text, m.end() - 1)
        at = _evaluate(m.group(1), args, consts, file_dir)
        if at is None:
            continue
        resolved.append((m.start(), end))
        found.add(at)
        if m.start() in rhs:
            consts[rhs[m.start()]] = at
    for m in _LIT.finditer(text):
        if _lit(m).startswith("../") and not any(a <= m.start() < b for a, b in resolved):
            found.add(posixpath.normpath(posixpath.join(file_dir, _lit(m).split("?")[0])))
    # the repository's root (or above it) is a base a path is built from, not a read
    return {p for p in found
            if p != CHECK_DIR and not p.startswith(CHECK_DIR + "/") and p != "." and not p.startswith("..")}


def _covered(path: str, declared: tuple[str, ...]) -> bool:
    return any(path == d or path.startswith(d + "/") for d in declared)


def _desktop_files() -> list[Path]:
    out = []
    for p in (ROOT / CHECK_DIR).rglob("*"):
        rel = p.relative_to(ROOT / CHECK_DIR).parts
        if any(part in SKIP_DIRS or part.startswith(".") for part in rel[:-1]):
            continue
        if p.suffix in EXTS and p.is_file() and not p.name.endswith(".d.ts"):
            out.append(p)
    return sorted(out)


def _declared() -> tuple[str, ...]:
    data = rpc.parse_strict((ROOT / rpc.CONFIG_PATH).read_bytes())
    return rpc.reads_for(rpc.checks_reads_of(data), CHECK_DIR)


def test_every_desktop_read_outside_desktop_is_declared():
    declared = _declared()
    files = _desktop_files()
    assert len(files) > 100                                  # the scan sees the tree
    missing = sorted(f"{p.relative_to(ROOT).as_posix()} reads {path}"
                     for p in files
                     for path in reads_outside(p.relative_to(ROOT).as_posix(),
                                               p.read_text(encoding="utf-8", errors="replace"))
                     if not _covered(path, declared))
    assert not missing, ("desktop files read paths outside desktop/ that .swarmai/pipeline.toml "
                         "[checks.reads] desktop does not declare: " + "; ".join(missing))
    stale = [d for d in declared if not (ROOT / d).exists()]
    assert not stale, f"[checks.reads] desktop declares paths that do not exist: {stale}"


def test_this_tree_declares_the_contract_reads():
    declared = _declared()
    want = {
        "desktop/src/services/__tests__/inbox.test.ts": {
            "backend/schemas/inbox.py", "backend/bot_plugins/inbox/schemas.py", "backend/bot_plugins/signals/routes.py"},
        "desktop/src/utils/terminalAttachment.test.ts": {"backend/schemas/message.py"},
        "desktop/src/components/layout/cognitionLevelText.test.ts":
            {"backend/tests/fixtures/north_star_trend_wording.json"},
        "desktop/src/services/__tests__/urlContract.test.ts": {".github/workflows/ci.yml"},
    }
    found = {f: reads_outside(f, (ROOT / f).read_text(encoding="utf-8")) for f in want}
    assert found == want
    assert all(_covered(path, declared) for paths in want.values() for path in paths)


F = "desktop/src/a/b/x.test.ts"


def test_the_scan_finds_an_undeclared_cross_directory_read():
    cases = {
        "readFileSync(join(__dirname, '../../../../backend/core/x.py'), 'utf8')": {"backend/core/x.py"},
        "readFileSync(resolve(dirname(fileURLToPath(import.meta.url)), '../../../../backend/y.py'))":
            {"backend/y.py"},
        "const R = join(__dirname, '..', '..', '..', '..');\nreadFileSync(join(R, 'scripts', 'z.sh'))":
            {"scripts/z.sh"},
        "readFileSync(resolve(process.cwd(), '..', 'VERSION'))": {"VERSION"},
        "import raw from '../../../../backend/schemas/w.py?raw';": {"backend/schemas/w.py"},
        'const s = readFileSync(path.join(__dirname, "../../../../hive/a.toml"), "utf8");': {"hive/a.toml"},
        # a template with ${} before it, a regex literal holding //, a lone $ in a template
        "const a = `n ${i}`;\nimport raw from '../../../../backend/w.py?raw';\nconst b = `z`;": {"backend/w.py"},
        "const re = /^https?:\\/\\//; const s = readFileSync(join(__dirname, '../../../../backend/y.py'));":
            {"backend/y.py"},
        "const t = `cost $5`; readFileSync(join(__dirname, '../../../../VERSION'))": {"VERSION"},
        "const u = `a ${f(`b ${g('x')}`)} c`; readFileSync(join(__dirname, '../../../../docs/d.md'))": {"docs/d.md"},
        "x = y / 2; readFileSync(join(__dirname, '../../../../scripts/s.sh')); z = w / 3;": {"scripts/s.sh"},
        "const p = `${readFileSync(join(__dirname, '../../../../hive/h.txt'))}`;": {"hive/h.txt"},
        "render(<p>x</p>); readFileSync(join(__dirname, '../../../../docs/j.md'))": {"docs/j.md"},
        "const f = (s) => /a\\/b/.test(s); readFileSync(join(__dirname, '../../../../docs/k.md'))": {"docs/k.md"},
        "x = a++ / 2; readFileSync(join(__dirname, '../../../../docs/l.md'))": {"docs/l.md"},
        "<a>https://x.y</a> readFileSync(join(__dirname, '../../../../docs/m.md'))": {"docs/m.md"},
        # a comment right after a colon is still a comment: its path is not a read
        "switch (k) { case 1:// see '../../../../docs/n.md'\n readFileSync(join(__dirname, '../../../../docs/o.md')) }":
            {"docs/o.md"},
        "const o = {k:// '../../../../docs/p.md'\n v: 1};": set(),
    }
    for text, want in cases.items():
        assert reads_outside(F, text) == want, text
        assert not want or not all(_covered(p, _declared()) for p in want)   # each would fail the tree test


def test_the_scan_leaves_reads_inside_desktop_and_plain_strings_alone():
    for text in (
        "const SRC = join(__dirname, '..', '..');\nreadFileSync(join(SRC, 'index.css'))",
        "readFileSync(resolve(__dirname, '../../index.css'), 'utf8')",
        "import { x } from '../../lib/y';",
        "fileChanged('backend/alpha.py', 'A'); const p = 'backend/core/x.py';",
        "// readFileSync(join(__dirname, '../../../../backend/core/x.py'))",
        "readFileSync(resolve(process.cwd(), 'src/components/x.tsx'), 'utf8')",
        "readFileSync(join(dir, name), 'utf8')",
    ):
        assert reads_outside(F, text) == set(), text
