"""Which windows a replay runs a walk in, and what reads its results (design
2026-11-23-feature-map-replay-conditions §9): one window for a change, both before a release and
for a new or edited walk; no reader takes a walk whose small window was not run for one that was
not replayed; a failure there that nobody ran again is said.

Methodology: the CLI's own ``main`` with a stand-in for the browser; the real one is in
test_feature_map_replay.py."""
from __future__ import annotations

import json

import pytest

from core.feature_map import files, ledger, pipeline
from scripts import feature_map as cli
from tests.feature_map_fixtures import app_data, git, make_repo  # noqa: F401 — fixture

FEATURES = """\
schema: 2
features:
  - {id: title-a1, title: Title, target: web, owns: [site/], spec: specs/title.spec.ts}
  - {id: other-b2, title: Other, target: web, owns: [site/other/], spec: specs/other.spec.ts}
"""
TREE = "a" * 40


@pytest.fixture()
def repo(tmp_path, app_data, monkeypatch, capsys):  # noqa: F811
    root = make_repo(tmp_path / "r", specs={"title.spec.ts": "x", "other.spec.ts": "y"}, features=FEATURES,
                     extra={"site/other/a.txt": "1"}).resolve()

    class Repo:
        small = "pass"              # what the small window answers
        asked: list = []

        def run(self, *args):
            self.asked = []
            code = cli.main([*args, "--repo-root", str(root), "--project", "B", "--repo", "app"])
            return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])
    r = Repo()
    r.root = root

    def replay(_fmap, _root, sel, **_k):
        r.asked.append(([f.id for f in sel.features], sel.every_window))
        return [{"feature": f.id, "walk": "opens", "project": p, "result": r.small if p == "compact" else "pass",
                 "reason": "", "error": "", "duration_s": 1.0, "evidence": []}
                for f in sel.features for p in ("regular", "compact")[:2 if sel.every_window else 1]], None
    monkeypatch.setattr(cli, "replay", replay)
    return r


@pytest.mark.parametrize("args, every", [
    (("replay", "title-a1"), False), (("replay", "--affected"), False),
    (("replay",), True), (("verify", "title-a1"), True)])
def test_a_change_runs_one_window_a_release_and_a_new_walk_both(repo, args, every):
    (repo.root / "site/index.html").write_text("changed")
    _code, out = repo.run(*args)
    assert [e for _ids, e in repo.asked] == [every]
    assert out["windows"] == {"regular": "every walk", "compact": "every walk" if every else "the walks tagged @small"}


def test_a_small_window_that_was_not_run_is_no_replay_that_was_missed(repo):
    repo.run("replay")                                      # before a release: both
    (repo.root / "site/other/a.txt").write_text("2")
    git(repo.root, "commit", "-qam", "c")
    repo.run("replay", "other-b2")
    walks = {(w["feature"], w["key"].rsplit("::", 1)[1]): w for w in repo.run("status")[1]["walks"]}
    assert walks["other-b2", "regular"]["commits_since_pass"] == 0 and "window" not in walks["other-b2", "regular"]
    assert walks["other-b2", "compact"]["commits_since_pass"] == 1
    assert "for a change only where the walk is tagged @small" in walks["other-b2", "compact"]["window"]


def _facts(repo, rows):
    fmap = files.load_folder(repo.root / files.REPO_FOLDER)
    h = files.content_hash(fmap, fmap.feature("title-a1"))
    ledger.append("B", "app", [{"feature": "title-a1", "walk": "opens", "project": p, "run": "run_x", "hash": h,
                                "key": ledger.walk_key("title-a1", "opens", p), "code_tree": t, "result": r,
                                "trigger": "replay"} for p, t, r in rows])
    return pipeline.facts(project_dir=None, project="B", repo="app", root=repo.root, base=git(repo.root, "rev-parse", "HEAD"),
                          code_tree=TREE, run_id="run_x", changed=["site/index.html"])


def test_a_runs_facts_count_a_walk_replayed_in_one_window(repo):
    facts = _facts(repo, [("compact", "b" * 40, "pass"), ("regular", TREE, "pass")])
    assert facts["missing"] == [] and [r["project"] for r in facts["rows"]] == ["regular"]


def test_a_quarantine_of_the_small_window_excuses_nobody_from_replaying(repo):
    """A change may never run it there, so it would stay quarantined and the feature unreplayed."""
    facts = _facts(repo, [("compact", "b" * 40, "flaky")] * 3)
    assert facts["missing"] == [{"feature": "title-a1", "quarantined": False}] and pipeline.unreplayed(facts)
    facts = _facts(repo, [("regular", "b" * 40, "flaky")] * 3)
    assert facts["missing"] == [{"feature": "title-a1", "quarantined": True}]


def test_a_runs_report_names_a_small_window_failure_nobody_ran_again(repo):
    key = ledger.walk_key("title-a1", "opens", "compact")
    facts = _facts(repo, [("compact", "b" * 40, "fail"), ("regular", TREE, "pass")])
    assert facts["open_failures"] == [key] and pipeline.failures(facts) == pipeline.unreplayed(facts) == []
    assert any("title-a1 · opens: failed in the small window, and no later" in ln for ln in pipeline.report_lines([facts]))
    facts = _facts(repo, [("compact", TREE, "pass")])
    assert facts["open_failures"] == [] and "small window" not in "".join(pipeline.report_lines([facts]))


def test_a_failure_in_the_small_window_is_said_until_it_is_run_again(repo):
    key = ledger.walk_key("title-a1", "opens", "compact")
    repo.small = "fail"
    assert repo.run("verify", "title-a1")[0] == 1
    assert "open_failures" not in repo.run("verify", "title-a1")[1], "it ran there now: it is among the results"
    code, out = repo.run("replay", "title-a1")
    assert code == 0 and out["open_failures"]["walks"] == [key] and "`verify`" in out["open_failures"]["note"]
    assert "open_failures" not in repo.run("replay", "other-b2")[1], "another walk's"
    # a window that gave no result (its app did not start) has not judged it
    repo.small = "not_run"
    assert repo.run("verify", "title-a1")[1]["open_failures"]["walks"] == [key]
    repo.small = "pass"
    repo.run("verify", "title-a1")
    assert "open_failures" not in repo.run("replay", "title-a1")[1]


@pytest.mark.parametrize("small, every", [("fail", True), ("pass", False)])
def test_a_failure_is_compared_with_the_base_in_the_window_it_was_seen_in(repo, monkeypatch, small, every):
    base = git(repo.root, "rev-parse", "HEAD")
    monkeypatch.setattr(cli, "_run_facts", lambda *_a: {
        "repo": "app", "project": "B", "project_dir": "", "code_tree": TREE, "base": base,
        "changed": ["site/index.html"], "since": None, "requirement": ""})
    seen = []

    def replay(_fmap, _root, sel, **_k):
        seen.append(sel.every_window)
        return [{"feature": f.id, "walk": "opens", "project": p, "result": r, "reason": "", "error": "",
                 "duration_s": 1.0, "evidence": []} for f in sel.features
                for p, r in (("regular", "fail" if small == "pass" else "pass"), ("compact", small))], None
    monkeypatch.setattr(cli, "replay", replay)
    repo.run("replay", "--affected", "--run", "run_x")
    assert seen == [False, every]
