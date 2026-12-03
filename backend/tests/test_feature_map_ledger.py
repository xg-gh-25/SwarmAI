"""Feature Map ledger: facts per Brain and repo, status, quarantine (R4.5, R5.1-R5.3)."""
from __future__ import annotations

from core.feature_map import ledger
from tests.feature_map_fixtures import app_data  # noqa: F401 — fixture

KEY = ledger.walk_key("home-a1b2", "opens", "regular")


def _line(result, *, h="h1", checkout="/main", trigger="replay", commit="c1", run=None, tree=None):
    return {"feature": "home-a1b2", "walk": "opens", "project": "regular", "key": KEY,
            "hash": h, "commit": commit, "clean": True, "code_tree": tree, "checkout": checkout,
            "trigger": trigger, "run": run, "result": result, "reason": "", "duration_s": 1.0,
            "evidence": ""}


def test_history_status_and_quarantine(app_data):  # noqa: F811
    # R5.1: every field of a line is written, under <app data>/feature_map/<brain>/<repo>/
    written = ledger.append("B", "app", [_line("pass", checkout="/main", commit="c1")])
    path = app_data / "feature_map" / "B" / "app" / "ledger.jsonl"
    assert path.is_file() and set(written[0]) >= {
        "at", "feature", "walk", "project", "key", "hash", "commit", "clean", "code_tree",
        "checkout", "trigger", "run", "result", "reason", "duration_s", "evidence"}
    # R5.3: a session worktree and a run worktree share one history
    ledger.append("B", "app", [_line("fail", checkout="/wt/run_x", commit="c2", run="run_x")])
    rows = ledger.read("B", "app")
    st = ledger.status(rows, KEY, "h1")
    assert st["last"]["result"] == "fail" and st["last"]["commit"] == "c2"
    # R5.2: the last pass is the commit it ran on, never a later one
    assert st["last_pass"]["commit"] == "c1" and not st["never_passed"]
    # an edited walk (new hash) starts its history over
    assert ledger.status(rows, KEY, "h2")["never_passed"] is True
    assert ledger.status(rows, KEY, "h2")["last"] is None
    # base replays are not the walk's own history
    ledger.append("B", "app", [_line("pass", trigger="base")])
    assert ledger.status(ledger.read("B", "app"), KEY, "h1")["last"]["result"] == "fail"


def test_quarantine_after_three_flakes_in_ten_released_by_five_passes(app_data):  # noqa: F811
    seq = ["pass", "flaky", "pass", "flaky", "pass", "pass"]
    ledger.append("B", "q", [_line(r) for r in seq])
    assert not ledger.quarantined(ledger.read("B", "q"), KEY, "h1")
    ledger.append("B", "q", [_line("flaky")])
    assert ledger.quarantined(ledger.read("B", "q"), KEY, "h1")
    ledger.append("B", "q", [_line("pass") for _ in range(4)])
    assert ledger.quarantined(ledger.read("B", "q"), KEY, "h1"), "4 passes do not release"
    ledger.append("B", "q", [_line("pass")])
    assert not ledger.quarantined(ledger.read("B", "q"), KEY, "h1"), "5 in a row release"
    # an edited walk is not quarantined by the old one's flakes
    assert not ledger.quarantined(ledger.read("B", "q"), KEY, "h2")


def test_unknown_result_is_refused(app_data):  # noqa: F811
    import pytest
    with pytest.raises(ValueError):
        ledger.append("B", "x", [_line("verified")])


# ── the sweep: evidence and line retention (design 2026-12-03 §3.1-§3.5, T1-T5) ──

import json  # noqa: E402
import multiprocessing  # noqa: E402
import os  # noqa: E402
import time  # noqa: E402
from datetime import datetime, timedelta, timezone  # noqa: E402
from pathlib import Path  # noqa: E402


def _ago(days: float) -> str:
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


def _k(name: str) -> str:
    return ledger.walk_key(name, "opens", "regular")


def _at_line(result, days, *, key=KEY, h="h1", trigger="replay", evidence="", lid=None):
    line = _line(result, h=h, trigger=trigger)
    line.update(key=key, at=_ago(days), evidence=evidence, id=lid or "")
    return line


def _with_evidence(brain, repo, lid, result, days, **kw):
    """A line whose evidence folder exists (one screenshot), as _record writes it."""
    d = ledger.evidence_dir(brain, repo, lid)
    d.mkdir(parents=True, exist_ok=True)
    (d / "0-shot.png").write_bytes(b"\x89PNG")
    return _at_line(result, days, evidence=str(d), lid=lid, **kw)


def test_sweep_keeps_evidence_per_the_three_rules(app_data):  # noqa: F811
    """T1: (a) last non-base pass per key, (b) current non-base fail/flaky, (c) < 7 days."""
    B, R = "B", "ev"
    A, Bk, C, D, E = _k("a"), _k("b"), _k("c"), _k("d"), _k("e")
    lines = [
        # A: a fixed failure: the old pass and the fail go, the last pass stays (a)
        _with_evidence(B, R, "a-old-pass", "pass", 20, key=A),
        _with_evidence(B, R, "a-fail", "fail", 15, key=A),
        _with_evidence(B, R, "a-last-pass", "pass", 10, key=A),
        # B: a run's head fail, then its base replays: base lines never count as latest
        _with_evidence(B, R, "b-pass", "pass", 12, key=Bk),
        _with_evidence(B, R, "b-head-fail", "fail", 10, key=Bk),
        _with_evidence(B, R, "b-base-pass", "pass", 9, key=Bk, trigger="base"),
        _with_evidence(B, R, "b-base-fail", "fail", 9, key=Bk, trigger="base"),
        # C: a flaky walk is a current failure (b); its older fail goes
        _with_evidence(B, R, "c-fail", "fail", 11, key=C),
        _with_evidence(B, R, "c-flaky", "flaky", 10, key=C),
        # D: an edited walk: (b) for the current hash, (a) for a pass of any hash
        _with_evidence(B, R, "d-pass-h1", "pass", 10, key=D, h="h1"),
        _with_evidence(B, R, "d-fail-h2", "fail", 9, key=D, h="h2"),
        # E: the last 7 days are kept whatever they are (c)
        _with_evidence(B, R, "e-old", "pass", 9, key=E),
        _with_evidence(B, R, "e-3d", "pass", 3, key=E),
        _with_evidence(B, R, "e-2d", "fail", 2, key=E),
        _with_evidence(B, R, "e-1d", "pass", 1, key=E),
    ]
    ledger.append(B, R, lines)
    out = ledger.sweep(B, R)
    kept = {p.name for p in (ledger.ledger_dir(B, R) / "evidence").iterdir()}
    assert kept == {"a-last-pass", "b-pass", "b-head-fail", "c-flaky", "d-pass-h1", "d-fail-h2",
                    "e-3d", "e-2d", "e-1d"}
    assert out["evidence_removed"] == 6
    # every line is younger than 30 days: the lines all stay, unchanged
    assert [r["id"] for r in ledger.read(B, R)] == [line["id"] for line in lines]


def _seq(results, *, key, h, old, young_from=0.0):
    """Lines for *results*, the first *old* older than 30 days, the rest recent."""
    out = []
    for i, res in enumerate(results):
        days = 60 - i * 0.01 if i < old else 20 - i * 0.01 + young_from
        out.append(_at_line(res, days, key=key, h=h, lid=f"{key}-{h}-{i}"))
    return out


def test_sweep_never_changes_a_quarantine(app_data):  # noqa: F811
    """T2: pruning never turns a walk quarantined, nor releases one."""
    B, R = "B", "q2"
    on, off, plain = _k("on"), _k("off"), _k("plain")
    # dropping the two oldest flakes would leave 3 flakes in the window: quarantined
    flip_on = ["flaky", "flaky", "flaky"] + ["pass"] * 5 + ["flaky", "flaky"]
    # dropping the three old flakes would end a long quarantine held by steady fails
    flip_off = ["flaky", "flaky", "flaky"] + ["fail"] * 5
    # the design's case: [F,F,F,F,P×5,F,F] with the first four old stays not quarantined
    no_flip = ["flaky"] * 4 + ["pass"] * 5 + ["flaky", "flaky"]
    lines = (_seq(flip_on, key=on, h="h1", old=2) + _seq(flip_off, key=off, h="h1", old=3)
             + _seq(no_flip, key=plain, h="h1", old=4))
    # each walk was edited since (h2 is its latest hash), so h1 is not kept as "latest"
    lines += [_at_line("pass", 1, key=k, h="h2", lid=f"{k}-h2") for k in (on, off, plain)]
    ledger.append(B, R, lines)
    before = ledger.read(B, R)
    expect = {k: ledger.quarantined(before, k, "h1") for k in (on, off, plain)}
    assert expect == {on: False, off: True, plain: False}
    ledger.sweep(B, R)
    after = ledger.read(B, R)
    assert {k: ledger.quarantined(after, k, "h1") for k in (on, off, plain)} == expect
    # the two that would flip keep every line of that key and hash; the other is pruned
    n = lambda k: sum(1 for r in after if r["key"] == k and r["hash"] == "h1")  # noqa: E731
    assert (n(on), n(off), n(plain)) == (len(flip_on), len(flip_off), len(no_flip) - 4)


def test_sweep_ages_out_old_hashes_and_keeps_the_latest_hashs_last_30(app_data):  # noqa: F811
    """T3: an edited walk's old hash ages out with the 30 days; the latest hash keeps its
    last 30 results; a base line does not make its hash the latest; a torn line stays."""
    B, R = "B", "t3"
    k = _k("t3")
    lines = [_at_line("pass", 90 - i * 0.01, key=k, h="h1", lid=f"h1-{i}") for i in range(5)]
    lines += [_at_line("pass", 80 - i * 0.01, key=k, h="h2", lid=f"h2-{i}") for i in range(35)]
    lines.append(_at_line("pass", 40, key=k, h="h1", trigger="base", lid="h1-base"))
    ledger.append(B, R, lines)
    path = ledger.ledger_dir(B, R) / "ledger.jsonl"
    with open(path, "a", encoding="utf-8") as fh:
        fh.write('{"torn": \n')
    out = ledger.sweep(B, R)
    ids = [r["id"] for r in ledger.read(B, R)]
    assert ids == [f"h2-{i}" for i in range(5, 35)]
    assert out["lines_dropped"] == 5 + 5 + 1
    assert path.read_text(encoding="utf-8").splitlines()[-1] == '{"torn": ', "kept as it is"


def _race_writer(data_dir: str, n: int) -> None:
    os.environ["SWARM_DATA_DIR"] = data_dir
    from core.feature_map import ledger as lg
    for i in range(n):
        # a recent marker line, and an old line of a hash of its own that the sweep drops
        lg.append("B", "race", [_at_line("pass", 0, key=_k("m"), lid=f"marker-{i}"),
                                _at_line("pass", 60, key=_k(f"junk{i}"), h=f"j{i}", lid=f"junk-{i}")])
        lg.append("B", "race", [_at_line("pass", 0, key=_k(f"junk{i}"), h=f"n{i}", lid=f"new-{i}")])


def test_sweep_loses_no_line_another_process_appends(app_data):  # noqa: F811
    """T4: a second process appends while sweeps rewrite the ledger: every line survives."""
    n = 150
    path = ledger.ledger_dir("B", "race") / "ledger.jsonl"
    path.parent.mkdir(parents=True)
    path.write_text('{"torn": \n', encoding="utf-8")
    ctx = multiprocessing.get_context("spawn")
    proc = ctx.Process(target=_race_writer, args=(str(app_data), n))
    proc.start()
    try:
        deadline = time.monotonic() + 60
        while proc.is_alive() and time.monotonic() < deadline:
            ledger.sweep("B", "race")
    finally:
        proc.join(30)
    assert proc.exitcode == 0
    ledger.sweep("B", "race")
    ids = {r["id"] for r in ledger.read("B", "race")}
    assert {f"marker-{i}" for i in range(n)} <= ids, "an appended line was lost"
    assert {f"new-{i}" for i in range(n)} <= ids
    assert not any(i.startswith("junk-") for i in ids)
    assert path.read_text(encoding="utf-8").splitlines()[0] == '{"torn": ', "an unparsable line survives"


def test_sweep_deletes_only_folders_its_lines_name_inside_the_root(app_data, tmp_path):  # noqa: F811
    """T5: only folders named by the lines whose evidence it drops, and orphans older than
    a day; nothing outside the evidence root; no symlink followed."""
    B, R = "B", "t5"
    root = ledger.ledger_dir(B, R) / "evidence"
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "keep.txt").write_text("not evidence")
    root.mkdir(parents=True)
    link = root / "link-line"
    link.symlink_to(outside, target_is_directory=True)
    orphan_link = root / "orphan-link"
    orphan_link.symlink_to(outside, target_is_directory=True)
    fresh, stale, same = root / "fresh-orphan", root / "stale-orphan", root / "same-name"
    for d in (fresh, stale, same):
        d.mkdir()
        (d / "0-shot.png").write_bytes(b"x")
    two_days = time.time() - 2 * 86400
    os.utime(stale, (two_days, two_days))
    os.utime(same, (two_days, two_days))
    os.utime(orphan_link, (two_days, two_days), follow_symlinks=False)
    k = _k("t5")
    dropped = _with_evidence(B, R, "dropped", "pass", 20, key=k)
    ledger.append(B, R, [
        dropped,
        _at_line("fail", 20, key=k, evidence=str(link), lid="via-link"),
        _at_line("fail", 20, key=k, evidence=str(outside), lid="outside"),
        _at_line("fail", 20, key=k, evidence=str(root / ".." / "evidence" / ".." / ".."), lid="up"),
        # a path elsewhere that ends in the name of a folder of the root names no folder here
        _at_line("fail", 20, key=k, evidence=str(tmp_path / "x" / same.name), lid="same-name"),
        # an older line naming the folder a kept line names: the folder stays
        _at_line("pass", 20, key=k, evidence=str(root / "last"), lid="dup"),
        _with_evidence(B, R, "last", "pass", 10, key=k),
    ])
    ledger.sweep(B, R)
    assert not Path(dropped["evidence"]).exists(), "named by a line whose evidence it drops"
    assert not stale.exists(), "an orphan older than a day"
    assert fresh.is_dir(), "a fresh orphan may be a replay whose line is not appended yet"
    assert same.is_dir(), "a line's path elsewhere deletes nothing here, and its name is kept"
    assert (outside / "keep.txt").is_file() and outside.is_dir(), "nothing outside the root"
    assert link.is_symlink() and orphan_link.is_symlink(), "a symlink is never followed"
    assert (root / "last").is_dir()
    assert ledger.ledger_dir(B, R).is_dir() and (ledger.ledger_dir(B, R) / "ledger.jsonl").is_file()


def test_append_and_sweep_take_the_ledger_lock(app_data, monkeypatch):  # noqa: F811
    """Both writers hold <ledger dir>/ledger.lock (design §3.4)."""
    from utils import file_lock
    held = []
    real = file_lock.flock_exclusive

    def spy(fd):
        held.append(Path(fd.name).name)
        return real(fd)
    monkeypatch.setattr(file_lock, "flock_exclusive", spy)
    ledger.append("B", "lk", [_at_line("pass", 0)])
    ledger.sweep("B", "lk")
    assert held == ["ledger.lock", "ledger.lock"]
    assert json.loads((ledger.ledger_dir("B", "lk") / "ledger.jsonl").read_text())["result"] == "pass"


def test_sweep_keeps_a_line_split_by_unicode_line_breaks_whole(app_data):  # noqa: F811
    """A reason holding U+2028 or NEL is written raw (ensure_ascii=False): the line is read
    and rewritten whole, never cut into fragments."""
    k = _k("uni")
    ledger.append("B", "uni", [dict(_at_line("fail", 60, key=k, h="h1", lid="old"), reason="a b\x85c"),
                               _at_line("pass", 1, key=k, h="h2", lid="new")])
    assert [r["reason"] for r in ledger.read("B", "uni")][0] == "a b\x85c"
    ledger.append("B", "uni", [dict(_at_line("fail", 0, key=k, h="h2", lid="keep"), reason="x y")])
    ledger.sweep("B", "uni")
    rows = ledger.read("B", "uni")
    assert [r["id"] for r in rows] == ["new", "keep"] and rows[1]["reason"] == "x y"


def test_sweep_keeps_a_line_with_fields_it_cannot_judge(app_data):  # noqa: F811
    """Valid JSON whose fields are not text is kept as it is and never crashes the sweep."""
    ledger.append("B", "typed", [_at_line("pass", 60, key=_k("t"), h="h1", lid="old"),
                                 _at_line("pass", 1, key=_k("t"), h="h2", lid="new")])
    path = ledger.ledger_dir("B", "typed") / "ledger.jsonl"
    odd = json.dumps({"key": _k("t"), "hash": ["not", "text"], "result": "pass", "at": _ago(90)})
    with open(path, "a", encoding="utf-8") as fh:
        fh.write(odd + "\n")
    out = ledger.sweep("B", "typed")
    assert out["lines_dropped"] == 1
    assert path.read_text(encoding="utf-8").splitlines()[-1] == odd


def test_sweep_never_deletes_through_a_symlinked_or_escaping_root(app_data, tmp_path):  # noqa: F811
    """A symlinked evidence root (or Brain or repo folder) is never listed nor emptied; a
    Brain or repo of dots never names a folder above the ledger's."""
    assert ledger._safe("..") == ledger._safe(".") == ledger._safe("") == "_"
    assert ledger.ledger_dir("..", "..").parent.parent == app_data / "feature_map"
    elsewhere = tmp_path / "elsewhere"
    old = elsewhere / "old-folder"
    old.mkdir(parents=True)
    two_days = time.time() - 2 * 86400
    os.utime(old, (two_days, two_days))
    named = elsewhere / "named"
    named.mkdir()
    d = ledger.ledger_dir("B", "linked")
    d.mkdir(parents=True)
    (d / "evidence").symlink_to(elsewhere, target_is_directory=True)
    k = _k("ln")
    ledger.append("B", "linked", [_at_line("pass", 20, key=k, evidence=str(d / "evidence" / "named"), lid="a"),
                                  _at_line("pass", 1, key=k, lid="b")])
    ledger.sweep("B", "linked")
    assert old.is_dir() and named.is_dir()
    # a symlinked repo folder: the same
    real = tmp_path / "real-repo"
    (real / "evidence" / "old-folder").mkdir(parents=True)
    os.utime(real / "evidence" / "old-folder", (two_days, two_days))
    ledger.ledger_dir("B", "x").parent.mkdir(parents=True, exist_ok=True)
    ledger.ledger_dir("B", "lrepo").symlink_to(real, target_is_directory=True)
    ledger.append("B", "lrepo", [_at_line("pass", 1, key=k, lid="c")])
    ledger.sweep("B", "lrepo")
    assert (real / "evidence" / "old-folder").is_dir()
    # a symlink inside feature_map, to another repo's evidence: its folders are not this
    # ledger's to judge
    other = ledger.ledger_dir("B", "other") / "evidence" / "theirs"
    other.mkdir(parents=True)
    os.utime(other, (two_days, two_days))
    d2 = ledger.ledger_dir("B", "lev")
    d2.mkdir(parents=True)
    (d2 / "evidence").symlink_to(other.parent, target_is_directory=True)
    ledger.append("B", "lev", [_at_line("pass", 1, key=k, lid="e")])
    ledger.sweep("B", "lev")
    assert other.is_dir()


def test_sweep_keeps_a_folder_a_line_names_from_a_moved_app_data(app_data):  # noqa: F811
    """A line whose path names its folder from an old app data place still protects the
    folder by its name: it is not an orphan."""
    k = _k("mv")
    d = ledger.evidence_dir("B", "mv", "moved-pass")
    d.mkdir(parents=True)
    two_days = time.time() - 2 * 86400
    os.utime(d, (two_days, two_days))
    ledger.append("B", "mv", [_at_line("pass", 10, key=k, evidence=f"/old/home/evidence/{d.name}", lid="m")])
    ledger.sweep("B", "mv")
    assert d.is_dir()


def test_sweep_survives_a_symlink_loop_in_a_lines_path(app_data, tmp_path):  # noqa: F811
    """A line whose path runs through a symlink loop names no folder: the sweep goes on
    (on Python < 3.13 resolve() raises RuntimeError there)."""
    loop = tmp_path / "loop"
    loop.symlink_to(loop)
    k = _k("loop")
    ledger.append("B", "loop", [_at_line("pass", 20, key=k, evidence=str(loop / "x" / "y"), lid="l"),
                                _at_line("pass", 1, key=k, lid="m")])
    assert ledger.sweep("B", "loop")["lines_dropped"] == 0
