#!/usr/bin/env python3
"""Exposure scan of every commit in a range: secrets and internal terms (SHIP's pre-push scan).

What a tree scan cannot see, this one does. ``security_scan.py`` and ``lint_terms.py --diff``
read the range's end trees, so a secret added in one commit and removed in a later one still
goes public in history, and commit messages and author fields are never read. This script
reads every commit of ``<base>..<tip>``: the lines each one adds (the whole repository, every
directory) and its message, author and committer. Only added lines are read, so text that is
already in the repository never fails a change, and the scan stays fast on a repository of any
size (detect-secrets over the full tree runs for minutes).

Usage::

    ship_range_scan.py secrets <base>..<tip>
    ship_range_scan.py terms [--require-terms-file] <base>..<tip>

SHIP runs both from ``.swarmai/pipeline.toml`` ``[ship] scans`` with ``{range}`` (the range it
is about to push), in a throwaway clone at the tip. Run by hand, they check what a push of the
current branch would carry: ``ship_range_scan.py secrets origin/main..HEAD``.

**secrets**: detect-secrets at the version ``security_scan.py`` pins, all its plugins and its
default filters, over the added lines of each commit, with ``security_scan.py``'s own
exclusions (files, lines, provenance digests) and its baseline (``.secrets.baseline``: a
finding whose type, path and hashed value are baselined passes, so a moved known value is not
new). A 64-hex value right after a name with a sha or digest word (``sop_sha``,
``UV_SHA256_X86_64``, ``package_release_digest``) and no word hinting at a secret (``key``,
``token``, ``secret``, ``hmac``, ...) is a public digest, not a secret. An inline allowlist
(``pragma: allowlist secret``) counts only on a line the tip still holds, where the tree's own
scanners and anyone reading the tree see it; a marked line added and removed inside the range is
a finding.
The commit's author and committer lines and its message are scanned as a file of their own.
Not read: a file that is binary (git's own test: a NUL byte near its start); a text file a
``.gitattributes`` entry marks binary is read.

**terms**: internal names, on the same added lines, messages and author fields:

- generic patterns, kept here: a developer's home directory (``/Users/<name>/``,
  ``/home/<name>/``, ``C:\\Users\\<name>\\``; placeholders such as ``<you>``, ``$USER``,
  ``alice`` or a one-letter name excepted), a host under an internal-only suffix (``*.corp.*``
  outside the reserved example domains, a multi-label ``*.internal`` / ``*.intranet``), a
  private skill name (``s_internal-*`` and each ``s_<name>-*`` glob the repository's
  ``.gitignore`` hides from git);
- the person's own internal names (customers, internal services, internal tools), which must
  never be committed to a public repository: read from a file outside it,
  ``$SWARM_INTERNAL_TERMS_FILE`` when set, else ``internal-terms.txt`` in the SwarmAI data
  directory (``$SWARM_DATA_DIR``, which SHIP sets for every scan; else ``~/.swarm-ai``). UTF-8,
  one term per line, matched without regard to case as a whole word (``Acme Corp`` does not
  match ``acmecorporation``); a line starting ``re:`` is a Python regular expression, matched
  without regard to case; blank lines and lines starting ``#`` are ignored. A finding names
  the line of the terms file it matched, never the term (the scan's output is read by agents
  and can be quoted into a commit). ``--require-terms-file``: a missing or unreadable file is
  an error, so SHIP holds the push until the file exists (an empty file is valid: the generic
  patterns only); without the flag a missing file means the generic patterns only.

**A finding already in a commit** cannot be removed by a later commit: the history is what
goes public. A real secret: rotate it, then rewrite the unpushed commits without it. A false
positive: add its fingerprint (``fp <hex>`` in the finding) to
``.swarmai/range-scan-allowlist.txt``, one per line with ``# why`` after it. The landing that
adds a line there is reviewed like any other change; SHIP reads ``[ship]`` at origin, but this
file, like the scan itself, is the scanned range's own.

Exit codes: 0 nothing found; 1 findings (each ``<commit12> <path>:<line> <rule> fp <hex>``,
never the secret or the term); 2 the scan could not run (not a range, git failed,
detect-secrets missing or not the pinned version, the terms file missing or invalid): fail
closed, nothing passes.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
#: this file spells the generic patterns it looks for
SELF = "scripts/ship_range_scan.py"
TERMS_ENV = "SWARM_INTERNAL_TERMS_FILE"
TERMS_NAME = "internal-terms.txt"
ALLOWLIST = ".swarmai/range-scan-allowlist.txt"
GIT_TIMEOUT_S = 120
#: the pseudo path a commit's author fields and message are scanned under
META = "<commit message and author>"


class ScanError(Exception):
    """The scan cannot run: exit 2."""


# ── git ──────────────────────────────────────────────────────────────────────

def _git(*args: str) -> str:
    """``git <args>`` with file names as they are (not octal-quoted) and every diff of the
    whole tree, wherever the scan was started (a repository's ``diff.relative`` would limit a
    diff to the current directory)."""
    what = next((a for a in args if not a.startswith("-")), "")
    try:
        p = subprocess.run(["git", "--literal-pathspecs", "-c", "core.quotePath=false",
                            "-c", "diff.relative=false", *args],
                           capture_output=True, timeout=GIT_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as e:
        raise ScanError(f"git {what} could not run ({type(e).__name__})") from None
    if p.returncode != 0:
        raise ScanError(f"git {what} exited {p.returncode}: "
                        f"{p.stderr.decode('utf-8', 'replace').strip()[:300]}")
    return p.stdout.decode("utf-8", "replace")


#: the prefixes are given, so a repository's diff.noprefix / mnemonicPrefix never changes them
_DIFF = ("--no-color", "--no-ext-diff", "--no-textconv", "-U0", "-M", "--src-prefix=a/",
         "--dst-prefix=b/")
_HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_ESCAPES = {"a": 7, "b": 8, "t": 9, "n": 10, "v": 11, "f": 12, "r": 13, '"': 34, "\\": 92}


def _unquote(text: str) -> str:
    """A path git wrote C-quoted (``"b/\\346\\226\\207.md"``: a byte it does not print as
    is, a quote, a backslash), as the file's real name."""
    if not (len(text) >= 2 and text[0] == text[-1] == '"'):
        return text
    out, i, body = bytearray(), 0, text[1:-1]
    while i < len(body):
        ch = body[i]
        if ch != "\\":
            out += ch.encode("utf-8")
            i += 1
        elif body[i + 1:i + 4].isdigit() and len(body[i + 1:i + 4]) == 3:
            out.append(int(body[i + 1:i + 4], 8) & 0xFF)
            i += 4
        elif i + 1 < len(body) and body[i + 1] in _ESCAPES:
            out.append(_ESCAPES[body[i + 1]])
            i += 2
        else:
            raise ScanError("git wrote a file name this scan cannot read")
    return out.decode("utf-8", "replace")


def _added(diff: str) -> "list[tuple[str, int, str]]":
    """(path, line number in the new file, text) of every added line of a unified diff.

    The diff is read as git writes it: a file's header lines come only between its
    ``diff --git`` line and its first hunk, and a hunk holds exactly the lines its
    ``@@ -a,b +c,d @@`` counts, so an added line whose text starts ``++ `` is content,
    never a header. A header naming a file this cannot read, or a line that fits no hunk,
    is an error (the scan fails closed), never a skipped file."""
    out: "list[tuple[str, int, str]]" = []
    path: "str | None" = None
    header = False
    old_left = new_left = 0
    n = 0
    for line in diff.split("\n"):
        if old_left > 0 or new_left > 0:              # inside a hunk: content lines only
            tag, text = line[:1], line[1:]
            if tag == "+" and new_left > 0:
                if path is not None:
                    out.append((path, n, text))
                n += 1
                new_left -= 1
            elif tag == "-" and old_left > 0:
                old_left -= 1
            elif tag == " " and old_left > 0 and new_left > 0:
                n += 1
                old_left -= 1
                new_left -= 1
            elif tag != "\\":                          # "\ No newline at end of file"
                raise ScanError("git's diff did not have the shape its hunk header said")
            continue
        if line.startswith("diff --git "):
            path, header = None, True
        elif line.startswith("@@"):
            m = _HUNK.match(line)
            if m is None:
                raise ScanError("git's diff has a hunk header this scan cannot read")
            old_left = int(m.group(1) if m.group(1) is not None else 1)
            n = int(m.group(2))
            new_left = int(m.group(3) if m.group(3) is not None else 1)
            header = False
        elif header and line.startswith("+++ "):
            raw = line[4:]
            # git ends the name with a TAB when it holds a space (a name ending in a TAB is
            # quoted), so the TAB is not part of it
            target = _unquote(raw[:-1] if raw.endswith("\t") else raw)
            if target == "/dev/null":
                path = None                            # a deleted file adds nothing
            elif target.startswith("b/"):
                path = target[2:]
            else:
                raise ScanError("git's diff names a file this scan cannot read")
        elif line.startswith("\\") and not header:
            continue
    return out


def commits(rng: str) -> "list[str]":
    """Every commit of *rng* (``base..tip``), oldest first, merges and both their sides."""
    if not isinstance(rng, str) or ".." not in rng or rng.startswith("-"):
        raise ScanError(f"not a range: {str(rng)[:80]!r} (expected <base>..<tip>)")
    return _git("rev-list", "--reverse", rng, "--").split()


def _git_bytes(*args: str) -> bytes:
    try:
        p = subprocess.run(["git", "--literal-pathspecs", *args], capture_output=True,
                           timeout=GIT_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as e:
        raise ScanError(f"git could not run ({type(e).__name__})") from None
    if p.returncode != 0:
        raise ScanError(f"git exited {p.returncode}")
    return p.stdout


#: git's own test for a binary file: a NUL byte in its first 8000 bytes
_BINARY_PROBE = 8000


def _diff_added(spec: "tuple[str, ...]", sha: str) -> "list[tuple[str, int, str]]":
    """The lines added by one diff (*spec*: ``("diff-tree", "--root", sha)`` or ``("diff",
    parent, sha)``). A file git shows only as "Binary files differ" is read too when its
    content at *sha* is text (no NUL byte where git looks for one): a ``.gitattributes``
    entry (``-diff``, ``binary``) would otherwise hide a text file's lines from the scan.
    A file that really is binary is not read."""
    kind, rest = spec[0], spec[1:]
    extra = ("-p", "--no-commit-id") if kind == "diff-tree" else ()
    rows = _added(_git(kind, *extra, *_DIFF, *rest, "--"))
    stat_extra = ("--no-commit-id", "-r") if kind == "diff-tree" else ()
    # what the diff adds or changes (a deleted file adds nothing): every name read below is
    # one the commit holds, so a failed read is an error, never a skipped file
    stat = _git(kind, *stat_extra, "--numstat", "-z", "--no-renames", "--diff-filter=d", *rest, "--")
    for entry in stat.split("\0"):
        added, _, tail = entry.partition("\t")
        deleted, _, path = tail.partition("\t")
        if added != "-" or deleted != "-" or not path:
            continue
        head = _git_bytes("cat-file", "blob", f"{sha}:{path}")[:_BINARY_PROBE]
        if b"\0" in head:
            continue
        rows += _added(_git(kind, *extra, *_DIFF, "--text", *rest, "--", path))
    return rows


def added_lines(sha: str) -> "list[tuple[str, int, str]]":
    """The lines *sha* adds. For a merge, only the lines new against every parent (what the
    merge itself brings): each side's lines are its own commits' to answer for, and a side
    already on origin is public already."""
    parents = _git("rev-list", "--parents", "-n", "1", sha).split()[1:]
    if len(parents) <= 1:
        return _diff_added(("diff-tree", "--root", sha), sha)
    first = _diff_added(("diff", parents[0], sha), sha)
    keep = {(p, t) for p, _n, t in first}
    for parent in parents[1:]:
        keep &= {(p, t) for p, _n, t in _diff_added(("diff", parent, sha), sha)}
    return [row for row in first if (row[0], row[2]) in keep]


def meta_lines(sha: str) -> "list[str]":
    """The commit's author and committer lines, then its whole message."""
    head = _git("show", "-s", "--format=%an <%ae>%n%cn <%ce>", sha).splitlines()
    body = _git("show", "-s", "--format=%B", sha).splitlines()
    return [*head, *body]


def _fingerprint(check: str, rule: str, path: str, value: str) -> str:
    return hashlib.sha256("\0".join((check, rule, path, value)).encode("utf-8")).hexdigest()[:16]


def _allowlist(root: Path) -> "set[str]":
    """The fingerprints the repository allows (``ALLOWLIST``, at the scanned tree)."""
    path = root / ALLOWLIST
    if not path.exists():
        return set()
    try:
        text = path.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as e:
        raise ScanError(f"{ALLOWLIST} is not readable ({type(e).__name__})") from None
    out = set()
    for raw in text.splitlines():
        word = raw.split("#", 1)[0].strip()
        if word:
            if not re.fullmatch(r"[0-9a-f]{16}", word):
                raise ScanError(f"{ALLOWLIST} holds a line that is not a 16-hex fingerprint")
            out.add(word)
    return out


# ── secrets ──────────────────────────────────────────────────────────────────

def _security_scan():
    """``security_scan.py`` beside this file: its pin and exclusions are the one source."""
    spec = importlib.util.spec_from_file_location("_swarm_security_scan", HERE / "security_scan.py")
    if spec is None or spec.loader is None:
        raise ScanError("scripts/security_scan.py is missing")
    mod = importlib.util.module_from_spec(spec)
    try:
        spec.loader.exec_module(mod)
    except (OSError, SyntaxError, ImportError) as e:
        raise ScanError(f"scripts/security_scan.py could not be loaded ({type(e).__name__})") from None
    return mod


def _baseline(root: Path) -> "set[str]":
    path = root / ".secrets.baseline"
    if not path.exists():
        return set()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {fp for fp in data.get("fingerprints") or () if isinstance(fp, str)}
    except (OSError, ValueError, AttributeError) as e:
        raise ScanError(f".secrets.baseline is not readable ({type(e).__name__})") from None


def _digest_line(sec, path: str, text: str) -> bool:
    """security_scan.py's provenance-digest exemption, for one added line."""
    if Path(path).name == sec.PROVENANCE_FILE:
        return bool(sec.PROVENANCE_DIGEST_LINE_RE.match(text))
    if path in sec.MEDIA_TOOLS_DATA_FILES:
        return bool(sec.MEDIA_TOOLS_DIGEST_LINE_RE.match(text))
    return False


_SHA256 = re.compile(r"[0-9a-f]{64}")
#: the name a value is given, right before it: ``"key": "``, ``KEY=``, ``key: ``
_KEY_BEFORE = re.compile(r"([A-Za-z0-9_-]+)['\"]?\s*[:=]\s*['\"]?$")
#: a name made of words, one of them a digest word (``sop_sha``, ``UV_SHA256_X86_64``,
#: ``package_release_digest``)
_DIGEST_WORD = re.compile(r"(?i)^(?:sha|sha1|sha256|sha512|digest|checksum)$")
#: a word that makes a digest-named value possibly a secret (``webhook_secret_sha256``)
_SECRET_WORD = re.compile(r"(?i)secret|key|token|pass|pwd|hmac|auth|cred|sig|salt|private")


def _public_digest(finding_type: str, value: "str | None", text: str) -> bool:
    """A sha256 digest named as one: ``"sha256": "<64 hex>"``, ``UV_SHA256_X86_64=<64 hex>``,
    ``"package_release_digest": "<64 hex>"``. Only that finding type, that length, a name
    with a digest word, and nothing before the value on its line hinting at a secret (a name
    is cut at a separator such as ``:`` or ``/``, so the whole start of the line is read)."""
    if finding_type != "Hex High Entropy String" or not value or not _SHA256.fullmatch(value):
        return False
    at = text.find(value)
    m = _KEY_BEFORE.search(text[:at]) if at > 0 else None
    if m is None or _SECRET_WORD.search(text[:at]):     # any hint before it on the line
        return False
    words = [w for w in re.split(r"[_-]", m.group(1)) if w]
    return any(_DIGEST_WORD.match(w) for w in words)


#: detect-secrets' inline allowlist (``pragma: allowlist secret`` on the line, ``pragma:
#: allowlist nextline secret`` on the line above), in every spelling detect-secrets honours
_PRAGMA = re.compile(r"(?i)pragma:\s*(?:allow|white)list[ -]secret")
_PRAGMA_NEXT = re.compile(r"(?i)pragma:\s*(?:allow|white)list[ -]nextline[ -]secret")


def _tip_lines(tip: str, path: str, cache: dict) -> "list[str]":
    if path not in cache:
        try:
            cache[path] = _git("show", f"{tip}:{path}").split("\n")
        except ScanError:
            cache[path] = []                      # not at the tip: nothing is allowed there
    return cache[path]


def _pragma_at_tip(tip: str, path: str, text: str, cache: dict) -> bool:
    """Whether *text* is a line of *path* at *tip* that an inline allowlist marks. An
    allowlist only counts there: at the tip it stays in the tree, where the tree's own
    scanners and every reader of the tree see it, while a marked line added and removed
    again inside the range is in history only, where nothing but this scan looks."""
    lines = _tip_lines(tip, path, cache)
    for i, line in enumerate(lines):
        if line == text and (_PRAGMA.search(line) or (i > 0 and _PRAGMA_NEXT.search(lines[i - 1]))):
            return True
    return False


def scan_secrets(rng: str, root: Path) -> "list[str]":
    sec = _security_scan()
    try:
        import importlib.metadata as md
        version = md.version("detect-secrets")
    except Exception:  # noqa: BLE001 — not installed or unreadable: fail closed
        raise ScanError("detect-secrets is not installed (the backend's dev environment: "
                        "uv sync --extra dev)") from None
    if version != sec.EXPECTED_DETECT_SECRETS_VERSION:
        raise ScanError(f"detect-secrets {version} is not the pinned "
                        f"{sec.EXPECTED_DETECT_SECRETS_VERSION}")
    from detect_secrets.core import scan as ds
    from detect_secrets.settings import default_settings, get_settings
    baseline = _baseline(root)
    allowed = _allowlist(root)
    skip_file = re.compile(sec.SECRETS_EXCLUDE_RE)
    skip_line = re.compile(sec.SECRETS_EXCLUDE_LINES_RE)
    found: "list[str]" = []
    with default_settings():
        # the file need not exist at the tip (added and removed inside the range), and a
        # message is no file at all: detect-secrets' own "is a file" filter would drop both
        get_settings().disable_filters("detect_secrets.filters.common.is_invalid_file")
        # an inline allowlist counts only on a line the tip still holds (_pragma_at_tip)
        get_settings().disable_filters("detect_secrets.filters.allowlist.is_line_allowlisted")
        ds.get_filters.cache_clear()
        shas = commits(rng)
        tip = rng.split("..", 1)[1].lstrip(".") or "HEAD"
        at_tip: dict = {}
        for sha in shas:
            files: "dict[str, list[tuple[int, str]]]" = {}
            for path, n, text in added_lines(sha):
                if skip_file.search("/" + path) or skip_line.search(text) or _digest_line(sec, path, text):
                    continue
                files.setdefault(path, []).append((n, text))
            files[META] = list(enumerate(meta_lines(sha), 1))
            for path, rows in files.items():
                if not rows or (path != META and ds._is_filtered_out(
                        required_filter_parameters=["filename"], filename=path)):
                    continue
                text_at = dict(rows)
                # the per-line scan of detect-secrets' own diff scan (scan_diff, which needs
                # unidiff), on the pinned version checked above
                for s in ds._process_line_based_plugins(rows, filename=path):
                    key = f"{s.type}\x00{path}\x00{s.secret_hash}"
                    if hashlib.sha256(key.encode()).hexdigest() in baseline:
                        continue
                    line = text_at.get(s.line_number, "")
                    if _public_digest(s.type, s.secret_value, line):
                        continue
                    if path != META and _pragma_at_tip(tip, path, line, at_tip):
                        continue
                    fp = _fingerprint("secrets", s.type, path, s.secret_hash)
                    if fp not in allowed:
                        found.append(f"{sha[:12]} {path}:{s.line_number} {s.type} fp {fp}")
    return found


# ── internal terms ───────────────────────────────────────────────────────────

#: a home directory name that is a placeholder or a service account, not a person's
_PLACEHOLDER_HOMES = frozenset({
    "user", "username", "name", "you", "your", "yourname", "your-name", "your_name", "me",
    "someone", "someone-else", "example", "runner", "runneradmin", "ubuntu", "ec2-user",
    "swarm", "admin", "root", "foo", "bar", "test", "tester", "dev", "developer", "home",
    "shared", "linuxbrew", "builder", "vscode", "node", "app", "alice", "bob", "carol",
    "dave", "jane", "john", "jdoe", "someuser", "myuser", "person", "default", "public",
})
_HOME = re.compile(r"(?:(?<![\w.~$-])/(?:Users|home)/|(?<![\w])[A-Za-z]:\\+Users\\+)"
                   r"([A-Za-z0-9][A-Za-z0-9._-]{0,63})(?=[/\\])")
#: example and test names (RFC 2606 / 6761): never a real host
_RESERVED = r"(?:example|test|invalid|localhost)"
_HOST = re.compile(
    r"\b(?:[a-z0-9-]+\.)+corp\.(?!" + _RESERVED + r"\b)(?:[a-z0-9-]+\.)*[a-z]{2,}\b"
    r"|\b[a-z0-9-]+\.(?:[a-z0-9-]+\.)+(?:internal|intranet)\b(?![.\w-])",
    re.IGNORECASE)
_GITIGNORE_SKILL = re.compile(r"(?:^|/)(s_[A-Za-z0-9]+-)\*/?$")


def _private_skill_prefixes(root: Path) -> "list[str]":
    prefixes = {"s_internal-"}
    try:
        text = (root / ".gitignore").read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError):
        text = ""
    for raw in text.splitlines():
        line = raw.strip()
        m = _GITIGNORE_SKILL.search(line)
        if m and not line.startswith(("#", "!")):
            prefixes.add(m.group(1))
    return sorted(prefixes)


def terms_path() -> Path:
    """Where the person's terms file is read from (the module doc)."""
    explicit = os.environ.get(TERMS_ENV)
    if explicit:
        return Path(explicit).expanduser()
    data = os.environ.get("SWARM_DATA_DIR")
    if data:
        return Path(data) / TERMS_NAME
    try:                       # HOME may be a scan's throwaway directory: the account's own
        import pwd
        home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    except (ImportError, KeyError, AttributeError):
        home = Path.home()
    return home / ".swarm-ai" / TERMS_NAME


def load_terms(path: Path, required: bool) -> "list[tuple[int, re.Pattern[str]]]":
    """(line number in the terms file, pattern) of each term; [] for a missing file that is
    not *required*."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        if required:
            raise ScanError(f"the internal-terms file {path} does not exist: create it (one "
                            "term per line; an empty file checks the generic patterns only)") from None
        return []
    except (OSError, UnicodeDecodeError) as e:
        raise ScanError(f"the internal-terms file {path} is not readable ({type(e).__name__})") from None
    out = []
    for i, raw in enumerate(text.splitlines(), 1):
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("re:"):
            try:
                out.append((i, re.compile(line[3:].strip(), re.IGNORECASE)))
            except re.error:
                raise ScanError(f"line {i} of the internal-terms file is not a valid regular "
                                "expression") from None
        else:
            out.append((i, re.compile(r"(?<!\w)" + re.escape(line) + r"(?!\w)", re.IGNORECASE)))
    return out


def term_rules(text: str, skills: "list[str]", terms) -> "list[str]":
    """The rules *text* breaks."""
    hit = []
    for m in _HOME.finditer(text):
        name = m.group(1).lower()
        if len(name) > 1 and name not in _PLACEHOLDER_HOMES:
            hit.append("home-directory-path")
            break
    if _HOST.search(text):
        hit.append("internal-hostname")
    for p in skills:
        if re.search(r"(?<![\w-])" + re.escape(p) + r"[A-Za-z0-9_-]", text):
            hit.append("private-skill-name")
            break
    hit += [f"internal-term(terms-file-line-{i})" for i, rx in terms if rx.search(text)]
    return hit


def scan_terms(rng: str, root: Path, required: bool) -> "list[str]":
    terms = load_terms(terms_path(), required)
    skills = _private_skill_prefixes(root)
    allowed = _allowlist(root)
    found: "list[str]" = []
    for sha in commits(rng):
        rows = [(p, n, t) for p, n, t in added_lines(sha) if p != SELF]
        rows += [(META, n, t) for n, t in enumerate(meta_lines(sha), 1)]
        for p, n, t in rows:
            for rule in term_rules(t, skills, terms):
                fp = _fingerprint("terms", rule, p, t.strip())
                if fp not in allowed:
                    found.append(f"{sha[:12]} {p}:{n} {rule} fp {fp}")
    return found


# ── main ─────────────────────────────────────────────────────────────────────

def main(argv: "list[str] | None" = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="check", required=True)
    s = sub.add_parser("secrets", help="detect-secrets on every added line and commit message")
    s.add_argument("range")
    t = sub.add_parser("terms", help="internal names on every added line and commit message")
    t.add_argument("--require-terms-file", action="store_true",
                   help="a missing or unreadable terms file is an error (SHIP)")
    t.add_argument("range")
    args = ap.parse_args(argv)
    try:
        root = Path(_git("rev-parse", "--show-toplevel").strip())
        # every git call from the top, wherever the scan was started: the names git prints
        # are relative to it, and a name handed back to git is read from there
        os.chdir(root)
        if args.check == "secrets":
            found = scan_secrets(args.range, root)
        else:
            found = scan_terms(args.range, root, args.require_terms_file)
    except ScanError as e:
        print(f"ship_range_scan {args.check}: cannot scan, nothing passes: {e}", file=sys.stderr)
        return 2
    for line in found:
        print(line)
    if found:
        print(f"ship_range_scan {args.check}: {len(found)} finding(s) in {args.range}. A later "
              "commit cannot remove them from history: a real secret is rotated and the unpushed "
              f"commits rewritten without it; a false positive's fingerprint goes in {ALLOWLIST} "
              "(the person confirms it).", file=sys.stderr)
        return 1
    print(f"ship_range_scan {args.check}: clean ({args.range})")
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException as e:  # noqa: BLE001 — anything unexpected: fail closed, exit 2
        print(f"ship_range_scan: cannot scan, nothing passes: {type(e).__name__}: "
              f"{str(e)[:300]}", file=sys.stderr)
        sys.exit(2)
