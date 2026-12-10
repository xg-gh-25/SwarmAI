#!/usr/bin/env python3
"""Code-security boundary gate — SSOT scanner (Python SAST + secrets + CORS).

WHAT THIS IS
    A decoupled, detect-only security gate that runs OUTSIDE the agent/model. It
    is invoked by two callers that share this ONE code path (SSOT):
      (A) CI  — `.github/workflows/ci.yml` runs it server-side on push/PR (hard gate).
      (B) local/pipeline wrapper — `scripts/security_scan.sh` for shift-left.

    It NEVER modifies code (no autofix) and NEVER mutates git configuration
    (`core.hooksPath` is owned by Amazon git-defender — repointing it would DISABLE
    git-defender, a security regression). It is not a git hook.

THREE FINDING SOURCES (all fingerprinted + baseline-diffed identically)
    1. bandit HIGH×HIGH  — SECURITY-BASELINE.md A1 (eval/exec/pickle), A3 (shell=True)
    2. detect-secrets    — A6 (hardcoded secrets)
    3. wildcard CORS (AST) — A4 ("Restrictive CORS — never regress to wildcard").
       bandit has NO CORS check, so A4 was review-only until this gate earned teeth.
       An AST walk of backend/*.py flags a LITERAL wildcard: `allow_origins` containing
       "*" (list/tuple/set) or `allow_origin_regex` set to a catch-all pattern (".*",
       "^.*$", …). A COMPUTED value (`allow_origins=cors_origins`, a Name node) is
       statically unprovable → NOT flagged (that case is the semantic reviewer's job;
       flagging the real safe config would get the gate disabled — F004).

WHY FINDING-LEVEL DIFF (not `bandit -b`)
    `bandit -b baseline.json` suppresses per-FILE + per-TEST-TYPE, not per-issue:
    a SECOND `md5()` added to a file that already has one baselined md5 is SILENTLY
    SUPPRESSED (empirically verified: exit 0). That is a false-green security gate —
    worse than none. So we parse the FULL bandit JSON ourselves and diff at the
    individual-finding level, fingerprinting on (test_id, relpath, normalized-code)
    — deliberately EXCLUDING line_number so a refactor that only moves a baselined
    finding does not re-trigger the gate.

SEVERITY POLICY (data-driven — see run_4b007e00 EVALUATE)
    Only bandit HIGH-severity × HIGH-confidence findings gate. MEDIUM/LOW are a
    false-positive wall on this repo (325 MEDIUM dominated by B608 internal-SQL
    interpolation) — blocking on them would get the gate disabled (F004). Secrets:
    any NEW detect-secrets finding gates.

EXIT CODES
    0  no NEW findings (all current findings are in the baselines) — PASS
    1  at least one NEW high-severity finding, NEW secret, or NEW wildcard CORS — BLOCK
    2  usage / infrastructure error (tool missing, version drift, bad args)

USAGE
    security_scan.py                      # scan repo (root inferred from this file)
    security_scan.py --root <dir>         # scan a specific tree (tests use this)
    security_scan.py --update-baseline    # regenerate all baselines from current state

Baselines (git-tracked, at repo root) — ALL use our OWN {"fingerprints": [...]}
schema (NOT detect-secrets' native baseline format), written/read only by this
script. Regenerate via `--update-baseline`; never hand-edit or overwrite with the
native `detect-secrets scan` output.
    bandit-baseline.json   — {"fingerprints": [...], "findings": {...}, "policy": {...}}
    .secrets.baseline      — {"fingerprints": [...], "findings": {...}} (our schema)
    cors-baseline.json     — {"fingerprints": [...], "findings": {...}} (wildcard CORS)
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import json
import os
import re
import subprocess
import sys
from pathlib import Path

# Repo root = parent of this script's dir (scripts/ lives at repo root). Anchored to
# __file__, NEVER cwd — the CI job runs from repo root but bandit's own -b path would
# otherwise resolve relative to cwd (Gate-1 BLOCKER-3).
REPO_ROOT = Path(__file__).resolve().parents[1]

# The scan scope. detect-secrets over the FULL repo hangs >2min on Projects/
# (workspace transcripts/artifacts); bandit over backend/ is ~seconds. Scope both
# to the Python source tree. `backend` is relative to the scan root.
SCAN_SUBDIR = "backend"
# Exclusions passed to bandit (-x) — comma-separated, relative to root.
# Private/internal skills (.gitignored: s_cmhk-*, s_internal-*, _shared) MUST be
# excluded here: they exist ONLY on the maintainer's machine (present on disk, absent
# from git), so scanning them bakes their private paths into the git-tracked baseline's
# findings[].file field → a private-skill-name LEAK on the public repo (C041 family,
# run_f1fe156b). Excluding at scan-time (not hand-editing the JSON) means the path is
# NEVER baselined and the fix survives `--update-baseline`. This list is the SHARED
# private-skill scope for ALL THREE finding sources (bandit -x, the secrets regex below,
# and _cors_fingerprints._is_excluded which derives from it) — it MUST stay in sync with
# .gitignore's private-skill globs (s_cmhk-* / s_internal-* / _shared); a source that
# scans a dir .gitignore hides is a leak door (P8: every finding source honors one scope).
# Beyond these lists, every finding source drops files git ignores and does not track
# (_git_ignored): a gitignored file can never be committed, so the lists matter only in
# a tree that is not a git checkout and to keep bandit from walking private skills.
# Local caches (.pytest_cache, __pycache__) are .gitignored machine state, regenerated
# per run (e.g. swarm_select_tests' source-graph cache): scanning them makes the result
# depend on which tests ran on this machine, and bakes local paths into the baseline.
BANDIT_EXCLUDES = "tests,.venv,node_modules,s_cmhk-*,s_internal-*,_shared,.pytest_cache,__pycache__"
# detect-secrets `--exclude-files` regex counterpart (same private-skill + cache scope).
SECRETS_EXCLUDE_RE = (r"\.venv/|node_modules/|/s_cmhk-[^/]*/|/s_internal-[^/]*/|/_shared/"
                      r"|/\.pytest_cache/|/__pycache__/")
# detect-secrets `--exclude-lines`: a golden-set case's `validated_by_4gate:` value is
# the 16-hex fingerprint the case was validated at, not a secret. Every re-validation
# writes a new one, so each read as a new "Hex High Entropy" finding and the baseline
# was regenerated by hand on every release. Only that exact key with that exact value
# shape is skipped: the same hex under any other key, or a longer value, is still scanned.
# The optional quotes are not decoration: detect-secrets' YAML parser hands the filter
# the value quoted (`validated_by_4gate: "52cf…"`), so an unquoted pattern never matches.
# A Subresource Integrity value is not a secret either and is skipped by the same rule,
# in any scanned file, only on a line of its own: ``integrity="sha384-<base64>"``,
# ``integrity: 'sha384-…',`` or ``integrity("sha384-…")``, with base64 of exactly that
# hash's length. An integrity value inside a longer line is still scanned.
_SRI = (r'^\s*integrity\s*[=:(]\s*["\'](?:sha256-[A-Za-z0-9+/]{43}=|sha384-[A-Za-z0-9+/]{64}'
        r'|sha512-[A-Za-z0-9+/]{86}==)["\']\s*\)?\s*[;,]?\s*$')
SECRETS_EXCLUDE_LINES_RE = ('|'.join((
    r'^\s*validated_by_4gate:\s*"?[0-9a-f]{16}"?\s*$',
    _SRI)))
# Provenance digests: a ``PROVENANCE.json`` records a ``"sha256": "<64 lowercase hex>"``
# per vendored or packaged file and a ``"commit": "<40 lowercase hex>"`` upstream pin, so
# every refresh wrote new baseline entries by hand. Those two lines are dropped, each
# only in its exact whole-line shape and only in a file named PROVENANCE.json: the same
# line in any other file is still a finding (a 40-hex secret under a key named commit,
# such as a GitHub OAuth client secret, must not pass). `--exclude-lines` sees a line
# without its file, so this filter runs on the scan's results (_secret_fingerprints).
PROVENANCE_FILE = "PROVENANCE.json"
PROVENANCE_DIGEST_LINE_RE = re.compile(
    r'^\s*"(?:sha256":\s*"[0-9a-f]{64}|commit":\s*"[0-9a-f]{40})",?\s*$')
# The media tools' pins and manifest hold the same kind of public pins: each source's and each published
# ffmpeg archive's ``"sha256"`` (the FFmpeg signature's ``"signature_sha256"``), x264's ``"commit"`` /
# ``"x264_commit"`` and FFmpeg's release-key ``"key_fingerprint"`` (40 uppercase hex). The release step
# rewrites the manifest on every release, so each would be a new baseline entry. Dropped only in these two
# files and only in those exact whole-line shapes; any other key, value or file is still scanned.
MEDIA_TOOLS_DATA_FILES = ("backend/core/media_tools_data/pins.json", "backend/core/media_tools_data/manifest.json")
MEDIA_TOOLS_DIGEST_LINE_RE = re.compile(
    r'^\s*"(?:(?:signature_)?sha256":\s*"[0-9a-f]{64}|(?:x264_)?commit":\s*"[0-9a-f]{40}'
    r'|key_fingerprint":\s*"[0-9A-F]{40})",?\s*$')

# The single severity/confidence policy — used identically for baseline generation
# AND compare, so they can never drift (Gate-1 MUST-FIX-5).
BANDIT_SEVERITY = "high"
BANDIT_CONFIDENCE = "high"

BANDIT_BASELINE = "bandit-baseline.json"
SECRETS_BASELINE = ".secrets.baseline"
CORS_BASELINE = "cors-baseline.json"

# CORS kwargs we inspect (Starlette/FastAPI CORSMiddleware). A wildcard in either is
# an A4 violation.
_CORS_ORIGINS_KW = "allow_origins"
_CORS_REGEX_KW = "allow_origin_regex"
# Catch-all regex patterns for allow_origin_regex — any of these reflects EVERY Origin
# (equivalent to a wildcard). Conservative denylist of the common catch-alls; a regex we
# can't statically prove catch-all is left to the reviewer (documented static limit).
_CATCHALL_REGEXES = {".*", ".*$", "^.*", "^.*$", "(.*)", "^(.*)$", ".+", "^.+$"}

# Pin: detect-secrets embeds plugins+version in its baseline; a version mismatch
# fails OPEN (silent under-detection). Assert the runtime matches the pin.
EXPECTED_DETECT_SECRETS_VERSION = "1.5.0"


# ────────────────────────────── helpers ──────────────────────────────
def _git_ignored(root: Path, relpaths) -> set[str]:
    """The *relpaths* (root-relative) that git would never commit: matched by an ignore
    rule and not tracked. These are machine-local files (a ``.env``, a private skill, a
    cache) — no finding in them can reach the repo, and a fingerprint of one would bake
    a local path into the tracked baseline. A TRACKED file stays in scope even when an
    ignore rule matches it (``git check-ignore`` reports only untracked paths), so a
    secret committed before its ignore rule was added is still caught.

    Not a git checkout, or git unavailable → empty set: scan everything, the safe side.
    """
    paths = sorted({p for p in relpaths if p})
    if not paths:
        return set()
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "check-ignore", "--stdin", "-z"],
            input="\0".join(paths) + "\0", capture_output=True, text=True,
        )
    except OSError:
        return set()
    if proc.returncode not in (0, 1):   # 1 = none ignored; 128 = not a repo / fatal
        return set()
    return {p for p in proc.stdout.split("\0") if p}


def _die(msg: str, code: int = 2) -> "NoReturn":  # type: ignore[name-defined]
    print(f"security_scan: ERROR: {msg}", file=sys.stderr)
    sys.exit(code)


def _flagged_line_content(code: str, flagged_line: int | None) -> str:
    """Extract the flagged line's SOURCE CONTENT from bandit's `code` block.

    bandit's `code` field prefixes each source line with its 1-based line number:
        "1 import hashlib\n2 x = hashlib.md5(b'a').hexdigest()\n"
    We split ONLY on the documented "<line_number> " prefix, using the KNOWN
    flagged_line number (not a digit heuristic — a source line that legitimately
    starts with digits must not be mistaken for a prefix; HIGH-4). We return the
    content of the flagged line specifically (move-robust: excludes surrounding
    context + the numeric prefix)."""
    if flagged_line is not None:
        want = f"{flagged_line} "
        for raw in code.splitlines():
            if raw.startswith(want):
                return raw[len(want):].strip()
    # Fallback (flagged_line unknown/absent): strip a leading "<int> " from each line
    # and join by ascending line number — deterministic, still prefix-free. Used only
    # when bandit omits line_number, which is rare.
    stripped: dict[int, str] = {}
    for raw in code.splitlines():
        head, _, rest = raw.partition(" ")
        if head.isdigit():
            stripped[int(head)] = rest.strip()
    return "\n".join(stripped[k] for k in sorted(stripped)) if stripped else code.strip()


def _fingerprint(test_id: str, relpath: str, content: str, occurrence: int) -> str:
    """Stable per-finding fingerprint.

    Keyed on (test_id, relpath, flagged-line-content, OCCURRENCE-ORDINAL). It
    deliberately EXCLUDES the absolute line_number so a finding that merely MOVES
    (unrelated code inserted above it) keeps its fingerprint (INV4 / refactor-robust).

    The `occurrence` ordinal is the fix for the fingerprint-COLLISION false-green
    (CRITICAL-1, run_4b007e00): two DISTINCT findings with identical flagged-line
    text (e.g. the same `hashlib.md5(data)` statement in two functions) would
    otherwise collide to one fingerprint — baselining one would silently absorb the
    other, and a genuinely NEW HIGH finding would pass the gate green. By numbering
    same-(test_id,relpath,content) findings 0,1,2,… the Nth duplicate gets a distinct
    fingerprint, so adding a 2nd identical-text finding IS caught. Ordinal is assigned
    in ascending line order (see _bandit_fingerprints), which is stable under whole-
    block moves (all occurrences shift together, order preserved)."""
    key = f"{test_id}\x00{relpath}\x00{content}\x00#{occurrence}"
    return hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()


def _run_bandit(root: Path) -> list[dict]:
    """Run bandit over root/backend, return the raw results list (HIGH×HIGH only)."""
    target = root / SCAN_SUBDIR
    if not target.exists():
        return []
    # -x takes GLOB patterns, NOT plain directory paths — absolute dir paths are
    # silently inert (MEDIUM-6, verified: backend/tests still scanned). Use */name/*.
    excludes = ",".join(f"*/{e}/*" for e in BANDIT_EXCLUDES.split(","))
    # --ini os.devnull: bandit otherwise takes its config from a `.bandit` file it finds
    # anywhere under the target, so the tree being scanned could switch its own tests off
    # (skips = ...). The empty ini has no [bandit] section: no option comes from the tree.
    cmd = [
        sys.executable, "-m", "bandit", "-r", str(target),
        "--ini", os.devnull,
        "-x", excludes,
        "--severity-level", BANDIT_SEVERITY,
        "--confidence-level", BANDIT_CONFIDENCE,
        "-f", "json", "-q",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    # bandit exit: 0 = no issues, 1 = issues found. Both are SUCCESS for us (we parse
    # JSON). rc>=2 is a config/internal ERROR — bandit can still emit valid JSON with
    # empty results on rc=2, which would silently read as "clean" (RP50 fail-open, the
    # exact class this gate exists to catch). Check the returncode, not just empty
    # stdout — a crash with valid-but-empty JSON must fail CLOSED (_die).
    if proc.returncode not in (0, 1):
        _die(f"bandit crashed (rc={proc.returncode}, expected 0|1) — infra/config error, "
             f"fail closed: {proc.stderr[:300]}")
    if not proc.stdout.strip():
        _die(f"bandit produced no JSON (rc={proc.returncode}): {proc.stderr[:300]}")
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        _die(f"bandit JSON parse failed: {e}; stderr={proc.stderr[:200]}")
    if data.get("errors"):
        # scan errors (syntax etc.) — surface but don't crash; they aren't findings
        print(f"security_scan: bandit reported {len(data['errors'])} scan error(s)",
              file=sys.stderr)
    # Fail CLOSED if the scan walked zero files (a path/scope bug must not read as
    # "clean" — HIGH-3). bandit's metrics dict has one entry per scanned file plus a
    # "_totals" summary; loc>0 proves real files were read.
    metrics = data.get("metrics", {})
    per_file = {k: v for k, v in metrics.items() if k != "_totals"}
    total_loc = metrics.get("_totals", {}).get("loc", 0)
    if not per_file or total_loc == 0:
        _die(f"bandit scanned 0 files under {target} — scope/path bug (fail closed). "
             f"files={len(per_file)} loc={total_loc}")
    return data.get("results", [])


def _bandit_fingerprints(root: Path) -> dict[str, dict]:
    """Map fingerprint → finding for every current HIGH×HIGH bandit result.

    Assigns an OCCURRENCE ORDINAL per (test_id, relpath, flagged-content) group so
    two distinct findings with identical text get distinct fingerprints (CRITICAL-1
    collision fix). Ordinal is assigned in ascending (line_number) order, which is
    stable under whole-block moves."""
    # Sort by (file, line) so the ordinal is deterministic + move-stable.
    results = sorted(_run_bandit(root),
                     key=lambda r: (r.get("filename", ""), r.get("line_number") or 0))
    def _rel(r: dict) -> str:
        # normalize to root-relative regardless of how bandit printed the path
        try:
            return str(Path(r["filename"]).resolve().relative_to(root.resolve()))
        except (ValueError, OSError):
            return r["filename"]
    ignored = _git_ignored(root, (_rel(r) for r in results))
    seen: dict[tuple[str, str, str], int] = {}
    out: dict[str, dict] = {}
    for r in results:
        relpath = _rel(r)
        if relpath in ignored:
            continue
        content = _flagged_line_content(r.get("code", ""), r.get("line_number"))
        group = (r["test_id"], relpath, content)
        occ = seen.get(group, 0)
        seen[group] = occ + 1
        fp = _fingerprint(r["test_id"], relpath, content, occ)
        out[fp] = {
            "test_id": r["test_id"],
            "file": relpath,
            "line": r.get("line_number"),
            "text": r.get("issue_text", "")[:100],
        }
    return out


def _check_detect_secrets_version() -> None:
    """Fail CLOSED unless the runtime detect-secrets version exactly matches the pin.

    CRITICAL-2 (run_4b007e00): `detect_secrets.VERSION` / `.__version__` are BOTH None
    on a real 1.5.0 install — the old getattr check was dead code that never fired,
    leaving the very version-drift fail-open it claimed to prevent. The real version
    lives in package metadata. An UNKNOWN version fails closed (never treated as OK)."""
    try:
        import importlib.metadata as _md
        ver = _md.version("detect-secrets")
    except _md.PackageNotFoundError:
        _die("detect-secrets not installed (pip install detect-secrets==1.5.0)")
    except Exception as e:  # pragma: no cover - metadata infra guard
        _die(f"cannot determine detect-secrets version (fail closed): {e}")
    if ver != EXPECTED_DETECT_SECRETS_VERSION:
        _die(f"detect-secrets version drift: runtime={ver}, "
             f"expected={EXPECTED_DETECT_SECRETS_VERSION} (plugin set must match the "
             f"baseline generator — under-detects silently otherwise). Pin it.")


def _secret_fingerprints(root: Path) -> dict[str, dict]:
    """Map fingerprint → secret for every current detect-secrets finding under backend/.
    Fingerprint = (type, relpath, hashed_secret) — excludes line_number (move-robust)."""
    target = root / SCAN_SUBDIR
    if not target.exists():
        return {}
    # Two detect-secrets footguns, both empirically verified (run_4b007e00):
    #   1. `scan <dir>` walks only git-TRACKED files → 0 results on an untracked tree.
    #      `--all-files` makes it scan the source tree regardless of git state.
    #   2. an ABSOLUTE path arg silently yields 0 findings; detect-secrets resolves +
    #      filters paths relative to CWD. So we run WITH cwd=root and pass the
    #      RELATIVE subdir. (This is the bug that made a real AWS key scan clean.)
    # And one more: by default detect-secrets VERIFIES what it finds over the network (a
    # Slack webhook is POSTed to, a Telegram token sent to getMe) and drops what the
    # service rejects, so the verdict depended on the network: a placeholder passed while
    # Slack answered and was a finding when the call failed, and every scan sent the
    # repository's candidate secrets off the machine. `--no-verify` makes the scan read
    # only the tree: a placeholder is rewritten so no detector matches it, or baselined.
    cmd = [
        sys.executable, "-m", "detect_secrets", "scan", "--all-files", "--no-verify",
        SCAN_SUBDIR,
        "--exclude-files", SECRETS_EXCLUDE_RE,
        "--exclude-lines", SECRETS_EXCLUDE_LINES_RE,
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, cwd=str(root))
    # detect-secrets rc: 0 = success (found secrets are reported IN the JSON, not via rc);
    # rc!=0 is a crash/config error that can still emit valid-but-empty JSON → would read
    # as "clean" (RP50 fail-open). Check the returncode, not just empty stdout.
    if proc.returncode != 0:
        _die(f"detect-secrets crashed (rc={proc.returncode}, expected 0) — infra/config "
             f"error, fail closed: {proc.stderr[:300]}")
    if not proc.stdout.strip():
        _die(f"detect-secrets produced no JSON (rc={proc.returncode}): {proc.stderr[:300]}")
    try:
        data = json.loads(proc.stdout)
    except json.JSONDecodeError as e:
        _die(f"detect-secrets JSON parse failed: {e}")
    # Fail CLOSED on scan-coverage / plugin drift (HIGH-3): detect-secrets ALWAYS
    # emits valid JSON with {"results": {}} even when it walked 0 files (the exact
    # silent-empty class as the abs-path bug). Assert the embedded version matches
    # the pin (this is where the REAL version lives, per CRITICAL-2) and that the
    # plugin set is non-empty — otherwise a scope/config bug reads as "clean".
    emitted_ver = data.get("version")
    if emitted_ver != EXPECTED_DETECT_SECRETS_VERSION:
        _die(f"detect-secrets baseline/runtime version mismatch: scan emitted "
             f"{emitted_ver!r}, expected {EXPECTED_DETECT_SECRETS_VERSION} (fail closed)")
    if not data.get("plugins_used"):
        _die("detect-secrets ran with 0 plugins — misconfigured (fail closed)")
    def _rel(fn: str) -> str:
        try:
            return str(Path(fn).resolve().relative_to(root.resolve()))
        except (ValueError, OSError):
            return fn
    results = data.get("results", {})
    ignored = _git_ignored(root, (_rel(fn) for fn in results))
    out: dict[str, dict] = {}
    for fn, secrets in results.items():
        relpath = _rel(fn)
        if relpath in ignored:
            continue
        digest_lines = _provenance_digest_lines(root, relpath)
        for s in secrets:
            if s.get("line_number") in digest_lines:
                continue
            key = f"{s.get('type')}\x00{relpath}\x00{s.get('hashed_secret')}"
            fp = hashlib.sha256(key.encode()).hexdigest()
            out[fp] = {"type": s.get("type"), "file": relpath, "line": s.get("line_number")}
    return out


def _provenance_digest_lines(root: Path, relpath: str) -> set[int]:
    """1-based numbers of the provenance digest lines of ``relpath``: PROVENANCE_DIGEST_LINE_RE in a
    file named PROVENANCE.json, MEDIA_TOOLS_DIGEST_LINE_RE in the media tools' pins and manifest
    (MEDIA_TOOLS_DATA_FILES); empty for any other file. A file that cannot be read keeps all its
    findings (fail closed)."""
    if Path(relpath).name == PROVENANCE_FILE:
        rule = PROVENANCE_DIGEST_LINE_RE
    elif Path(relpath).as_posix() in MEDIA_TOOLS_DATA_FILES:
        rule = MEDIA_TOOLS_DIGEST_LINE_RE
    else:
        return set()
    try:
        lines = (root / relpath).read_text(encoding="utf-8").splitlines()
    except (OSError, UnicodeDecodeError):
        return set()
    return {i for i, line in enumerate(lines, 1) if rule.match(line)}


def _iterable_literal_has_wildcard(node: ast.AST) -> bool:
    """True if an ast.List/ast.Tuple/ast.Set literal contains a bare "*" string constant.

    Set is included because Starlette's CORSMiddleware tests `"*" in allow_origins`,
    so `allow_origins={"*"}` is a fully functional (credentialed) wildcard just like
    a list/tuple — a literal in the exact class this gate catches (adversarial-found,
    Gate-2)."""
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        for elt in node.elts:
            if isinstance(elt, ast.Constant) and isinstance(elt.value, str) and elt.value == "*":
                return True
    return False


def _cors_fingerprints(root: Path) -> dict[str, dict]:
    """Map fingerprint → finding for every LITERAL wildcard-CORS site under backend/.

    AST-based (bandit has no CORS check). Flags a keyword arg:
      * ``allow_origins=`` whose value is a list/tuple LITERAL containing "*", or
      * ``allow_origin_regex=`` set to a catch-all pattern (see _CATCHALL_REGEXES).
    A COMPUTED value (a Name / call / f-string) is statically unprovable and NOT
    flagged (documented limit; the semantic reviewer covers it). Fingerprint =
    (kind='cors', relpath, locus-string, occurrence-ordinal) — line EXCLUDED so a
    move doesn't re-trigger, mirroring _bandit_fingerprints.

    A file that fails to parse is SKIPPED with a stderr note (bandit is the syntax
    gate; RP50 — a broken file must NOT silently clean the tree, but it also must not
    mask a real finding in a sibling). The tree-level coverage floor is inherited from
    _run_bandit's loc>0 _die guard over the same subdir."""
    target = root / SCAN_SUBDIR
    if not target.exists():
        return {}
    excluded = tuple(e.strip() for e in BANDIT_EXCLUDES.split(","))

    def _is_excluded(p: Path) -> bool:
        # match any path segment against the (glob-free) exclude names; s_cmhk-* is a glob
        for seg in p.relative_to(target).parts:
            for pat in excluded:
                if pat.endswith("*"):
                    if seg.startswith(pat[:-1]):
                        return True
                elif seg == pat:
                    return True
        return False

    findings: list[tuple[str, str]] = []  # (relpath, locus) in deterministic order
    for py in sorted(target.rglob("*.py")):
        if _is_excluded(py):
            continue
        try:
            tree = ast.parse(py.read_text(encoding="utf-8", errors="replace"))
        except (SyntaxError, ValueError, OSError) as e:
            # Skip THIS file (bandit already gates syntax); never silence the tree.
            print(f"security_scan: cors: skipped unparseable {py.name}: {e}",
                  file=sys.stderr)
            continue
        try:
            relpath = str(py.resolve().relative_to(root.resolve()))
        except (ValueError, OSError):
            relpath = str(py)
        for node in ast.walk(tree):
            if not isinstance(node, ast.keyword):
                continue
            if node.arg == _CORS_ORIGINS_KW and _iterable_literal_has_wildcard(node.value):
                findings.append((relpath, f"{_CORS_ORIGINS_KW}=*"))
            elif node.arg == _CORS_REGEX_KW and isinstance(node.value, ast.Constant) \
                    and isinstance(node.value.value, str) \
                    and node.value.value.strip() in _CATCHALL_REGEXES:
                findings.append((relpath, f"{_CORS_REGEX_KW}={node.value.value.strip()}"))

    ignored = _git_ignored(root, (rel for rel, _ in findings))
    findings = [f for f in findings if f[0] not in ignored]
    # occurrence-ordinal per (relpath, locus) so two identical loci get distinct fps
    seen: dict[tuple[str, str], int] = {}
    out: dict[str, dict] = {}
    for relpath, locus in sorted(findings):
        occ = seen.get((relpath, locus), 0)
        seen[(relpath, locus)] = occ + 1
        key = f"cors\x00{relpath}\x00{locus}\x00#{occ}"
        fp = hashlib.sha256(key.encode("utf-8", "replace")).hexdigest()
        out[fp] = {"kind": "cors", "file": relpath, "locus": locus}
    return out


def _load_cors_baseline(root: Path) -> set[str]:
    p = root / CORS_BASELINE
    if not p.exists():
        return set()
    try:
        return set(json.loads(p.read_text()).get("fingerprints", []))
    except (json.JSONDecodeError, OSError) as e:
        _die(f"cannot read {CORS_BASELINE}: {e}")


def _load_bandit_baseline(root: Path) -> set[str]:
    p = root / BANDIT_BASELINE
    if not p.exists():
        return set()
    try:
        return set(json.loads(p.read_text()).get("fingerprints", []))
    except (json.JSONDecodeError, OSError) as e:
        _die(f"cannot read {BANDIT_BASELINE}: {e}")


def _load_secret_baseline(root: Path) -> set[str]:
    p = root / SECRETS_BASELINE
    if not p.exists():
        return set()
    try:
        return set(json.loads(p.read_text()).get("fingerprints", []))
    except (json.JSONDecodeError, OSError) as e:
        _die(f"cannot read {SECRETS_BASELINE}: {e}")


# ────────────────────────────── commands ──────────────────────────────
def update_baseline(root: Path) -> int:
    """Regenerate both baselines from the CURRENT state of the tree."""
    _check_detect_secrets_version()
    bandit_fps = _bandit_fingerprints(root)
    secret_fps = _secret_fingerprints(root)
    cors_fps = _cors_fingerprints(root)
    (root / BANDIT_BASELINE).write_text(json.dumps({
        "_comment": "Auto-generated by scripts/security_scan.py --update-baseline. "
                    "Finding-level fingerprints (test_id+relpath+normalized-code, "
                    "line-number EXCLUDED). Gate blocks only NEW HIGHxHIGH bandit "
                    "findings not listed here. Do not hand-edit.",
        "policy": {"severity": BANDIT_SEVERITY, "confidence": BANDIT_CONFIDENCE},
        "count": len(bandit_fps),
        "fingerprints": sorted(bandit_fps),
        "findings": {fp: bandit_fps[fp] for fp in sorted(bandit_fps)},
    }, indent=2) + "\n")
    (root / SECRETS_BASELINE).write_text(json.dumps({
        "_comment": "Auto-generated by scripts/security_scan.py --update-baseline. "
                    "Secret fingerprints (type+relpath+hashed_secret). Gate blocks "
                    "only NEW secrets not listed here. Do not hand-edit.",
        "detect_secrets_version": EXPECTED_DETECT_SECRETS_VERSION,
        "count": len(secret_fps),
        "fingerprints": sorted(secret_fps),
        "findings": {fp: secret_fps[fp] for fp in sorted(secret_fps)},
    }, indent=2) + "\n")
    (root / CORS_BASELINE).write_text(json.dumps({
        "_comment": "Auto-generated by scripts/security_scan.py --update-baseline. "
                    "Wildcard-CORS fingerprints (kind+relpath+locus, line EXCLUDED). "
                    "Gate blocks only NEW literal wildcard CORS sites (allow_origins "
                    "'*' list/tuple, or catch-all allow_origin_regex) not listed here. "
                    "Empty is the desirable steady state. Do not hand-edit.",
        "count": len(cors_fps),
        "fingerprints": sorted(cors_fps),
        "findings": {fp: cors_fps[fp] for fp in sorted(cors_fps)},
    }, indent=2) + "\n")
    print(f"security_scan: baselines updated — {len(bandit_fps)} bandit HIGH, "
          f"{len(secret_fps)} secret(s), {len(cors_fps)} wildcard-CORS absorbed.")
    return 0


def scan(root: Path) -> int:
    """Scan; return 1 if any NEW finding vs baseline, else 0."""
    _check_detect_secrets_version()
    bandit_fps = _bandit_fingerprints(root)
    secret_fps = _secret_fingerprints(root)
    cors_fps = _cors_fingerprints(root)
    bandit_base = _load_bandit_baseline(root)
    secret_base = _load_secret_baseline(root)
    cors_base = _load_cors_baseline(root)

    new_bandit = {fp: v for fp, v in bandit_fps.items() if fp not in bandit_base}
    new_secrets = {fp: v for fp, v in secret_fps.items() if fp not in secret_base}
    new_cors = {fp: v for fp, v in cors_fps.items() if fp not in cors_base}

    if not new_bandit and not new_secrets and not new_cors:
        print("security_scan: PASS — no new HIGH findings, secrets, or wildcard CORS.")
        return 0

    print("security_scan: BLOCK — new security findings (not in baseline):\n")
    for v in new_bandit.values():
        print(f"  [bandit {v['test_id']}] {v['file']}:{v['line']} — {v['text']}")
    for v in new_secrets.values():
        print(f"  [secret {v['type']}] {v['file']}:{v['line']}")
    for v in new_cors.values():
        print(f"  [cors A4] {v['file']} — wildcard CORS ({v['locus']}); "
              f"restrict allow_origins to an explicit allowlist (SECURITY-BASELINE.md A4)")
    print("\nFix the finding, or if it is a verified false-positive, regenerate the "
          "baseline: scripts/security_scan.py --update-baseline (and justify in the commit).")
    return 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Code-security boundary gate (bandit + detect-secrets).")
    ap.add_argument("--root", default=str(REPO_ROOT),
                    help="Tree to scan (default: repo root inferred from this file).")
    ap.add_argument("--update-baseline", action="store_true",
                    help="Regenerate both baselines from the current tree state.")
    args = ap.parse_args(argv)
    root = Path(args.root).resolve()
    if not root.exists():
        _die(f"--root does not exist: {root}")
    # Fail CLOSED if the scan target is missing (LOW-1, Gate-2): _run_bandit /
    # _secret_fingerprints early-return [] when SCAN_SUBDIR is absent, which would
    # bypass the coverage guards and read as "clean" (exit 0) — silently disabling
    # the entire gate if backend/ is ever renamed or SCAN_SUBDIR drifts.
    if not (root / SCAN_SUBDIR).is_dir():
        _die(f"scan target '{SCAN_SUBDIR}' not found under {root} — the gate cannot "
             f"verify anything (fail closed). If the source tree moved, update SCAN_SUBDIR.")
    if args.update_baseline:
        return update_baseline(root)
    return scan(root)


if __name__ == "__main__":
    # exit codes: 0 passes, 1 a new finding, 2 cannot scan (_die). An uncaught error would
    # exit 1 and read as a finding, so it exits 2 too.
    try:
        sys.exit(main())
    except SystemExit:
        raise
    except BaseException as e:  # noqa: BLE001 — anything unexpected: fail closed, exit 2
        print(f"security_scan: ERROR: cannot scan: {type(e).__name__}: {str(e)[:300]}",
              file=sys.stderr)
        sys.exit(2)
