"""ToDo completion conditions (core/todo_conditions) and source-object dedup.

A ToDo Swarm made closes on a recorded fact, with the fact stored as its evidence; the
person's own (manual) only goes to their review; what cannot be read changes nothing; an
external object is one open ToDo whatever its title.
"""
from __future__ import annotations

from tests.helpers import admitted_create
import json
import os
import stat
from datetime import datetime, timedelta, timezone

import pytest

from core import todo_conditions as tc


# ── fixtures ──────────────────────────────────────────────────────────────────

@pytest.fixture
async def tdb(tmp_path, monkeypatch):
    """A fresh database every module of the check reads (todo_manager's and the lazy
    ``from database import db`` of todo_conditions)."""
    import database
    import core.todo_manager as tm_mod
    from database.sqlite import SQLiteDatabase
    d = SQLiteDatabase(db_path=str(tmp_path / "t.db"))
    await d.initialize()
    monkeypatch.setattr(database, "db", d)
    monkeypatch.setattr(tm_mod, "db", d)
    # the run the closing conditions below name is accepted on this machine
    from core import swarm_out_settle
    monkeypatch.setattr(swarm_out_settle, "load",
                        lambda did: {"settled": {"outcome": "passed"}} if did == _RUN else {})
    return d


_NOW = "2026-12-01T00:00:00+00:00"


async def _put(d, tid, *, source_type="chat", status="pending", review=None, done_when=None,
               linked=None, source_ref=None):
    await d.todos.put({"id": tid, "workspace_id": "swarmws", "title": f"t {tid}",
                       "source_type": source_type, "status": status, "priority": "none",
                       "review_state": review, "created_at": _NOW, "updated_at": _NOW,
                       "linked_context": json.dumps(linked or {"next_step": "x"}),
                       "done_when": json.dumps(done_when) if done_when else None,
                       "source_ref": source_ref})


_RUN = "so_0123456789ab"
_PAST = {"kind": "swarm_out_run", "ref": _RUN}        # a fact that holds: the run is accepted


# ── the condition's shape ─────────────────────────────────────────────────────

def test_parse_accepts_the_three_kinds_and_fills_defaults():
    assert tc.parse({"kind": "date", "at": "2026-12-20"}) == {"kind": "date", "at": "2026-12-20",
                                                              "then": "expire"}
    assert tc.parse('{"kind": "swarm_out_run", "ref": "so_0123456789ab"}') == {
        "kind": "swarm_out_run", "ref": "so_0123456789ab", "states": ["accepted"], "then": "done"}
    assert tc.parse({"kind": "review", "ref": "https://x.test/r/1", "states": ["merged"]})["then"] == "done"


@pytest.mark.parametrize("bad", [
    "not json", [], {"kind": "Date", "at": "2026-01-01"}, {"kind": "date"},
    {"kind": "date", "at": "tomorrow"}, {"kind": "date", "at": "2026-01-01", "ref": "x"},
    {"kind": "review", "ref": "r1"}, {"kind": "review", "ref": "-rf", "states": ["merged"]},
    {"kind": "review", "ref": "a b", "states": ["merged"]},
    {"kind": "review", "ref": "r1", "states": ["Merged!"]},
    {"kind": "swarm_out_run", "ref": "so_0123456789ab", "states": ["merged"]},
    {"kind": "review", "ref": "r1", "states": ["merged"], "then": "close"},
    {"kind": "review", "ref": "r1", "states": ["merged"], "extra": 1},
])
def test_parse_refuses_what_cannot_be_checked(bad):
    with pytest.raises(tc.ConditionError):
        tc.parse(bad)


def test_a_new_condition_must_wait_for_a_fact_still_to_come():
    past = {"kind": "date", "at": "2020-01-01"}
    assert tc.parse(past)["at"] == "2020-01-01"          # a stored one is still read
    with pytest.raises(tc.ConditionError):
        tc.parse(past, new=True)
    assert tc.parse({"kind": "date", "at": "2999-01-01"}, new=True)["then"] == "expire"
    # a date only lapses a ToDo, and is given when the ToDo is made
    with pytest.raises(tc.ConditionError):
        tc.parse({"kind": "date", "at": "2999-01-01", "then": "done"})
    with pytest.raises(tc.ConditionError):
        tc.attachable(tc.parse({"kind": "date", "at": "2999-01-01"}))
    tc.attachable(tc.parse({"kind": "swarm_out_run", "ref": _RUN}))


def _cli_module():
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "skills" / "s_radar-todo" / "scripts" / "todo_db.py"
    spec = importlib.util.spec_from_file_location("todo_db_copy", path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_the_cli_checks_conditions_as_the_backend_does():
    """todo_db.py writes data.db itself, so it keeps a copy of the daemon's condition rules
    (parse with new=True): the two accept and refuse the same conditions."""
    mod = _cli_module()
    samples = [
        {"kind": "date", "at": "2999-12-20"}, {"kind": "date", "at": "2999-12-20T10:00:00Z", "then": "done"},
        {"kind": "date", "at": "2020-01-01"}, {"kind": "date", "at": "soon"}, {"kind": "date"},
        {"kind": "date", "at": "2999-01-01", "ref": "x"},
        {"kind": "swarm_out_run", "ref": "so_0123456789ab"},
        {"kind": "swarm_out_run", "ref": "so_0123456789ab", "states": ["accepted", "closed"]},
        {"kind": "swarm_out_run", "ref": "x", "states": ["merged"]},
        {"kind": "swarm_out_work", "ref": "so_0123456789ab"},
        {"kind": "swarm_out_work", "ref": "so_0123456789ab,pl_0123abcd", "states": ["accepted", "closed"]},
        {"kind": "swarm_out_work", "ref": "pl_0123abcd,pl_0123abcd"},
        {"kind": "swarm_out_work", "ref": "so_0123456789ab,"}, {"kind": "swarm_out_work", "ref": "r1"},
        {"kind": "swarm_out_work", "ref": "so_0123456789ab", "states": ["merged"]},
        {"kind": "swarm_out_work", "ref": ",".join(f"so_{i:012x}" for i in range(41))},
        {"kind": "swarm_out_work", "ref": ",".join(f"so_{i:012x}" for i in range(40))},
        {"kind": "swarm_out_work", "ref": "so_0123456789ab", "by": "dispatch"},
        {"kind": "swarm_out_work", "ref": 3}, {"kind": "review", "ref": "r1", "states": ["m"], "by": "x"},
        {"kind": "review", "ref": "https://x.test/r/1?a=1", "states": ["merged"]},
        {"kind": "review", "ref": "r1"}, {"kind": "review", "ref": "-x", "states": ["merged"]},
        {"kind": "review", "ref": "a b", "states": ["merged"]},
        {"kind": "review", "ref": "r1", "states": ["Merged"]},
        {"kind": "review", "ref": "r1", "states": ["m"] * 9},
        {"kind": "review", "ref": "r1", "states": ["merged"], "then": "close"},
        {"kind": "review", "ref": "r1", "states": ["merged"], "extra": 1},
        {"kind": "Review", "ref": "r1", "states": ["merged"]}, [], "x",
    ]
    for cond in samples:
        try:
            tc.parse(cond, new=True)
            backend_ok = True
        except tc.ConditionError:
            backend_ok = False
        assert (mod._check_condition(cond) is None) == backend_ok, cond


def test_normalize_source_ref():
    assert tc.normalize_source_ref("  HTTPS://Code.Example.TEST/r/12/#c3 ") == "https://code.example.test/r/12"
    assert tc.normalize_source_ref("https://x.test/a?b=1") == "https://x.test/a?b=1"
    assert tc.normalize_source_ref("Review:CR-12") == "review:cr-12"
    assert tc.normalize_source_ref("https://x.test/r?id=1&token=abc&X-Amz-Signature=zz&sessionKey=q") == \
        "https://x.test/r?id=1&token=REDACTED&X-Amz-Signature=REDACTED&sessionKey=REDACTED"
    assert tc.normalize_source_ref("   ") is None and tc.normalize_source_ref(None) is None
    with pytest.raises(tc.ConditionError):
        tc.normalize_source_ref("x" * 501)


def test_the_cli_normalizes_source_refs_as_the_backend_does():
    """todo_db.py keeps an identical copy of normalize_source_ref (it cannot import the
    backend): the two agree on every shape."""
    mod = _cli_module()
    for raw in ("HTTPS://Code.Example.TEST/r/12/#c3", "https://x.test/a?b=1", "Review:CR-12",
                "https://x.test/r?id=1&access_token=abc;sig=1",
                "  mail:  <abc@x>  ", "slack://T1/C2/p3/", "ticket:ÄÖ-1", ""):
        assert mod._normalize_source_ref(raw) == tc.normalize_source_ref(raw), raw


# ── observing facts ───────────────────────────────────────────────────────────

def test_date_is_met_once_its_time_has_passed():
    cond = tc.parse({"kind": "date", "at": "2026-12-20T10:00:00+00:00"})       # then: expire
    before = datetime(2026, 12, 20, 9, 59, tzinfo=timezone.utc)
    after = datetime(2026, 12, 20, 10, 0, tzinfo=timezone.utc)
    assert tc.observe(cond, now=before)["met"] is False
    assert tc.observe(cond, now=after) == {"met": True, "observed": "passed", "source": "date", "final": True}
    # a bare date ends at the end of that day (local time): not met during it
    day = tc.parse({"kind": "date", "at": "2026-12-20"})
    noon = datetime(2026, 12, 20, 12, 0).astimezone()
    assert tc.observe(day, now=noon)["met"] is False
    assert tc.observe(day, now=noon + timedelta(days=1))["met"] is True


def test_swarm_out_run_reads_the_local_settle_record(monkeypatch):
    from core import swarm_out_settle
    records = {"so_0123456789ab": {"settled": {"outcome": "passed"}},
               "so_00000000000c": {"abandoned_at": "2026-12-01T00:00:00Z"},
               "so_00000000000d": {}}
    monkeypatch.setattr(swarm_out_settle, "load", lambda did: records.get(did, {}))
    cond = tc.parse({"kind": "swarm_out_run", "ref": "so_0123456789ab"})
    assert tc.observe(cond) == {"met": True, "observed": "accepted", "source": "swarm_out_run", "final": False}
    closed = tc.parse({"kind": "swarm_out_run", "ref": "so_00000000000c"})
    assert tc.observe(closed) == {"met": False, "observed": "closed", "source": "swarm_out_run", "final": True}
    still = tc.parse({"kind": "swarm_out_run", "ref": "so_00000000000d"})
    assert tc.observe(still) == {"met": False, "observed": "open", "source": "swarm_out_run", "final": False}
    # not a dispatch id: unknown, never a fact
    assert tc.observe({"kind": "swarm_out_run", "ref": "elsewhere", "states": ["accepted"],
                       "then": "done"}) is None


def _toolkit(tmp_path, monkeypatch, body: str, table: str = 'review = "bin/review-state"'):
    from core import internal_toolkit
    root = tmp_path / "toolkit"
    (root / "bin").mkdir(parents=True)
    (root / "toolkit.toml").write_text(f"[todo_conditions]\n{table}\n", encoding="utf-8")
    prog = root / "bin" / "review-state"
    prog.write_text("#!/bin/sh\n" + body, encoding="utf-8")
    prog.chmod(prog.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setattr(internal_toolkit, "toolkit_dir", lambda: root)
    return root


@pytest.mark.skipif(os.name == "nt", reason="a POSIX shell script stands in for the toolkit program")
def test_a_toolkit_kind_runs_its_command_with_the_ref(tmp_path, monkeypatch):
    root = _toolkit(tmp_path, monkeypatch, 'echo "checking $1" >&2\n'
                    'if [ "$1" = "r-1" ]; then echo \'{"state": "merged"}\'; '
                    'else echo \'{"state": "open"}\'; fi\n')
    assert tc.toolkit_kinds() == {"review": str((root / "bin" / "review-state").resolve())}
    merged = tc.parse({"kind": "review", "ref": "r-1", "states": ["merged"]})
    assert tc.observe(merged) == {"met": True, "observed": "merged", "source": "toolkit", "final": False}
    other = tc.parse({"kind": "review", "ref": "r-2", "states": ["merged"]})
    assert tc.observe(other) == {"met": False, "observed": "open", "source": "toolkit", "final": False}


@pytest.mark.skipif(os.name == "nt", reason="a POSIX shell script stands in for the toolkit program")
@pytest.mark.parametrize("body", ["exit 3\n", "echo not-json\n", 'echo \'{"state": "Not A Word"}\'\n',
                                  "sleep 1 & wait\necho late\n"])
def test_a_toolkit_answer_that_says_nothing_is_unknown(tmp_path, monkeypatch, body):
    monkeypatch.setattr(tc, "TOOLKIT_TIMEOUT_S", 1)
    _toolkit(tmp_path, monkeypatch, body)
    assert tc.observe(tc.parse({"kind": "review", "ref": "r-1", "states": ["merged"]})) is None


@pytest.mark.skipif(os.name == "nt", reason="a POSIX shell script stands in for the toolkit program")
def test_a_command_that_hangs_is_ended_with_everything_it_started(tmp_path, monkeypatch):
    """The command runs in its own process group: the timeout ends what it started too,
    not only the command itself."""
    import signal
    import time as _time
    monkeypatch.setattr(tc, "TOOLKIT_TIMEOUT_S", 1)
    pidfile = tmp_path / "child.pid"
    _toolkit(tmp_path, monkeypatch, f"sleep 30 &\necho $! > {pidfile}\nwait\necho late\n")
    assert tc.observe(tc.parse({"kind": "review", "ref": "r-1", "states": ["merged"]})) is None
    child = int(pidfile.read_text().strip())
    deadline = _time.monotonic() + 5
    alive = True
    while alive and _time.monotonic() < deadline:
        try:
            os.kill(child, 0)
            _time.sleep(0.05)
        except ProcessLookupError:
            alive = False
    if alive:
        os.kill(child, signal.SIGKILL)
    assert not alive, "the command's child outlived the timeout"


def test_without_a_toolkit_a_toolkit_kind_is_unknown(tmp_path, monkeypatch):
    from core import internal_toolkit
    monkeypatch.setattr(internal_toolkit, "toolkit_dir", lambda: tmp_path / "none")
    assert tc.toolkit_kinds() == {}
    assert tc.observe(tc.parse({"kind": "review", "ref": "r-1", "states": ["merged"]})) is None


def test_a_toolkit_program_outside_the_toolkit_is_refused(tmp_path, monkeypatch):
    _toolkit(tmp_path, monkeypatch, "true\n", table='review = "../outside"\ndate = "bin/review-state"')
    assert tc.toolkit_kinds() == {}          # one leaves the toolkit, one shadows a built-in


def test_the_product_names_no_internal_system():
    """The checks the product carries are generic: internal kinds exist only as toolkit
    declarations."""
    from pathlib import Path
    text = Path(tc.__file__).read_text(encoding="utf-8").lower()
    for word in ("crux", "matrix", "brazil", "midway", "amazon"):
        assert word not in text, word
    assert tc.BUILTIN_KINDS == ("date", "swarm_out_run", "swarm_out_work")


# ── the sweep ─────────────────────────────────────────────────────────────────

async def test_sweep_closes_swarm_todo_and_suggests_manual(tdb):
    await _put(tdb, "swarm", source_type="ai_detected", done_when=_PAST, linked={"notes": "mine"})
    await _put(tdb, "expire", source_type="email", done_when={"kind": "date", "at": "2020-01-01"},
               review="completed")
    await _put(tdb, "person", source_type="manual", done_when=_PAST)
    await _put(tdb, "later", source_type="chat",
               done_when={"kind": "date", "at": "2999-01-01"})
    counts = await tc.sweep()
    assert counts == {"checked": 4, "closed": 2, "suggested": 1, "detached": 0}

    done = await tdb.todos.get("swarm")
    assert done["status"] == "handled" and done["review_state"] == "confirmed"
    assert done["review_kind"] == "auto" and done["reviewed_at"] and done["completed_at"]
    ev = done["closed_by"]
    assert ev["by"] == "swarm" and ev["condition"]["ref"] == _RUN and ev["observed"] == "accepted"
    assert ev["then"] == "done" and ev["checked_at"]
    # nothing else of the ToDo changed: its work packet and title stay as they were
    assert json.loads(done["linked_context"]) == {"notes": "mine"} and done["title"] == "t swarm"

    gone = await tdb.todos.get("expire")
    assert gone["status"] == "cancelled" and gone["review_state"] is None
    assert gone["closed_by"]["then"] == "expire"

    person = await tdb.todos.get("person")
    assert person["status"] == "pending" and person["review_state"] == "completed"
    assert person["closed_by"] is None
    ctx = json.loads(person["linked_context"])
    assert ctx["review_suggested_by"] == "condition" and "is accepted" in ctx["notes"]

    assert (await tdb.todos.get("later"))["status"] == "pending"
    # a second sweep adds nothing: the closed ones are no longer open, the person's waits
    assert await tc.sweep() == {"checked": 2, "closed": 0, "suggested": 0, "detached": 0}
    assert json.loads((await tdb.todos.get("person"))["linked_context"])["notes"].count("is accepted") == 1


async def test_sweep_loses_to_concurrent_edit(tdb, monkeypatch):
    """The close is one conditional write on the row as read: a person's edit between the
    read and the write wins, and the ToDo is left as they made it."""
    import sqlite3
    await _put(tdb, "a", done_when=_PAST)
    real = tc.observe

    def observe_then_person_edits(cond, **kw):
        conn = sqlite3.connect(tdb.db_path)
        conn.execute("UPDATE todos SET title = 'mine', updated_at = '2026-12-02T00:00:00' WHERE id = 'a'")
        conn.commit()
        conn.close()
        return real(cond, **kw)
    monkeypatch.setattr(tc, "observe", observe_then_person_edits)
    assert (await tc.sweep())["closed"] == 0
    row = await tdb.todos.get("a")
    assert row["status"] == "pending" and row["title"] == "mine" and row["closed_by"] is None


async def test_unknown_facts_change_nothing(tdb, tmp_path, monkeypatch):
    from core import internal_toolkit
    monkeypatch.setattr(internal_toolkit, "toolkit_dir", lambda: tmp_path / "none")
    await _put(tdb, "tk", done_when={"kind": "review", "ref": "r-1", "states": ["merged"]})
    await _put(tdb, "bad", done_when=None)
    import sqlite3
    conn = sqlite3.connect(tdb.db_path)
    conn.execute("UPDATE todos SET done_when = '{\"kind\": \"date\"}' WHERE id = 'bad'")
    conn.commit()
    conn.close()
    before = await tdb.todos.get("tk")
    assert await tc.sweep() == {"checked": 2, "closed": 0, "suggested": 0, "detached": 1}
    assert await tdb.todos.get("tk") == before      # a fact that cannot be read: untouched
    # a stored condition that can never be checked is removed once, with a note, and the
    # ToDo stays open: no endless warning, nothing closed
    bad = await tdb.todos.get("bad")
    assert bad["status"] == "pending" and bad["done_when"] is None
    assert "could not be checked" in json.loads(bad["linked_context"])["notes"]
    assert (await tc.sweep())["checked"] == 1


async def test_close_on_fact_never_closes_a_manual_todo(tdb):
    from core.todo_manager import todo_manager
    await _put(tdb, "m", source_type="manual")
    row = await tdb.todos.get("m")
    assert await todo_manager.close_on_fact(row, {"then": "done"}) is False
    assert (await tdb.todos.get("m"))["status"] == "pending"


# ── creation: source-object dedup and conditions ──────────────────────────────

async def test_create_dedups_by_source_ref(tdb):
    from core.todo_manager import todo_manager
    from schemas.todo import ToDoCreate
    first = await todo_manager.create(admitted_create(
        workspace_id="swarmws", title="Reminder: review waiting", source_type="email",
        source_ref="https://Code.Example.TEST/r/12/"))
    again = await todo_manager.create(admitted_create(
        workspace_id="swarmws", title="Second reminder, worded anew", source_type="slack",
        source_ref="https://code.example.test/r/12#c9"))
    assert again.id == first.id and first.source_ref == "https://code.example.test/r/12"
    other = await todo_manager.create(admitted_create(
        workspace_id="swarmws", title="Reminder: review waiting", source_type="email",
        source_ref="https://code.example.test/r/13"))
    assert other.id != first.id                     # same title, another object
    await tdb.todos.update(first.id, {"status": "handled"})
    after_close = await todo_manager.create(admitted_create(
        workspace_id="swarmws", title="Third reminder", source_type="email",
        source_ref="https://code.example.test/r/12"))
    assert after_close.id not in (first.id, other.id)  # only closed ones carried it


async def test_create_stores_a_checked_condition_and_refuses_a_bad_one(tdb):
    from core.todo_manager import todo_manager
    from schemas.todo import ToDoCreate
    made = await todo_manager.create(admitted_create(
        workspace_id="swarmws", title="Register before the 20th", source_type="chat",
        done_when={"kind": "date", "at": "2999-12-20"}))
    assert made.done_when == {"kind": "date", "at": "2999-12-20", "then": "expire"}
    with pytest.raises(ValueError):
        await todo_manager.create(admitted_create(workspace_id="swarmws", title="x", source_type="chat",
                                             done_when={"kind": "review", "ref": "r"}))



def test_owner_is_person_unless_the_type_is_named_swarms():
    for t in ("chat", "ai_detected", "email", "slack", "meeting", "integration"):
        assert tc.owner_is_person({"source_type": t}) is False
    for t in ("manual", "a_type_added_later", None, ""):
        assert tc.owner_is_person({"source_type": t}) is True


async def test_reopen_of_a_condition_suggestion_stays_open(tdb):
    """The person reopens their own ToDo a met condition put into review: the condition is
    removed, so the next sweep does not send it back for confirmation."""
    from core.todo_manager import todo_manager
    await _put(tdb, "p", source_type="manual", done_when=_PAST)
    assert (await tc.sweep())["suggested"] == 1
    assert await todo_manager.reopen("p") is True
    row = await tdb.todos.get("p")
    assert row["review_state"] is None and row["done_when"] is None
    assert "condition was removed" in json.loads(row["linked_context"])["notes"]
    assert await tc.sweep() == {"checked": 0, "closed": 0, "suggested": 0, "detached": 0}
    assert (await tdb.todos.get("p"))["review_state"] is None


async def test_confirming_a_lapse_cancels_it(tdb):
    """The person's own notice that lapsed goes to their review; their Confirm ends it as
    cancelled (a lapse is not work done), not handled."""
    from core.todo_manager import todo_manager
    await _put(tdb, "n", source_type="manual", done_when={"kind": "date", "at": "2020-01-01"})
    await tc.sweep()
    assert json.loads((await tdb.todos.get("n"))["linked_context"])["review_suggested_then"] == "expire"
    assert await todo_manager.confirm("n") is True
    row = await tdb.todos.get("n")
    assert row["status"] == "cancelled" and row["review_kind"] == "manual"
    await _put(tdb, "d", source_type="manual", done_when=_PAST)
    await tc.sweep()
    assert await todo_manager.confirm("d") is True
    assert (await tdb.todos.get("d"))["status"] == "handled"


async def test_a_run_that_ended_without_being_accepted_frees_the_todo(tdb, monkeypatch):
    """A Swarm Out run that is closed (discarded, expired, its Hive gone) will never be
    accepted: the ToDo is not left waiting for it; the condition goes, a note says why."""
    from core import swarm_out_settle
    monkeypatch.setattr(swarm_out_settle, "load", lambda did: {"abandoned_at": "2026-12-01T00:00:00Z"})
    await _put(tdb, "r", source_type="chat", done_when={"kind": "swarm_out_run", "ref": "so_0123456789ab"})
    assert (await tc.sweep())["detached"] == 1
    row = await tdb.todos.get("r")
    assert row["status"] == "pending" and row["done_when"] is None and row["closed_by"] is None
    assert "ended otherwise" in json.loads(row["linked_context"])["notes"]


async def test_source_ref_dedup_skips_a_todo_waiting_in_review(tdb):
    """A new request about an object whose ToDo waits for the person's Confirm is new work:
    folded into it, the person would confirm it and lose the request."""
    from core.todo_manager import todo_manager
    from schemas.todo import ToDoCreate
    await _put(tdb, "rev", source_type="email", review="completed", source_ref="https://x.test/r/9")
    made = await todo_manager.create(admitted_create(workspace_id="swarmws", title="Again", source_type="email",
                                                source_ref="https://x.test/r/9"))
    assert made.id != "rev"


@pytest.mark.skipif(os.name == "nt", reason="a POSIX shell script stands in for the toolkit program")
async def test_one_sweep_reads_the_toolkit_once_and_runs_checks_side_by_side(tdb, tmp_path, monkeypatch):
    import time as _time
    _toolkit(tmp_path, monkeypatch, 'sleep 1\necho \'{"state": "open"}\'\n')
    reads = []
    real = tc.toolkit_kinds
    monkeypatch.setattr(tc, "toolkit_kinds", lambda: reads.append(1) or real())
    for i in range(4):
        await _put(tdb, f"k{i}", done_when={"kind": "review", "ref": f"r-{i}", "states": ["merged"]})
    started = _time.monotonic()
    assert (await tc.sweep())["checked"] == 4
    assert reads == [1]
    assert _time.monotonic() - started < 3          # four 1-second checks, not one after another


async def test_start_sweep_runs_one_at_a_time(tdb, monkeypatch):
    import asyncio
    gate = asyncio.Event()
    calls = []

    async def slow_sweep():
        calls.append(1)
        await gate.wait()
    monkeypatch.setattr(tc, "sweep", slow_sweep)
    monkeypatch.setattr(tc, "_SWEEP_TASK", None)
    assert tc.start_sweep() is True
    await asyncio.sleep(0)
    assert tc.start_sweep() is False                # the first still runs
    gate.set()
    await tc._SWEEP_TASK
    assert tc.start_sweep() is True and calls
    await tc._SWEEP_TASK


@pytest.mark.skipif(os.name == "nt", reason="a POSIX shell script stands in for the toolkit program")
def test_a_final_toolkit_state_is_reported_final(tmp_path, monkeypatch):
    _toolkit(tmp_path, monkeypatch, 'echo \'{"state": "abandoned", "final": true}\'\n')
    got = tc.observe(tc.parse({"kind": "review", "ref": "r-1", "states": ["merged"]}))
    assert got == {"met": False, "observed": "abandoned", "source": "toolkit", "final": True}



async def test_each_review_carries_only_its_own_lapse_mark(tdb):
    """A lapse confirmed and reopened, then done for real: the next review is not read as a
    lapse again (its Confirm ends it handled)."""
    from core.todo_manager import todo_manager
    await _put(tdb, "m", source_type="manual", done_when={"kind": "date", "at": "2020-01-01"})
    await tc.sweep()
    assert await todo_manager.confirm("m") is True
    assert (await tdb.todos.get("m"))["status"] == "cancelled"
    assert await todo_manager.reopen("m") is True
    assert await todo_manager.to_review("m", "worked on in a session", source="hook_explicit") is True
    assert await todo_manager.confirm("m") is True
    assert (await tdb.todos.get("m"))["status"] == "handled"


async def test_a_new_review_drops_an_old_lapse_mark(tdb):
    """A mark left by an earlier review (older data) does not decide a later one."""
    from core.todo_manager import todo_manager
    await _put(tdb, "o", source_type="manual", linked={"review_suggested_then": "expire"})
    assert await todo_manager.to_review("o", "done in a session", source="hook_explicit") is True
    assert await todo_manager.confirm("o") is True
    assert (await tdb.todos.get("o"))["status"] == "handled"



async def test_confirm_leaves_a_work_packet_without_marks_as_it_is(tdb):
    from core.todo_manager import todo_manager
    await _put(tdb, "w", source_type="chat", review="completed")
    import sqlite3
    conn = sqlite3.connect(tdb.db_path)
    conn.execute("UPDATE todos SET linked_context = 'free text, not JSON' WHERE id = 'w'")
    conn.commit()
    conn.close()
    assert await todo_manager.confirm("w") is True
    row = await tdb.todos.get("w")
    assert row["status"] == "handled" and row["linked_context"] == "free text, not JSON"


async def test_an_edit_neither_sets_nor_drops_a_review_mark(tdb):
    from core.todo_manager import todo_manager
    from schemas.todo import ToDoUpdate
    await _put(tdb, "e", source_type="chat", review="completed",
               linked={"notes": "x", "review_suggested_by": "condition", "review_suggested_then": "done"})
    await todo_manager.update("e", ToDoUpdate(linked_context=json.dumps(
        {"notes": "edited", "review_suggested_then": "expire"})))
    ctx = json.loads((await tdb.todos.get("e"))["linked_context"])
    assert ctx == {"notes": "edited", "review_suggested_by": "condition", "review_suggested_then": "done"}
    await _put(tdb, "f", source_type="chat", linked={"notes": "y"})
    await todo_manager.update("f", ToDoUpdate(linked_context=json.dumps(
        {"notes": "y", "review_suggested_then": "expire"})))
    assert "review_suggested_then" not in json.loads((await tdb.todos.get("f"))["linked_context"])


@pytest.mark.skipif(os.name == "nt", reason="a POSIX shell script stands in for the toolkit program")
def test_an_answer_is_read_even_when_the_command_leaves_a_child_behind(tmp_path, monkeypatch):
    """A command that answers and exits while a child it started still holds its output:
    the answer is read at once and the child is ended (core.process_group.run)."""
    import signal
    import time as _time
    monkeypatch.setattr(tc, "TOOLKIT_TIMEOUT_S", 5)
    pidfile = tmp_path / "child.pid"
    _toolkit(tmp_path, monkeypatch, f"echo '{{\"state\": \"merged\"}}'\nsleep 30 &\necho $! > {pidfile}\n")
    started = _time.monotonic()
    got = tc.observe(tc.parse({"kind": "review", "ref": "r-1", "states": ["merged"]}))
    assert got is not None and got["met"] is True
    assert _time.monotonic() - started < 4
    child = int(pidfile.read_text().strip())
    deadline = _time.monotonic() + 5
    alive = True
    while alive and _time.monotonic() < deadline:
        try:
            os.kill(child, 0)
            _time.sleep(0.05)
        except ProcessLookupError:
            alive = False
    if alive:
        os.kill(child, signal.SIGKILL)
    assert not alive, "the command's child outlived its answer"


def test_migration_v36_adds_the_condition_columns_to_a_v35_store(tmp_path):
    """A store already at user_version 35 (every existing install) gets done_when,
    closed_by and source_ref and the source_ref index; its ToDos stay as they were."""
    import sqlite3

    from tests.test_carriers_agentcore import _make_db
    from database.sqlite import CURRENT_SCHEMA_VERSION
    path = tmp_path / "m.db"
    _make_db(path)
    with sqlite3.connect(path) as c:
        c.execute("INSERT INTO todos (id, workspace_id, title, source_type, status, priority, "
                  "created_at, updated_at) VALUES ('t', 'w', 'x', 'manual', 'pending', 'none', 'now', 'now')")
        c.execute("DROP INDEX idx_todos_source_ref")
        for col in ("done_when", "closed_by", "source_ref"):     # a v35 store: no columns yet
            c.execute(f"ALTER TABLE todos DROP COLUMN {col}")
        c.execute("PRAGMA user_version = 35")
    _make_db(path)
    with sqlite3.connect(path) as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION >= 36
        cols = {r[1] for r in c.execute("PRAGMA table_info(todos)")}
        assert {"done_when", "closed_by", "source_ref"} <= cols
        assert "idx_todos_source_ref" in {r[1] for r in c.execute("PRAGMA index_list(todos)")}
        assert c.execute("SELECT id, title, done_when, source_ref FROM todos").fetchall() == [("t", "x", None, None)]
