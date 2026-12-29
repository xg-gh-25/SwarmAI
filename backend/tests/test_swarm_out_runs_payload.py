"""GET /api/swarm-out/runs over a long log (core/swarm_out ``runs_body``,
core/swarm_out_answer, core/record_cache).

Questions:
1. is the list's answer for 771 runs of real lengths under 500 KB, with every field a list of
   the desktop reads as the snapshot has it, and is the rest of a run its own read, while the
   in-process snapshot keeps the whole row and the CLI gets whole rows?
2. is one snapshot encoded once, off the event loop, for polls one after another and at the
   same time, and again after a command, a correction being sent and a renamed machine?
3. is a settled run's record not parsed again while its file is unchanged, seen as soon as
   it changes, and is a run that can still change read from disk each time?
4. does an encoding that failed leave nothing behind, and does the kept-record store stay
   within its bound?
5. does a reader that names the answer it holds get exactly what changed since, and the
   whole answer when it is not known any more?
A re-send from the whole row after a poll: tests/test_elastic_dispatch_e2e.py.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import sqlite3
import threading
from pathlib import Path

import pytest

from core import hive_bundle, hive_return, record_cache, swarm_out, swarm_out_answer
from core import swarm_out_results, swarm_out_settle
from tests import _swarm_out_log as log

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture
def host(tmp_path, monkeypatch):
    """A Host with one stopped Hive and the session that answers for every run."""
    state, db = tmp_path / "state", tmp_path / "data.db"
    state.mkdir()
    with sqlite3.connect(db) as c:
        c.execute("CREATE TABLE hive_instances (id TEXT, name TEXT, status TEXT, alias TEXT)")
        c.execute("INSERT INTO hive_instances VALUES (?, 'worker-1', 'stopped', NULL)", (log.HIVE,))
    monkeypatch.setattr(swarm_out, "_state_dir", lambda: state)
    monkeypatch.setattr(swarm_out, "_db_path", lambda: str(db))
    monkeypatch.setattr(swarm_out_results, "_start_check", lambda r: False)
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    fresh = dict(at=None, data=None, task=None, task_gen=0, gen=0, body=None, whole=None)
    monkeypatch.setattr(swarm_out, "_SNAPSHOT", fresh)
    monkeypatch.setattr(swarm_out, "_CORRECTIONS", {})
    record_cache.clear()
    yield state
    record_cache.clear()


def _unpack(table: dict) -> list[dict]:
    """The rows of a table, without the fields a row does not have (as the desktop's
    services/runsTable reads it)."""
    rows: list[dict] = [{} for _ in range(table["n"])]
    for field, col in table["cols"].items():
        values = table["same"].get(field)
        *parents, leaf = field.split(".")
        for row, cell in zip(rows, col):
            value = cell if values is None else values[cell]
            if value is None:
                continue
            for p in parents:
                row = row.setdefault(p, {})
            row[leaf] = value
    return rows


def _runs(answer: dict) -> list[dict]:
    """The rows of an answer, as the desktop makes them (services/runsTable)."""
    return _unpack(answer["table"])


def _get(path="", **params):
    """The route's answer, as a client reads it; the list as the desktop asks for it."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routers.swarm_out import router
    app = FastAPI()
    app.include_router(router, prefix="/api/swarm-out")
    r = TestClient(app).get(f"/api/swarm-out/runs{path}", params={**({} if path else {"table": True}), **params})
    assert r.status_code == 200 and r.headers["content-type"] == "application/json"
    return r


@pytest.fixture
def encodings(monkeypatch):
    """The threads each encoding ran in."""
    real, ran = swarm_out_answer.encode_answer, []

    def encode(data, as_of):
        ran.append(threading.current_thread())
        return real(data, as_of)
    monkeypatch.setattr(swarm_out_answer, "encode_answer", encode)
    return ran


# ── 1. what the answer carries ──

def _real_lengths(i: int, row: dict) -> None:
    """The made-up log repeats itself; a real one does not. Give *row* a title, a session, an
    owner and figures of its own, as long as they get."""
    row["title"] = f"{i} 把列表里每一行要显示的内容和打开之后才看的内容分开，慢的读取放到后面，页面先显示"
    row["session_id"] = f"{i:08x}-2222-4333-8444-{i:012x}"
    row["owner_session"] = f"{i % 90:08x}-2222-4333-8444-555555555555"
    row["result"].update(cost_usd=1.234567 + i, active_s=1700 + i * 7, turns=1 + i % 9, tokens={
        "input": 10_000 + i * 31, "output": 20_000 + i * 17, "cache_read": 3_000_000 + i * 1009,
        "cache_write": 400_000 + i * 101})
    row["machine"] = {"seconds": 900 + i, "usd": 0.123456 + i / 1000}
    row.update(plan=f"plan_{i % 60:012x}", wp=f"W{i % 7}")


def test_the_list_of_771_runs_is_under_500_kb(host):
    log.generate(host, 771)
    assert len(_get(table=False).content) > 3_500_000              # what it was
    kept = swarm_out.snapshot()
    for i, row in enumerate(kept["runs"]):
        _real_lengths(i, row)
    swarm_out._SNAPSHOT["body"] = None
    r = _get()
    assert len(r.content) < 500_000
    sent = _runs(r.json())
    assert [x["dispatch_id"] for x in sent] == [x["dispatch_id"] for x in kept["runs"]] and len(sent) == 771
    for one, row in zip(sent, kept["runs"]):
        for k in ("title", "session_id", "owner_session", "stage", "machine", "plan", "wp", "actions", "end"):
            assert one[k] == row[k]
        for k in ("ended", "ended_at", "active_s", "turns", "tokens", "cost_usd"):
            assert one["result"][k] == row["result"][k]
        assert one["project_agent"] == {k: row["project_agent"][k] for k in swarm_out_answer.AGENT_FIELDS}
        assert row["round_task"] and row["work_checks"]          # what a new round is sent
    states = {x["stage"] for x in sent}
    assert "accepted" in states and len(states) > 1              # settled runs and open ones


def test_a_list_leaves_the_rest_to_the_runs_own_read_and_the_cli_gets_whole_rows(host):
    log.generate(host, 8)
    whole = json.loads(json.dumps(swarm_out.snapshot() or asyncio.run(swarm_out.refresh_runs())))
    for row in whole["runs"]:
        del row["round_task"], row["work_checks"], row["project_agent"]["policies"], row["project_agent"]["validations"]
        row.setdefault("hive_alias", None)      # read as it is now, for every answer
    assert _get(table=False).json() == whole
    listed, opened = _runs(_get().json())[0], _get(f"/{log.did(7)}").json()
    assert opened == whole["runs"][0]
    assert opened["brief"] and opened["timings"] and opened["project_agent"]["acceptance"] and opened["result"]["checks"]
    assert not {"brief", "timings", "repos", "placement"} & set(listed)
    assert "acceptance" not in listed["project_agent"] and "checks" not in listed["result"]
    # one who does not ask for the table (the CLI, an app window from before it) gets plain rows,
    # also when it names an answer it held
    assert _get(table=False, known=_get().json()["token"]).json() == whole
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routers.swarm_out import router
    app = FastAPI()
    app.include_router(router, prefix="/api/swarm-out")
    assert TestClient(app).get("/api/swarm-out/runs/so_nobody").status_code == 404


def test_the_desktop_reads_no_field_of_a_list_row_that_is_not_sent():
    """A list of the desktop reads ``SwarmOutRun`` (services/swarmOut.ts), a run's page
    ``SwarmOutOpenRun``: a field the list does not get is not in the first, so a reader of one
    does not compile."""
    ts = (REPO / "desktop" / "src" / "services" / "swarmOut.ts").read_text(encoding="utf-8")

    def fields(name: str) -> set[str]:
        body = re.search(rf"export interface {name}(?: extends [^{{]+)? \{{(.*?)\n\}}", ts, re.S).group(1)
        return set(re.findall(r"^  (\w+)\??:", body, re.M))
    parts = {"project_agent", "result", "funnel", "settle", "rounds", "dispatched_from"}
    assert fields("SwarmOutRun") == set(swarm_out_answer.ROW_FIELDS) | parts
    assert fields("SwarmOutRunAgent") == set(swarm_out_answer.AGENT_FIELDS)
    assert set(swarm_out_answer.RESULT_FIELDS) <= fields("SwarmOutRunResult")
    assert "brief" in fields("SwarmOutOpenRun")
    assert not fields("SwarmOutOpenRun") & set(swarm_out_answer.ROW_LEFT_OUT)


def test_a_table_gives_back_the_rows_it_was_made_of():
    """Values that repeat and values that do not, 1 and 1.0 and true, a part one row lacks, an
    empty list of rows."""
    rows = [{"dispatch_id": f"r{i}", "hive": "a" if i % 2 else "b", "n": [1, 1.0, True][i % 3],
             **({"result": {"work": {"human": {"said": i % 2}}, "ended_at": f"t{i}"}} if i % 4 else {})}
            for i in range(12)]
    table = json.loads(json.dumps(swarm_out_answer.pack(rows)))
    assert [repr(r) for r in _unpack(table)] == [repr(r) for r in rows]
    assert set(table["same"]) == {"hive", "n", "result.work.human.said"}
    assert _unpack(swarm_out_answer.pack([])) == []


def test_what_a_list_row_says_and_leaves_out():
    """A field of the list is sent as it is, also when it is empty (a run with no command is not
    one that names none; a stage list that was not read is an empty one); one the row does not
    have is not made up."""
    row = swarm_out_answer.list_row({
        "dispatch_id": "so_1", "title": "é", "why": None, "stuck": False, "needs_person": False, "owner_session": None,
        "dispatched_from": "s1", "stage": "accepted", "actions": [], "person_decisions": 0, "sending": {"now": "old"},
        "live_stage": {"run_id": "run_1", "stage": "build", "stages": [], "at": None}, "brief": "of its page",
        "funnel": {"gates": [{"key": "review", "state": "done", "by": "agent"}, {"key": "land", "state": "done"}],
                   "current": None, "ask": None, "reruns": 0},
        "result": {"ended": "completed", "ended_at": "t", "final_at": "t", "provisional": False,
                   "turn_spans": [{"start": "a", "end": "b"}, {"start": "c", "end": None, "by": "agent"}],
                   "work": {"repos": [{"commits_total": 2, "url": "u"}, {"commits_total": 1}], "files": [{"path": "p"}]},
                   "pipeline": {"run_id": "run_1", "status": "x", "audit": [{"dim": "D", "verdict": "PASS", "detail": "long"}]}}})
    [sent] = _unpack(json.loads(json.dumps(swarm_out_answer.pack([row]))))
    for got in (row, sent):
        assert got["actions"] == [] and got["live_stage"]["stages"] == [] and got["stuck"] is False
        assert got["needs_person"] is False and got["funnel"]["gates"] == [{"key": "land", "state": "done"}]
        assert not {"brief", "sending", "dispatched_from", "cleanup_soon"} & set(got)
        res = got["result"]
        assert res["provisional"] is False and "final_at" not in res and res["turn_spans"][0]["start"] == "c"
        assert res["pipeline"]["audit"] == [{"dim": "D", "verdict": "PASS"}]
        # commits with no bundle are only on the Hive: what discarding the run would lose
        assert res["work"]["repos"] == [{"commits_total": 3, "unsealed": True}]
    # a row that does not know of owners at all: the session that sent it is said
    assert swarm_out_answer.list_row({"dispatch_id": "so_2", "dispatched_from": "s1"})["dispatched_from"] == "s1"


def test_an_empty_answer():
    empty = swarm_out_answer.encode_answer({"runs": []}, [])
    assert json.loads(empty.body) == {"table": {"n": 0, "cols": {}, "same": {}}, "token": empty.token}


def test_a_number_that_is_not_one_is_null_and_not_a_failed_poll():
    """As the route answered it before it wrote its own bytes."""
    data = {"runs": [{"dispatch_id": "so_1", "machine": {"usd": float("nan"), "seconds": 1.5}}], "asks": []}
    sent = json.loads(swarm_out_answer.encode_answer(data, [{}]).body)
    assert _runs(sent)[0]["machine"] == {"seconds": 1.5} and sent["asks"] == []
    assert json.loads(swarm_out_answer.encode_whole(data, [{}]))["runs"][0]["machine"] == {"usd": None, "seconds": 1.5}


def _merged(base: dict, got: dict) -> dict:
    """What the desktop makes of an answer to ``known`` (services/swarmOut mergeRuns)."""
    if got.get("unchanged"):
        return base
    if "table" in got:
        return {k: v for k, v in got.items() if k != "table"} | {"runs": _runs(got)}
    changed = _unpack(got["changed"])
    by = {r["dispatch_id"]: r for r in base["runs"]} | {r["dispatch_id"]: r for r in changed}
    rest = {k: v for k, v in got.items() if k not in ("since", "ids", "changed")}
    return rest | {"runs": [by[i] for i in got["ids"]]}


def test_a_reader_that_names_its_answer_gets_only_what_changed():
    """A row changed, one new in front, one gone and another field changed: the difference
    put onto the held answer is the whole new answer. Nothing changed: no rows at all."""
    def data(*rows, asks=()):
        return {"runs": [{"dispatch_id": i, "state": s} for i, s in rows], "asks": list(asks)}

    def enc(d):
        return swarm_out_answer.encode_answer(d, [{} for _ in d["runs"]])
    old, new = enc(data(("a", 1), ("b", 1), ("c", 1))), enc(data(("n", 1), ("a", 1), ("b", 2), asks=["q"]))
    delta = json.loads(new.since(old.token))
    assert delta["changed"]["cols"]["dispatch_id"] == ["n", "b"] and "table" not in delta
    whole = [_merged({}, json.loads(a.body)) for a in (old, new)]
    assert _merged(whole[0], delta) == whole[1]
    assert json.loads(new.since(new.token)) == {"token": new.token, "unchanged": True}
    # the same content encoded again (a new snapshot in which nothing moved) is the same answer
    assert enc(data(("n", 1), ("a", 1), ("b", 2), asks=["q"])).token == new.token
    # only what is outside the rows changed: no row is sent, and it is not "unchanged"
    asked = json.loads(enc(data(("n", 1), ("a", 1), ("b", 2), asks=["r"])).since(new.token))
    assert asked["changed"]["n"] == 0 and asked["asks"] == ["r"]


def test_a_token_nobody_knows_and_rows_that_cannot_be_named_get_the_whole_answer(monkeypatch):
    monkeypatch.setattr(swarm_out_answer, "_HELD_MAX", 2)
    first = swarm_out_answer.encode_answer({"runs": [{"dispatch_id": "a", "wp": "0"}]}, [{}])
    for n in (1, 2):
        last = swarm_out_answer.encode_answer({"runs": [{"dispatch_id": "a", "wp": str(n)}]}, [{}])
    assert last.since(first.token) == last.body                   # pushed out by the later ones
    assert last.since("nonsense") == last.since(None) == last.body
    twice = swarm_out_answer.encode_answer({"runs": [{"dispatch_id": "a"}, {"dispatch_id": "a"}]}, [{}, {}])
    assert twice.since(last.token) == twice.body


def test_the_route_answers_a_known_token_with_the_difference(host):
    log.generate(host, 8)
    whole = _get().json()
    assert _get(known=whole["token"]).json() == {"token": whole["token"], "unchanged": True}


# ── 2. encoded once per snapshot, off the event loop ──

def test_polls_of_one_snapshot_encode_once_off_the_event_loop(host, encodings):
    log.generate(host, 8)

    async def go():
        first = await swarm_out.runs_body()
        later = await asyncio.gather(*(swarm_out.runs_body() for _ in range(3)))
        assert all(b is first for b in later)
        assert len(encodings) == 1 and encodings[0] is not threading.current_thread()
        # another snapshot of the same runs has bytes of its own
        await swarm_out.refresh_runs()
        both = await asyncio.gather(swarm_out.runs_body(), swarm_out.runs_body())
        assert both[0] is both[1] and both[0] is not first and len(encodings) == 2
    asyncio.run(go())


def test_after_a_command_the_next_poll_shows_the_change(host, encodings):
    log.generate(host, 8)
    newest = log.did(7)

    async def go():
        before = _runs(json.loads(await swarm_out.runs_body()))[0]
        assert before["dispatch_id"] == newest and before["stage"] != "closed"
        swarm_out_settle.discard(newest, "not needed")
        swarm_out.invalidate_snapshot()
        after = _runs(json.loads(await swarm_out.runs_body()))[0]
        assert (after["stage"], after["why"]) == ("closed", "discarded") and len(encodings) == 2
    asyncio.run(go())


def test_an_answer_from_before_a_command_leaves_no_bytes_for_the_next_one(host, monkeypatch):
    """A poll whose computation a command overtook gets its own, older answer, maybe after the
    newer one was kept: its bytes are not the next poll's."""
    answers = [{"runs": [{"dispatch_id": "so_1", "stage": "running"}]},
               {"runs": [{"dispatch_id": "so_1", "stage": "closed"}]}]

    async def listed(max_age_s=0, _left=iter(answers)):
        return next(_left)
    monkeypatch.setattr(swarm_out, "list_runs", listed)

    async def go():
        return [_runs(json.loads(await swarm_out.runs_body()))[0]["stage"] for _ in range(2)]
    assert asyncio.run(go()) == ["running", "closed"]


def test_a_correction_being_sent_and_a_new_alias_show_within_one_snapshot(host, encodings, tmp_path):
    log.generate(host, 3)

    async def row():
        return _runs(json.loads(await swarm_out.runs_body()))[0]

    async def go():
        got = await row()
        assert "sending" not in got and "hive_alias" not in got
        p = swarm_out._sending_begin(log.did(2))
        assert "now" not in (await row())["sending"]
        p["now"] = "sending the correction"
        assert (await row())["sending"]["now"] == "sending the correction"
        assert (await row())["sending"]["now"] and len(encodings) == 3       # the same one twice
        swarm_out._sending_end(log.did(2), p, None)
        with sqlite3.connect(tmp_path / "data.db") as c:
            c.execute("UPDATE hive_instances SET alias = 'Bench'")
        got = await row()
        assert "sending" not in got and got["hive_alias"] == "Bench"
    asyncio.run(go())


def test_a_poll_that_goes_away_does_not_end_the_shared_encoding(host, monkeypatch):
    log.generate(host, 3)
    go_on, real = threading.Event(), swarm_out_answer.encode_answer
    monkeypatch.setattr(swarm_out_answer, "encode_answer", lambda d, a: (go_on.wait(10), real(d, a))[1])

    async def go():
        await swarm_out.refresh_runs()
        gone, stays = (asyncio.ensure_future(swarm_out.runs_body()) for _ in range(2))
        while swarm_out._SNAPSHOT["body"] is None:
            await asyncio.sleep(0.005)
        gone.cancel()
        await asyncio.sleep(0.01)
        go_on.set()
        assert len(_runs(json.loads(await stays))) == 3 and gone.cancelled()
    asyncio.run(go())


def test_an_encoding_that_failed_is_tried_again(host, monkeypatch):
    log.generate(host, 3)
    real, calls = swarm_out_answer.encode_answer, []

    def once(data, as_of):
        calls.append(1)
        if len(calls) == 1:
            raise MemoryError
        return real(data, as_of)
    monkeypatch.setattr(swarm_out_answer, "encode_answer", once)

    async def go():
        with pytest.raises(MemoryError):
            await swarm_out.runs_body()
        await asyncio.sleep(0)
        assert len(_runs(json.loads(await swarm_out.runs_body()))) == 3
    asyncio.run(go())


# ── 3. a settled run's records ──

@pytest.fixture
def parsed(monkeypatch):
    """(kind, dispatch id) of every record parsed from disk."""
    seen: list[tuple[str, str]] = []
    for kind, mod in (("settle", swarm_out_settle), ("result", swarm_out_results), ("return", hive_return)):
        def load(did, *a, _real=mod.load, _kind=kind):
            seen.append((_kind, did))
            return _real(did, *a)
        monkeypatch.setattr(mod, "load", load)
    return seen


def _rows() -> dict[str, dict]:
    return {r["dispatch_id"]: r for r in asyncio.run(swarm_out._compute_runs())["runs"]}


def test_a_settled_runs_records_are_parsed_once_and_an_open_ones_every_time(host, parsed):
    log.generate(host, 12)
    settled, still_open = {log.did(i) for i in range(12 - log.OPEN)}, {log.did(i) for i in range(12 - log.OPEN, 12)}
    key = hive_bundle.key(log.log_row(11)["repos"][0]["dir"])       # an open one whose commits landed
    log.write(host / "returns" / log.did(11) / f"{key}.json", log.return_state(11))
    judging = log.settle_record(11, False)
    judging["commands"].pop()                                    # not judged yet, so not settled
    log.write(host / "settle" / f"{log.did(11)}.json", judging)
    first = _rows()
    assert {k for k, d in parsed if d in settled} == {"settle", "result", "return"}
    parsed.clear()
    second = _rows()
    assert not [x for x in parsed if x[1] in settled]
    assert {(k, d) for k, d in parsed} >= {(k, d) for k in ("settle", "result") for d in still_open}
    assert second == first                                       # and says the same
    # nothing of a run that can still change is held at all
    assert record_cache._KEPT and not [p for p in record_cache._KEPT if any(d in p for d in still_open)]


@pytest.mark.parametrize("kind", ["settle", "result", "return"])
def test_a_changed_record_of_a_settled_run_is_seen(host, kind):
    log.generate(host, 12)
    i = 0
    before = _rows()[log.did(i)]
    if kind == "settle":
        rec = log.settle_record(i, True)
        rec["settled"].update(outcome="reverted", verdict="reverted")
        log.write(host / "settle" / f"{log.did(i)}.json", rec)
        assert before["stage"] == "accepted" and _rows()[log.did(i)]["why"] == "reverted"
    elif kind == "result":
        rec = log.result_record(i)
        rec["result"]["turns"] = 9                               # the same size: only the file is new
        log.write(host / "results" / f"{log.did(i)}.json", rec)
        assert before["result"]["turns"] == 3 and _rows()[log.did(i)]["result"]["turns"] == 9
    else:
        rec = {**log.return_state(i), "landed": "c" * 40}
        key = hive_bundle.key(log.log_row(i)["repos"][0]["dir"])
        log.write(host / "returns" / log.did(i) / f"{key}.json", rec)

        def land(row):
            return next(g["ref"] for g in row["funnel"]["gates"] if g["key"] == "land")
        assert land(before) == log.return_state(i)["landed"] and land(_rows()[log.did(i)]) == "c" * 40


@pytest.mark.parametrize("folder", ["settle", "results", "returns", "records"])
def test_a_read_that_failed_once_is_not_kept(host, monkeypatch, folder):
    """A settled run's file that could not be read for a moment is read at the next refresh,
    never kept as a file that says nothing."""
    log.generate(host, 6)
    did = log.did(0)
    if folder == "records":                                      # a run that returned a file
        rec = log.settle_record(0, True)
        rec["settled"]["code"] = "none"
        log.write(host / "settle" / f"{did}.json", rec)
        lines = [json.loads(x) for x in (host / "dispatches.jsonl").read_text().splitlines()]
        lines[0]["project_agent"]["returns"] = "document"
        (host / "dispatches.jsonl").write_text("".join(json.dumps(x) + "\n" for x in lines))
        log.write(host / "records" / did / "placed.json", {"1": {"path": "Outputs/a.md", "local": "Knowledge/a.md"}})
    want = _rows()[did]
    assert want["result"] and any(g["key"] == "land" and g["ref"] for g in want["funnel"]["gates"])
    record_cache.clear()
    real, down = Path.read_text, [True]

    def read_text(self, *a, **kw):
        if down[0] and folder in self.parts and did in str(self):
            raise OSError(24, "Too many open files")
        return real(self, *a, **kw)
    monkeypatch.setattr(Path, "read_text", read_text)
    # looked at while it cannot be read (no refresh: that one would settle the run again)
    if folder == "settle":
        assert swarm_out_settle.look(did) == {}
    elif folder == "results":
        assert swarm_out_results._kept_for_list(did) is None
    else:
        assert not any(g["key"] == "land" and g["ref"] for g in _rows()[did]["funnel"]["gates"])
    down[0] = False
    assert _rows()[did] == want


def test_a_run_that_settles_shows_it_at_once(host):
    log.generate(host, 6)
    did = log.did(5)
    assert _rows()[did]["settle"]["settled"] is None
    log.write(host / "settle" / f"{did}.json", log.settle_record(5, True))
    assert _rows()[did]["settle"]["settled"]["outcome"] == "passed"


def test_the_kept_result_leaves_the_records_own_readers_the_whole_record(host):
    """What the list keeps has no reply; ``load`` (the run's card, a new round) has it."""
    log.generate(host, 6)
    _rows()
    kept = swarm_out_results._kept_for_list(log.did(0))
    assert "report" not in kept["result"] and kept["result"]["report_chars"] == 7250
    assert swarm_out_results.load(log.did(0)) == log.result_record(0)


def test_the_refresh_that_settles_a_run_says_what_the_next_one_says(host):
    """Settling adds the run's first decision entry to an old record that has none: the row
    is made from the record with it."""
    log.generate(host, 6)
    did = log.did(5)
    log.write(host / "settle" / f"{did}.json", {"abandoned_at": "2026-12-01T00:00:00Z"})
    first = _rows()[did]
    assert first["settle"]["settled"]["outcome"] == "abandoned"
    assert _rows()[did]["person_decisions"] == first["person_decisions"]


# ── 4. the store's bound ──

def test_the_store_stays_within_its_bound_and_still_serves_a_repeated_scan(tmp_path, monkeypatch):
    record_cache.clear()
    monkeypatch.setattr(record_cache, "MAX_BYTES", 1000)
    files = [tmp_path / f"{k}.json" for k in range(20)]
    for f in files:
        f.write_text("x" * 100)
    loads: list[Path] = []

    def scan():
        loads.clear()
        for f in files:
            assert record_cache.read(f, lambda f=f: loads.append(f) or f.name, lambda _v: True) == f.name
    scan()
    assert record_cache._held <= 1000 and len(record_cache._KEPT) == 10
    scan()
    assert 0 < len(loads) <= 11                                  # not every one of them again
    files[0].unlink()
    record_cache.read(files[0], lambda: None, lambda _v: True)   # gone: not served, not held
    assert str(files[0]) not in record_cache._KEPT
    big = tmp_path / "big.json"
    big.write_text("x" * 2000)
    record_cache.read(big, lambda: 1, lambda _v: True)
    assert str(big) not in record_cache._KEPT and record_cache._held <= 1000
    record_cache.clear()


def test_a_file_replaced_while_it_was_read_is_read_again(tmp_path):
    record_cache.clear()
    p = tmp_path / "r.json"
    p.write_text("old")

    def load():
        text = p.read_text()
        new = tmp_path / "n"
        new.write_text("new")
        os.replace(new, p)
        return text
    assert record_cache.read(p, load, lambda _v: True) == "old"
    assert record_cache.read(p, p.read_text, lambda _v: True) == "new"
    record_cache.clear()
