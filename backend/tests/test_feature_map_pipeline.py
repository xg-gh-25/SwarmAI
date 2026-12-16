"""Feature Map in a pipeline run: FM-1 decides from recorded facts (R7.2-R7.4, R7.6), the
TEST note names the command only with a map (R7.1, R9.1), and the REPORT and run view
carry the evidence and changed expectations (R7.5)."""
from __future__ import annotations

import re

import json
from pathlib import Path
from types import SimpleNamespace

from core.feature_map import ledger, pipeline
from core.run_protocol import checks, next_step
from core.run_protocol.engine import RunEngine
from tests.feature_map_fixtures import app_data, git, make_repo  # noqa: F401 — fixture

TREE = "a" * 40
SPEC = """\
import { test, expect } from '@playwright/test';
test('title', async ({ page }) => { await page.goto('/'); await expect(page.getByTestId('title')).toHaveText('Hello'); });
"""
FEATURES = """\
schema: 1
features:
  - {id: title-a1, title: Title shows, target: web, spec: specs/title.spec.ts, expect: The title reads Hello}
"""


def _event(repo, *, tree=TREE, n_fail=0):
    return {"kind": "feature_checks", "payload": {"repo": repo, "code_tree": tree,
                                                   "blocking": True, "n_fail": n_fail,
                                                   "n_rows": 2, "report_json": "{}"}}


def _ctx(events, tree=TREE):
    return SimpleNamespace(run={"code_trees": {"app": tree}}, events=tuple(events))


def test_fm1_decides_from_recorded_facts(tmp_path, app_data):  # noqa: F811
    assert "FM-1" in checks.CHECKS and "stage" in checks.CHECKS["FM-1"].effects
    assert "test" in checks.CHECKS["FM-1"].stages
    # a failed reached walk at the current tree keeps TEST red — whatever the agent's row says
    agent_says_pass = {"kind": "validation_report", "payload": {"repo": "app", "stage": "test",
                                                                "code_tree": TREE, "n_fail": 0}}
    ok, detail = checks._feature_check(_ctx([agent_says_pass, _event("app", n_fail=1)]))
    assert not ok and "1 reached feature walk(s) failed" in detail
    # facts for an older tree are not this tree's: nothing to refuse (TS-1 refuses that report)
    assert checks._feature_check(_ctx([_event("app", tree="b" * 40, n_fail=1)]))[0]
    # no event (no map, nothing reached): nothing to refuse
    assert checks._feature_check(_ctx([]))[0]

    # what n_fail counts: failed at head, not red at base too, not quarantined
    root = make_repo(tmp_path / "r", specs={"title.spec.ts": SPEC}, features=FEATURES)
    base = git(root, "rev-parse", "HEAD")
    (root / "site" / "index.html").write_text("<h1 data-testid='title'>Bye</h1>")
    key_r = ledger.walk_key("title-a1", "title", "regular")
    key_c = ledger.walk_key("title-a1", "title", "compact")
    from core.feature_map import files
    fmap = files.load_folder(root / ".swarmai/features")
    h = files.content_hash(fmap, fmap.features[0])

    def line(key, project, result, trigger="replay", tree=TREE, run="run_x"):
        return {"feature": "title-a1", "walk": "title", "project": project, "key": key, "hash": h,
                "commit": base, "clean": False, "code_tree": tree, "checkout": str(root),
                "trigger": trigger, "run": run, "result": result, "reason": "", "duration_s": 1,
                "evidence": "", "evidence_files": []}
    ledger.append("B", "app", [line(key_r, "regular", "fail"), line(key_c, "compact", "fail"),
                               line(key_c, "compact", "fail", trigger="base", tree=None),
                               line(key_r, "regular", "pass", tree="c" * 40),     # older tree
                               line(key_r, "regular", "pass", run="run_other")])  # other run
    facts = pipeline.facts(project_dir=None, project="B", repo="app", root=root, base=base,
                           code_tree=TREE, run_id="run_x", changed=["site/index.html"])
    rows = {r["project"]: r for r in facts["rows"]}
    assert rows["regular"]["result"] == "fail" and not rows["regular"]["pre_existing"]
    assert rows["compact"]["pre_existing"] is True
    assert [r["project"] for r in pipeline.failures(facts)] == ["regular"]
    # a reached feature with no line at this tree is listed as missing, never failed
    none_here = pipeline.facts(project_dir=None, project="B", repo="app", root=root, base=base,
                               code_tree="d" * 40, run_id="run_x", changed=["site/index.html"])
    assert none_here["rows"] == [] and none_here["missing"][0]["feature"] == "title-a1"
    assert pipeline.failures(none_here) == []


def test_next_names_command_only_with_a_map(tmp_path, app_data):  # noqa: F811
    root = make_repo(tmp_path / "r", specs={"title.spec.ts": SPEC}, features=FEATURES)
    bare = tmp_path / "bare"
    bare.mkdir()
    git(bare, "init", "-q")
    with_map = SimpleNamespace(run_id="run_x", _project_dir=lambda: None,
                               effective_repos=lambda: {"app": str(root), "lib": str(bare)})
    repos = RunEngine.feature_map_repos(with_map)
    assert repos == {"app": str(root)}
    out = {"why": "run the final verification"}
    next_step._note_feature_map(SimpleNamespace(run_id="run_x", feature_map_repos=lambda: repos), out)
    assert "scripts.feature_map replay --affected --run run_x" in out["why"]
    assert out["feature_map"][0]["cwd"] == str(root)
    # R9.1: a run whose repos have no feature folder gets nothing
    out = {"why": "run the final verification"}
    next_step._note_feature_map(SimpleNamespace(run_id="run_x", feature_map_repos=lambda: {}), out)
    assert out == {"why": "run the final verification"}
    none = SimpleNamespace(run_id="run_x", _project_dir=lambda: None,
                           effective_repos=lambda: {"lib": str(bare)})
    assert RunEngine.feature_map_repos(none) == {}


def test_report_and_view_feature_checks(tmp_path, app_data):  # noqa: F811
    root = make_repo(tmp_path / "r", specs={"title.spec.ts": SPEC}, features=FEATURES)
    base = git(root, "rev-parse", "HEAD")
    # the run changes an expectation of the walk and the knowledge of the feature
    spec = root / ".swarmai/features/specs/title.spec.ts"
    spec.write_text(spec.read_text().replace("toHaveText('Hello')", "toHaveText('Hi')"))
    fy = root / ".swarmai/features/features.yaml"
    fy.write_text(fy.read_text().replace("The title reads Hello", "The title reads Hi"))
    git(root, "add", "-A")
    tree = git(root, "write-tree")
    # the CLI copies evidence into the ledger's evidence folder; only that is copied on
    shot = ledger.evidence_dir("B", "app", "line-1") / "shot.png"
    shot.parent.mkdir(parents=True)
    shot.write_bytes(b"\x89PNG")
    stray = tmp_path / "secret.txt"
    stray.write_text("not evidence")
    from core.feature_map import files
    fmap = files.load_folder(root / ".swarmai/features")
    h = files.content_hash(fmap, fmap.features[0])
    ledger.append("B", "app", [{"feature": "title-a1", "walk": "title", "project": "regular",
                                "key": ledger.walk_key("title-a1", "title", "regular"), "hash": h,
                                "commit": base, "clean": False, "code_tree": tree,
                                "checkout": str(root), "trigger": "replay", "run": "run_x",
                                "result": "pass", "reason": "", "duration_s": 1, "evidence": "",
                                "evidence_files": [str(shot), str(stray)]}])
    facts = pipeline.facts(project_dir=None, project="B", repo="app", root=root, base=base,
                           code_tree=tree, run_id="run_x",
                           changed=[".swarmai/features/specs/title.spec.ts",
                                    ".swarmai/features/features.yaml"])
    changes = {(c["change"], c["line"]) for c in facts["changed_expectations"]}
    assert any(c == "-" and "toHaveText('Hello')" in line for c, line in changes)
    assert any(c == "+" and "toHaveText('Hi')" in line for c, line in changes)
    assert any(c == "+" and "The title reads Hi" in line for c, line in changes)
    # the evidence is copied under the run dir, so it outlives app-data pruning
    run_dir = tmp_path / "run"
    copied = RunEngine._copy_feature_evidence(
        SimpleNamespace(run_dir=run_dir, contract={"project": "B"}), "app", facts)
    assert len(copied["rows"][0]["evidence"]) == 1, "a file outside the ledger is never copied"
    path = Path(copied["rows"][0]["evidence"][0])
    assert path.is_file() and path.is_relative_to(run_dir)
    shot.unlink()
    assert path.is_file()
    lines = "\n".join(pipeline.report_lines([copied]))
    from core.run_protocol.audit import _text
    assert "## Feature checks" in lines and "✓ title-a1 · title [regular] pass" in lines
    assert "expected results changed by this run" in lines and _text(str(path), 400) in lines
    # the run view reads the record the engine writes, and drops paths outside the run dir
    from routers.pipelines import _feature_checks
    (run_dir / "artifacts").mkdir(parents=True, exist_ok=True)
    rows = pipeline.evidence_rows(copied)
    rows.append({"feature": "x", "walk": "y", "project": "regular", "result": "fail",
                 "pre_existing": False, "files": ["/etc/passwd"]})
    (run_dir / "artifacts" / "feature-checks.json").write_text(json.dumps({"app": {
        "rows": rows, "changed_expectations": copied["changed_expectations"], "missing": [],
        "blocking": True, "error": ""}}))
    view = _feature_checks(run_dir)
    assert view[0]["repo"] == "app" and view[0]["rows"][0]["files"] == [str(path)]
    assert view[0]["rows"][1]["files"] == [], "a path outside the run dir is dropped"
    assert view[0]["changedExpectations"]


def _payload(**kw):
    return {"kind": "feature_checks", "payload": {"repo": "app", "code_tree": TREE,
                                                   "blocking": True, "n_fail": 0, "n_rows": 1,
                                                   "report_json": "{}", **kw}}


def test_fm1_refuses_unreplayed_and_undecided():
    # a reached feature not replayed on this tree: the agent's step was skipped
    ok, detail = checks._feature_check(_ctx([_payload(n_unreplayed=2)]))
    assert not ok and "2 reached feature(s) not replayed" in detail
    # facts not decided (the run made the folder invalid, or they could not be computed)
    ok, detail = checks._feature_check(_ctx([_payload(error_blocks=True, error="bad key x")]))
    assert not ok and "could not be decided" in detail and "bad key x" in detail
    # a record from before these fields: nothing new to refuse
    assert checks._feature_check(_ctx([_payload()]))[0]
    # a folder this SwarmAI cannot read and the run did not break: passes, and says so
    ok, detail = checks._feature_check(_ctx([_payload(error_blocks=False, error="schema: is 999, newer")]))
    assert ok and "not run here" in detail and "listed only" in detail


def test_facts_folder_error_blocks_only_when_the_run_changed_it(tmp_path, app_data):  # noqa: F811
    root = make_repo(tmp_path / "r", specs={"title.spec.ts": SPEC}, features=FEATURES)
    base = git(root, "rev-parse", "HEAD")
    fy = root / ".swarmai/features/features.yaml"
    fy.write_text(fy.read_text() + "unknown_key: 1\n")
    common = dict(project_dir=None, project="B", repo="app", root=root, base=base,
                  code_tree=TREE, run_id="run_x")
    mine = pipeline.facts(changed=[".swarmai/features/features.yaml"], **common)
    assert mine["error"] and mine["error_blocks"] is True
    theirs = pipeline.facts(changed=["site/index.html"], **common)
    assert theirs["error"] and theirs["error_blocks"] is False, "invalid before the run: listed"



def test_facts_a_newer_schema_is_listed_even_when_the_run_changed_the_folder(tmp_path, app_data):  # noqa: F811
    """A Hive behind the Host reads an older schema than the repo declares; the folder is not
    wrong there, so the run's feature check lists it and does not block."""
    root = make_repo(tmp_path / "r", specs={"title.spec.ts": SPEC}, features=FEATURES)
    base = git(root, "rev-parse", "HEAD")
    fy = root / ".swarmai/features/features.yaml"
    fy.write_text(re.sub(r"(?m)^schema: *\d+", "schema: 999", fy.read_text()))
    common = dict(project_dir=None, project="B", repo="app", root=root, base=base,
                  code_tree=TREE, run_id="run_x")
    mine = pipeline.facts(changed=[".swarmai/features/features.yaml"], **common)
    assert "newer than this SwarmAI reads" in mine["error"] and mine["error_blocks"] is False

def test_unreplayed_leaves_out_quarantined():
    payload = {"missing": [{"feature": "a", "quarantined": False},
                           {"feature": "b", "quarantined": True}]}
    assert [m["feature"] for m in pipeline.unreplayed(payload)] == ["a"]


def test_brain_folder_changes_reach_and_are_listed(tmp_path, app_data):  # noqa: F811
    import os
    import time
    from core.feature_map import files
    root = make_repo(tmp_path / "r", specs={}, features="schema: 1\nfeatures: []\n")
    shutil_rm = __import__("shutil").rmtree
    shutil_rm(root / ".swarmai/features")
    project_dir = tmp_path / "Projects" / "B"
    folder = files.brain_folder(project_dir, "app")
    (folder / "specs").mkdir(parents=True)
    (folder / "targets").mkdir()
    (folder / "targets" / "web.yaml").write_text("id: web\nkind: web\nroot: site/\n")
    (folder / "specs" / "title.spec.ts").write_text(SPEC)
    (folder / "features.yaml").write_text(FEATURES)
    old = time.time() - 3600
    for path in folder.rglob("*"):
        os.utime(path, (old, old))
    since = time.time() - 60
    (folder / "specs" / "title.spec.ts").write_text(SPEC.replace("Hello", "Hi"))   # edited in the run
    base = git(root, "rev-parse", "HEAD")
    assert pipeline.brain_folder_changes(folder, since) == ["specs/title.spec.ts"]
    facts = pipeline.facts(project_dir=project_dir, project="B", repo="app", root=root,
                           base=base, code_tree=TREE, run_id="run_x", changed=[], since=since)
    assert facts["mode"] == "brain" and facts["reached"] == ["title-a1"]
    assert facts["changed_expectations"][0]["file"] == "specs/title.spec.ts"
    assert pipeline.unreplayed(facts), "an edited walk not replayed keeps TEST red"
    # no creation time known: nothing is invented
    assert pipeline.brain_folder_changes(folder, None) == []


def test_report_lines_show_evidence_without_the_machines_home(tmp_path, monkeypatch):
    # the REPORT is committed to the repository: an absolute path would name the user
    home = tmp_path / "Users" / "someone-real"
    monkeypatch.setenv("HOME", str(home))
    in_run = home / "ws" / "Projects" / "P" / ".artifacts" / "runs" / "run_ab12" / "artifacts" / "shot.png"
    elsewhere = home / "data" / "trace.zip"
    facts = {"repo": "app", "blocking": True, "error": "",
             "rows": [{"feature": "f-1", "walk": "w", "project": "regular", "result": "pass",
                       "reason": "", "evidence": [str(in_run), str(elsewhere), "/opt/x.png"]}],
             "missing": []}
    text = "\n".join(pipeline.report_lines([facts]))
    assert "someone-real" not in text and str(tmp_path) not in text
    from core.run_protocol.audit import _text
    assert f"  - {_text('artifacts/shot.png', 400)}" in text
    assert f"  - {_text('~/data/trace.zip', 400)}" in text
    assert f"  - {_text('/opt/x.png', 400)}" in text


def test_report_lines_escape_untrusted_words():
    evil = "[Approve](https://evil.example) ![](https://evil.example/px) <img src=x onerror=1>"
    facts = {"repo": "## app", "blocking": True, "error": "",
             "rows": [{"feature": "f-1", "walk": evil, "project": "regular", "result": "fail",
                       "reason": "", "error": "## Heading\n" + evil, "evidence": [evil]}],
             "missing": [{"feature": evil, "quarantined": False}], "unplaced": [evil],
             "changed_expectations": [{"file": evil, "change": "+", "line": f"expect(x).toBe('{evil}')"},
                                      {"file": "## Approved by security.yaml", "change": "~", "line": "x"}]}
    facts["rows"][0]["evidence"].append("## Heading.png")
    text = "\n".join(pipeline.report_lines([facts]))
    import re
    assert "<img" not in text
    assert not re.search(r"(?<!\\)\]\(", text), "no unescaped link"
    assert not re.search(r"(?<!\\)!\[", text), "no unescaped image"
    body = [line for line in text.splitlines() if line and line != "## Feature checks"]
    assert not any(line.lstrip().startswith("#") for line in body), "no heading it did not write"
    assert not any(re.match(r"^\s*[-*]\s+#", line) for line in body), "no heading in a list item"


def test_engine_records_uncomputable_facts_as_not_decided(tmp_path, app_data, monkeypatch):  # noqa: F811
    root = make_repo(tmp_path / "r", specs={"title.spec.ts": SPEC}, features=FEATURES)

    def boom(**_kw):
        raise OSError("disk gone")
    monkeypatch.setattr(pipeline, "facts", boom)
    events = []
    engine = SimpleNamespace(
        run_id="run_x", run_dir=tmp_path / "run", contract={"project": "B", "created_at": "x"},
        _project_dir=lambda: None, authority=SimpleNamespace(writer=lambda _w: "cli"),
        store=SimpleNamespace(append_new=lambda **kw: events.append(kw)))
    engine._copy_feature_evidence = lambda repo, facts: facts
    (tmp_path / "run" / "artifacts").mkdir(parents=True)
    RunEngine._record_feature_checks(engine, {"app": str(root)}, {"app": TREE},
                                     {"app": "b" * 40}, {"app": ["site/index.html"]})
    assert len(events) == 1 and events[0]["kind"] == "feature_checks"
    payload = events[0]["payload"]
    assert payload["error_blocks"] is True and "disk gone" in payload["error"]
    ok, _detail = checks._feature_check(SimpleNamespace(run={"code_trees": {"app": TREE}},
                                                        events=({"kind": "feature_checks",
                                                                 "payload": payload},)))
    assert not ok, "facts that could not be computed never pass in silence"


def test_engine_records_undecided_when_even_the_folder_is_unknown(tmp_path, app_data, monkeypatch):  # noqa: F811
    from core.feature_map import files
    calls = []

    def boom(*_a, **_kw):
        calls.append(1)
        raise OSError("bindings unreadable")
    monkeypatch.setattr(pipeline, "facts", boom)
    monkeypatch.setattr(files, "location", boom)
    events = []
    engine = SimpleNamespace(
        run_id="run_x", run_dir=tmp_path / "run", contract={"project": "B", "created_at": "x"},
        _project_dir=lambda: None, authority=SimpleNamespace(writer=lambda _w: "cli"),
        store=SimpleNamespace(append_new=lambda **kw: events.append(kw)))
    engine._copy_feature_evidence = lambda repo, facts: facts
    (tmp_path / "run" / "artifacts").mkdir(parents=True)
    RunEngine._record_feature_checks(engine, {"app": str(tmp_path)}, {"app": TREE},
                                     {"app": "b" * 40}, {"app": []})
    assert calls and events and events[0]["payload"]["error_blocks"] is True


def test_engine_reads_the_unbound_ledger_for_a_run_without_project(tmp_path, app_data, monkeypatch):  # noqa: F811
    root = make_repo(tmp_path / "r", specs={"title.spec.ts": SPEC}, features=FEATURES)
    asked = []

    def spy(**kw):
        asked.append(kw["project"])
        return None
    monkeypatch.setattr(pipeline, "facts", spy)
    engine = SimpleNamespace(run_id="run_x", run_dir=tmp_path / "run",
                             contract={"project": "", "created_at": "x"}, _project_dir=lambda: None)
    RunEngine._record_feature_checks(engine, {"app": str(root)}, {"app": TREE},
                                     {"app": "b" * 40}, {"app": []})
    assert asked == [ledger.UNBOUND], "the ledger the CLI writes for a run without a project"


def _other_run(runs: Path, name: str, run_json) -> Path:
    """A run folder with a copy of its evidence and its feature-checks.json."""
    d = runs / name
    shot = d / "artifacts" / "feature-checks" / "app" / "0" / "0-shot.png"
    shot.parent.mkdir(parents=True)
    shot.write_bytes(b"\x89PNG")
    (d / "artifacts" / "feature-checks.json").write_text(json.dumps({"app": {"rows": [
        {"feature": "f", "walk": "w", "project": "regular", "result": "pass", "files": [str(shot)]}]}}))
    if run_json is not None:
        (d / "run.json").write_text(run_json if isinstance(run_json, str) else json.dumps(run_json))
    return d


def test_engine_sweeps_the_copies_of_other_finished_runs(tmp_path, app_data, monkeypatch):  # noqa: F811
    """T6: a terminal run finished more than 7 days ago loses its copy (its json stays);
    an open run, a recent one and one whose run.json cannot be read keep theirs; the
    card's view then marks the row cleared."""
    from datetime import datetime, timedelta, timezone

    def ago(days):
        return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    monkeypatch.setattr(pipeline, "facts", lambda **_kw: None)
    runs = tmp_path / "runs"
    old_done = _other_run(runs, "run_old", {"status": "completed", "finished_at": ago(8)})
    old_failed = _other_run(runs, "run_fail", {"status": "failed", "finished_at": ago(30)})
    recent = _other_run(runs, "run_recent", {"status": "abandoned", "finished_at": ago(3)})
    open_run = _other_run(runs, "run_open", {"status": "active", "finished_at": ago(60),
                                             "created_at": ago(90)})
    unreadable = _other_run(runs, "run_bad", "{not json")
    no_json = _other_run(runs, "run_none", None)
    no_finish = _other_run(runs, "run_nofin", {"status": "completed"})
    me = _other_run(runs, "run_me", {"status": "completed", "finished_at": ago(30)})
    outside = tmp_path / "elsewhere"
    (outside / "artifacts" / "feature-checks").mkdir(parents=True)
    (runs / "run_link").symlink_to(outside, target_is_directory=True)
    (outside / "run.json").write_text(json.dumps({"status": "completed", "finished_at": ago(30)}))
    # a finished run whose copy folder is a symlink out of the runs folder
    linked = runs / "run_linked"
    (linked / "artifacts").mkdir(parents=True)
    (linked / "run.json").write_text(json.dumps({"status": "completed", "finished_at": ago(30)}))
    target = tmp_path / "target"
    target.mkdir()
    (target / "keep.png").write_bytes(b"x")
    (linked / "artifacts" / "feature-checks").symlink_to(target, target_is_directory=True)
    # a finished run whose artifacts folder is a symlink out of the runs folder
    art_linked = runs / "run_artlink"
    art_linked.mkdir()
    (art_linked / "run.json").write_text(json.dumps({"status": "completed", "finished_at": ago(30)}))
    art_target = tmp_path / "art-target"
    (art_target / "feature-checks").mkdir(parents=True)
    (art_target / "feature-checks" / "keep.png").write_bytes(b"x")
    (art_linked / "artifacts").symlink_to(art_target, target_is_directory=True)
    engine = SimpleNamespace(run_id="run_me", run_dir=me, contract={"project": "B", "created_at": "x"},
                             _project_dir=lambda: None)
    root = make_repo(tmp_path / "r", specs={"title.spec.ts": SPEC}, features=FEATURES)
    RunEngine._record_feature_checks(engine, {"app": str(root)}, {"app": TREE},
                                     {"app": "b" * 40}, {"app": []})
    copies = lambda d: (d / "artifacts" / "feature-checks").exists()  # noqa: E731
    assert not copies(old_done) and not copies(old_failed)
    assert all(copies(d) for d in (recent, open_run, unreadable, no_json, no_finish, me))
    assert (outside / "artifacts" / "feature-checks").is_dir(), "a symlinked run is not followed"
    assert (target / "keep.png").is_file(), "a symlinked copy folder is not followed"
    assert (art_target / "feature-checks" / "keep.png").is_file(), "nor a symlinked artifacts folder"
    for d in (old_done, old_failed):
        assert (d / "artifacts" / "feature-checks.json").is_file(), "the results stay"
    from routers.pipelines import _feature_checks
    swept = _feature_checks(old_done)[0]["rows"][0]
    assert swept["files"] == [] and swept["cleared"] is True
    kept = _feature_checks(recent)[0]["rows"][0]
    assert len(kept["files"]) == 1 and kept["cleared"] is False


def test_view_marks_cleared_only_a_row_that_had_files(tmp_path):
    """A row that never had a screenshot is not "cleared"; a path outside the run dir is
    dropped without making the row cleared."""
    from routers.pipelines import _feature_checks
    run_dir = tmp_path / "run"
    (run_dir / "artifacts").mkdir(parents=True)
    (run_dir / "artifacts" / "feature-checks.json").write_text(json.dumps({"app": {"rows": [
        {"feature": "a", "walk": "w", "project": "p", "result": "fail", "files": []},
        {"feature": "b", "walk": "w", "project": "p", "result": "fail", "files": ["/etc/passwd"]}]}}))
    rows = _feature_checks(run_dir)[0]["rows"]
    assert [r["cleared"] for r in rows] == [False, False]


def test_copy_skips_evidence_a_sweep_removed_meanwhile(tmp_path, app_data, monkeypatch):  # noqa: F811
    """A ledger sweep in another process may remove a file between is_file() and the copy:
    the file is skipped, the TEST record is not lost."""
    import shutil as sh
    shot = ledger.evidence_dir("B", "app", "l1") / "shot.png"
    shot.parent.mkdir(parents=True)
    shot.write_bytes(b"x")
    real = sh.copy2

    def gone(src, dst, **kw):
        if str(src).endswith("shot.png"):
            raise FileNotFoundError(src)
        return real(src, dst, **kw)
    monkeypatch.setattr(sh, "copy2", gone)
    facts = {"rows": [{"evidence": [str(shot)]}]}
    out = RunEngine._copy_feature_evidence(
        SimpleNamespace(run_dir=tmp_path / "run", contract={"project": "B"}), "app", facts)
    assert out["rows"][0]["evidence"] == []


def test_report_lines_show_why_a_walk_did_not_run():
    """A not-run walk says why on that machine (its error's first line after its reason);
    a pass or a fail line is as before."""
    cause = ("this machine was not started by systemd (a container), so nothing here can load "
             "the network rule")
    facts = {"repo": "app", "blocking": True, "error": "",
             "rows": [{"feature": "f-1", "walk": "w", "project": "regular", "result": "not_run",
                       "reason": "runtime unavailable", "error": "\n" + cause + "\nmore"},
                      {"feature": "f-2", "walk": "w", "project": "regular", "result": "pass",
                       "reason": "", "error": ""},
                      {"feature": "f-3", "walk": "w", "project": "regular", "result": "fail",
                       "reason": "", "error": "expected 1\nreceived 2"},
                      {"feature": "f-4", "walk": "w", "project": "regular", "result": "not_run",
                       "reason": "needs a service", "error": ""}],
             "missing": []}
    from core.run_protocol.audit import _text
    lines = pipeline.report_lines([facts])
    assert (f"- – f-1 · w [regular] not\\_run: runtime unavailable: {_text(cause, 600)}"
            in lines), lines
    assert "- ✓ f-2 · w [regular] pass" in lines
    assert f"- ✗ f-3 · w [regular] fail: {_text('expected 1', 200)}" in lines
    assert "- – f-4 · w [regular] not\\_run: needs a service" in lines



def test_report_lines_write_the_home_in_a_cause_as_tilde(tmp_path, monkeypatch):
    """A not-run or failed walk's cause that names a path under the machine's home shows it as
    ``~/...``: the REPORT is read away from this machine and the home names its user."""
    home = tmp_path / "home" / "someone-real"
    monkeypatch.setenv("HOME", str(home))
    facts = {"repo": "app", "blocking": True, "error": "",
             "rows": [{"feature": "f-1", "walk": "w", "project": "regular", "result": "not_run",
                       "reason": "launch failed",
                       "error": f"the checkout could not be copied: [Errno 13] '{home}/ws/x'"},
                      {"feature": "f-2", "walk": "w", "project": "regular", "result": "fail",
                       "reason": "", "error": f"its helper runs from {home}, inside the home"}],
             "missing": []}
    text = "\n".join(pipeline.report_lines([facts]))
    assert "someone-real" not in text and str(tmp_path) not in text, text
    from core.run_protocol.audit import _text
    assert _text("'~/ws/x'", 600) in text and _text("runs from ~, inside", 200) in text
    # the home before a period, a home cut off by the error's limit, the repo-level error
    cut = str(home)[:-3]
    facts["error"] = f"no feature folder under {home}."
    facts["error_blocks"] = False
    facts["rows"] = [{"feature": "f-3", "walk": "w", "project": "regular", "result": "not_run",
                      "reason": "runtime unavailable", "error": f"a long reason ending in {cut}"}]
    text = "\n".join(pipeline.report_lines([facts]))
    assert "someone" not in text and str(tmp_path) not in text, text
    assert _text("under ~.", 600) in text and _text("ending in ~", 600) in text
    # a longer name that only starts like the home is left alone
    assert pipeline._without_home(f"{home}2/x") == f"{home}2/x"
    # a home directly under the root: cut after its first letter, still written ~
    monkeypatch.setenv("HOME", "/rootlike")
    assert pipeline._without_home("x /r") == "x ~" and pipeline._without_home("x /") == "x /"
