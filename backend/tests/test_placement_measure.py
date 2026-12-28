"""How the long turns were decided (core/placement_measure, core/placement_record, north star).

Questions: is each reminded turn counted once as sent out, stayed or not decided, by its own
session and its own span; is a turn that may still run left out; does the north star say it on a
fourth line only when there is such a turn; and does the record stay bounded?
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone

import pytest

from core import north_star as N, placement_measure as pm, placement_record as rec, swarm_out
from tests.test_north_star import parts  # noqa: F401 — the other parts of the snapshot, stubbed

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)     # a Friday


@pytest.fixture
def log(monkeypatch):
    rows: list[dict] = []
    monkeypatch.setattr(swarm_out, "_read_log", lambda: list(rows))

    def sent(session, ago_min):
        rows.append({"dispatch_id": f"so_{len(rows):012x}", "dispatched_from": session,
                     "sent_at": rec.stamp(NOW - timedelta(minutes=ago_min))})
    return sent


def _row(event, session, turn, ago_min, **fields):
    rec.append(event, session, turn, rec.stamp(NOW - timedelta(minutes=ago_min)), **fields)


def _turn(session, turn, start, end):
    _row("reminded", session, turn, start, trigger="long", machines=["elastic"])
    if end is not None:
        _row("ended", session, turn, end)


def _counts(r):
    return (r["turns"], r["sent_out"], r["stayed"], r["not_decided"])


def test_each_turn_is_counted_by_how_it_was_decided(log):
    _turn("a", "a1", 100, 60)
    log("a", 80)                                                # sent out
    _turn("b", "b1", 100, 60)
    _row("stayed", "b", "b1", 90, why="local")                  # stayed
    _turn("c", "c1", 100, 60)
    _row("stayed", "c", "c1", 90, why="small")
    log("c", 70)                                                # stayed, then dispatched: sent out
    _turn("d", "d1", 100, 60)                                   # neither
    log("d", 30)                                                # a dispatch in a later turn
    _turn("e", "e1", 100, None)                                 # still running
    log("e", 50)
    r = pm.report(NOW)
    assert _counts(r) == (4, 2, 1, 1)
    assert r["reasons"] == {"local": 1}


def test_two_sessions_interleaved_are_told_apart(log):
    _row("reminded", "a", "a1", 100, trigger="long", machines=[])
    _row("reminded", "b", "b1", 99, trigger="long", machines=[])
    _row("stayed", "b", "b1", 95, why="person")
    log("a", 90)
    _row("ended", "b", "b1", 80)
    _row("ended", "a", "a1", 70)
    _row("reminded", "a", "a2", 60, trigger="long", machines=[])
    _row("stayed", "b", "b2", 55, why="other")                  # another session, another turn
    _row("ended", "a", "a2", 50)
    assert _counts(pm.report(NOW)) == (3, 1, 1, 1)


def test_a_turn_whose_end_was_never_written_is_closed_after_a_day(log):
    day = 24 * 60
    _turn("a", "a1", 3 * day, None)
    _turn("a", "a2", 3 * day - 60, 3 * day - 90)                # the session's next row, an hour on
    log("a", 3 * day - 70)                                      # in a2, not in a1
    _turn("b", "b1", 3 * day, None)
    log("b", 3 * day - 300)                                     # within its day
    _turn("c", "c1", 3 * day, None)
    log("c", day)                                               # past it
    assert _counts(pm.report(NOW)) == (4, 2, 0, 2)


def test_only_the_week_is_on_the_headline_and_four_weeks_in_the_detail(log):
    day = 24 * 60
    _turn("a", "a1", 10 * day, 10 * day - 5)
    _row("stayed", "a", "a1", 10 * day - 1, why="private")
    _turn("a", "a2", 40 * day, 40 * day - 5)                    # older than four weeks
    r = pm.report(NOW)
    assert _counts(r) == (0, 0, 0, 0)
    assert [(w["week"], w["turns"]) for w in r["weeks"]] == [
        ("2026-W49", 0), ("2026-W50", 0), ("2026-W51", 1), ("2026-W52", 0)]
    assert r["reasons"] == {"private": 1}


def test_a_stay_counts_as_split_only_when_its_rest_was_sent(log):
    log("a", 80)                                                # so_000000000000
    log("a", 70)
    _row("stayed", "a", "a1", 60, why="local", here="the look", rest="so_000000000000, so_000000000001 write it")
    _row("stayed", "a", "a1", 50, why="person", here="the choice", rest="nothing else stands alone")   # one turn
    _row("stayed", "b", "b1", 60, why="local", here="all", rest="so_ffffffffffff")        # no such run
    _row("stayed", "c", "c1", 60, why="local", here="all", rest="nothing else stands alone")
    _row("stayed", "d", "d1", 60, why="local")                  # a row from before --rest
    _row("stayed", "e", "e1", 60 * 24 * 10, why="small")        # last week's
    _row("stayed", "f", "f1", 60, why="local", here="看结果", rest="其余由so_000000000001做")
    r = pm.report(NOW)
    assert _counts(r) == (0, 0, 0, 0) and (r["stays"], r["stays_split"]) == (5, 2)
    assert [(w["stays"], w["stays_split"]) for w in r["weeks"]] == [(0, 0), (0, 0), (1, 0), (5, 2)]
    assert pm.headline(r) == ("Where work ran (7 days): 5 turns recorded a stay, 2 naming a part that was sent out.")


# ── the north star ───────────────────────────────────────────────────────────

def test_the_north_star_has_a_fourth_line_when_the_week_has_such_a_turn(parts, log):  # noqa: F811
    _turn("a", "a1", 100, 60)
    log("a", 80)
    _turn("b", "b1", 100, 60)
    _row("stayed", "b", "b1", 90, why="local")
    snap = N.compute(NOW)
    assert snap["headline"][3:] == [
        "Where work ran (7 days): 2 turns were reminded (long or fanned out, a Hive had room, "
        "nothing decided yet): 1 then sent work out, "
        "1 stayed with a reason, 0 not decided; 1 turn recorded a stay, 0 naming a part that was sent out."]
    assert snap["measures"]["placement"]["sent_out"] == 1
    text = "\n".join(snap["detail"])
    assert "2026-W52: 2; 1 sent work out, 1 stayed with a reason, 0 not decided; 1 turn recorded a stay, 0 naming" in text
    assert "why work stayed (4 weeks): local 1" in text


def test_the_north_star_is_what_it_was_without_such_a_turn(parts, log, monkeypatch):  # noqa: F811
    with_part = N.compute(NOW)
    assert len(with_part["headline"]) == 3 and "placement" not in with_part["measures"]
    monkeypatch.setattr(pm, "report", lambda now: None)
    assert N.compute(NOW) == with_part
    assert not rec.path().exists() and not rec.path().parent.exists()      # reading leaves nothing behind

    def boom(now):
        raise OSError("unreadable")
    monkeypatch.setattr(pm, "report", boom)
    assert N.compute(NOW) == with_part


def test_an_older_turn_is_detail_only(parts, log):  # noqa: F811
    _turn("a", "a1", 10 * 24 * 60, 10 * 24 * 60 - 5)
    snap = N.compute(NOW)
    assert len(snap["headline"]) == 3 and any("2026-W51: 1;" in ln for ln in snap["detail"])


# ── the record ───────────────────────────────────────────────────────────────

def test_old_and_torn_rows_are_dropped_at_most_once_a_day(monkeypatch):
    monkeypatch.setattr(rec, "_PRUNED_ON", None)
    now = datetime.now(timezone.utc)
    p = rec.path()
    p.parent.mkdir(parents=True)
    old = json.dumps({"at": rec.stamp(now - timedelta(days=91)), "session": "s", "turn": "t", "event": "ended"})
    kept = json.dumps({"at": rec.stamp(now - timedelta(days=89)), "session": "s", "turn": "u", "event": "ended"})
    p.write_text(f"{old}\n{kept}\n{{\"at\": \"20\n")
    rec.append("stayed", "s", "v", why="small", note="字")
    assert [r["turn"] for r in rec.rows()] == ["u", "v"] and len(p.read_text().splitlines()) == 2
    with open(p, "a", encoding="utf-8") as f:
        f.write(old + "\n")
    rec.append("ended", "s", "w")
    assert len(p.read_text().splitlines()) == 4                 # pruned today already
    monkeypatch.setattr(rec, "_PRUNED_ON", now.date() - timedelta(days=1))
    rec.append("ended", "s", "x")
    assert [r["turn"] for r in rec.rows()] == ["u", "v", "w", "x"]


def test_a_write_cut_short_spoils_its_own_line_only(monkeypatch):
    """The disk filled, or the daemon was killed, in the middle of a character."""
    monkeypatch.setattr(rec, "_PRUNED_ON", None)
    rec.append("stayed", "s", "a", why="other", note="字")
    whole = rec.path().read_bytes()
    rec.path().write_bytes(whole + whole[:whole.index("字".encode()) + 1])
    assert [r["turn"] for r in rec.rows()] == ["a"]
    rec.append("ended", "s", "b")
    assert [r["turn"] for r in rec.rows()] == ["a", "b"]
    monkeypatch.setattr(rec, "_PRUNED_ON", None)                # the next day's prune reads it too
    rec.append("ended", "s", "c")
    assert [r["turn"] for r in rec.rows()] == ["a", "b", "c"]
    assert len(rec.path().read_bytes().splitlines()) == 3

    def full(_p):
        raise OSError("disk")
    monkeypatch.setattr(rec, "_PRUNED_ON", None)
    monkeypatch.setattr(rec, "_prune", full)
    rec.append("ended", "s", "d")                               # a prune that fails keeps no row out
    assert rec.rows()[-1]["turn"] == "d"


def test_writers_at_once_leave_whole_lines(monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    monkeypatch.setattr(rec, "_PRUNED_ON", None)
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(lambda i: rec.append("stayed", f"s{i}", "t", why="other", note="x" * 200), range(80)))
    assert len(rec.rows()) == len(rec.path().read_text().splitlines()) == 80
