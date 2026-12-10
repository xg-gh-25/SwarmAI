"""Tests for scripts/security_scan.py — the code-security boundary gate.

Methodology: these tests drive the REAL security_scan module against REAL bandit
and detect-secrets over throwaway tmp fixtures (no mocking of the tools — the whole
point of the gate is the tools' actual behavior). Each test constructs a tiny code
tree + a baseline, then asserts the scanner's exit decision.

Key invariants proven here (the ones Gate-1 flagged as make-or-break):
  * INV1  clean tree (all findings baselined) → exit 0  (not a no-op: INV2 flips it)
  * INV2  a NEW bandit HIGH finding → exit 1 + reports file  — INCLUDING the
          BLOCKER-1 case: a 2ND same-type finding (2nd md5) in an ALREADY-baselined
          file. `bandit -b` silently suppresses this (verified exit 0); our
          finding-level diff MUST catch it. This is the test that proves we did
          NOT just delegate to `bandit -b`.
  * INV3  a NEW secret → exit 1
  * INV4  a baselined finding whose LINE MOVED (unrelated edit above it) → exit 0
          (fingerprint excludes line_number → refactor-robust)
  * INV5  the scanner never issues a `git config` write (core.hooksPath untouched —
          git-defender preserved). Static + behavioral check.
"""
from __future__ import annotations

import base64 as _b64
import hashlib as _hl
import subprocess
import sys
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
SCAN_PY = REPO_ROOT / "scripts" / "security_scan.py"

pytestmark = pytest.mark.skipif(
    not SCAN_PY.exists(), reason="security_scan.py not built yet (RED phase)"
)


def _run_scan(tmp: Path, *extra: str) -> subprocess.CompletedProcess:
    """Run the scanner rooted at tmp. Returns CompletedProcess (rc + stdout+stderr)."""
    return subprocess.run(
        [sys.executable, str(SCAN_PY), "--root", str(tmp), *extra],
        capture_output=True,
        text=True,
        timeout=120,
    )


def _make_baseline(tmp: Path) -> None:
    """Generate both baselines for the current state of tmp (the --update-baseline path)."""
    subprocess.run(
        [sys.executable, str(SCAN_PY), "--root", str(tmp), "--update-baseline"],
        capture_output=True,
        text=True,
        timeout=120,
        check=True,
    )


@pytest.fixture()
def scan_tree(tmp_path: Path) -> Path:
    """A minimal scannable tree with a `backend/` dir (scanner scopes to backend/)."""
    (tmp_path / "backend").mkdir()
    return tmp_path


# ── INV1: clean tree (everything baselined) → exit 0 ────────────────────────────
def test_inv1_clean_baselined_tree_exits_zero(scan_tree: Path):
    f = scan_tree / "backend" / "mod.py"
    f.write_text("import hashlib\nx = hashlib.md5(b'a').hexdigest()\n")
    _make_baseline(scan_tree)
    r = _run_scan(scan_tree)
    assert r.returncode == 0, f"clean baselined tree should pass. stdout={r.stdout}\nstderr={r.stderr}"


# ── INV2: NEW bandit HIGH → exit 1 (incl. the BLOCKER-1 2nd-same-type case) ─────
def test_inv2_new_high_finding_blocks(scan_tree: Path):
    f = scan_tree / "backend" / "mod.py"
    f.write_text("import hashlib\nx = hashlib.md5(b'a').hexdigest()\n")
    _make_baseline(scan_tree)
    # add a NEW, different-type HIGH: shell=True on a variable
    f.write_text(
        "import hashlib, subprocess\n"
        "x = hashlib.md5(b'a').hexdigest()\n"
        "subprocess.call('ls ' + x, shell=True)\n"
    )
    r = _run_scan(scan_tree)
    assert r.returncode == 1, f"a new HIGH finding must block. stdout={r.stdout}"
    assert "mod.py" in r.stdout


def test_inv2b_second_same_type_in_baselined_file_blocks(scan_tree: Path):
    """BLOCKER-1 regression: `bandit -b` suppresses a 2nd md5 in an already-baselined
    file (verified exit 0). Our finding-level diff MUST catch it. If this test passes
    only because we delegated to `bandit -b`, it would go GREEN wrongly → this is the
    canary that we do our own diff."""
    f = scan_tree / "backend" / "mod.py"
    f.write_text("import hashlib\nx = hashlib.md5(b'a').hexdigest()\n")
    _make_baseline(scan_tree)
    # add a SECOND md5 — SAME test-type (B324), SAME file. bandit -b misses this.
    f.write_text(
        "import hashlib\n"
        "x = hashlib.md5(b'a').hexdigest()\n"
        "y = hashlib.md5(b'THIS_IS_NEW').hexdigest()\n"
    )
    r = _run_scan(scan_tree)
    assert r.returncode == 1, (
        "a 2nd same-type HIGH in a baselined file MUST block (BLOCKER-1). "
        f"exit={r.returncode} — if 0, we regressed to bandit -b delegation. stdout={r.stdout}"
    )


def test_inv2c_identical_text_finding_collision_blocks(scan_tree: Path):
    """CRITICAL-1 (adversarial-found false-green): two DISTINCT findings with IDENTICAL
    flagged-line text (same md5 statement in two functions). A content-only fingerprint
    collides them → baselining one silently absorbs the other → a real NEW HIGH passes
    green. The occurrence-ordinal in _fingerprint must give the 2nd occurrence a distinct
    fingerprint so adding it is caught. (INV2b used different var names and missed this.)"""
    f = scan_tree / "backend" / "mod.py"
    f.write_text(
        "import hashlib\n"
        "def a(data):\n"
        "    return hashlib.md5(data).hexdigest()\n"
    )
    _make_baseline(scan_tree)
    # add a SECOND function with the byte-for-byte IDENTICAL flagged line
    f.write_text(
        "import hashlib\n"
        "def a(data):\n"
        "    return hashlib.md5(data).hexdigest()\n"
        "def evil(data):\n"
        "    return hashlib.md5(data).hexdigest()\n"
    )
    r = _run_scan(scan_tree)
    assert r.returncode == 1, (
        "a 2nd finding with IDENTICAL flagged-line text MUST block (CRITICAL-1 collision). "
        f"exit={r.returncode} — if 0, fingerprints collided and a real vuln slipped through. "
        f"stdout={r.stdout}"
    )


# ── INV3: NEW secret → exit 1 ───────────────────────────────────────────────────
def test_inv3_new_secret_blocks(scan_tree: Path):
    f = scan_tree / "backend" / "conf.py"
    f.write_text("SAFE = 'nothing here'\n")
    _make_baseline(scan_tree)
    f.write_text('AWS_KEY = "AKIAIOSFODNN7EXAMPLE"\n')
    r = _run_scan(scan_tree)
    assert r.returncode == 1, f"a new hardcoded secret must block. stdout={r.stdout}"


# ── the secrets scan reads only the tree: no network verification ────────────────
# By default detect-secrets checks a Slack webhook or Telegram token with the service and
# drops it when the service rejects it, so a placeholder passed while the network answered
# and blocked a push when it did not. The scan must give one answer, online or offline.
def test_secrets_scan_never_verifies_over_the_network(tmp_path, monkeypatch):
    mod = _load_scan_module()
    (tmp_path / "backend").mkdir()
    seen = []
    valid = ('{"version": "' + mod.EXPECTED_DETECT_SECRETS_VERSION +
             '", "plugins_used": [{"name": "SlackDetector"}], "results": {}}')

    def _spy(argv, *a, **k):
        seen.append(list(argv))
        return _FakeProc(0, valid)

    monkeypatch.setattr(mod.subprocess, "run", _spy)
    mod._secret_fingerprints(tmp_path)
    assert len(seen) == 1 and "--no-verify" in seen[0], seen


def test_placeholder_slack_webhook_blocks_whatever_slack_answers(scan_tree: Path):
    f = scan_tree / "backend" / "conf.py"
    f.write_text("SAFE = 'nothing here'\n")
    _make_baseline(scan_tree)
    # written in two parts so this test file itself holds no webhook for the scan to find
    url = "https://hooks.slack.com/services/" + "T00/B00/xxx"
    f.write_text(f'WEBHOOK_URL = "{url}"\n')
    r = _run_scan(scan_tree)
    assert r.returncode == 1 and "Slack Token" in r.stdout, r.stdout


# ── a golden-set case's validation fingerprint is not a secret; the same hex elsewhere is
def test_case_validation_fingerprint_is_not_a_secret(scan_tree: Path):
    (scan_tree / "backend" / "mod.py").write_text("SAFE = 'nothing here'\n")   # bandit needs code
    f = scan_tree / "backend" / "golden_set.yaml"
    f.write_text("- id: A\n  tier: gate\n")
    _make_baseline(scan_tree)
    f.write_text("- id: A\n  tier: gate\n  validated_by_4gate: 52cfcd83f260dfba\n")
    r = _run_scan(scan_tree)
    assert r.returncode == 0, f"a re-validated case must not block. stdout={r.stdout}"
    f.write_text("- id: A\n  tier: gate\n  validated_by_4gate: 52cfcd83f260dfba\n"
                 "  api_token: 9f86d081884c7d659a2feaa0c55ad015a3bf4f1b2b0b822cd15d6c15b0f00a08\n")
    r = _run_scan(scan_tree)
    assert r.returncode == 1, f"a hex value under any other key is still a secret. stdout={r.stdout}"


# ── INV4: baselined finding whose line MOVED → exit 0 (move-robust) ─────────────
def test_inv4_moved_baselined_finding_still_passes(scan_tree: Path):
    f = scan_tree / "backend" / "mod.py"
    f.write_text("import hashlib\nx = hashlib.md5(b'a').hexdigest()\n")
    _make_baseline(scan_tree)
    # insert an UNRELATED line ABOVE the baselined md5 — its line number shifts.
    f.write_text(
        "import hashlib\n"
        "UNRELATED = 42  # new line above\n"
        "x = hashlib.md5(b'a').hexdigest()\n"
    )
    r = _run_scan(scan_tree)
    assert r.returncode == 0, (
        "a baselined finding that only MOVED must not re-block (fingerprint must "
        f"exclude line_number). exit={r.returncode} stdout={r.stdout}"
    )


# ── INV6: missing scan target fails CLOSED (exit 2), never silent-pass ──────────
def test_inv6_missing_scan_target_fails_closed(tmp_path: Path):
    """LOW-1 (Gate-2): if the scan subdir (backend/) is absent, the scanner must
    fail CLOSED (exit 2), NOT early-return a silent PASS — otherwise a rename of the
    source tree would silently disable the whole gate."""
    # tmp_path has NO backend/ subdir
    r = _run_scan(tmp_path)
    assert r.returncode == 2, (
        f"missing scan target must fail closed (exit 2), got {r.returncode}. "
        f"stdout={r.stdout} stderr={r.stderr}"
    )


# ── INV5: scanner never writes git config (core.hooksPath / git-defender safe) ──
def test_inv5_scanner_never_writes_git_config():
    """Static guard: the scanner must never INVOKE a git-config write. git-defender
    owns core.hooksPath; a stray write would disable Amazon's own secret scanner.

    We check for an actual invocation signature, not the phrase in prose (the module
    docstring legitimately explains the constraint). A git-config write shows up as
    the token 'config' inside a subprocess arg list that also references 'git', or a
    literal 'hooksPath' write. We assert neither invocation form is present."""
    import ast

    tree = ast.parse(SCAN_PY.read_text())
    offenders: list[str] = []
    for node in ast.walk(tree):
        # The real threat is an INVOCATION: a subprocess arg list that runs
        # `git config ...`. A docstring mentioning the constraint is fine; a command
        # list is not. (Checking the invocation, not the phrase, is the point — a
        # naive substring grep flags the module docstring that explains the rule.)
        if isinstance(node, (ast.List, ast.Tuple)):
            elts = [e.value for e in node.elts
                    if isinstance(e, ast.Constant) and isinstance(e.value, str)]
            if "git" in elts and "config" in elts:
                offenders.append("subprocess arg list contains git + config")
        # also catch a single-string shell command "git config ..."
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            if "git config" in node.value and "\n" not in node.value:  # a command, not prose
                offenders.append(f"single-line git-config command: {node.value[:50]!r}")
    assert not offenders, f"scanner must not mutate git config (git-defender owns hooksPath): {offenders}"


# ── INV7: private/internal skills are excluded from scan → never baselined ──────
def test_inv7_private_skill_paths_never_enter_baseline(scan_tree: Path):
    """C041-family leak fix (run_f1fe156b): private skills (s_cmhk-*, _shared) are
    .gitignored (local-only). If the scanner walked them, their private paths would
    be baked into the git-tracked baseline's findings[].file → a private-skill-name
    LEAK on the public repo. This asserts a HIGH finding inside a private-skill dir
    does NOT appear in the generated baseline (excluded at scan-time, so the fix
    survives --update-baseline — not a hand-edit that regenerates back)."""
    priv = scan_tree / "backend" / "skills" / ("s_cmhk-" + "weekly-report")  # the real family glob
    priv.mkdir(parents=True)
    # a real HIGH×HIGH bandit finding (md5) inside the private skill
    (priv / "leak.py").write_text(
        "import hashlib\nx = hashlib.md5(b'secret').hexdigest()\n"
    )
    # and a public finding so the baseline is non-empty (proves scan ran)
    (scan_tree / "backend" / "pub.py").write_text(
        "import hashlib\ny = hashlib.md5(b'a').hexdigest()\n"
    )
    _make_baseline(scan_tree)
    bandit_bl = (scan_tree / "bandit-baseline.json").read_text()
    secrets_bl = (scan_tree / ".secrets.baseline").read_text()
    assert "s_cmhk" not in bandit_bl, "private skill path leaked into bandit baseline"
    assert "s_cmhk" not in secrets_bl, "private skill path leaked into secrets baseline"
    # sanity: the public finding IS baselined (scan genuinely ran, not empty-pass)
    assert "pub.py" in bandit_bl, "public finding missing — scan didn't cover backend/"


def test_inv7b_shared_dir_excluded(scan_tree: Path):
    """The _shared helper dir (also .gitignored) is likewise excluded."""
    shared = scan_tree / "backend" / "skills" / "_shared"
    shared.mkdir(parents=True)
    (shared / "util.py").write_text(
        "import hashlib\nz = hashlib.md5(b'x').hexdigest()\n"
    )
    (scan_tree / "backend" / "pub.py").write_text(
        "import hashlib\ny = hashlib.md5(b'a').hexdigest()\n"
    )
    _make_baseline(scan_tree)
    assert "_shared" not in (scan_tree / "bandit-baseline.json").read_text(), \
        "_shared path leaked into bandit baseline"


def test_private_skill_scope_consistent_across_all_sources():
    """P8 (Gate-2 meta-review): all THREE finding sources must honor the SAME
    private-skill scope, or a source that scans a .gitignored dir leaks its private
    path into that source's git-tracked baseline (C041). The scope lives in two
    syntaxes — BANDIT_EXCLUDES (comma-list, also used by _cors_fingerprints._is_excluded)
    and SECRETS_EXCLUDE_RE (regex) — with nothing binding them, so a future private-skill
    glob added to one could silently miss the other. This test is that binding: every
    private-skill family must be covered by BOTH."""
    import re
    mod = _load_scan_module()
    bandit_globs = set(mod.BANDIT_EXCLUDES.split(","))
    # Each private-skill family → a concrete on-disk DIR NAME the scanner would walk.
    # s_cmhk-*/s_internal-* are prefix globs (a real dir is the prefix plus a name); _shared
    # is an exact dir name. The sample path is what _cors_fingerprints/detect-secrets sees.
    families = {"s_cmhk-": "s_cmhk-" + "weekly", "s_internal-": "s_internal-" + "example", "_shared": "_shared",
                ".pytest_cache": ".pytest_cache", "__pycache__": "__pycache__"}
    for family, dirname in families.items():
        # BANDIT_EXCLUDES (also the CORS _is_excluded source): a glob 'fam*' or exact match
        covered_bandit = any(
            (g.endswith("*") and dirname.startswith(g[:-1])) or g == dirname
            for g in bandit_globs
        )
        assert covered_bandit, (
            f"{dirname} not covered by BANDIT_EXCLUDES (bandit + CORS scope): {bandit_globs}"
        )
        # SECRETS_EXCLUDE_RE (regex): a sample path under that dir must match
        sample = f"backend/skills/{dirname}/leak.py"
        assert re.search(mod.SECRETS_EXCLUDE_RE, sample), (
            f"{dirname} not covered by SECRETS_EXCLUDE_RE={mod.SECRETS_EXCLUDE_RE!r}"
        )


# ---------------------------------------------------------------------------
# RP50 fail-open regression (run_a278e1ca): the gate MUST fail CLOSED when a
# scanner tool CRASHES while still emitting valid JSON. bandit rc>=2 (config /
# internal error) and detect-secrets rc!=0 both produce parseable JSON with empty
# results — read as "clean" unless returncode is checked. RP50's own ledger traces
# to a security_scan.py fail-open incident; these force the recovery path (RP28:
# a recovery branch needs a test that MAKES it execute, not just compiles).
#
# These import the module + monkeypatch subprocess.run (the end-to-end _run_scan
# tests above can't stably construct a rc=2-with-valid-JSON crash from real tools).
# ---------------------------------------------------------------------------
import importlib.util as _ilu


def _load_scan_module():
    spec = _ilu.spec_from_file_location("_secscan_under_test", SCAN_PY)
    mod = _ilu.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class _FakeProc:
    def __init__(self, returncode, stdout, stderr=""):
        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


def test_bandit_crash_with_valid_json_fails_closed(tmp_path, monkeypatch):
    """Finding A: bandit rc=2 (internal/config error) + valid JSON + empty results
    must FAIL CLOSED (_die → SystemExit), not read as clean. rc in (0,1) = success;
    rc>=2 = crash."""
    mod = _load_scan_module()
    (tmp_path / "backend").mkdir()
    valid_empty = '{"results": [], "metrics": {"_totals": {"loc": 10}, "backend/a.py": {"loc": 10}}, "errors": []}'
    monkeypatch.setattr(mod.subprocess, "run",
                        lambda *a, **k: _FakeProc(2, valid_empty, "internal error"))
    with pytest.raises(SystemExit) as ei:
        mod._run_bandit(tmp_path)
    assert ei.value.code == 2, "bandit rc>=2 must fail closed with exit 2"


def test_bandit_success_rc_still_parses(tmp_path, monkeypatch):
    """Guard the fix's boundary: rc=0 and rc=1 are BOTH success (must NOT _die)."""
    mod = _load_scan_module()
    (tmp_path / "backend").mkdir()
    valid = '{"results": [], "metrics": {"_totals": {"loc": 10}, "backend/a.py": {"loc": 10}}, "errors": []}'
    for rc in (0, 1):
        monkeypatch.setattr(mod.subprocess, "run",
                            lambda *a, **k: _FakeProc(rc, valid))
        assert mod._run_bandit(tmp_path) == [], f"rc={rc} is success, must not die"


def test_detect_secrets_crash_with_valid_json_fails_closed(tmp_path, monkeypatch):
    """Finding A (ds half): detect-secrets rc!=0 + valid JSON must fail closed."""
    mod = _load_scan_module()
    (tmp_path / "backend").mkdir()
    # NOTE: detect-secrets JSON has NO filelist/files-scanned field (verified: keys are
    # version/plugins_used/filters_used/results/generated_at only) — so files-scanned>0
    # is unassertable; the rc check + bandit's loc>0 guard over the same subtree is the
    # coverage floor. This fixture mirrors the REAL shape (no invented field).
    valid = ('{"version": "' + mod.EXPECTED_DETECT_SECRETS_VERSION +
             '", "plugins_used": [{"name": "Base64HighEntropyString"}], "results": {}}')
    monkeypatch.setattr(mod.subprocess, "run",
                        lambda *a, **k: _FakeProc(2, valid, "boom"))
    with pytest.raises(SystemExit) as ei:
        mod._secret_fingerprints(tmp_path)
    assert ei.value.code == 2, "detect-secrets rc!=0 must fail closed"


# ═══════════════════════════════════════════════════════════════════════════════
# A4 WILDCARD-CORS regression gate (SECURITY-BASELINE.md A4 — the review-only rule
# earning a machine gate). The scanner grows a 3rd finding source (AST-based, no
# bandit HIGH check exists for CORS). Tests mirror INV1/INV2: a NEW wildcard blocks,
# a baselined wildcard passes, a computed (variable) allow_origins is NOT flagged.
# ═══════════════════════════════════════════════════════════════════════════════
_CORS_WILDCARD_APP = (
    "from fastapi.middleware.cors import CORSMiddleware\n"
    "app.add_middleware(CORSMiddleware, allow_origins=['*'], allow_credentials=True)\n"
)
_CORS_SAFE_APP = (
    "from fastapi.middleware.cors import CORSMiddleware\n"
    "cors_origins = ['https://example.com']\n"
    "app.add_middleware(CORSMiddleware, allow_origins=cors_origins, allow_credentials=True)\n"
)


def test_cors_new_wildcard_blocks(scan_tree: Path):
    """AC1: a NEWLY-introduced literal `allow_origins=['*']` must BLOCK (exit 1).
    bandit has no HIGH CORS check → without this gate the wildcard ships silently."""
    f = scan_tree / "backend" / "server.py"
    f.write_text(_CORS_SAFE_APP)          # clean starting state
    _make_baseline(scan_tree)
    f.write_text(_CORS_WILDCARD_APP)      # regression: wildcard introduced
    r = _run_scan(scan_tree)
    assert r.returncode == 1, (
        f"a newly-introduced wildcard CORS origin must block. exit={r.returncode} "
        f"stdout={r.stdout} stderr={r.stderr}"
    )
    assert "server.py" in r.stdout and "cors" in r.stdout.lower(), (
        f"BLOCK output must name the CORS finding + file. stdout={r.stdout}"
    )


def test_cors_variable_origins_not_flagged(scan_tree: Path):
    """AC1 (no-false-positive half): the REAL backend/main.py shape —
    `allow_origins=cors_origins` (a Name node, computed at runtime) — must NOT be
    flagged. A static gate can only prove a LITERAL wildcard; the computed case is
    the reviewer's job (F004: a gate that false-flags the safe real config gets
    disabled)."""
    f = scan_tree / "backend" / "server.py"
    f.write_text(_CORS_SAFE_APP)
    r = _run_scan(scan_tree)   # no baseline needed — nothing should be found
    assert r.returncode == 0, (
        f"a computed allow_origins=variable must NOT be flagged (only literal '*'). "
        f"exit={r.returncode} stdout={r.stdout}"
    )


def test_cors_baselined_wildcard_passes(scan_tree: Path):
    """AC3: a PRE-EXISTING (baselined) wildcard is absorbed and does NOT re-block,
    but a SECOND, distinct wildcard site introduced afterwards DOES block — the
    finding-level diff, same as bandit/secrets."""
    f = scan_tree / "backend" / "server.py"
    f.write_text(_CORS_WILDCARD_APP)
    _make_baseline(scan_tree)             # wildcard is now baselined
    assert _run_scan(scan_tree).returncode == 0, "baselined wildcard must not re-block"
    # add a SECOND wildcard site in a different file → NEW finding, must block
    (scan_tree / "backend" / "other.py").write_text(_CORS_WILDCARD_APP)
    r = _run_scan(scan_tree)
    assert r.returncode == 1, (
        f"a 2nd, non-baselined wildcard site must block (finding-level diff). "
        f"exit={r.returncode} stdout={r.stdout}"
    )
    assert "other.py" in r.stdout, f"the NEW site must be named. stdout={r.stdout}"


def test_cors_regex_catchall_blocks(scan_tree: Path):
    """AC1 (Gate-1 caveat #1): `allow_origin_regex='.*'` is a wildcard too — a
    catch-all regex reflects every Origin. The list-only matcher would MISS it;
    the gate must flag known catch-all regex patterns."""
    f = scan_tree / "backend" / "server.py"
    f.write_text(_CORS_SAFE_APP)
    _make_baseline(scan_tree)
    f.write_text(
        "from fastapi.middleware.cors import CORSMiddleware\n"
        "app.add_middleware(CORSMiddleware, allow_origin_regex='.*', allow_credentials=True)\n"
    )
    r = _run_scan(scan_tree)
    assert r.returncode == 1, (
        f"a catch-all allow_origin_regex ('.*') must block. exit={r.returncode} "
        f"stdout={r.stdout}"
    )


def test_cors_tuple_wildcard_blocks(scan_tree: Path):
    """AC1 (Gate-1 rec #3): `allow_origins=('*',)` (a tuple) is just as exploitable
    as a list — the matcher must handle ast.Tuple, not only ast.List."""
    f = scan_tree / "backend" / "server.py"
    f.write_text(_CORS_SAFE_APP)
    _make_baseline(scan_tree)
    f.write_text(
        "from fastapi.middleware.cors import CORSMiddleware\n"
        "app.add_middleware(CORSMiddleware, allow_origins=('*',), allow_credentials=True)\n"
    )
    r = _run_scan(scan_tree)
    assert r.returncode == 1, (
        f"a tuple wildcard allow_origins=('*',) must block. exit={r.returncode} "
        f"stdout={r.stdout}"
    )


def test_cors_set_wildcard_blocks(scan_tree: Path):
    """AC1 (Gate-2 adversarial finding): `allow_origins={'*'}` (a SET literal) is a
    functional Starlette wildcard — CORSMiddleware tests `"*" in allow_origins`, and a
    set supports `in`. The matcher must handle ast.Set, not only List/Tuple, or a
    credentialed wildcard ships green."""
    f = scan_tree / "backend" / "server.py"
    f.write_text(_CORS_SAFE_APP)
    _make_baseline(scan_tree)
    f.write_text(
        "from fastapi.middleware.cors import CORSMiddleware\n"
        "app.add_middleware(CORSMiddleware, allow_origins={'*'}, allow_credentials=True)\n"
    )
    r = _run_scan(scan_tree)
    assert r.returncode == 1, (
        f"a set-literal wildcard allow_origins={{'*'}} must block. exit={r.returncode} "
        f"stdout={r.stdout}"
    )


def test_cors_private_internal_skill_not_baselined(scan_tree: Path):
    """C041-family leak (Gate-2 adversarial finding): s_internal-* skills are
    .gitignored (present on disk, absent from git). If the CORS walk scanned them, a
    wildcard inside one would bake its PRIVATE path into the git-tracked cors-baseline.json
    → a private Amazon-internal skill-name LEAK on the public repo. This asserts a
    wildcard inside s_internal-* does NOT enter the baseline (excluded at scan-time),
    while a public one DOES (scan genuinely ran)."""
    priv = scan_tree / "backend" / "skills" / ("s_internal-" + "example-cr")
    priv.mkdir(parents=True)
    (priv / "dev.py").write_text(
        "from fastapi.middleware.cors import CORSMiddleware\n"
        "app.add_middleware(CORSMiddleware, allow_origins=['*'])\n"
    )
    (scan_tree / "backend" / "pub.py").write_text(_CORS_WILDCARD_APP)
    _make_baseline(scan_tree)
    cors_bl = (scan_tree / "cors-baseline.json").read_text()
    assert "s_internal" not in cors_bl, "private s_internal-* path leaked into cors baseline"
    assert "pub.py" in cors_bl, "public wildcard missing — CORS scan didn't cover backend/"


def test_cors_unparseable_file_does_not_silence_tree(scan_tree: Path):
    """AC2 (fail-closed): a syntactically-broken .py must NOT make the CORS walk
    silently clean the whole tree. A real wildcard in a SIBLING valid file must
    still block. (The broken file is skipped-with-stderr; bandit is the syntax gate.)"""
    (scan_tree / "backend" / "broken.py").write_text("def (:\n  this is not python\n")
    (scan_tree / "backend" / "server.py").write_text(_CORS_WILDCARD_APP)
    # no baseline → the wildcard in server.py is a new finding
    r = _run_scan(scan_tree)
    assert r.returncode == 1, (
        f"an unparseable sibling must not silence a real wildcard finding. "
        f"exit={r.returncode} stdout={r.stdout} stderr={r.stderr}"
    )


def test_cors_baseline_file_is_written(scan_tree: Path):
    """AC3: --update-baseline writes a cors baseline file alongside the other two,
    so the CORS diff has a persistent, git-trackable baseline (empty = clean is the
    desirable steady state; any new wildcard then blocks)."""
    (scan_tree / "backend" / "server.py").write_text(_CORS_SAFE_APP)
    _make_baseline(scan_tree)
    # a cors baseline must exist after --update-baseline (name asserted via the module)
    mod = _load_scan_module()
    cors_bl = scan_tree / mod.CORS_BASELINE
    assert cors_bl.exists(), f"{mod.CORS_BASELINE} must be written by --update-baseline"


# ── INV8: a file git ignores and does not track is out of scope; a tracked one is not ──
_LOCAL_ONLY = (
    'import hashlib\n'
    'AWS_KEY = "AKIAIOSFODNN7EXAMPLE"\n'
    'x = hashlib.md5(b"a").hexdigest()\n'
    'app.add_middleware(CORSMiddleware, allow_origins=["*"])\n'
)


def _git(tmp: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(tmp), "-c", "user.email=t@t", "-c", "user.name=t", *args],
                   check=True, capture_output=True, text=True)


def test_inv8_gitignored_untracked_file_is_not_scanned(scan_tree: Path):
    """A gitignored local file (a .env, a private skill) can never be committed: no
    bandit, secret or CORS finding in it blocks, and its path never enters a baseline."""
    _git(scan_tree, "init", "-q")
    (scan_tree / ".gitignore").write_text("backend/local_only.py\n")
    (scan_tree / "backend" / "conf.py").write_text("SAFE = 'nothing here'\n")
    _make_baseline(scan_tree)
    (scan_tree / "backend" / "local_only.py").write_text(_LOCAL_ONLY)
    r = _run_scan(scan_tree)
    assert r.returncode == 0, f"a gitignored file must not block. stdout={r.stdout}"
    _make_baseline(scan_tree)
    for name in (".secrets.baseline", "bandit-baseline.json", "cors-baseline.json"):
        assert "local_only" not in (scan_tree / name).read_text(), name


def test_inv8b_tracked_file_is_scanned_even_when_an_ignore_rule_matches(scan_tree: Path):
    """A file committed before its ignore rule was added is still in the repo: it stays
    in scope (the 'gitignore is not retroactive' leak)."""
    _git(scan_tree, "init", "-q")
    f = scan_tree / "backend" / "leak.py"
    f.write_text("SAFE = 'nothing here'\n")
    _git(scan_tree, "add", "backend/leak.py")
    _git(scan_tree, "commit", "-q", "-m", "x")
    (scan_tree / ".gitignore").write_text("backend/leak.py\n")
    _make_baseline(scan_tree)
    f.write_text(_LOCAL_ONLY)
    r = _run_scan(scan_tree)
    assert r.returncode == 1, f"a tracked file must still be scanned. stdout={r.stdout}"
    for kind in ("[bandit", "[secret", "[cors"):
        assert kind in r.stdout, (kind, r.stdout)


# ── content hashes (provenance digests, upstream pins, SRI) are not secrets; the same
#    values in any other shape still are. The values are made here, not written out: a
#    literal digest in this file would itself be a scan finding.
_HEX64 = _hl.sha256(b"content").hexdigest()
_HEX40 = _hl.sha1(b"content").hexdigest()
_SHA384 = "sha384-" + _b64.b64encode(_hl.sha384(b"content").digest()).decode()


def test_content_hashes_are_not_secrets(scan_tree: Path):
    (scan_tree / "backend" / "mod.py").write_text("SAFE = 'nothing here'\n")   # bandit needs code
    prov = scan_tree / "backend" / "PROVENANCE.json"
    guide = scan_tree / "backend" / "guide.md"
    prov.write_text('{"files": []}\n')
    guide.write_text("# A guide\n")
    _make_baseline(scan_tree)
    prov.write_text('{\n  "sources": [{\n    "commit": "' + _HEX40 + '",\n'
                    '    "license": "Apache-2.0"\n  }],\n  "files": [{\n    "localPath": "a.md",\n'
                    f'    "sha256": "{_HEX64}"\n  }}]\n}}\n')
    guide.write_text(f'<script\n  src="https://cdn.example/x.js"\n  integrity="{_SHA384}"\n'
                     f'  crossorigin="anonymous"></script>\n\n```js\n  integrity: \'{_SHA384}\',\n```\n')
    r = _run_scan(scan_tree)
    assert r.returncode == 0, f"digests, pins and SRI values must not block. stdout={r.stdout}"
    # the same digest and pin lines in a file not named PROVENANCE.json are still secrets
    other = scan_tree / "backend" / "settings.json"
    for line in (f'    "commit": "{_HEX40}"', f'    "sha256": "{_HEX64}"'):
        other.write_text('{\n' + line + '\n}\n')
        r = _run_scan(scan_tree)
        assert r.returncode == 1 and "backend/settings.json:2" in r.stdout, \
            f"a digest-shaped line outside PROVENANCE.json is scanned: {line!r}. stdout={r.stdout}"
    other.unlink()
    # the same 64 hex under another key is still a secret
    prov.write_text('{\n  "files": [{\n' f'    "token": "{_HEX64}"\n' '  }]\n}\n')
    r = _run_scan(scan_tree)
    assert r.returncode == 1, f"a hex value under any other key is still a secret. stdout={r.stdout}"
    # a sha256 field of another length is not a digest
    prov.write_text('{\n  "files": [{\n' f'    "sha256": "{_HEX64}ab"\n' '  }]\n}\n')
    r = _run_scan(scan_tree)
    assert r.returncode == 1, f"a sha256 field that is not 64 hex is scanned. stdout={r.stdout}"
    # a secret on the line beside a digest is still a secret
    prov.write_text('{\n  "files": [{\n' f'    "sha256": "{_HEX64}",\n'
                    '    "key": "AKIAIOSFODNN7EXAMPLE"\n  }]\n}\n')
    r = _run_scan(scan_tree)
    assert r.returncode == 1, f"a secret beside a digest is still a secret. stdout={r.stdout}"
    # an integrity value inside a longer line is still scanned: text before it, or after it
    prov.write_text('{"files": []}\n')
    for line in (f'  token = "{_HEX64}"; integrity="{_SHA384}"\n',
                 f'  integrity="{_SHA384}" token="{_HEX64}"\n'):
        guide.write_text(line)
        r = _run_scan(scan_tree)
        # the token beside it is reported itself (detect-secrets judges each finding of a
        # line against the exclusion, so a too-wide rule would drop exactly this one)
        assert r.returncode == 1 and "Hex High Entropy String] backend/guide.md:1" in r.stdout, \
            f"an integrity value inside a longer line is scanned: {line!r}. stdout={r.stdout}"


def test_media_tools_pins_are_not_secrets(scan_tree: Path):
    """The media tools' pins.json and manifest.json: their digest, commit and key-fingerprint lines pass; the
    same lines in any other file, and a hex value under another key in these files, are still secrets."""
    (scan_tree / "backend" / "mod.py").write_text("SAFE = 'nothing here'\n")
    data = scan_tree / "backend" / "core" / "media_tools_data"
    data.mkdir(parents=True)
    _make_baseline(scan_tree)
    body = ('{\n "ffmpeg": {\n  "sha256": "' + _HEX64 + '",\n  "signature_sha256": "' + _HEX64 + '",\n'
            '  "key_fingerprint": "' + _HEX40.upper() + '"\n },\n "x264": {\n  "commit": "' + _HEX40 + '"\n }\n}\n')
    manifest = ('{\n "targets": {\n  "linux-arm64": {\n   "sha256": "' + _HEX64 + '",\n   "x264_commit": "'
                + _HEX40 + '"\n  }\n }\n}\n')
    (data / "pins.json").write_text(body)
    (data / "manifest.json").write_text(manifest)
    r = _run_scan(scan_tree)
    assert r.returncode == 0, f"the media tools' pins must not block. stdout={r.stdout}"
    other = scan_tree / "backend" / "core" / "other.json"
    other.write_text(body)
    r = _run_scan(scan_tree)
    assert r.returncode == 1 and "backend/core/other.json" in r.stdout, f"the same lines elsewhere are scanned. {r.stdout}"
    other.unlink()
    (data / "manifest.json").write_text('{\n "targets": {\n  "token": "' + _HEX64 + '"\n }\n}\n')
    r = _run_scan(scan_tree)
    assert r.returncode == 1, f"a hex value under another key is still a secret. stdout={r.stdout}"


def test_the_hash_exclusions_match_whole_lines_only():
    """The rule itself, line by line: a hash shape on a line of its own is skipped; the
    same shape with anything before or after it on the line is not."""
    import importlib.util
    import re
    spec = importlib.util.spec_from_file_location("security_scan_mod", SCAN_PY)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    rule = re.compile(mod.SECRETS_EXCLUDE_LINES_RE)
    digest = mod.PROVENANCE_DIGEST_LINE_RE
    digests = [f'    "sha256": "{_HEX64}",', f'      "commit": "{"a" * 40}"']
    not_digests = [f'    "token": "{_HEX64}",', f'    "sha256": "{_HEX64}", "key": "x"',
                   f'    "sha256": "{_HEX64.upper()}"', f'    "commit": "{"a" * 41}"',
                   f'    "sha256": "{_HEX64}" "x"']
    assert [x for x in digests if not digest.match(x)] == []
    assert [x for x in not_digests if digest.match(x)] == []
    # the file-blind line rule no longer skips digest lines: only PROVENANCE.json does
    assert [x for x in digests if rule.search(x)] == []
    skipped = [f'  integrity="{_SHA384}"', f"  integrity: '{_SHA384}',", f'    integrity("{_SHA384}")',
               '  validated_by_4gate: 52cfcd83f260dfba']
    kept = [f'    "token": "{_HEX64}",', f'    "sha256": "{_HEX64}", "key": "x"',
            f'  integrity="{_SHA384}" token="{_HEX64}"', f'  x = 1; integrity="{_SHA384}"',
            f'  integrity="{_SHA384[:-1]}"', f'    "sha256": "{_HEX64.upper()}"']
    assert [x for x in skipped if not rule.search(x)] == []
    assert [x for x in kept if rule.search(x)] == []



def test_a_bandit_file_in_the_scanned_tree_switches_nothing_off(tmp_path):
    """The tree being scanned cannot configure bandit: a `.bandit` anywhere under the
    target (bandit walks it for one) that skips the shell test does not hide the finding
    (``--ini`` is the empty os.devnull). Real bandit, a throwaway tree."""
    mod = _load_scan_module()
    (tmp_path / "backend" / "sub").mkdir(parents=True)
    (tmp_path / "backend" / "x.py").write_text(
        "import subprocess\nsubprocess.call(input(), shell=True)\n")
    (tmp_path / "backend" / "sub" / ".bandit").write_text("[bandit]\nskips = B602,B604\n")
    assert "B602" in {r["test_id"] for r in mod._run_bandit(tmp_path)}


def test_an_unexpected_error_exits_2_not_1(scan_tree: Path):
    """The [ship] scans convention (core/ship_engine, Floor 3): 1 is a new finding, 2
    cannot scan. A baseline of the wrong shape is no finding: the error must not exit 1."""
    (scan_tree / "backend" / "mod.py").write_text("x = 1\n")
    _make_baseline(scan_tree)
    (scan_tree / "bandit-baseline.json").write_text("[]\n")
    r = _run_scan(scan_tree)
    assert r.returncode == 2, f"stdout={r.stdout}\nstderr={r.stderr}"
    assert "cannot scan" in r.stderr
