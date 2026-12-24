"""A run with several repos: PLAN and TEST resolve a test reference the same way.

A plan for a run carrying more than one repo names its tests as ``<repo>/<path>``
(which repo the file is in). PLAN (DS-2a) counted such a reference when a task listed
it in ``creates_test_files``, but the files TEST (TS-4) resolved against were the repos'
own paths only, so TEST refused the very references PLAN had accepted and the run could
not pass TEST. Both now read one set of known files from the engine, which in a run
with several repos holds every file as ``<repo>/<path>`` too.

What is tested, one question per test:
- does a two-repo run whose plan names a planned ``<repo>/<path>`` test, which PLAN
  accepts, pass TEST with it once the test exists (the defect's shape)?
- do existing tests of either repo named ``<repo>/<path>``, next to the repo-path form,
  pass PLAN (not degraded) and TEST?
- does a ``<repo>/<path>`` reference still name only a file of THAT repo (a file of the
  other repo under a wrong prefix, an unknown repo, or a repo's name alone, the whole
  repo as ``.`` is in the repo-path form, is refused by TS-4)?
- does PLAN's DS-2a refuse a repo's name alone the same way, and accept it as a plain
  directory in a run with one repo?
Methodology: the real CLI through the pipeline rig with a second real git repo.
"""
from __future__ import annotations

import dataclasses
from pathlib import Path
from typing import Any

import pytest

from core.run_protocol import checks
from tests.pipeline_v1_rig import Rig, _git, documents, write

NEW_TEST = {"tests/test_new.py": "def test_new():\n    assert True\n"}


class TwoRepoRig(Rig):
    """The rig's repo (``repo``) plus a second repo ``two`` holding one test already."""

    #: the plan's test references (its exit criteria); the planned new test of ``two``
    #: and the repo-path form, the shape of the run that hit the defect
    refs = ("two/tests/test_new.py::test_new", "backend/tests/test_x.py::test_add")

    def __init__(self, tmp_path: Path, monkeypatch) -> None:
        super().__init__(tmp_path, monkeypatch, profile="trivial")
        self.two = tmp_path / "two"
        write(self.two, {"tests/test_old.py": "def test_old():\n    assert True\n"})
        _git(self.two, "init", "-q", "-b", "main")
        _git(self.two, "add", "-A")
        _git(self.two, "commit", "-q", "-m", "init")

    def create(self, *args: str, **kwargs: Any) -> dict:
        return super().create("--repo", f"two={self.two}", *args, **kwargs)

    def documents(self) -> dict[str, Any]:
        docs = documents(self.profile)
        plan = docs["plan"]
        plan["tasks"][0]["creates_test_files"] = ["two/tests/test_new.py"]
        plan["exit_criteria"] = [{"id": f"X{i}", "kind": "test", "ref": ref,
                                  "covers": ["R1.1"]} for i, ref in enumerate(self.refs, 1)]
        return docs

    def edit_two(self, files: dict[str, str]) -> None:
        root = Path(self.engine().effective_repos()["two"])
        write(root, files)
        from core import run_intent
        for name in files:
            run_intent.mark_intent(str(root / name))

    def report(self, result: str = "pass") -> dict:
        out = super().report(result)
        out["reports"].append({
            "repo": "two",
            "commands": [{"command": "python -m pytest tests/test_new.py", "cwd": ".",
                          "result": result,
                          **({} if result == "pass" else {"reason": "the test failed"})}],
            "tests_changed": ["tests/test_new.py"], "rationale": "the new test of two"})
        return out


@pytest.fixture
def rig(tmp_path, monkeypatch):
    r = TwoRepoRig(tmp_path, monkeypatch)
    yield r
    r.close()


def _plan(r: TwoRepoRig) -> dict:
    """PLAN as the agent does it here: the change in ``repo``, the planned test in ``two``."""
    r.drive(until="plan")
    r.edit(r.CHANGE)
    r.edit_two(NEW_TEST)
    return r.v1("stage-complete", "--artifact", r.artifact("design", r.documents()["plan"]))


def _plan_and_test(rig: TwoRepoRig) -> None:
    rig.create()
    planned = _plan(rig)
    assert planned.get("ok") is True, planned
    assert rig.state()["stages"]["plan"] != "degraded", rig.state()["stages"]
    rig.drive(until="test")
    tested = rig.report_and_complete()
    ts4 = [c for c in tested.get("checks") or () if c.get("id") == "TS-4"]
    assert ts4 and ts4[0]["passed"] is True, ts4 or tested
    assert tested.get("ok") is True, tested
    state = rig.state()
    assert state["stage"] != "test", state


def test_a_planned_repo_prefixed_test_that_plan_accepted_passes_test(rig):
    """The defect's shape: PLAN counts ``two/tests/test_new.py`` as planned; once BUILD
    created ``tests/test_new.py`` in ``two``, TEST must find it under the same name."""
    _plan_and_test(rig)


def test_existing_tests_of_either_repo_pass_plan_and_test_under_their_prefix(rig):
    rig.refs = ("repo/backend/tests/test_x.py::test_add", "two/tests/test_old.py",
                "two/tests/test_new.py::test_new", "backend/tests/test_x.py::test_add")
    _plan_and_test(rig)


def test_a_repo_prefix_names_only_a_file_of_that_repo(rig):
    rig.create()
    assert _plan(rig).get("ok") is True
    context = rig.engine().check_context()

    def ts4(ref: str) -> tuple[bool, str]:
        design = {"exit_criteria": [{"id": "X1", "kind": "test", "ref": ref,
                                     "covers": ["R1.1"]}]}
        return checks.evaluate("TS-4", dataclasses.replace(context, design=design))

    assert ts4("two/tests/test_new.py::test_new")[0] is True
    assert ts4("repo/backend/tests/test_x.py")[0] is True
    for wrong in ("two/backend/tests/test_x.py", "repo/tests/test_old.py",
                  "three/tests/test_old.py", "two", "two test_new"):
        ok, detail = ts4(wrong)
        assert ok is False and wrong in detail, (wrong, detail)
        # the refusal says why when the path is a repo's name alone
        assert ("name alone" in detail) is (wrong.split(" ")[0] == "two"), (wrong, detail)


def test_ds2a_refuses_a_repo_name_alone_only_in_a_run_with_several_repos():
    from core.run_protocol import schemas
    design = documents("trivial")["plan"]
    design["exit_criteria"] = [{"id": "X1", "kind": "test", "ref": "two TestNew",
                                "covers": ["R1.1"]}]
    files = {"tests/test_new.py", "two/tests/test_new.py"}

    def ds2a(repos: frozenset[str]) -> list[tuple[str, str]]:
        return [(i.path, i.message) for i in schemas.validate_design_spec(
            design, variant="lite", requirement_ids={"R1.1"}, existing_files=files,
            repos=repos) if i.check_id == "DS-2a"]
    # several repos: refused, saying how to name a top-level directory of that name
    assert ds2a(frozenset({"repo", "two"})) == [("exit_criteria[0].ref",
                                                 schemas.REPO_NAME_ALONE)]
    assert ds2a(frozenset()) == []       # one repo: ``two/`` is that repo's own directory
