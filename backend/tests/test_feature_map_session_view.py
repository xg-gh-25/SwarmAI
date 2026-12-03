"""core/feature_map/session_view — the walks one session replayed, for the Canvas Changes
tab (design docs/design/2026-12-03-feature-map-evidence-retention-and-native-review.md
§5.2, T9).

Methodology: an isolated app data folder (``feature_map_fixtures.app_data``) holding real
ledgers written through ``ledger.append``, and real evidence files; the commit notice's
in-process state set directly, as its hooks would leave it.

Invariants:
- per ledger, the latest non-base line of each walk key carrying this session's key (the
  12-hex hash of the raw id, never the raw id); other sessions' and unattributed lines
  are not shown; a session with none gets no entry at all;
- the run card's shape (repo, rows, missing, blocking=false, changedExpectations=[],
  error) plus ``commit`` (short sha) and ``dirty`` on each row; only files that still
  exist inside the ledger's own evidence folder are listed, a row that lost some says
  ``cleared``;
- ``missing`` is what the commit notice holds for the raw session id; it is known only
  for a session created after this process started whose notice state was never
  dropped (a replay after a restart creates state, and still does not make it known);
  otherwise ``missingKnown`` is false, never an empty "all replayed";
- parsed ledgers are cached on the file's mtime and size: an unchanged ledger is not
  read again, a new line is seen at once.
"""
from __future__ import annotations

import pytest

from core.app_session_id import session_key
from core.feature_map import ledger, notice, session_view
from tests.feature_map_fixtures import app_data  # noqa: F401 — fixture

SID = "sess-abc"
OTHER = "sess-other"
CHECKOUT = "/r/swarmai"
NEW = notice._watch_floor() + 1.0   # a session created in this process: watched from its start


@pytest.fixture(autouse=True)
def _fresh():
    session_view.clear_cache()
    notice._state.clear()
    notice._forgotten.clear()
    yield
    session_view.clear_cache()
    notice._state.clear()
    notice._forgotten.clear()


def _line(feature, result, *, sid=SID, walk="opens", project="regular", trigger="replay",
          commit="c3c3c3c3c3d4d4d4", clean=True, files=(), checkout=CHECKOUT):
    return {"feature": feature, "walk": walk, "project": project,
            "key": ledger.walk_key(feature, walk, project), "hash": "h1", "commit": commit,
            "clean": clean, "code_tree": None, "checkout": checkout, "trigger": trigger,
            "run": None, "result": result, "reason": "", "duration_s": 1.0,
            "evidence": "", "evidence_files": list(files),
            "session": session_key(sid) if sid else None}


def _shot(brain, repo, name):
    d = ledger.evidence_dir(brain, repo, name)
    d.mkdir(parents=True, exist_ok=True)
    p = d / "0-end.png"
    p.write_bytes(b"\x89PNG")
    return str(p)


def test_latest_non_base_line_per_walk_for_this_session_only(app_data):  # noqa: F811
    shot = _shot("SwarmAI", "swarmai", "l2")
    ledger.append("SwarmAI", "swarmai", [
        _line("home-a1b2", "fail"),
        _line("home-a1b2", "pass", commit="a1a1a1a1a1b2b2b2", clean=False, files=[shot]),
        _line("home-a1b2", "fail", trigger="base"),            # a base replay is never "latest"
        _line("home-a1b2", "pass", project="compact"),
        _line("todo-c3d4", "pass", sid=OTHER),                 # another session's
        _line("jobs-e5f6", "pass", sid=None),                  # a replay outside any session
    ])
    out = session_view.for_session(SID)
    assert len(out) == 1
    fc = out[0]
    assert set(fc) == {"repo", "rows", "missing", "missingKnown", "blocking",
                       "changedExpectations", "error"}
    assert fc["repo"] == "swarmai" and fc["blocking"] is False
    assert fc["changedExpectations"] == [] and fc["error"] == ""
    assert [(r["feature"], r["project"], r["result"]) for r in fc["rows"]] == [
        ("home-a1b2", "compact", "pass"), ("home-a1b2", "regular", "pass")]
    regular = fc["rows"][1]
    assert regular["commit"] == "a1a1a1a1a" and regular["dirty"] is True
    assert regular["files"] == [shot] and regular["cleared"] is False
    assert regular["walk"] == "opens" and regular["preExisting"] is False
    assert fc["rows"][0]["dirty"] is False
    # the other session sees only its own line; a session with none gets nothing
    assert [r["feature"] for r in session_view.for_session(OTHER)[0]["rows"]] == ["todo-c3d4"]
    assert session_view.for_session("sess-none") == []


def test_the_raw_id_never_matches_only_its_key_does(app_data):  # noqa: F811
    line = _line("home-a1b2", "pass")
    line["session"] = SID                                       # a raw id in the ledger
    ledger.append("SwarmAI", "swarmai", [line])
    assert session_view.for_session(SID) == []


def test_files_swept_or_outside_the_evidence_folder_are_not_listed(app_data, tmp_path):  # noqa: F811
    kept = _shot("SwarmAI", "swarmai", "k1")
    gone = str(ledger.evidence_dir("SwarmAI", "swarmai", "gone") / "0-end.png")
    outside = tmp_path / "elsewhere.png"
    outside.write_bytes(b"x")
    ledger.append("SwarmAI", "swarmai", [
        _line("home-a1b2", "pass", files=[kept, gone]),
        _line("todo-c3d4", "pass", files=[str(outside)]),
    ])
    rows = {r["feature"]: r for r in session_view.for_session(SID)[0]["rows"]}
    assert rows["home-a1b2"]["files"] == [kept] and rows["home-a1b2"]["cleared"] is True
    assert rows["todo-c3d4"]["files"] == [] and rows["todo-c3d4"]["cleared"] is False


def test_missing_comes_from_the_notice_state_of_the_raw_id(app_data):  # noqa: F811
    ledger.append("SwarmAI", "swarmai", [_line("home-a1b2", "pass"),
                                          _line("todo-c3d4", "pass", checkout="/wt/fix-x")])
    ledger.append("Other", "docs", [_line("readme-z9y8", "pass", checkout="/r/docs")])
    notice._state[SID] = {"heads": {}, "reached": {
        CHECKOUT: {"todo-c3d4": "owns x", "jobs-e5f6": "owns y"},
        "/wt/fix-x": {"bots-q1w2": "owns z"},          # a session worktree: matched by its checkout
        "/r/docs": {}}}
    by_repo = {fc["repo"]: fc for fc in session_view.for_session(SID, created_at=NEW)}
    assert set(by_repo) == {"swarmai", "docs"}
    assert by_repo["swarmai"]["missing"] == ["bots-q1w2", "jobs-e5f6", "todo-c3d4"]
    assert by_repo["swarmai"]["missingKnown"] is True
    assert by_repo["docs"]["missing"] == [] and by_repo["docs"]["missingKnown"] is True
    assert notice.pending(SID, created_at=NEW) == {
        CHECKOUT: ["jobs-e5f6", "todo-c3d4"], "/wt/fix-x": ["bots-q1w2"], "/r/docs": []}


def test_a_reached_repo_without_a_replay_is_listed_once_the_session_replayed(app_data):  # noqa: F811
    ledger.append("SwarmAI", "swarmai", [_line("home-a1b2", "pass")])
    notice._state[SID] = {"heads": {}, "reached": {"/wt/session-x/docs": {"readme-z9y8": "w"}}}
    by_repo = {fc["repo"]: fc for fc in session_view.for_session(SID, created_at=NEW)}
    assert by_repo["docs"]["rows"] == [] and by_repo["docs"]["missing"] == ["readme-z9y8"]
    # reached but never replayed anywhere: no section
    notice._state["sess-none"] = {"heads": {}, "reached": {CHECKOUT: {"home-a1b2": "w"}}}
    assert session_view.for_session("sess-none", created_at=NEW) == []


def test_a_repo_name_two_brains_share_decides_nothing(app_data):  # noqa: F811
    ledger.append("A", "docs", [_line("readme-z9y8", "pass", checkout="/a/docs")])
    ledger.append("B", "docs", [_line("readme-z9y8", "fail", checkout="/b/docs")])
    notice._state[SID] = {"heads": {}, "reached": {
        "/a/docs": {"a-only": "w"}, "/wt/1/docs": {"one": "w"}, "/wt/2/docs": {"two": "w"}}}
    by_repo = {fc["repo"]: fc for fc in session_view.for_session(SID, created_at=NEW)}
    # matched by checkout; an unmatched root whose name two Brains share is its own entry,
    # labelled by its root so no two entries share a label
    assert set(by_repo) == {"A · docs", "B · docs", "/wt/1/docs", "/wt/2/docs"}
    assert by_repo["A · docs"]["missing"] == ["a-only"] and by_repo["B · docs"]["missing"] == []
    assert by_repo["/wt/1/docs"]["missing"] == ["one"] and by_repo["/wt/2/docs"]["rows"] == []


def test_a_name_another_brain_also_has_decides_nothing_even_without_its_replays(app_data):  # noqa: F811
    # only X/app holds this session's lines; Y/app (another Brain, same name) has none
    ledger.append("X", "app", [_line("home-a1b2", "pass", checkout="/p/x/app")])
    ledger.append("Y", "app", [_line("home-a1b2", "pass", sid=OTHER, checkout="/p/y/app")])
    notice._state[SID] = {"heads": {}, "reached": {"/p/y/app": {"f-y": "w"}}}
    by_repo = {fc["repo"]: fc for fc in session_view.for_session(SID, created_at=NEW)}
    assert by_repo["X · app"]["missing"] == [], "X's repo is not charged with Y's feature"
    assert by_repo["/p/y/app"]["missing"] == ["f-y"]


def test_a_checkout_reached_through_a_symlink_is_the_same_checkout(app_data, tmp_path):  # noqa: F811
    real = tmp_path / "work" / "swarmai"
    real.mkdir(parents=True)
    link = tmp_path / "link"
    link.symlink_to(tmp_path / "work")
    ledger.append("SwarmAI", "swarmai", [_line("home-a1b2", "pass", checkout=str(real))])
    ledger.append("Other", "swarmai", [_line("home-a1b2", "pass", checkout="/elsewhere/swarmai")])
    notice._state[SID] = {"heads": {}, "reached": {str(link / "swarmai"): {"todo-c3d4": "w"}}}
    by_repo = {fc["repo"]: fc for fc in session_view.for_session(SID, created_at=NEW)}
    assert by_repo["SwarmAI · swarmai"]["missing"] == ["todo-c3d4"]


def test_the_floor_is_the_process_start_with_a_margin(monkeypatch):
    import psutil
    monkeypatch.setattr(notice, "_floor", None)
    assert notice._watch_floor() == psutil.Process().create_time() + notice._FLOOR_MARGIN_S


def test_a_session_watched_from_its_start_with_nothing_reached_is_known(app_data):  # noqa: F811
    ledger.append("SwarmAI", "swarmai", [_line("home-a1b2", "pass")])
    assert notice.pending(SID, created_at=NEW) == {}
    fc = session_view.for_session(SID, created_at=NEW)[0]
    assert fc["missing"] == [] and fc["missingKnown"] is True


def test_not_watched_from_its_start_is_not_known_never_all_replayed(app_data):  # noqa: F811
    ledger.append("SwarmAI", "swarmai", [_line("home-a1b2", "pass")])
    # created before this process started (a restart since), even once a replay after the
    # restart created state for it; its creation time not known; its state dropped
    notice._state[SID] = {"heads": {}, "reached": {}}
    before = notice._watch_floor() - 60
    assert notice.pending(SID, created_at=before) is None
    assert notice.pending(SID, created_at=None) is None
    fc = session_view.for_session(SID, created_at=before)[0]
    assert fc["missing"] == [] and fc["missingKnown"] is False
    assert session_view.for_session(SID)[0]["missingKnown"] is False
    notice.forget(SID)
    assert notice.pending(SID, created_at=NEW) is None
    notice._state[SID] = {"heads": {}, "reached": {}}          # watched again after it
    assert session_view.for_session(SID, created_at=NEW)[0]["missingKnown"] is False


def test_forgetting_too_many_moves_the_floor(app_data, monkeypatch):  # noqa: F811
    monkeypatch.setattr(notice, "_MAX_FORGOTTEN", 2)
    monkeypatch.setattr(notice, "_floor", None)
    for sid in ("x1", "x2", "x3"):
        notice.forget(sid)
    assert notice._forgotten == set()
    moved = notice._floor
    assert notice.pending(SID, created_at=moved - 1) is None, "created before the floor moved"
    assert notice.pending(SID, created_at=moved + 1) == {}


def test_pending_is_a_copy(app_data):  # noqa: F811
    notice._state[SID] = {"heads": {}, "reached": {CHECKOUT: {"a": "w"}}}
    got = notice.pending(SID, created_at=NEW)
    got[CHECKOUT].append("b")
    assert notice._state[SID]["reached"][CHECKOUT] == {"a": "w"}


def test_ledgers_are_cached_on_mtime_and_size_and_a_new_line_is_seen(app_data, monkeypatch):  # noqa: F811
    ledger.append("SwarmAI", "swarmai", [_line("home-a1b2", "fail")])
    reads = []
    real = session_view._parse
    monkeypatch.setattr(session_view, "_parse", lambda p: reads.append(p) or real(p))
    assert session_view.for_session(SID)[0]["rows"][0]["result"] == "fail"
    session_view.for_session(SID)
    session_view.for_session(OTHER)
    assert len(reads) == 1, "an unchanged ledger is parsed once"
    ledger.append("SwarmAI", "swarmai", [_line("home-a1b2", "pass")])
    assert session_view.for_session(SID)[0]["rows"][0]["result"] == "pass"
    assert len(reads) == 2
