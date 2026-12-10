"""Tests for scripts/ship_range_scan.py: SHIP's exposure scan of every commit in a range.

Method: real git repositories in tmp_path, the real script run as SHIP runs it (its own
process, cwd the scanned tree, the range as its argument). The fake secrets and internal
names are assembled at run time, so this file itself carries none for a scan to find.

Questions answered:
- a secret outside backend/ (desktop/), one added and removed again inside the range, one in
  a commit message, and one on a merged side branch are caught; the value is never printed;
- a scan that cannot run (not a range, an unknown commit) exits 2, never 0;
- an internal name in an added line is caught (home path, internal host, private skill, the
  person's own term), the person's term is never printed, a missing terms file holds when it
  is required, and text already in the repository is not reported;
- the internal toolkit's terms.txt is merged with the person's list, is never required, and
  an invalid one stops the scan;
- a public digest is not a secret; a fingerprint in the repository's allowlist passes; an
  inline allowlist pragma on a line the range adds never counts (only the allowlist file does);
- a made-up account number of no placeholder shape and an internal host added by a range are
  refused, the same range without them passes; without its rules module the scan exits 2;
- ``--tree`` reports every hit in a tracked file (a planted synthetic term, a host, a number)
  as path:line and rule, never the text, and the allowlist clears it.
"""
from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ship_range_scan.py"
# assembled, never written whole in this file
AWS_KEY = "AKIA" + "Q3VZ7K2M9P4T6W8X"
TERM = "Globex" + " Widgets"
HOME_PATH = "/Us" + "ers/jsmith/work/notes.txt"
HOST = "build1.corp." + "globex.com"
SKILL = "s_internal" + "-crm-sync"


def _g(cwd, *a):
    return subprocess.run(["git", "-C", str(cwd), *a], check=True, capture_output=True,
                          text=True).stdout.strip()


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(k, v)
    r = tmp_path / "repo"
    subprocess.run(["git", "init", "-q", "-b", "main", str(r)], check=True)
    (r / "README.md").write_text("hello\n")
    _g(r, "add", "-A")
    _g(r, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "init")
    return r


def _commit(repo, files, message="change"):
    for path, text in files.items():
        p = repo / path
        if text is None:
            p.unlink()
            continue
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(text)
    _g(repo, "add", "-A")
    _g(repo, "-c", "core.hooksPath=/dev/null", "commit", "-qm", message)
    return _g(repo, "rev-parse", "HEAD")


def _scan(repo, *args, env=None):
    e = {k: v for k, v in os.environ.items()
         if k not in ("SWARM_INTERNAL_TERMS_FILE", "SWARM_DATA_DIR", "SWARM_INTERNAL_TOOLKIT_DIR")}
    e["SWARM_INTERNAL_TOOLKIT_DIR"] = str(repo.parent / "no-toolkit")   # never this machine's
    e.update(env or {})
    return subprocess.run([sys.executable, str(SCRIPT), *args], cwd=str(repo), env=e,
                          capture_output=True, text=True, timeout=120)


# ── secrets ─────────────────────────────────────────────────────────────────

def test_secret_in_desktop_is_caught(repo):
    base = _g(repo, "rev-parse", "HEAD")
    tip = _commit(repo, {"desktop/src/config.ts": f'export const awsKey = "{AWS_KEY}";\n'})
    p = _scan(repo, "secrets", f"{base}..{tip}")
    assert p.returncode == 1, p.stdout + p.stderr
    assert f"{tip[:12]} desktop/src/config.ts:1 AWS Access Key" in p.stdout
    assert AWS_KEY not in p.stdout + p.stderr


def test_secret_added_then_removed_in_range_is_caught(repo):
    base = _g(repo, "rev-parse", "HEAD")
    leak = _commit(repo, {"docs/setup.md": f"key: {AWS_KEY}\n"}, "add setup notes")
    tip = _commit(repo, {"docs/setup.md": None}, "drop setup notes")
    assert _g(repo, "diff", base, tip) == ""                  # the end trees are identical
    p = _scan(repo, "secrets", f"{base}..{tip}")
    assert p.returncode == 1 and f"{leak[:12]} docs/setup.md:1" in p.stdout


def test_secret_in_commit_message_is_caught(repo):
    base = _g(repo, "rev-parse", "HEAD")
    tip = _commit(repo, {"notes.txt": "x\n"}, f"wire the client\n\nused {AWS_KEY} to test it")
    p = _scan(repo, "secrets", f"{base}..{tip}")
    assert p.returncode == 1 and "<commit message and author>:" in p.stdout
    assert AWS_KEY not in p.stdout + p.stderr


def test_secret_on_a_merged_side_branch_is_caught(repo):
    base = _g(repo, "rev-parse", "HEAD")
    _g(repo, "checkout", "-q", "-b", "side")
    side = _commit(repo, {"hive/env.sh": f"export K={AWS_KEY}\n"})
    _g(repo, "checkout", "-q", "main")
    _commit(repo, {"other.txt": "o\n"})
    _g(repo, "-c", "core.hooksPath=/dev/null", "merge", "-q", "--no-ff", "-m", "merge", "side")
    tip = _g(repo, "rev-parse", "HEAD")
    p = _scan(repo, "secrets", f"{base}..{tip}")
    assert p.returncode == 1 and f"{side[:12]} hive/env.sh:1" in p.stdout
    assert f"{tip[:12]} hive/env.sh" not in p.stdout          # the merge repeats nothing


def test_secret_scan_fails_closed_on_a_bad_range(repo):
    tip = _g(repo, "rev-parse", "HEAD")
    for rng in ("0" * 40 + ".." + tip, tip, "--all"):
        p = _scan(repo, "secrets", rng)
        assert p.returncode == 2, (rng, p.stdout, p.stderr)
        assert "nothing passes" in p.stderr or rng.startswith("-")   # an option: argparse's 2


def test_a_public_digest_is_not_a_secret_and_the_allowlist_clears_a_finding(repo):
    base = _g(repo, "rev-parse", "HEAD")
    digest = "".join("0123456789abcdef"[(i * 7 + 3) % 16] for i in range(64))
    tip = _commit(repo, {"desktop/fixture.json": f'{{"sha256": "{digest}"}}\n'})
    assert _scan(repo, "secrets", f"{base}..{tip}").returncode == 0
    tip = _commit(repo, {"desktop/b.ts": f'const awsKey = "{AWS_KEY}";\n'})
    p = _scan(repo, "secrets", f"{base}..{tip}")
    assert p.returncode == 1
    fp = p.stdout.split(" fp ")[1].split()[0]
    tip = _commit(repo, {".swarmai/range-scan-allowlist.txt": f"{fp}  # test fixture, not a key\n"})
    assert _scan(repo, "secrets", f"{base}..{tip}").returncode == 0


# ── internal terms ──────────────────────────────────────────────────────────

def _terms_file(tmp_path, text):
    f = tmp_path / "terms.txt"
    f.write_text(text)
    return {"SWARM_INTERNAL_TERMS_FILE": str(f)}


def test_internal_term_in_added_line_is_caught(repo, tmp_path):
    env = _terms_file(tmp_path, "# my internal names\n" + TERM + "\nre:acme[-_ ]?svc\n")
    base = _g(repo, "rev-parse", "HEAD")
    tip = _commit(repo, {"docs/a.md": "\n".join([
        f"see {HOME_PATH}", f"ssh {HOST}", f"use {SKILL}", f"for {TERM.lower()}",
        "calls ACME_svc", "plain line"]) + "\n"}, f"talk to {TERM}")
    p = _scan(repo, "terms", "--require-terms-file", f"{base}..{tip}", env=env)
    assert p.returncode == 1, p.stdout + p.stderr
    out = p.stdout
    assert f"{tip[:12]} docs/a.md:1 home-directory-path" in out
    assert "docs/a.md:2 internal-hostname" in out
    assert "docs/a.md:3 private-skill-name" in out
    assert "docs/a.md:4 internal-term(terms-file-line-2)" in out
    assert "docs/a.md:5 internal-term(terms-file-line-3)" in out
    assert "docs/a.md:6" not in out
    assert "<commit message and author>:3 internal-term(terms-file-line-2)" in out
    assert TERM.lower() not in (out + p.stderr).lower()       # the person's term is never printed


def test_placeholders_and_example_hosts_are_not_internal(repo, tmp_path):
    base = _g(repo, "rev-parse", "HEAD")
    tip = _commit(repo, {"docs/b.md": "\n".join([
        "/Us" + "ers/<you>/x", "/ho" + "me/alice/x", "$HOME/x", "/Us" + "ers/a/x",
        "https://git.corp." + "example/x", "db.internal", "printer.local"]) + "\n"})
    p = _scan(repo, "terms", f"{base}..{tip}", env=_terms_file(tmp_path, ""))
    assert p.returncode == 0, p.stdout


def test_missing_terms_file_holds(repo, tmp_path):
    base = _g(repo, "rev-parse", "HEAD")
    tip = _commit(repo, {"a.txt": "clean\n"})
    missing = {"SWARM_INTERNAL_TERMS_FILE": str(tmp_path / "nope.txt")}
    p = _scan(repo, "terms", "--require-terms-file", f"{base}..{tip}", env=missing)
    assert p.returncode == 2 and str(tmp_path / "nope.txt") in p.stderr
    # the data directory is the default place (SHIP sets SWARM_DATA_DIR for every scan)
    data = tmp_path / "data"
    data.mkdir()
    p = _scan(repo, "terms", "--require-terms-file", f"{base}..{tip}", env={"SWARM_DATA_DIR": str(data)})
    assert p.returncode == 2 and str(data / "internal-terms.txt") in p.stderr
    (data / "internal-terms.txt").write_text("")
    p = _scan(repo, "terms", "--require-terms-file", f"{base}..{tip}", env={"SWARM_DATA_DIR": str(data)})
    assert p.returncode == 0, p.stderr
    # without the flag a missing file means the generic patterns only
    assert _scan(repo, "terms", f"{base}..{tip}", env=missing).returncode == 0
    (data / "internal-terms.txt").write_text("re:(\n")         # not a valid expression
    p = _scan(repo, "terms", f"{base}..{tip}", env={"SWARM_DATA_DIR": str(data)})
    assert p.returncode == 2


def test_the_toolkit_terms_are_merged_with_the_persons_own(repo, tmp_path):
    toolkit = tmp_path / "toolkit"
    toolkit.mkdir()
    team = "Initech" + " Ledger"
    (toolkit / "terms.txt").write_text("# team names\n" + team + "\n")
    env = {**_terms_file(tmp_path, TERM + "\n"), "SWARM_INTERNAL_TOOLKIT_DIR": str(toolkit)}
    base = _g(repo, "rev-parse", "HEAD")
    tip = _commit(repo, {"docs/c.md": f"for {TERM}\nfor {team}\nplain\n"})
    p = _scan(repo, "terms", "--require-terms-file", f"{base}..{tip}", env=env)
    assert p.returncode == 1, p.stdout + p.stderr
    assert "docs/c.md:1 internal-term(terms-file-line-1)" in p.stdout
    assert "docs/c.md:2 internal-term(toolkit-terms-line-2)" in p.stdout
    assert "docs/c.md:3" not in p.stdout
    assert team.lower() not in (p.stdout + p.stderr).lower()
    # the data directory's internal/ is the default place
    data = tmp_path / "data"
    (data / "internal").mkdir(parents=True)
    (data / "internal-terms.txt").write_text("")
    (data / "internal" / "terms.txt").write_text(team + "\n")
    e = {"SWARM_DATA_DIR": str(data), "SWARM_INTERNAL_TOOLKIT_DIR": ""}
    p = _scan(repo, "terms", "--require-terms-file", f"{base}..{tip}", env=e)
    assert p.returncode == 1 and "toolkit-terms-line-1" in p.stdout, p.stdout + p.stderr


def test_no_toolkit_terms_is_fine_and_an_invalid_one_stops_the_scan(repo, tmp_path):
    base = _g(repo, "rev-parse", "HEAD")
    tip = _commit(repo, {"a.txt": "clean\n"})
    env = _terms_file(tmp_path, "")
    assert _scan(repo, "terms", "--require-terms-file", f"{base}..{tip}", env=env).returncode == 0
    toolkit = tmp_path / "toolkit"
    toolkit.mkdir()
    (toolkit / "terms.txt").write_text("re:(\n")
    p = _scan(repo, "terms", f"{base}..{tip}", env={**env, "SWARM_INTERNAL_TOOLKIT_DIR": str(toolkit)})
    assert p.returncode == 2 and "nothing passes" in p.stderr


def test_existing_text_is_not_reported(repo, tmp_path):
    env = _terms_file(tmp_path, TERM + "\n")
    _commit(repo, {"old.md": f"{TERM} and {HOME_PATH}\n"})
    base = _g(repo, "rev-parse", "HEAD")
    tip = _commit(repo, {"old.md": f"{TERM} and {HOME_PATH}\nan unrelated new line\n"})
    p = _scan(repo, "terms", "--require-terms-file", f"{base}..{tip}", env=env)
    assert p.returncode == 0, p.stdout


# ── review round 1: what the diff reader must never skip ────────────────────

def test_a_non_ascii_file_name_is_read(repo):
    base = _g(repo, "rev-parse", "HEAD")
    name = "docs/文档.md"                          # a file name git octal-quotes
    tip = _commit(repo, {name: f"key {AWS_KEY}\n", 'docs/a "q".md': f"key {AWS_KEY}\n"})
    p = _scan(repo, "secrets", f"{base}..{tip}")
    assert p.returncode == 1 and f"{name}:1" in p.stdout and 'docs/a "q".md:1' in p.stdout


def test_an_added_line_starting_with_plus_signs_is_content(repo):
    base = _g(repo, "rev-parse", "HEAD")
    tip = _commit(repo, {"n.txt": "a\n++ b/other.txt\n+++ x\n" + f"key {AWS_KEY}\n"})
    p = _scan(repo, "secrets", f"{base}..{tip}")
    assert p.returncode == 1 and f"{tip[:12]} n.txt:4" in p.stdout


def test_an_inline_allowlist_on_an_added_line_never_counts(repo):
    """The range adds every line this scan reads, so a pragma there is the range's own say:
    the finding stands, whether the tip still holds the line or not, on the line or above it."""
    base = _g(repo, "rev-parse", "HEAD")
    marked = f'KEY = "{AWS_KEY}"  # pragma: ' + "allowlist secret\n"
    leak = _commit(repo, {"desktop/k.py": marked})
    p = _scan(repo, "secrets", f"{base}..{leak}")
    assert p.returncode == 1 and f"{leak[:12]} desktop/k.py:1" in p.stdout, p.stdout + p.stderr
    tip = _commit(repo, {"desktop/k.py": None})
    p = _scan(repo, "secrets", f"{base}..{tip}")
    assert p.returncode == 1 and f"{leak[:12]} desktop/k.py:1" in p.stdout   # history only
    above = "# pragma: " + "allowlist nextline secret\n" + f'KEY = "{AWS_KEY}"\n'
    nxt = _commit(repo, {"desktop/n.py": above})
    p = _scan(repo, "secrets", f"{tip}..{nxt}")
    assert p.returncode == 1 and f"{nxt[:12]} desktop/n.py:2" in p.stdout, p.stdout + p.stderr
    assert AWS_KEY not in p.stdout + p.stderr
    # a false positive passes through the allowlist file only
    fps = sorted({line.split(" fp ")[1].split()[0] for line in
                  _scan(repo, "secrets", f"{base}..{nxt}").stdout.splitlines() if " fp " in line})
    assert len(fps) == 2
    tip = _commit(repo, {".swarmai/range-scan-allowlist.txt":
                         "".join(f"{fp}  # a test fixture, not a key\n" for fp in fps)})
    p = _scan(repo, "secrets", f"{base}..{tip}")
    assert p.returncode == 0, p.stdout + p.stderr


def test_a_secret_named_as_a_digest_is_still_a_secret(repo):
    base = _g(repo, "rev-parse", "HEAD")
    value = "".join("0123456789abcdef"[(i * 5 + 1) % 16] for i in range(64))
    tip = _commit(repo, {"desktop/c.ts": f'const webhook_secret_sha256 = "{value}";\n'})
    p = _scan(repo, "secrets", f"{base}..{tip}")
    assert p.returncode == 1 and "desktop/c.ts:1 Hex High Entropy String" in p.stdout


def test_a_repository_diff_prefix_setting_changes_nothing(repo):
    _g(repo, "config", "diff.noprefix", "true")
    _g(repo, "config", "diff.mnemonicPrefix", "true")
    base = _g(repo, "rev-parse", "HEAD")
    _g(repo, "checkout", "-q", "-b", "side")
    side = _commit(repo, {"s.txt": f"key {AWS_KEY}\n"})
    _g(repo, "checkout", "-q", "main")
    _commit(repo, {"m.txt": "m\n"})
    _g(repo, "-c", "core.hooksPath=/dev/null", "merge", "-q", "--no-ff", "-m", "merge", "side")
    tip = _g(repo, "rev-parse", "HEAD")
    p = _scan(repo, "secrets", f"{base}..{tip}")
    assert p.returncode == 1 and f"{side[:12]} s.txt:1" in p.stdout, p.stderr


def test_a_dotted_secret_name_is_not_a_digest(repo):
    base = _g(repo, "rev-parse", "HEAD")
    value = "".join("0123456789abcdef"[(i * 11 + 2) % 16] for i in range(64))
    tip = _commit(repo, {"conf/app.toml": f'webhook.secret.sha256 = "{value}"\n'})
    p = _scan(repo, "secrets", f"{base}..{tip}")
    assert p.returncode == 1 and "conf/app.toml:1" in p.stdout


def test_a_secret_word_anywhere_before_a_digest_value_keeps_it_a_finding(repo):
    base = _g(repo, "rev-parse", "HEAD")
    value = "".join("0123456789abcdef"[(i * 13 + 4) % 16] for i in range(64))
    tip = _commit(repo, {"conf/app.json": f'{{"Webhook:Secret:Sha256": "{value}"}}\n'})
    p = _scan(repo, "secrets", f"{base}..{tip}")
    assert p.returncode == 1 and "conf/app.json:1" in p.stdout


def test_a_scan_started_in_a_subdirectory_reads_the_whole_tree(repo):
    _g(repo, "config", "diff.relative", "true")
    (repo / "sub").mkdir()
    base = _commit(repo, {"sub/x.txt": "x\n", "top.txt": "t\n"})
    _g(repo, "checkout", "-q", "-b", "side")
    _commit(repo, {"sub/y.txt": "y\n"})
    _g(repo, "checkout", "-q", "main")
    _commit(repo, {"sub/z.txt": "z\n"})
    _g(repo, "-c", "core.hooksPath=/dev/null", "merge", "-q", "--no-ff", "--no-commit", "side")
    (repo / "top.txt").write_text(f"t\nkey {AWS_KEY}\n")         # the merge itself adds it
    _g(repo, "add", "-A")
    _g(repo, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "merge")
    tip = _g(repo, "rev-parse", "HEAD")
    e = {k: v for k, v in os.environ.items() if k not in ("SWARM_INTERNAL_TERMS_FILE", "SWARM_DATA_DIR")}
    p = subprocess.run([sys.executable, str(SCRIPT), "secrets", f"{base}..{tip}"], cwd=str(repo / "sub"),
                       env=e, capture_output=True, text=True, timeout=120)
    assert p.returncode == 1 and f"{tip[:12]} top.txt:2" in p.stdout, p.stdout + p.stderr


def test_a_text_file_marked_binary_is_still_read(repo):
    base = _g(repo, "rev-parse", "HEAD")
    tip = _commit(repo, {".gitattributes": "*.cfg -diff\n", "app.cfg": f"key = {AWS_KEY}\n",
                         "logo.bin": "\x00\x01PNG" + "x" * 50 + "\n"})
    p = _scan(repo, "secrets", f"{base}..{tip}")
    assert p.returncode == 1 and f"{tip[:12]} app.cfg:1 AWS Access Key" in p.stdout, p.stdout + p.stderr
    assert "logo.bin" not in p.stdout


def test_a_marked_binary_text_file_is_read_from_a_subdirectory_and_odd_names_fail_closed(repo):
    (repo / "sub").mkdir()
    base = _commit(repo, {"sub/x.txt": "x\n"})
    tip = _commit(repo, {".gitattributes": "*.cfg -diff\n:(exclude)* -diff\n", "app.cfg": f"key = {AWS_KEY}\n",
                         "[a].cfg": f"key = {AWS_KEY}\n", ":(exclude)*": f"key = {AWS_KEY}\n"})
    e = {k: v for k, v in os.environ.items() if k not in ("SWARM_INTERNAL_TERMS_FILE", "SWARM_DATA_DIR")}
    p = subprocess.run([sys.executable, str(SCRIPT), "secrets", f"{base}..{tip}"], cwd=str(repo / "sub"),
                       env=e, capture_output=True, text=True, timeout=120)
    assert p.returncode == 1, p.stdout + p.stderr
    assert f"{tip[:12]} app.cfg:1" in p.stdout and f"{tip[:12]} [a].cfg:1" in p.stdout
    assert f"{tip[:12]} :(exclude)*:1" in p.stdout         # a name, never a pattern
    gone = _commit(repo, {"app.cfg": None})                  # a deleted file adds nothing
    assert _scan(repo, "secrets", f"{gone}~1..{gone}").returncode == 0
    # a name git cannot hand back as text: the scan stops, it never skips the file
    # written into git's index directly: a file system such as APFS refuses the name itself
    blob = subprocess.run(["git", "hash-object", "-w", "--stdin"], cwd=str(repo), check=True,
                          input=f"key = {AWS_KEY}\n".encode(), capture_output=True).stdout.strip()
    subprocess.run(["git", "update-index", "--add", "--index-info"], cwd=str(repo), check=True,
                   input=b"100644 " + blob + b"\t\xff.cfg\n", capture_output=True)
    _g(repo, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "odd name")
    tip = _g(repo, "rev-parse", "HEAD")
    p = _scan(repo, "secrets", f"{tip}~1..{tip}")
    assert p.returncode in (1, 2) and p.returncode != 0, p.stdout + p.stderr


# ── built-in account numbers, the rules module, --tree ───────────────────────
# made-up ids and reserved names only, assembled at run time
ACCOUNT = "4829" + "13650274"                 # a made-up 12-digit id of no placeholder shape
UUID = "550e8400-e29b-41d4-a716-446655440000"
SYNTH_HOST = "git.corp." + "globex.example"


def test_an_added_account_number_is_refused_and_the_same_range_without_it_passes(repo, tmp_path):
    env = _terms_file(tmp_path, "")
    base = _g(repo, "rev-parse", "HEAD")
    clean = {"docs/c.md": "\n".join([
        "account " + "1234" + "56789012", "example " + "1111" + "22223333", f"id {UUID}",
        "plain"]) + "\n"}
    tip = _commit(repo, clean)
    p = _scan(repo, "terms", f"{base}..{tip}", env=env)
    assert p.returncode == 0, p.stdout                 # made-up shapes and a UUID pass
    tip = _commit(repo, {"docs/c.md": clean["docs/c.md"] + f"deploy to {ACCOUNT}\nssh {SYNTH_HOST}\n"})
    p = _scan(repo, "terms", f"{base}..{tip}", env=env)
    assert p.returncode == 1, p.stdout + p.stderr
    assert f"{tip[:12]} docs/c.md:5 account-number" in p.stdout
    assert f"{tip[:12]} docs/c.md:6 internal-hostname" in p.stdout
    assert ACCOUNT not in p.stdout + p.stderr and SYNTH_HOST not in p.stdout + p.stderr


def test_the_scan_fails_closed_without_its_rules_module(repo, tmp_path):
    """A copy of the script with no backend/core/exposure_rules.py beside it cannot scan."""
    lone = tmp_path / "lone" / "scripts"
    lone.mkdir(parents=True)
    (lone / "ship_range_scan.py").write_text(SCRIPT.read_text())
    base = _g(repo, "rev-parse", "HEAD")
    tip = _commit(repo, {"a.txt": "clean\n"})
    e = {k: v for k, v in os.environ.items() if k != "SWARM_INTERNAL_TERMS_FILE"}
    e.update(_terms_file(tmp_path, ""))
    p = subprocess.run([sys.executable, str(lone / "ship_range_scan.py"), "terms", f"{base}..{tip}"],
                       cwd=str(repo), env=e, capture_output=True, text=True, timeout=120)
    assert p.returncode == 2 and "exposure_rules.py is missing" in p.stderr
    # a rules module that fails while it loads (any exception): the same, never exit 1
    broken = tmp_path / "lone" / "backend" / "core" / "exposure_rules.py"
    broken.parent.mkdir(parents=True)
    broken.write_text("undefined_name\n")
    p = subprocess.run([sys.executable, str(lone / "ship_range_scan.py"), "terms", f"{base}..{tip}"],
                       cwd=str(repo), env=e, capture_output=True, text=True, timeout=120)
    assert p.returncode == 2 and "could not be loaded (NameError)" in p.stderr


def test_tree_mode_reports_every_tracked_hit_by_file_line_never_the_term(repo, tmp_path):
    synthetic = "Zorbly" + "Widgets"
    env = _terms_file(tmp_path, "# synthetic\n" + synthetic + "\n")
    _commit(repo, {"docs/old.md": f"line one\nwe sell {synthetic} here\n",
                   "src/cfg.ts": f"const host = '{SYNTH_HOST}';\nconst id = '{ACCOUNT}';\n"})
    (repo / "untracked.md").write_text(f"{synthetic}\n")       # not tracked: not read
    p = _scan(repo, "terms", "--tree", env=env)
    assert p.returncode == 1, p.stdout + p.stderr
    lines = p.stdout.splitlines()
    assert any(x.startswith("docs/old.md:2 internal-term(terms-file-line-2) fp ") for x in lines)
    assert any(x.startswith("src/cfg.ts:1 internal-hostname fp ") for x in lines)
    assert any(x.startswith("src/cfg.ts:2 account-number fp ") for x in lines)
    assert "untracked.md" not in p.stdout and "README.md" not in p.stdout
    out = p.stdout + p.stderr
    assert synthetic.lower() not in out.lower() and SYNTH_HOST not in out and ACCOUNT not in out
    # the allowlist covers a tree finding with the fingerprint the range scan would give it
    fps = [x.rsplit(" fp ", 1)[1] for x in lines]
    (repo / "untracked.md").unlink()                          # _commit adds every file
    _commit(repo, {".swarmai/range-scan-allowlist.txt": "".join(f"{f}  # test\n" for f in fps)})
    p = _scan(repo, "terms", "--tree", env=env)
    assert p.returncode == 0, p.stdout + p.stderr


def test_tree_mode_and_a_range_are_one_or_the_other(repo, tmp_path):
    tip = _g(repo, "rev-parse", "HEAD")
    env = _terms_file(tmp_path, "")
    assert _scan(repo, "terms", env=env).returncode == 2
    assert _scan(repo, "terms", "--tree", f"{tip}..{tip}", env=env).returncode == 2
    assert _scan(repo, "terms", "--tree", env=env).returncode == 0
    missing = {"SWARM_INTERNAL_TERMS_FILE": str(tmp_path / "nope.txt")}
    assert _scan(repo, "terms", "--tree", "--require-terms-file", env=missing).returncode == 2
