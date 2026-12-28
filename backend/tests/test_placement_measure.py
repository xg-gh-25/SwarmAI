"""Where execution ran each week (core/placement_measure, core/placement_record, north star).

Questions: are both sides summed by the time they ended, from the first row of the record on, with
the single commands run on a Hive, whatever else their file holds; is a reminder counted as
followed only by a dispatch of its own session, soon and before the next one; do rows of before
still read; does the north star say it on a fourth line only when there is something to
say; and does the record stay bounded?
"""
from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from core import exec_wire as wire, north_star as N, placement_measure as pm, placement_record as rec, swarm_out
from core import swarm_exec, swarm_out_results as results
from tests.test_north_star import parts  # noqa: F401 — the other parts of the snapshot, stubbed

NOW = datetime(2026, 12, 25, 12, 0, tzinfo=timezone.utc)     # a Friday
HOUR, DAY = 60, 24 * 60


@pytest.fixture
def log(monkeypatch):
    """Runs in the dispatch log: ``log(session, sent minutes ago, rounds)`` with each round's
    (ended minutes ago, active seconds) in the result kept on disk."""
    rows: list[dict] = []
    monkeypatch.setattr(swarm_out, "_read_log", lambda: list(rows))

    def sent(session, ago_min, rounds=None, **result):
        did = f"so_{len(rows):012x}"
        rows.append({"dispatch_id": did, "dispatched_from": session,
                     "sent_at": rec.stamp(NOW - timedelta(minutes=ago_min))})
        if rounds is not None or result:
            spans = [{"start": None, "end": end and (NOW - timedelta(minutes=end)).isoformat(), "active_s": s, "by": None}
                     for end, s in rounds or []]
            results._path(did).write_text(json.dumps({"dispatch_id": did, "result": {"turn_spans": spans, **result}}))
        return did
    return sent


def _row(event, session, turn, ago_min, **fields):
    rec.append(event, session, turn, rec.stamp(NOW - timedelta(minutes=ago_min)), **fields)


def _ran(ago_min, seconds):
    _row("executed", None, None, ago_min, seconds=seconds)


def _reminded(session, ago_min):
    _row("reminded", session, "t", ago_min, minutes=11, machines=["elastic"])


# ── the two sides ────────────────────────────────────────────────────────────

def test_both_sides_are_summed_by_when_they_ended(log):
    _ran(8 * DAY, 60)                                           # the record began before the seven days
    _ran(3 * DAY, 3600)
    _ran(10, 3960)
    log("a", 9 * DAY, [(8 * DAY + 5, 9999), (6 * DAY, 36000), (5, 75600)])      # one round before the record began
    log(None, 60, [(None, None)])                               # running: nothing yet
    log("b", 60)                                                # no result here
    r = pm.report(NOW)
    assert (r["here_s"], r["hives_s"], r["since"]) == (7560, 111600, None)
    assert pm.headline(r) == ("Where execution ran (7 days): 2.1 h in chats, 31 h on Hives (6% here); "
                              "reminded 0 times, 0 then sent work out.")
    assert [(w["week"], w["here_s"], w["hives_s"]) for w in r["weeks"]] == [
        ("2026-W49", None, None), ("2026-W50", None, None), ("2026-W51", 60, 36000), ("2026-W52", 7560, 75600)]


def test_a_result_without_rounds_counts_whole_and_a_broken_one_not_at_all(log):
    _ran(8 * DAY, 60)
    log("a", 60, ended_at=(NOW - timedelta(minutes=30)).isoformat(), active_s=600)
    log("a", 60, ended_at="?", active_s=600)
    log("a", 60, [(20, "9"), (20, True), (20, -4)])
    results._path(log("a", 60, [(20, 5)])).write_text("{torn")
    assert pm.report(NOW)["hives_s"] == 600


def test_the_sides_are_compared_from_the_first_row_on(log):
    log("a", 6 * DAY, [(5 * DAY, 36000), (30, 1800)])           # its first round: before anything was recorded
    _ran(60, 600)
    r = pm.report(NOW)
    assert (r["here_s"], r["hives_s"]) == (600, 1800)
    assert "10 min in chats, 30 min on Hives (25% here), recorded since 12-2" in pm.headline(r)
    assert "2026-W51: not recorded; reminded 0 times" in "\n".join(pm.detail(r))


@pytest.fixture
def commanded(monkeypatch):
    """Single commands that ended on a Hive: ``commanded(ended minutes ago, seconds)``, written
    by what follows them (core/swarm_exec)."""
    def ended(ago_min, seconds):
        at = (NOW - timedelta(minutes=ago_min)).timestamp()
        row = dict.fromkeys(("alias", "hive", "location_id", "carrier", "repo", "command", "session", "exit_code"))
        row.update(id=wire.new_id(), at=at - 9 * DAY * 60, outcome="exited", seconds=seconds)    # began long before
        swarm_exec._dir(row["id"]).mkdir(parents=True)
        monkeypatch.setattr(swarm_exec, "time", SimpleNamespace(time=lambda: at))
        swarm_exec._ended(row)
    return ended


def test_single_commands_count_on_the_hives_side(log, commanded):
    _ran(8 * DAY, 60)
    _ran(10, 7200)
    log("a", 60, [(30, 3600)])
    commanded(9 * DAY, 9999)                                    # before the record began
    commanded(6 * DAY, 1200)
    commanded(20, 2400)
    commanded(15, None)                                         # its Hive never said
    r = pm.report(NOW)
    assert (r["here_s"], r["hives_s"], r["commands_s"]) == (7200, 7200, 3600)
    assert pm.headline(r) == ("Where execution ran (7 days): 2.0 h in chats, 2.0 h on Hives (50% here); "
                              "reminded 0 times, 0 then sent work out.")
    assert [(w["hives_s"], w["commands_s"]) for w in r["weeks"]] == [
        (None, None), (None, None), (1200, 1200), (6000, 2400)]
    text = "\n".join(pm.detail(r))
    assert "2026-W51: 1 min in chats, 20 min on Hives, of which 20 min single commands (5% here)" in text
    assert "2026-W52: 2.0 h in chats, 1.7 h on Hives, of which 40 min single commands (55% here)" in text


def test_a_command_row_that_does_not_read_changes_nothing(log, commanded):
    _ran(8 * DAY, 60)
    log("a", 60, [(30, 600)])
    assert not swarm_exec._ended_path().exists()
    without = pm.report(NOW)
    assert (without["hives_s"], without["commands_s"]) == (600, 0)
    assert "of which" not in "\n".join(pm.detail(without))
    now = NOW.timestamp() - 60
    broken = [{"at": now, "seconds": 50}, {"ended_at": "yesterday", "seconds": 50}, {"ended_at": None, "seconds": 50},
              {"ended_at": now}, [], 7, None]
    broken += [{"ended_at": now, "seconds": s} for s in ("50", True, -5, float("inf"), float("nan"), 10**400)]
    broken += [{"ended_at": t, "seconds": 50} for t in (float("nan"), float("inf"), 10**400, 1e18)]
    lines = [*(json.dumps(b).encode() for b in broken), b"\xe5\xad", b"", b"[" * 200_000, b'{"torn": ']
    swarm_exec._ended_path().write_bytes(b"\n".join(lines))
    assert len(swarm_exec.ended_rows()) == len(broken) - 3        # what is no row is not handed on
    assert pm.report(NOW) == without
    commanded(5, 60)
    assert pm.report(NOW)["commands_s"] == 60                   # the row after a torn one counts
    swarm_exec._ended_path().unlink()
    swarm_exec._ended_path().mkdir()                            # not to be read at all
    assert pm.report(NOW) == without


# ── reminders ────────────────────────────────────────────────────────────────

def test_a_reminder_is_followed_by_its_own_sessions_next_dispatch(log):
    _reminded("a", 300)                                         # followed
    _reminded("a", 280)                                         # the dispatch comes after the next reminder
    _reminded("a", 260)                                         # followed
    log("a", 290)
    log("a", 250)
    _reminded("b", 300)                                         # another session's dispatch
    _reminded("c", 300)
    log("c", 230)                                               # over an hour later
    r = pm.report(NOW)
    assert (r["reminded"], r["sent_out"]) == (5, 2)
    assert pm.headline(r) == "Where execution ran (7 days): not recorded; reminded 5 times, 2 then sent work out."


def test_rows_of_before_still_read(log):
    _row("reminded", "a", "a1", 100, trigger="long", machines=["elastic"])
    _row("stayed", "a", "a1", 90, why="finishing")
    _row("ended", "a", "a1", 60)
    _row("stayed", "b", "b1", 60, why="local")                  # from before --here and --rest
    _row("executed", None, None, 50)                            # no seconds in it
    r = pm.report(NOW)
    assert (r["reminded"], r["sent_out"], r["here_s"]) == (1, 0, 0)
    assert r["reasons"] == {"finishing": 1, "local": 1} and "finishing 1, local 1" in "\n".join(pm.detail(r))


def test_a_stay_counts_as_split_only_when_its_rest_was_sent(log):
    log("a", 80)                                                # so_000000000000
    log("a", 70)
    _row("stayed", "a", "a1", 60, why="local", here="the look", rest="so_000000000000, so_000000000001 write it")
    _row("stayed", "a", "a1", 50, why="person", here="the choice", rest="nothing else stands alone")   # one turn
    _row("stayed", "b", "b1", 60, why="local", here="all", rest="so_ffffffffffff")        # no such run
    _row("stayed", "f", "f1", 60, why="local", here="看结果", rest="其余由so_000000000001做")
    _row("stayed", "g", "g1", 40 * DAY, why="small")            # older than four weeks
    r = pm.report(NOW)
    assert (r["stays"], r["stays_split"], r["reasons"]) == (3, 2, {"local": 2, "person": 1})
    assert pm.headline(r) == ""
    assert "3 turns recorded a stay, 2 naming a part that was sent out" in "\n".join(pm.detail(r))


# ── the north star ───────────────────────────────────────────────────────────

def test_the_north_star_says_it_on_a_fourth_line(parts, log):  # noqa: F811
    _ran(8 * DAY, 60)
    _ran(60, 7200)
    _reminded("a", 100)
    log("a", 80, [(10, 21600)])
    snap = N.compute(NOW)
    assert snap["headline"][3:] == [
        "Where execution ran (7 days): 2.0 h in chats, 6.0 h on Hives (25% here); reminded 1 time, 1 then sent work out."]
    assert snap["measures"]["placement"]["hives_s"] == 21600
    text = "\n".join(snap["detail"])
    assert "2026-W52: 2.0 h in chats, 6.0 h on Hives (25% here); reminded 1 time, 1 then sent work out" in text
    assert pm.NOT_COVERED in text


def test_the_north_star_is_what_it_was_without_any(parts, log, monkeypatch):  # noqa: F811
    with_part = N.compute(NOW)
    assert len(with_part["headline"]) == 3 and "placement" not in with_part["measures"]
    monkeypatch.setattr(pm, "report", lambda now: None)
    assert N.compute(NOW) == with_part
    assert not rec.path().exists()                              # reading leaves nothing behind

    def boom(now):
        raise OSError("unreadable")
    monkeypatch.setattr(pm, "report", boom)
    assert N.compute(NOW) == with_part


def test_an_older_week_is_detail_only(parts, log):  # noqa: F811
    _reminded("a", 10 * DAY)
    snap = N.compute(NOW)
    assert len(snap["headline"]) == 3 and any("2026-W51: not recorded; reminded 1 time," in ln for ln in snap["detail"])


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
