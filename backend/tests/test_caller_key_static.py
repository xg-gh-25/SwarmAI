"""Static check: no caller key reaches a URL, a cookie, a command line or a log statement.

Question this test answers: anywhere in the shipped code (backend, desktop/src,
desktop/src-tauri/src; tests excluded), does a caller-key identifier (the header, the
environment variable, the person-key accessors, the issued keys) appear on a line that
builds a URL, sets a cookie, builds a command line, or logs? And does the Rust shell send
/shutdown without spawning curl or PowerShell?

The scanner is checked against snippets that must be caught (``test_scanner_catches...``),
so a scanner that silently matches nothing fails too.
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
ROOTS = [REPO / "backend", REPO / "desktop" / "src", REPO / "desktop" / "src-tauri" / "src"]
SKIP_DIRS = {".venv", "node_modules", "__pycache__", "tests", "__tests__", "target", "dist", ".git"}
SUFFIXES = {".py", ".ts", ".tsx", ".rs"}

# Identifiers that carry or name a caller key.
KEY_ID = re.compile(
    r"(?i)(caller_?key|person_?key|SWARM_CALLER_KEY|CALLER_KEY_HEADER|X-Swarm-Caller-Key"
    r"|agent_key\s*\(|issue_job\s*\(|start_person\s*\()")
URL = re.compile(r"https?://|[?&][A-Za-z_]+=\{|searchParams|URLSearchParams|urlencode")
COOKIE = re.compile(r"(?i)cookie")
CMDLINE = re.compile(
    r"Command::new|\.args?\(|subprocess\.(run|Popen|call|check_call|check_output)|"
    r"\bcmd\.(append|extend)|\bargv\b|child_process|\bspawn\(|\bexecv|os\.system")
LOG_TS = re.compile(r"console\.\w+\(")
LOG_RS = re.compile(r"\b(println!|eprintln!|print!|eprint!|dbg!|log::\w+!|info!|warn!|error!|debug!)")
LOG_PY_FUNCS = {"debug", "info", "warning", "warn", "error", "exception", "critical", "log"}
# Names that hold a key in the files that handle keys; logging one of them is a leak.
KEY_VARS = {"key", "raw", "stored", "presented", "person", "callerKey", "k"}


def _files():
    for root in ROOTS:
        for path in root.rglob("*"):
            if path.suffix not in SUFFIXES or not path.is_file():
                continue
            if any(part in SKIP_DIRS for part in path.relative_to(root).parts):
                continue
            if path.name.endswith((".test.ts", ".test.tsx")):
                continue
            yield path


def _names(node: ast.AST) -> set[str]:
    out = set()
    for n in ast.walk(node):
        if isinstance(n, ast.Name):
            out.add(n.id)
        elif isinstance(n, ast.Attribute):
            out.add(n.attr)
    return out


def _is_log_call(node: ast.AST) -> bool:
    if not isinstance(node, ast.Call):
        return False
    f = node.func
    if isinstance(f, ast.Name):
        return f.id == "print"
    return (isinstance(f, ast.Attribute) and f.attr in LOG_PY_FUNCS
            and "log" in ast.unparse(f.value).lower())


def _py_log_leaks(text: str, path: str) -> list[str]:
    """A log call whose arguments name a key (anywhere), or a key-holding variable inside a
    function that handles caller keys."""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return []
    hits = set()
    for node in ast.walk(tree):
        if _is_log_call(node):
            for arg in node.args + [k.value for k in node.keywords]:
                if not isinstance(arg, ast.Constant) and KEY_ID.search(ast.unparse(arg)):
                    hits.add(f"{path}:{node.lineno}: logs {ast.unparse(arg)[:80]}")
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and _handles_keys(ast.unparse(node)):
            for call in ast.walk(node):
                if _is_log_call(call):
                    for arg in call.args + [k.value for k in call.keywords]:
                        if _names(arg) & KEY_VARS:
                            hits.add(f"{path}:{call.lineno}: logs a key variable in {ast.unparse(arg)[:80]}")
    return sorted(hits)


def _handles_keys(text: str) -> bool:
    return bool(re.search(r"caller_identity|SWARM_CALLER_KEY|person_key|CALLER_KEY", text))


def _strip_strings(line: str) -> str:
    return re.sub(r'"(?:[^"\\]|\\.)*"|\'(?:[^\'\\]|\\.)*\'|`(?:[^`\\]|\\.)*`', '""', line)


def scan(path: Path, text: str) -> list[str]:
    rel = str(path.relative_to(REPO)) if path.is_absolute() and REPO in path.parents else str(path)
    hits = []
    lang = path.suffix
    for i, line in enumerate(text.splitlines(), 1):
        stripped = line.strip()
        if stripped.startswith(("#", "//", "*", "/*", "///", '"""')):
            continue
        if not KEY_ID.search(line):
            continue
        if URL.search(line):
            hits.append(f"{rel}:{i}: key on a URL line: {stripped[:100]}")
        if COOKIE.search(line):
            hits.append(f"{rel}:{i}: key on a cookie line: {stripped[:100]}")
        if CMDLINE.search(line):
            hits.append(f"{rel}:{i}: key on a command-line line: {stripped[:100]}")
        if lang in (".ts", ".tsx") and LOG_TS.search(line):
            hits.append(f"{rel}:{i}: key in a console log: {stripped[:100]}")
        if lang == ".rs" and LOG_RS.search(line):
            hits.append(f"{rel}:{i}: key in a Rust log: {stripped[:100]}")
    if lang in (".ts", ".tsx", ".rs") and _handles_keys(text):
        log = LOG_TS if lang != ".rs" else LOG_RS
        for i, line in enumerate(text.splitlines(), 1):
            if log.search(line):
                args = _strip_strings(line)
                if any(re.search(rf"\b{re.escape(v)}\b", args) for v in KEY_VARS):
                    hits.append(f"{rel}:{i}: logs a key variable: {line.strip()[:100]}")
    if lang == ".py":
        hits += _py_log_leaks(text, rel)
    return hits


def test_no_key_in_url_cookie_cmdline_or_log():
    files = list(_files())
    assert len(files) > 500  # the scan really covers the code base
    hits = []
    for path in files:
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        hits += scan(path, text)
    assert hits == [], "\n".join(hits)


def test_shutdown_is_sent_without_a_spawned_process():
    lib = (REPO / "desktop" / "src-tauri" / "src" / "lib.rs").read_text(encoding="utf-8")
    body = lib[lib.index("fn send_shutdown_request"):]
    body = body[:body.index("\n}\n")]
    assert "reqwest::Client" in body
    assert "Command::new" not in body
    assert "Invoke-WebRequest" not in lib
    assert 'Command::new("curl")' not in lib
    # the key is a header, never part of the URL
    assert 'format!("http://127.0.0.1:{}/shutdown", port)' in body


def test_caller_key_command_is_main_window_only():
    lib = (REPO / "desktop" / "src-tauri" / "src" / "lib.rs").read_text(encoding="utf-8")
    body = lib[lib.index("async fn get_caller_key"):]
    body = body[:body.index("\n}\n")]
    assert 'window.label() != "main"' in body
    assert "get_caller_key," in lib  # registered in generate_handler!


def test_scanner_catches_each_leak_shape(tmp_path):
    cases = {
        "a.py": 'url = f"http://127.0.0.1:{port}/x?k={caller_identity.person_key()}"\n',
        "b.py": 'subprocess.run(["curl", "-H", f"X-Swarm-Caller-Key: {person_key()}"])\n',
        "c.py": 'def f():\n    key = caller_identity.person_key()\n    logger.info("key %s", key)\n',
        "d.py": 'logger.warning("got %s", caller_identity.agent_key(sid))\n',
        "e.ts": "document.cookie = `k=${callerKey}`;\n",
        "f.ts": "console.log('caller key', callerKey);\n",
        "g.rs": 'Command::new("curl").args(["-H", CALLER_KEY_HEADER]);\n',
        "h.rs": 'let k = person_key();\neprintln!("key {}", k);\n',
        "i.ts": "const u = `http://localhost:1/api?key=${callerKey}`;\n",
    }
    for name, text in cases.items():
        p = tmp_path / name
        p.write_text(text)
        assert scan(p, text), f"the scanner missed {name}"
    ok = 'logger.info("caller: person key handed to the app")\n'
    assert scan(tmp_path / "ok.py", ok) == []
