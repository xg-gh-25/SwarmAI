"""A landing a chat brought in from a Hive shows on that turn's card and in that chat's
Canvas, and a card whose landings could not be read heals when it is looked at.

Real git repositories (tests/test_hive_return's world) and the real path of the command:
the gate's export, the CLI's request, the route, ``hive_return.land``, the readers. What
each test answers:
- a return-land of a turn is on that turn's card and in that session's Canvas, titled as its
  run, with its files and their diff; in no other turn's or session's; the ship ledger still
  reads its dispatch;
- a landing nobody's turn made (the person's button) is stamped none and shown nowhere;
- an older landing (stamped none) is the Canvas of the session whose land entry holds it;
- a stamp of a session or turn that does not hold against git is not shown;
- a read that timed out is one entry on the card; looking at it again writes the card back,
  and while it still cannot be read the card stays as it was;
- a card of before, with one line per repository, heals to the landing; a read that finds
  nothing takes no landing and no line off the stored card;
- a turn that ends while its own return-land still runs says so, and heals after it.
"""
from __future__ import annotations

import asyncio
import uuid

import pytest

from core import session_changes as sc
from core import session_landings as sl
from core import turn_changes as tc
from core.app_session_id import session_key
from core.caller_identity import PERSON, Caller
from core.run_owner_gate import create_run_owner_gate
from core.turn_changes import TurnChanges
from tests.test_hive_return import (  # noqa: F401 — the fixtures of its world
    DID, URL, _commit, _git_world, _hive_bundle, _no_network, _rewrites, git, world)

CHAT = "11111111-2222-3333-4444-555555555555"
OTHER = "99999999-2222-3333-4444-555555555555"
T1, T2 = "1" * 32, "2" * 32
LAND = f'"$SWARM_BACKEND_BIN" py -m scripts.swarm_out return-land {DID} --key k --tip t --summary-file f --why w'


@pytest.fixture
def ready(world, monkeypatch):  # noqa: F811
    """A Hive's commit taken back for review; the chat's repository is the bound one."""
    from core import hive_return, swarm_out, swarm_out_actor
    _no_network(monkeypatch, world)
    _commit(world["hive"], "src/a.py", "a = 2\n", "x")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    monkeypatch.setattr(sl, "_bound_checkouts", lambda: [str(world["host"])])
    monkeypatch.setattr(tc, "code_roots", lambda: [str(world["host"])])

    async def row(did):
        return {"dispatch_id": did, "dispatched_from": CHAT, "stage": "awaiting",
                "actions": [{"key": "accept", "variant": "land"}]}
    monkeypatch.setattr(swarm_out, "run_row", row)
    monkeypatch.setattr(swarm_out, "_refresh_soon", lambda: None)
    monkeypatch.setattr(swarm_out_actor, "land_blocker", lambda did: None)
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    return {**world, "key": st["key"], "tip": st["tip"]}


def _command(ready, monkeypatch, caller, *, turn, daemon=None):
    """``return-land`` as the chat's Bash runs it: the CLI's request, given to the route."""
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routers.swarm_out import router
    from scripts import swarm_out as cli
    from tests.caller_helpers import with_caller
    app = FastAPI()
    with_caller(app, caller)
    app.include_router(router, prefix="/api/swarm-out")
    summary = ready["tmp"] / "summary.txt"
    summary.write_text("What changed and why.")
    if caller is not PERSON:
        monkeypatch.setenv("SWARM_APP_SESSION_ID", caller.id)
    if turn:
        monkeypatch.setenv("SWARM_TURN_ID", turn)
    answers = []

    def call(method, path, body=None, **k):
        # the daemon's own environment (*daemon*: a session it happens to hold), not the command's
        with pytest.MonkeyPatch.context() as mp:
            mp.delenv("SWARM_TURN_ID", raising=False)
            mp.setenv("SWARM_APP_SESSION_ID", daemon) if daemon else mp.delenv("SWARM_APP_SESSION_ID", raising=False)
            answers.append(TestClient(app).request(method, "/api/swarm-out" + path, json=body))
        return 0
    monkeypatch.setattr(cli, "_call", call)
    cli.main(["return-land", DID, "--key", ready["key"], "--tip", ready["tip"],
              "--summary-file", str(summary), "--why", "reviewed"])
    monkeypatch.delenv("SWARM_APP_SESSION_ID", raising=False)
    monkeypatch.delenv("SWARM_TURN_ID", raising=False)
    [r] = answers
    assert r.status_code == 200 and r.json()["landed"] is True, r.text
    return git(ready["host"], "reflog", "-1", "--format=%gs", "main")


def _canvas(session):
    return sl.read_session(session, deadline=sl.Deadline(20), since_days=30, limit=20)["landed"]


def test_a_return_land_is_on_its_turns_card_and_in_its_chats_canvas(ready, monkeypatch):
    async def turn():
        ctx = {"sdk_session_id": CHAT, "_turn_id": T1, "_turn_sw": False, "_turn_worktree": False}
        t = TurnChanges.start(session_id=CHAT, turn_id=T1, context=ctx)
        await t.ready()
        out = await create_run_owner_gate(ctx, "check")(
            {"tool_name": "Bash", "tool_input": {"command": LAND}}, "tu", None)
        command = out["hookSpecificOutput"]["updatedInput"]["command"]
        assert command.startswith(f"export SWARM_APP_SESSION_ID={CHAT} SWARM_TURN_ID={T1}; ")
        stamp = await asyncio.to_thread(_command, ready, monkeypatch, Caller("agent", CHAT), turn=T1)
        return stamp, await t.finish()
    stamp, card = asyncio.run(turn())
    assert stamp.startswith(f"swarm-land hive/{DID} session={session_key(CHAT)} turn={T1} onto=")
    [land] = card["landed"]
    assert land["title"] == "fix the signer" and land["repo"] == "lib" and land["dest"] == "main"
    assert land["count"] == 1 and land["state"] == "on" and card["unknown"] == []
    assert land["subjects"] == [{"sha": land["new"][:len(land["subjects"][0]["sha"])], "subject": ""}]    # its title, once
    [row] = land["files"]
    assert (row["path"], row["added"], row["deleted"]) == ("src/a.py", 1, 1)
    assert "+a = 2" in tc.diff_text(row["gitRoot"], row["start"], row["end"], row["path"])
    [seen] = _canvas(CHAT)
    assert (seen["title"], seen["new"]) == (land["title"], land["new"])
    assert _canvas(OTHER) == []
    for sid, turn_id in ((CHAT, T2), (OTHER, T1)):
        assert sl.read_turn(sid, turn_id, deadline=sl.Deadline(20))["landed"] == []
    # the ship ledger and commit coverage read it by its dispatch, as before
    from core.ship_ledger import _owner
    assert sl.run_landing(stamp)[:2] == ("hive", DID)
    assert _owner(stamp, [(land["new"], land["onto"], [], [])])["kind"] == "dispatch"


def test_a_landing_nobodys_turn_made_is_stamped_none(ready, monkeypatch):
    monkeypatch.delenv("SWARM_APP_SESSION_ID", raising=False)
    stamp = _command(ready, monkeypatch, PERSON, turn=None, daemon=CHAT)
    assert " session=none turn=none " in stamp
    assert _canvas(CHAT) == []


def test_an_older_landing_is_the_canvas_of_the_session_that_landed_it(ready, monkeypatch):
    from core import hive_return, swarm_out_record
    hive_return.land(DID, ready["key"], ready["tip"])          # as every one before: stamped none
    assert _canvas(CHAT) == []
    swarm_out_record.append(DID, "agent", "review", "looked", OTHER)
    swarm_out_record.append(DID, "agent", "land", "reviewed", CHAT, "return_land")
    swarm_out_record.append(DID, "agent", "land", "a later round", OTHER, "return_land")
    [land] = _canvas(CHAT)
    assert land["title"] == "fix the signer" and [f["path"] for f in land["files"]] == ["src/a.py"]
    assert _canvas(OTHER) == []


def test_a_forged_or_stale_hive_stamp_is_not_shown(ready):
    host, key = ready["host"], session_key(CHAT)
    tip, before = git(host, "rev-parse", "main"), git(host, "rev-parse", "main~1")
    for onto in ("0" * 40, tip):       # not a commit here; no commits of its own
        git(host, "update-ref", "-m", f"swarm-land hive/{DID} session={key} turn={T1} onto={onto}: Fast-forward",
            "refs/heads/main", before)
        git(host, "update-ref", "-m", "back", "refs/heads/main", tip)
    git(host, "update-ref", "-m", f"swarm-land hive/{DID} session=none turn=none onto={before}: Fast-forward",
        "refs/heads/main", before)         # no record says who landed it
    res = sl.read_turn(CHAT, T1, deadline=sl.Deadline(20))
    assert res["landed"] == [] and res["unverified"] == 2
    assert _canvas(CHAT) == []


# ── a read that did not get everything ───────────────────────────────────────

async def _stored(card):
    from database import db
    rid = str(uuid.uuid4())
    await db.messages.put({"id": rid, "session_id": CHAT, "role": "assistant", "created_at": "2026-12-30T15:46:00",
                           "content": [{"type": "text", "text": "Landed."}, card], "metadata": {}})

    async def now():
        return (await db.messages.get(rid))["content"][1]
    return now


async def test_one_timeout_is_one_entry_and_heals_on_the_next_look(ready, monkeypatch):
    from core import hive_return
    await asyncio.to_thread(hive_return.land, DID, ready["key"], ready["tip"], session=CHAT, turn=T1)
    others = [str(ready["origin"]), str(ready["hive"])]         # bound too, nothing landed there
    monkeypatch.setattr(sl, "_bound_checkouts", lambda: [*others, str(ready["host"])])
    monkeypatch.setattr(tc, "LANDINGS_BUDGET_S", 0.0)
    t = TurnChanges.start([], session_id=CHAT, turn_id=T1, context={"_turn_sw": True})
    card = await t.finish()
    assert card["landed"] == [] and card["unknown"] == [{"repo": "lib", "reason": "timeout"}]
    stored = await _stored(card)
    assert await tc.reread_landings(CHAT, T1) == {**card, "unknown": card["unknown"]} and await stored() == card
    monkeypatch.setattr(tc, "LANDINGS_BUDGET_S", 20.0)
    healed = await tc.reread_landings(CHAT, T1)
    assert [x["title"] for x in healed["landed"]] == ["fix the signer"] and healed["unknown"] == []
    assert await stored() == healed                                          # and it stays
    monkeypatch.setattr(sl, "_bound_checkouts", lambda: [])
    assert await tc.reread_landings(CHAT, T1) == healed
    assert await tc.reread_landings(OTHER, T1) is None


async def test_a_card_of_before_heals_to_its_landing_or_to_nothing(ready):
    from core import hive_return
    await asyncio.to_thread(hive_return.land, DID, ready["key"], ready["tip"], session=CHAT, turn=T1)
    lines = [{"repo": f"r{i}", "reason": "timeout"} for i in range(17)]
    edited = {"path": "src/a.py", "gitRoot": str(ready["host"]), "added": 1, "deleted": 1}
    kept = {"path": "b.py", "gitRoot": str(ready["host"]), "added": 1, "deleted": 0}
    old = {"type": "turn_changes", "files": [edited, kept], "omitted": 3, "landed": [], "landed_truncated": False,
           "unverified": 0, "unknown": lines}
    one = await _stored({**old, "turn_id": T1})
    healed = await tc.reread_landings(CHAT, T1)
    assert len(healed["landed"]) == 1 and healed["unknown"] == []
    # the file the landing holds is under it, the other row and the count stay
    assert [f["path"] for f in healed["files"]] == ["b.py"] and healed["omitted"] == 3
    assert await one() == healed

async def test_a_read_that_finds_nothing_takes_nothing_off_the_card(ready, monkeypatch):
    """A repository no longer bound, or a reflog that expired, is no proof nothing landed."""
    from core import hive_return
    await asyncio.to_thread(hive_return.land, DID, ready["key"], ready["tip"], session=CHAT, turn=T1)
    whole = await tc.read_landings(CHAT, T1)
    monkeypatch.setattr(sl, "_bound_checkouts", lambda: [])
    line = [{"repo": "r", "reason": "timeout"}]
    none = {"type": "turn_changes", "files": [], "turn_id": T2, "unknown": line}
    stored = await _stored(none)
    assert not (await tc.reread_landings(CHAT, T2)).get("unknown") and await stored() == none
    some = await _stored({"type": "turn_changes", "files": [], "turn_id": T1, "landed": whole["landed"], "unknown": line})
    for card in (await tc.reread_landings(CHAT, T1), await some()):
        assert [x["title"] for x in card["landed"]] == ["fix the signer"] and card["unknown"] == line


async def test_a_return_land_still_running_when_its_turn_ends_heals_after_it(ready, monkeypatch):
    import threading
    from core import hive_return
    inside, go = threading.Event(), threading.Event()
    real = hive_return._prepared             # its first step: the landing has only begun
    monkeypatch.setattr(hive_return, "_prepared", lambda *a: (inside.set(), go.wait(30), real(*a))[2])
    landing = asyncio.create_task(asyncio.to_thread(
        hive_return.land, DID, ready["key"], ready["tip"], session=CHAT, turn=T1))
    assert await asyncio.to_thread(inside.wait, 30)
    card = await TurnChanges.start([], session_id=CHAT, turn_id=T1, context={"_turn_sw": True}).finish()
    assert card["landed"] == [] and len(card["unknown"]) == 1
    assert (await tc.read_landings(OTHER, T1))["unknown"] == []
    stored = await _stored(card)
    go.set()
    await landing
    await tc.reread_landings(CHAT, T1)
    assert len((await stored())["landed"]) == 1 and not (await stored())["unknown"] and not sl.UNDER_WAY


@pytest.mark.parametrize("turn", ["x" * 32, T1 + "\n", f"{T1} onto=0", ""])
def test_a_turn_that_is_none_reaches_no_stamp(turn):
    assert sl.stamp("hive/x", "0" * 40, sl.named(CHAT, turn)).split(" ")[3:] == ["turn=none", "onto=" + "0" * 40]


def test_canvas_does_not_keep_a_read_that_timed_out(monkeypatch):
    answers = [[{"repo": "r", "reason": "timeout"}], []]
    monkeypatch.setattr(sl, "read_session", lambda *a, **k: {
        "landed": [], "truncated": False, "unverified": 0, "unknown": answers.pop(0)})
    monkeypatch.setattr(sc, "_tips", lambda: ())
    sc.clear_cache()
    assert sc._landed(CHAT)["unknown"] and not sc._landed(CHAT)["unknown"]
    assert not sc._landed(CHAT)["unknown"] and not answers     # a whole read is kept
    sc.clear_cache()


async def test_the_route_gives_the_card_or_404(ready, monkeypatch):
    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient
    from routers.chat import router
    app = FastAPI()
    app.include_router(router, prefix="/api/chat")
    await _stored({"type": "turn_changes", "files": [], "turn_id": T1, "unknown": [{"repo": "r", "reason": "timeout"}]})
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://t") as c:
        r = await c.post(f"/api/chat/sessions/{CHAT}/turns/{T1}/landings")
        assert r.status_code == 200 and r.json()["block"]["turn_id"] == T1
        assert (await c.post(f"/api/chat/sessions/{CHAT}/turns/{T2}/landings")).status_code == 404
