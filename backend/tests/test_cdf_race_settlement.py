"""A race record that is settled does not stay open (core/ingestion/writer, store schema v12).

What must hold:
- a person's edit that loses a race raises StaleRevision and records no ``user_race`` event;
  a race nobody is told of (a resumed plan, a repository sync) is recorded;
- a unit's race is recorded with its unit, and is settled in the transaction that marks that
  unit ``written``, by every path that does so; deferred, poisoned or fenced, it stays;
- the other integrity kinds are never touched, and ``ingest resolve`` refuses all four;
- schema v12 settles the older events of both kinds once and leaves every other one.

Methodology: the real store (``connect_rw``) and writer over a temporary workspace. A race
is a write to the target file at a step boundary, where another program's write would land.
"""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest

from core.ingestion import events, governed_edit, writer
from core.ingestion.api import StaleRevision
from tests.test_cdf_writer_core import _decision, _unit

BASE = "# M\n\n## Guidelines\n"
OTHERS = sorted(events.INTEGRITY - {"user_race"})


@pytest.fixture
def cdf(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    workspace = tmp_path / "SwarmWS"
    (workspace / ".context").mkdir(parents=True)
    (tmp_path / "data").mkdir()
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path / "data"))
    monkeypatch.setenv("SWARM_WORKSPACE", str(workspace))
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    conn.execute("INSERT INTO ingestion_owner(id,epoch,pid,started_at) VALUES (1,1,?,'t')", (os.getpid(),))
    conn.execute("INSERT INTO ingestion_inbox(id,idem_key,source,source_ref,lane,payload,payload_schema,"
                 "content_hash,envelope,project_snapshot,created_at) VALUES "
                 "('candidate','i','remember','r','immediate','{}','v1','h','{}','{}','2026-12-24T00:00:00+00:00')")
    memory = workspace / ".context" / "MEMORY.md"
    memory.write_text(BASE, encoding="utf-8")
    writer.ensure_baseline()
    yield {"conn": conn, "memory": memory, "ws": workspace}
    conn.close()


def _events(conn, kind="user_race"):
    return [(json.loads(d), r) for d, r in conn.execute(
        "SELECT detail,resolved FROM ingestion_events WHERE kind=? ORDER BY id", (kind,))]


def _open_items():
    from core import attention_authority
    return {i.id: i for i in attention_authority._collect_ingestion()}


def _change_at_step(monkeypatch, memory: Path, step: str):
    """Another program writes the file just as the plan starts *step*, once."""
    real = writer._claim_step
    left = [1]

    def claim(conn, op_id, at, epoch):
        if at == step and left:
            left.pop()
            memory.write_text(memory.read_text(encoding="utf-8") + "\nsomeone else\n", encoding="utf-8")
        return real(conn, op_id, at, epoch)
    monkeypatch.setattr(writer, "_claim_step", claim)


def _apply(conn, unit_id: str) -> str:
    conn.execute("UPDATE ingestion_units SET state='judged' WHERE unit_id=?", (unit_id,))
    row = conn.execute("SELECT * FROM ingestion_units WHERE unit_id=?", (unit_id,)).fetchone()
    return writer.apply_unit(_decision(unit_id, "MEMORY", ".context/MEMORY.md", "Guidelines"), row, conn)


def _raced(cdf, monkeypatch, unit_id="race.1", step="archive_applied") -> None:
    _unit(cdf["conn"], unit_id, "Planned text.")
    _change_at_step(monkeypatch, cdf["memory"], step)
    assert _apply(cdf["conn"], unit_id) == "deferred"


def _state(conn, unit_id="race.1") -> str:
    return conn.execute("SELECT state FROM ingestion_units WHERE unit_id=?", (unit_id,)).fetchone()[0]


# ── a person's edit ──────────────────────────────────────────────────────────

def test_the_loser_of_two_edits_is_told_and_leaves_no_event(cdf, monkeypatch):
    memory, revision = cdf["memory"], governed_edit.revision_of(cdf["memory"])
    real, nested = governed_edit._execute_plan, []

    def other_edit_first(conn, plan, **kw):
        if not nested:           # the second edit lands between the first one's plan and write
            nested.append(1)
            governed_edit.apply_user_edit(memory, b"# M\n\nsecond\n", expected_revision=revision, actor="user")
        return real(conn, plan, **kw)
    monkeypatch.setattr(governed_edit, "_execute_plan", other_edit_first)
    with pytest.raises(StaleRevision):
        governed_edit.apply_user_edit(memory, b"# M\n\nfirst\n", expected_revision=revision, actor="user")
    assert memory.read_bytes() == b"# M\n\nsecond\n"
    steps = [r[0] for r in cdf["conn"].execute(
        "SELECT step FROM ingestion_writes WHERE op_kind='user_edit' ORDER BY step")]
    assert steps == ["abandoned", "done"]                 # it did race, inside the writer
    assert _events(cdf["conn"]) == [] and "ingestion:user_race" not in _open_items()


@pytest.mark.parametrize("step", ["planned", "archive_applied"])
def test_an_edit_losing_at_any_step_leaves_no_event(cdf, monkeypatch, step):
    _change_at_step(monkeypatch, cdf["memory"], step)
    with pytest.raises(StaleRevision):
        governed_edit.apply_user_edit(cdf["memory"], b"# M\n\nmine\n", actor="user",
                                      expected_revision=governed_edit.revision_of(cdf["memory"]))
    assert "someone else" in cdf["memory"].read_text(encoding="utf-8")
    assert _events(cdf["conn"]) == []


def test_an_edit_overwritten_right_after_its_write_leaves_no_event(cdf, monkeypatch):
    from core.ingestion.materializer import get_materializer
    cls = type(get_materializer())
    real = cls.write_bytes

    def overwritten(self, path, data, *, op_id):
        out = real(self, path, data, op_id=op_id)
        if Path(path) == cdf["memory"]:                   # not the archive copy
            Path(path).write_text("someone else\n", encoding="utf-8")
        return out
    monkeypatch.setattr(cls, "write_bytes", overwritten)
    with pytest.raises(StaleRevision):
        governed_edit.apply_user_edit(cdf["memory"], b"# M\n\nmine\n", actor="user",
                                      expected_revision=governed_edit.revision_of(cdf["memory"]))
    assert _events(cdf["conn"]) == []


def test_an_edit_recovery_resumes_records_its_race(cdf, monkeypatch):
    """The process that asked for the edit is gone: nobody else can learn of the loss."""
    memory = cdf["memory"]
    with monkeypatch.context() as m:
        m.setattr(governed_edit, "_execute_plan", lambda *a, **k: (_ for _ in ()).throw(RuntimeError("died")))
        with pytest.raises(RuntimeError, match="died"):
            governed_edit.apply_user_edit(memory, b"# M\n\nmine\n", actor="user",
                                          expected_revision=governed_edit.revision_of(memory))
    _change_at_step(monkeypatch, memory, "planned")
    assert writer.recover(cdf["conn"])["abandoned"] == 1
    ((detail, resolved),) = _events(cdf["conn"])
    assert detail["op_id"].startswith("user-edit:") and "unit_id" not in detail and resolved == 0


def test_a_sync_that_loses_a_race_is_recorded(cdf, monkeypatch):
    """A sync's caller only logs the failure, so its record stays."""
    memory = cdf["memory"]
    before = governed_edit.sync_baseline_revision(memory, writer.ensure_baseline())
    memory.write_text(BASE + "\nsynced\n", encoding="utf-8")
    _change_at_step(monkeypatch, memory, "archive_applied")
    with pytest.raises(RuntimeError, match="deferred"):
        governed_edit.apply_sync([memory], {str(memory): before},
                                 {str(memory): governed_edit.sync_revision_of(memory)}, "test")
    ((detail, resolved),) = _events(cdf["conn"])
    assert detail["op_id"].startswith("sync:") and resolved == 0


# ── a unit's race ────────────────────────────────────────────────────────────

@pytest.mark.parametrize("step", ["planned", "archive_applied"])
def test_a_units_race_is_settled_when_the_unit_is_written(cdf, monkeypatch, step):
    conn = cdf["conn"]
    _raced(cdf, monkeypatch, step=step)
    ((detail, resolved),) = _events(conn)
    assert detail["unit_id"] == "race.1" and resolved == 0 and _state(conn) == "deferred"
    item = _open_items()["ingestion:user_race"]
    assert item.tier == "blocking" and item.dispatch["context"]["unit_id"] == "race.1"

    assert _apply(conn, "race.1") == "done"
    assert _state(conn) == "written"
    assert "cand:race.1" in cdf["memory"].read_text(encoding="utf-8")
    assert _events(conn) == [(detail, 1)]                 # settled, and the row stays
    assert "ingestion:user_race" not in _open_items()


def test_every_race_of_the_unit_is_settled_and_no_other_units(cdf, monkeypatch):
    conn = cdf["conn"]
    _raced(cdf, monkeypatch)
    _change_at_step(monkeypatch, cdf["memory"], "archive_applied")
    assert _apply(conn, "race.1") == "deferred"           # it lost twice
    _raced(cdf, monkeypatch, unit_id="race.10")
    assert _apply(conn, "race.1") == "done"
    assert [(d["unit_id"], r) for d, r in _events(conn)] == [("race.1", 1), ("race.1", 1), ("race.10", 0)]
    assert "ingestion:user_race" in _open_items()


def test_a_race_recorded_without_its_unit_id_is_settled_by_its_op_id(cdf, monkeypatch):
    """Recorded by an earlier version while the unit was still deferred at the upgrade."""
    conn = cdf["conn"]
    _raced(cdf, monkeypatch)
    conn.execute("UPDATE ingestion_events SET detail=json_remove(detail,'$.unit_id')")
    conn.execute("INSERT INTO ingestion_events(at,kind,detail) VALUES('t','user_race','not json')")
    assert _apply(conn, "race.1") == "done"
    assert [r[0] for r in conn.execute("SELECT resolved FROM ingestion_events ORDER BY id")] == [1, 0]


def test_a_unit_recovery_marks_written_settles_its_race(cdf, monkeypatch):
    """The process stopped after the plan was done, before the unit was marked written."""
    conn = cdf["conn"]
    _raced(cdf, monkeypatch)
    with monkeypatch.context() as m:
        m.setattr(writer, "_mark_written", lambda *a, **k: None)
        assert _apply(conn, "race.1") == "done"
    assert _state(conn) == "writing" and _events(conn)[0][1] == 0
    writer.recover(conn)
    assert _state(conn) == "written" and _events(conn)[0][1] == 1


def test_written_and_settled_are_one_transaction(cdf, monkeypatch):
    conn = cdf["conn"]
    _raced(cdf, monkeypatch)
    conn.execute("CREATE TRIGGER stop BEFORE UPDATE ON ingestion_events "
                 "BEGIN SELECT RAISE(ABORT,'process died'); END")
    with pytest.raises(sqlite3.Error, match="process died"):
        _apply(conn, "race.1")
    assert _state(conn) == "writing" and _events(conn)[0][1] == 0 and not conn.in_transaction
    conn.execute("DROP TRIGGER stop")
    writer.recover(conn)
    assert _state(conn) == "written" and _events(conn)[0][1] == 1


def test_a_re_home_that_loses_a_race_leaves_no_open_event(cdf, monkeypatch):
    """The unit is put back, written at its old home, and a later pass moves it."""
    from core.ingestion import rehome
    from core.ingestion.contracts import Destination
    conn = cdf["conn"]
    ddd = cdf["ws"] / "Projects" / "P" / "2-understanding" / "TECH.md"
    ddd.parent.mkdir(parents=True)
    ddd.write_text("# T\n\n## Conventions\n", encoding="utf-8")
    old = "Projects/P/2-understanding/TECH.md"
    decision = _decision("move.1", "DDD", old, "Conventions")
    decision["destination"]["project"] = "P"
    assert writer.apply_unit(decision, _unit(conn, "move.1", "Planned text."), conn) == "done"
    rehome.ensure_table(conn)
    plan = {"unit_id": "move.1", "from": old, "from_anchor": f"{old}#Conventions#cand:move.1",
            "to": ".context/MEMORY.md",
            "destination": Destination(store="MEMORY", relative_path=".context/MEMORY.md", section="Guidelines"),
            "decision": _decision("move.1", "MEMORY", ".context/MEMORY.md", "Guidelines")}
    _raced(cdf, monkeypatch)                              # another unit's race stays
    _change_at_step(monkeypatch, cdf["memory"], "archive_applied")
    assert rehome._write(conn, plan, cdf["ws"]) is False
    assert _state(conn, "move.1") == "written" and "cand:move.1" in ddd.read_text(encoding="utf-8")
    assert [(d["unit_id"], r) for d, r in _events(conn)] == [("race.1", 0), ("move.1", 1)]
    assert rehome._write(conn, plan, cdf["ws"]) is True


def test_an_owner_that_was_replaced_settles_nothing(cdf, monkeypatch):
    conn = cdf["conn"]
    _raced(cdf, monkeypatch)
    conn.execute("UPDATE ingestion_units SET state='writing', owner_epoch=2")
    writer._mark_written(conn, "race.1", 1)
    assert _state(conn) == "writing" and _events(conn)[0][1] == 0


def test_a_poisoned_units_race_stays_until_it_is_requeued_and_written(cdf, monkeypatch):
    conn = cdf["conn"]
    _unit(conn, "race.1", "Planned text.")
    for _ in range(writer.DEFER_LIMIT):
        _change_at_step(monkeypatch, cdf["memory"], "archive_applied")
        assert _apply(conn, "race.1") == "deferred"
    assert _state(conn) == "failed_poison"
    writer.recover(conn)                                  # nothing later closes them either
    assert [r for _, r in _events(conn)] == [0] * writer.DEFER_LIMIT
    # such a unit has no poison item of its own: this item's text names its requeue
    items = _open_items()
    assert not [i for i in items if i.startswith("ingestion:poison")]
    assert "ingest requeue --reason retries_exhausted" in items["ingestion:user_race"].dispatch["message"]
    from core.ingestion.pipeline_v2 import requeue_units
    assert requeue_units("retries_exhausted") == 1
    assert _apply(conn, "race.1") == "done"
    assert [r for _, r in _events(conn)] == [1] * writer.DEFER_LIMIT


def test_the_other_integrity_kinds_stay_when_the_unit_is_written(cdf, monkeypatch):
    conn = cdf["conn"]
    _raced(cdf, monkeypatch)
    detail = json.dumps({"unit_id": "race.1", "op_id": "ingestion:race.1"})
    for kind in OTHERS:
        conn.execute("INSERT INTO ingestion_events(at,kind,detail) VALUES('t',?,?)", (kind, detail))
    assert _apply(conn, "race.1") == "done"
    for kind in OTHERS:
        assert [r for _, r in _events(conn, kind)] == [0]
    for kind in sorted(events.INTEGRITY):
        with pytest.raises(ValueError, match="never resolve it"):
            events.resolve(kind, 10**6)


# ── the events recorded before (schema v12) ──────────────────────────────────

def _old_store(conn) -> dict[str, int]:
    """Events as the earlier version recorded them; {name: event id}."""
    for op, kind, step in (("user-edit:lost", "user_edit", "abandoned"), ("user-edit:done", "user_edit", "done"),
                           ("sync:lost", "user_edit", "abandoned"), ("user-tree:lost", "user_tree_move", "abandoned")):
        conn.execute("INSERT INTO ingestion_writes(op_id,op_kind,target_path,step,created_at,updated_at) "
                     "VALUES(?,?,'.context/MEMORY.md',?,'t','t')", (op, kind, step))
    for state in ("written", "deferred", "failed_poison", "rejected", "reinforced"):
        _unit(conn, f"{state}.unit", "x")
        conn.execute("UPDATE ingestion_units SET state=? WHERE unit_id=?", (state, f"{state}.unit"))
    for state in ("written", "failed_poison"):            # rows the 30-day cleanup removed
        conn.execute("INSERT INTO ingestion_eval_log(unit_id,at,source,state,reason,record) "
                     "VALUES(?,'t','S6',?,'-','{}')", (f"cleaned-{state}.unit", state))
    rows = [("user_race", op) for op in (
        "user-edit:lost", "user-edit:done", "user-edit:unknown", "sync:lost", "user-tree:lost",
        "ingestion:written.unit", "ingestion:deferred.unit", "ingestion:failed_poison.unit",
        "ingestion:rejected.unit", "ingestion:reinforced.unit", "ingestion:gone.unit",
        "ingestion:cleaned-written.unit", "ingestion:cleaned-failed_poison.unit")]
    rows += [(kind, "user-edit:lost") for kind in (*OTHERS, "recovery_failed")]
    ids = {}
    for kind, op in rows:
        detail = json.dumps({"op_id": op, "target_path": ".context/MEMORY.md", "reason": "user_race"})
        ids[f"{kind} {op}"] = conn.execute(
            "INSERT INTO ingestion_events(at,kind,detail) VALUES('t',?,?)", (kind, detail)).lastrowid
    ids["unreadable"] = conn.execute(
        "INSERT INTO ingestion_events(at,kind,detail) VALUES('t','user_race','not json')").lastrowid
    return ids


def _resolved(conn) -> set[int]:
    return {r[0] for r in conn.execute("SELECT id FROM ingestion_events WHERE resolved=1")}


def test_v12_settles_the_old_events_that_are_over_once(cdf):
    from core.ingestion.store import connect_rw, ingestion_db_path
    ids = _old_store(cdf["conn"])
    cdf["conn"].execute("PRAGMA user_version=11")
    before = [tuple(r) for r in cdf["conn"].execute("SELECT id,at,kind,detail FROM ingestion_events ORDER BY id")]
    over = {ids[f"user_race {op}"] for op in ("user-edit:lost", "ingestion:written.unit",
                                              "ingestion:cleaned-written.unit")}
    conn = connect_rw()
    try:
        assert conn.execute("PRAGMA user_version").fetchone()[0] == 12
        assert _resolved(conn) == over
        after = [tuple(r) for r in conn.execute("SELECT id,at,kind,detail FROM ingestion_events ORDER BY id")]
        assert after == before                            # only the flag changed
        assert _state(conn, "deferred.unit") == "deferred"
    finally:
        conn.close()
    store = Path(ingestion_db_path())
    (backup,) = store.parent.glob(f"{store.name}.pre-v12-from-v11-*.bak")
    with sqlite3.connect(f"file:{backup}?mode=ro", uri=True) as check:
        assert check.execute("SELECT COUNT(*) FROM ingestion_events WHERE resolved=0").fetchone()[0] == len(ids)


def test_v12_runs_once_and_running_its_rule_again_changes_nothing(cdf):
    from core.ingestion.store import _V12_DDL, connect_rw
    ids = _old_store(cdf["conn"])
    cdf["conn"].execute("PRAGMA user_version=11")
    connect_rw().close()
    first = _resolved(cdf["conn"])
    assert first
    cdf["conn"].execute("UPDATE ingestion_events SET resolved=0 WHERE id=?", (ids["user_race user-edit:lost"],))
    connect_rw().close()                                  # already at v12: the rule does not run
    assert _resolved(cdf["conn"]) == first - {ids["user_race user-edit:lost"]}
    cdf["conn"].executescript(_V12_DDL)
    assert _resolved(cdf["conn"]) == first
    cdf["conn"].executescript(_V12_DDL)
    assert _resolved(cdf["conn"]) == first
