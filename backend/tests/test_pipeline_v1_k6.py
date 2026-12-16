"""K6 (conformance L2, L4): two checks follow the design text exactly.

- (L1, RQ-8b's zh/en keyword table, was removed in S6-4c: Gate-0 judges the wording
  in any language; tests/test_design_spec_generic.py.)
- L2: a full DESIGN_SPEC must name ``properties`` and ``failure_modes`` (empty is fine).
- (L4, the ``.py`` AST compare of a comment-only change, was removed in cleanup
  2026-12-16 D4-14: every file but a document counts as executable alike.)
- ``_blob`` tells an absent file from an unreadable one (review 950a628c).
"""
from __future__ import annotations

from core.run_protocol import schemas

def _design(**over):
    base = {"alternatives": [{"id": "a"}], "chosen": "a",
            "design": {"user_workflow": "u", "architecture": "a", "flow": "f",
                       "states": [{"name": "s", "created_by": "x", "removed_by": "y"}]},
            "properties": [], "failure_modes": [], "tasks": [], "exit_criteria": [],
            "consumers": [], "no_contract_change_reason": "none",
            "security_boundaries": []}
    base.update(over)
    return {k: v for k, v in base.items() if v is not ...}


def test_a_full_design_must_name_properties_and_failure_modes():
    for key in ("properties", "failure_modes"):
        issues = schemas.validate_design_spec(_design(**{key: ...}), variant="full",
                                              requirement_ids=set())
        assert any(issue.path == key for issue in issues), (key, issues)
    issues = schemas.validate_design_spec(_design(), variant="full", requirement_ids=set())
    assert not any(issue.path in ("properties", "failure_modes") for issue in issues)


CODE = 'def f(x):\n    """Doc."""\n    return x + 1  # add\n'


def test_blob_tells_absent_from_unreadable(tmp_path):
    import subprocess
    from core.run_protocol.engine import _blob
    repo = tmp_path / "r"
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    (repo / "-odd: name.py").write_text("x = 1\n")
    subprocess.run(["git", "-C", str(repo), "add", "-A"], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.email=a@b", "-c", "user.name=a",
                    "commit", "-qm", "m"], check=True)
    assert _blob(str(repo), "HEAD", "-odd: name.py") == ("100644", b"x = 1\n")
    assert _blob(str(repo), "HEAD", "missing.py") == ("absent", None)
    assert _blob(str(repo), "no-such-tree", "x.py") is None
