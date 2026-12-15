"""Pipeline v1 tree identity tests (v13 §A3.7, §D4 LG-3).

Methodology: injected deterministic tree writers/differs; no git or filesystem I/O.
Properties: code_tree excludes the reserved directory, delivery_tree IS the code tree
(the REPORT stays in the run's records, never in a repository), all repos are bound, and
LG-3 passes only for equal trees: any extra/missing/changed path or a wrong sha fails.
"""
from __future__ import annotations

import hashlib

import pytest

from core.run_protocol import tree

R1 = "1" * 40
R2 = "2" * 40
D1 = "a" * 40
REPORT = b"# Delivery\n"
SHA = hashlib.sha256(REPORT).hexdigest()
REPOS = {"api": "/work/api", "web": "/work/web"}


class Writer:
    def __init__(self):
        self.calls = []

    def __call__(self, root, excludes, overlays):
        self.calls.append((root, excludes, dict(overlays)))
        return R1 if root.endswith("api") else R2


def test_reserved_dir_is_run_scoped_and_rejects_traversal():
    assert tree.reserved_dir("run_abc") == ".aidlc/deliverables/run_abc/"
    for bad in ("", "../x", "a/b", "a\\b", ".", "..", "run_../x", "run_x\x00y",
                "run_x\ny", "other"):
        with pytest.raises(tree.TreeError):
            tree.reserved_dir(bad)


def test_code_trees_exclude_the_complete_reserved_directory():
    writer = Writer()
    out = tree.build_code_trees(REPOS, "run_abc", writer, lambda *_: [])
    assert out == {"api": R1, "web": R2}
    assert [call[0] for call in writer.calls] == ["/work/api", "/work/web"]
    assert all(call[1] == (".aidlc/deliverables/run_abc/",) for call in writer.calls)
    assert all(call[2] == {} for call in writer.calls)


def test_delivery_trees_are_the_code_trees_with_no_report_overlay():
    out = tree.build_delivery_trees(REPOS, "run_abc", {"api": R1, "web": R2},
                                    REPORT, SHA, lambda *_: [])
    assert out == {
        "api": {"code_tree": R1, "delivery_tree": R1, "report_sha": SHA},
        "web": {"code_tree": R2, "delivery_tree": R2, "report_sha": SHA},
    }


def test_tree_builders_reject_missing_repos_bad_ids_and_report_mismatch():
    writer = Writer()
    with pytest.raises(tree.TreeError, match="non-empty"):
        tree.build_code_trees({}, "run_x", writer, lambda *_: [])
    with pytest.raises(tree.TreeError, match="exactly"):
        tree.build_delivery_trees(REPOS, "run_x", {"api": R1}, REPORT, SHA, lambda *_: [])
    with pytest.raises(tree.TreeError, match="render event"):
        tree.build_delivery_trees(REPOS, "run_x", {"api": R1, "web": R2},
                                  REPORT, "0" * 64, lambda *_: [])
    with pytest.raises(tree.TreeError, match="invalid git tree"):
        tree.build_delivery_trees(REPOS, "run_x", {"api": R1, "web": "bad"},
                                  REPORT, SHA, lambda *_: [])

    def bad(*_args):
        return "not-a-tree"
    with pytest.raises(tree.TreeError, match="invalid git tree"):
        tree.build_code_trees({"api": "/work/api"}, "run_x", bad, lambda *_: [])


def _binding():
    return {"code_tree": R1, "delivery_tree": R1, "report_sha": SHA}


def test_tree_builders_reject_any_preexisting_reserved_path_content():
    foreign = lambda _root, _reserved: [".aidlc/deliverables/run_x/foreign.txt"]
    writer = Writer()
    with pytest.raises(tree.TreeError, match="not empty"):
        tree.build_code_trees(REPOS, "run_x", writer, foreign)
    with pytest.raises(tree.TreeError, match="not empty"):
        tree.build_delivery_trees(REPOS, "run_x", {"api": R1, "web": R2},
                                  REPORT, SHA, foreign)
    assert writer.calls == []  # provenance check runs before exclusion can hide it


def _diff(entries):
    return lambda _repo, _code, _delivery: entries


def test_lg3_accepts_a_delivery_tree_equal_to_the_code_tree():
    ok, reason = tree.check_lg3(
        repo="/work/api", run_id="run_x", binding=_binding(),
        rendered_report_sha=SHA, diff_trees=_diff([]),
    )
    assert ok and "equals the code tree" in reason


@pytest.mark.parametrize("entries", [
    # the delivery tree of a landing before 2026-12-15: code + the REPORT
    [{"status": "A", "path": ".aidlc/deliverables/run_x/REPORT.md", "blob_sha256": SHA}],
    [{"status": "A", "path": "extra.py", "blob_sha256": SHA}],
    [{"status": "M", "path": "README.md"}],
    [{"status": "D", "path": "README.md"}],
    [{"status": "R100", "old_path": "a.py", "path": "b.py"}],
    [{"status": "A", "path": ".aidlc/deliverables/run_x/REPORT.md", "blob_sha256": SHA},
     {"status": "A", "path": "extra.py", "blob_sha256": SHA}],
])
def test_lg3_rejects_a_delivery_tree_with_any_extra_or_changed_path(entries):
    binding = {**_binding(), "delivery_tree": D1}
    ok, reason = tree.check_lg3(
        repo="/work/api", run_id="run_x", binding=binding,
        rendered_report_sha=SHA, diff_trees=_diff(entries),
    )
    assert not ok and f"by {len(entries)} path(s)" in reason
    assert entries[0]["path"] in reason


def test_lg3_rejects_differing_tree_ids_even_without_a_diff():
    ok, reason = tree.check_lg3(
        repo="/work/api", run_id="run_x", binding={**_binding(), "delivery_tree": D1},
        rendered_report_sha=SHA, diff_trees=_diff([]),
    )
    assert not ok and "id differs" in reason


def test_lg3_rejects_incomplete_bad_run_or_wrong_render_binding():
    cases = [
        ({}, "run_x", "incomplete"),
        ({"code_tree": R1, "delivery_tree": R1}, "run_x", "incomplete"),
        (_binding(), "../x", "LG-3:"),
        ({**_binding(), "report_sha": "0" * 64}, "run_x", "differs from the render"),
        ({**_binding(), "delivery_tree": "bad"}, "run_x", "invalid git tree"),
    ]
    for binding, run_id, part in cases:
        ok, reason = tree.check_lg3(
            repo="/work/api", run_id=run_id, binding=binding,
            rendered_report_sha=SHA, diff_trees=_diff([]),
        )
        assert not ok and part in reason, reason


def test_lg3_accepts_a_binding_that_still_carries_a_report_path():
    """A binding with the older extra key still lands as delivery = code."""
    binding = {**_binding(), "report_path": ".aidlc/deliverables/run_x/REPORT.md"}
    ok, reason = tree.check_lg3(repo="/work/api", run_id="run_x", binding=binding,
                                rendered_report_sha=SHA, diff_trees=_diff([]))
    assert ok, reason


def test_lg3_fails_closed_when_the_tree_adapter_fails_or_returns_bad_shape():
    def boom(*_args):
        raise OSError("git died")
    ok, reason = tree.check_lg3(repo="/work/api", run_id="run_x", binding=_binding(),
                                rendered_report_sha=SHA, diff_trees=boom)
    assert not ok and "OSError" in reason
    ok, reason = tree.check_lg3(repo="/work/api", run_id="run_x", binding=_binding(),
                                rendered_report_sha=SHA, diff_trees=lambda *_: "bad")
    assert not ok and "invalid" in reason


def test_all_lg3_requires_and_checks_every_repo():
    bindings = {
        "api": _binding(),
        "web": {**_binding(), "code_tree": R2, "delivery_tree": D1},
    }

    def differ(repo, _code, _delivery):
        return [] if repo.endswith("api") else [
            {"status": "A", "path": ".aidlc/deliverables/run_x/REPORT.md",
             "blob_sha256": SHA}]

    ok, details = tree.check_all_lg3(
        repos=REPOS, run_id="run_x", bindings=bindings,
        rendered_report_sha=SHA, diff_trees=differ,
    )
    assert not ok and "equals" in details["api"] and "REPORT.md" in details["web"]
    ok, details = tree.check_all_lg3(
        repos=REPOS, run_id="run_x", bindings={"api": _binding()},
        rendered_report_sha=SHA, diff_trees=differ,
    )
    assert not ok and set(details) == {"*"}
