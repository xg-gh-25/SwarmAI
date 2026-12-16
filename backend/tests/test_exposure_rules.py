"""Tests for core/exposure_rules.py: the built-in exposure rules SHIP's push scan, its --tree
mode, the build's check of unpushed files and the DDD packager share.

Questions answered:
- the packager's internal-string patterns are the shared host and account-number objects, in
  their old order around its own two tool-name patterns, and it still flags a made-up account
  number in an external package (it stays as strict as before);
- line_rules reports a host of INTERNAL_CODE_HOSTS (a synthetic pattern swapped in, and each
  real pattern's own host derived from its source at run time, so no host is written here),
  a made-up account number of no placeholder shape (also grouped), a home path and an
  internal-suffix host, and lets placeholder numbers, a UUID's last group, a short commit id
  and a cloud provider's private DNS names pass;
- lines are counted as git counts them, and the fingerprint is the range scan's;
- no host pattern matches the escaped form the module spells it in, and no rule fires on
  the module's own text (its examples are placeholders).

Only made-up ids and reserved names (RFC 2606 ``.example`` / ``.test``) appear here.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

import pytest

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
from core import ddd_packager as pk  # noqa: E402
from core import exposure_rules as er  # noqa: E402

MADE_UP = "4829" + "13650274"


def test_the_packager_composes_its_patterns_from_the_shared_rules_unchanged():
    pats = pk._INTERNAL_STRING_PATTERNS
    assert len(pats) == 7
    assert all(a is b for a, b in zip(pats[:4], er.INTERNAL_CODE_HOSTS))
    assert pats[6] is er.ACCOUNT_NUMBER and er.ACCOUNT_NUMBER.pattern == r"\b\d{12}\b"
    assert all(p.flags & re.IGNORECASE for p in pats[4:6])          # its own two tool names
    assert not any(p.flags & re.IGNORECASE for p in er.INTERNAL_CODE_HOSTS)


def test_the_packager_still_flags_a_placeholder_number_in_an_external_package(tmp_path):
    """The scan's placeholder exemption is the scan's: the packager applies the bare pattern."""
    (tmp_path / "doc.md").write_text("account " + "1234" + "56789012\n")
    found = pk.content_safety_scan(tmp_path, external=True)
    assert [(f.kind, f.line) for f in found] == [("internal-string", 1)]
    assert pk.content_safety_scan(tmp_path, external=False) == []


def test_an_internal_code_host_is_reported(monkeypatch):
    monkeypatch.setattr(er, "INTERNAL_CODE_HOSTS", (re.compile(r"\bcode\.example\.test\b"),))
    assert er.line_rules("clone https://code.example.test/pkg") == ["internal-code-host"]
    assert er.line_rules("clone https://git.example.test/pkg") == []


@pytest.mark.parametrize("line, rules", [
    (f"deploy to {MADE_UP}", ["account-number"]),
    ("/Us" + "ers/jsmith/work", ["home-directory-path"]),
    ("ssh build1.corp." + "globex.example", ["internal-hostname"]),
    ("db.svc." + "globex.internal", ["internal-hostname"]),
    ("ip-10-0-0-1.ec2." + "internal and ip-10-0-0-2.us-west-2.compute." + "internal", []),
    ("id 550e8400-e29b-41d4-a716-446655440000", []),
    ("1" * 12 + " " + "0" * 11 + "1 " + "1234" * 3 + " " + "1234567890" + "12", []),
    ("2109876543" + "21 " + "1111" + "22223333 " + "555666" + "777888", []),
    (MADE_UP + "7", []),                                         # 13 digits: not an account id
    ("id 4829 1365" + " 0274", ["account-number"]),              # grouped as a screen shows it
    ("id 4829-1365" + "-0274", ["account-number"]),
    ("id 4444 5555 6666 and 1234-5678-9012", []),                # made-up shapes, grouped
    ("card " + "4829 1365 0274 1111", []),                       # a fourth group: not an account id
    ("4829 1365-0274", []),                                      # mixed separators
    ("/Us" + "ers/you/x /home/circleci/x", []),
])
def test_line_rules(line, rules):
    assert er.line_rules(line) == rules


def _findings(path) -> "list[tuple[int, str]]":
    """(line number, rule id) of every built-in rule the file at *path* breaks; [] for a
    binary file (``text_lines`` + ``line_rules``, as the range scan reads a file)."""
    lines = er.text_lines(path)
    if lines is None:
        return []
    return [(n, rule) for n, line in enumerate(lines, 1) for rule in er.line_rules(line)]


def test_the_module_spells_no_host_it_looks_for():
    module = BACKEND / "core" / "exposure_rules.py"
    text = module.read_text()
    for p in er.INTERNAL_CODE_HOSTS:
        assert not p.search(text), p.pattern
    assert _findings(module) == []          # its examples are placeholders only
    assert set(er.SELF_PATHS) == {"backend/core/exposure_rules.py", "scripts/ship_range_scan.py"}


def test_a_binary_file_is_not_read(tmp_path):
    f = tmp_path / "blob.bin"
    f.write_bytes(b"\0\1" + f"deploy {MADE_UP}".encode())
    assert _findings(f) == []
    f.write_bytes(f"x\ndeploy {MADE_UP}\n".encode())
    assert _findings(f) == [(2, "account-number")]


def _sample(pattern: str, tld: "str | None" = None) -> str:
    """A host the pattern source spells (``[a-z0-9.-]+`` becomes ``build1``, an escaped dot a
    dot, ``\\b`` nothing), derived at run time so no host is written in this file; with *tld*
    its last label is swapped for that one."""
    host = pattern.replace(r"\b", "").replace("[a-z0-9.-]+", "build1").replace("\\.", ".")
    return host.rsplit(".", 1)[0] + "." + tld if tld else host


def test_every_real_internal_code_host_pattern_is_reported():
    for p in er.INTERNAL_CODE_HOSTS:
        host = _sample(p.pattern)
        assert p.search(host), p.pattern                      # the sample is what it spells
        assert er.line_rules(f"clone https://{host}/pkg") == ["internal-code-host"], p.pattern
        assert er.line_rules(f"clone https://{_sample(p.pattern, 'test')}/pkg") == [], p.pattern


def test_a_short_commit_id_is_not_an_account_number():
    sha = "1607" + "40152556"
    assert er.line_rules(f"- test · swarmai @ {sha}: 14 pass") == []
    assert er.line_rules(f"landed as commit {sha}") == []
    assert er.line_rules(f"account {sha}") == ["account-number"]


def test_lines_are_counted_as_git_counts_them(tmp_path):
    """A form feed or a Unicode line separator does not start a new line (git splits at \\n)."""
    f = tmp_path / "doc.md"
    f.write_bytes(("one\x0ctwo three\r\ndeploy " + MADE_UP + "\n").encode())
    assert _findings(f) == [(2, "account-number")]


def test_the_fingerprint_is_the_range_scans():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "_range_scan_for_test", BACKEND.parent / "scripts" / "ship_range_scan.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    line = f"  deploy {MADE_UP}  "
    assert er.fingerprint("account-number", "a/b.md", line) == \
        mod._fingerprint("terms", "account-number", "a/b.md", line.strip())
