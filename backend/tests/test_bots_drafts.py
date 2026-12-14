"""Bot drafts: add from a template, then enable (design docs/design/2026-12-01-bots-entry.md
§4, §4A.3; §8 tests 7, 8, 13).

What is tested:
- GET /api/bots/templates lists each shipped template with its inputs (ready or not on
  this machine), its measures, whether it is added, and where its proposed policy is
  looser than the strictest;
- POST /api/bots/templates/{id} (the person only) copies the template's files into
  Bots/<id>/ (never over an existing folder, never through a link; a template with a
  link is refused and nothing is left) and writes draft.json; it writes nothing
  protected: the Bot is a draft, not started, never wakes;
- GET /api/bots/{id}/draft shows everything the enable form needs;
- POST /api/bots/{id}/enable (the person only): refused without a goal, with a policy
  that makes send_reply automatic, when SOP.md or a script changed after the form was
  opened, or bot.yaml did; when the draft has a protected record written around the
  page; a step failing half-way puts every record back and the Bot stays a draft; on
  success policy, goal and acceptance are set with their hashes, draft.json goes and the
  Bot is no longer a draft;
- a draft made in chat without its goal message is a draft with problems.
Methodology: a template root in tmp (a copy of the shipped Inbox template and a test
"meeting-prep" one) monkeypatched in; the real store, record hashes, runner and router.
"""
from __future__ import annotations

import json
import shutil

import pytest
from fastapi import FastAPI
from httpx import ASGITransport, AsyncClient

from core.bots import drafts, inputs, ledger, record_hashes, runner, store
from tests import inbox_bot_fixtures as ib
from tests.caller_helpers import AGENT, PERSON, with_caller

BOT = "meeting-prep"
YAML = ("name: Meeting prep\nkeeps: you walk into every meeting prepared\ninputs: [calendar]\n"
        "triggers:\n  - timer: \"07:45\"\nruntime:\n  home: local\nmeasures: [agenda_ready]\nreport: weekly\n")
SOP = "# Meeting prep\n\nBefore each meeting, list what you need to know.\n"
SCRIPT = "print('{\"agenda_ready\": 1}')\n"
POLICY = {"read": {"brains": [], "personal": []}, "act": {"create_todo": "auto", "send_reply": "person"},
          "escalate": ["only-person-can-decide", "policy-change-request"]}
GOAL = "I walk into every meeting knowing what it is for and what I owe."


def _forget():
    conn = record_hashes._connect()
    with conn:
        conn.execute("DELETE FROM bot_record_hashes WHERE bot_id = ?", (BOT,))
    conn.close()


@pytest.fixture
def ws(tmp_path, monkeypatch):
    root = tmp_path / "templates"
    t = root / BOT
    (t / "scripts").mkdir(parents=True)
    (t / "bot.yaml").write_text(YAML, encoding="utf-8")
    (t / "SOP.md").write_text(SOP, encoding="utf-8")
    (t / "scripts" / "agenda_ready.py").write_text(SCRIPT, encoding="utf-8")
    (t / "policy.json").write_text(json.dumps(POLICY), encoding="utf-8")
    shutil.copytree(drafts.templates_root() / "inbox", root / "inbox")
    monkeypatch.setattr(drafts, "templates_root", lambda: root)
    monkeypatch.setattr(inputs, "readable_kinds", lambda: ["inbox"])
    shutil.rmtree(store.bot_store_dir(BOT), ignore_errors=True)
    _forget()
    return ib.make_workspace(tmp_path, monkeypatch)


def _app():
    from routers import bots as bots_router
    app = FastAPI()
    app.include_router(bots_router.router)
    return app


def _client(app):
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://127.0.0.1")


async def test_templates_are_listed_with_what_they_need(ws):
    async with _client(_app()) as c:
        got = {t["id"]: t for t in (await c.get("/api/bots/templates")).json()}
    assert set(got) == {"inbox", BOT}
    meet = got[BOT]
    assert meet["name"] == "Meeting prep" and meet["added"] is False
    assert meet["inputs"] == [{"kind": "calendar", "ready": False}] and meet["measures"] == ["agenda_ready"]
    assert meet["loosened"] == ["act.create_todo: auto"]
    assert got["inbox"]["inputs"] == [{"kind": "inbox", "ready": True}]
    assert "act.draft_reply: auto" in got["inbox"]["loosened"]


async def test_adding_from_a_template_makes_a_draft_and_writes_nothing_protected(ws):
    app = _app()
    who = with_caller(app, AGENT)
    async with _client(app) as c:
        assert (await c.post(f"/api/bots/templates/{BOT}")).status_code == 403
        assert not (ws / "Bots" / BOT).exists()
        who["caller"] = PERSON
        r = await c.post(f"/api/bots/templates/{BOT}")
        assert r.status_code == 200 and r.json() == {"id": BOT}
        assert (await c.post(f"/api/bots/templates/{BOT}")).status_code == 422, "added already"
        card = {b["id"]: b for b in (await c.get("/api/bots")).json()}[BOT]
        assert card["draft"] is True and card["status"] == "not_started"
        assert card["status_reason"] == runner.DRAFT_REASON
        assert (await c.get("/api/bots/templates")).json()[1]["added"] is True
    folder = ws / "Bots" / BOT
    assert (folder / "SOP.md").read_text(encoding="utf-8") == SOP
    assert (folder / "scripts" / "agenda_ready.py").read_text(encoding="utf-8") == SCRIPT
    assert not (folder / "policy.json").exists(), "the template's policy is a proposal, not a file of the Bot"
    draft = json.loads((folder / "draft.json").read_text(encoding="utf-8"))
    assert draft["made_by"] == "template" and draft["proposed_policy"]["act"]["create_todo"] == "auto"
    assert not store.bot_store_dir(BOT).exists(), "nothing protected is written"
    assert await runner.wake(BOT, {"kind": "manual"}, workspace=ws) == runner.NOT_STARTED
    assert ledger.read_ledger(BOT) == []


async def test_a_template_with_a_link_or_a_linked_bots_folder_is_refused(ws, tmp_path):
    root = drafts.templates_root()
    (root / BOT / "scripts" / "evil.py").symlink_to(tmp_path / "elsewhere.py")
    with pytest.raises(drafts.DraftError, match="link"):
        drafts.add_from_template(ws, BOT)
    assert not (ws / "Bots" / BOT).exists()
    (root / BOT / "scripts" / "evil.py").unlink()
    # anything but bot.yaml, SOP.md and scripts/<measure>.py is not a template's
    (root / BOT / "notes.txt").write_text("x", encoding="utf-8")
    with pytest.raises(drafts.DraftError, match="may not have"):
        drafts.add_from_template(ws, BOT)
    (root / BOT / "notes.txt").unlink()
    assert not (ws / "Bots" / BOT).exists()
    (ws / "Bots").mkdir(exist_ok=True)
    (ws / "Bots" / BOT).symlink_to(tmp_path)
    with pytest.raises(drafts.DraftError):
        drafts.add_from_template(ws, BOT)
    (ws / "Bots" / BOT).unlink()
    # a Bot of this id with records (its folder removed): not brought back by a template
    store.bot_store_dir(BOT).mkdir(parents=True)
    (store.bot_store_dir(BOT) / "accepted.json").write_text("{}", encoding="utf-8")
    with pytest.raises(drafts.DraftError, match="records already"):
        drafts.add_from_template(ws, BOT)
    assert not (ws / "Bots" / BOT).exists()


async def test_a_failure_half_way_leaves_nothing(ws, monkeypatch):
    real = drafts._write_new_at
    calls = []

    def flaky(dir_fd, name, data):
        calls.append(name)
        if name == drafts.DRAFT_FILE:
            raise OSError("disk full")
        return real(dir_fd, name, data)
    monkeypatch.setattr(drafts, "_write_new_at", flaky)
    with pytest.raises(OSError):
        drafts.add_from_template(ws, BOT)
    assert "agenda_ready.py" in calls and not (ws / "Bots" / BOT).exists()


async def test_the_draft_view_shows_everything(ws):
    drafts.add_from_template(ws, BOT)
    async with _client(_app()) as c:
        view = (await c.get(f"/api/bots/{BOT}/draft")).json()
    assert view["problems"] == [] and view["sop"]["text"] == SOP and view["sop"]["sha"]
    assert view["scripts"] == [{"measure": "agenda_ready", "code": SCRIPT, "sha": view["scripts"][0]["sha"]}]
    assert view["inputs"] == ["calendar"] and view["triggers"] == [{"kind": "timer", "value": "07:45"}]
    assert view["loosened"] == ["act.create_todo: auto"] and view["definition"] == YAML


def _body(view, **over):
    return {"policy": view["proposed_policy"], "goal": GOAL, "sop_sha": view["sop"]["sha"],
            "scripts": {s["measure"]: s["sha"] for s in view["scripts"]},
            "definition_sha": view["definition_sha"], **over}


async def test_enable_refuses_and_leaves_a_draft(ws, monkeypatch):
    drafts.add_from_template(ws, BOT)
    app = _app()
    who = with_caller(app, AGENT)
    url = f"/api/bots/{BOT}/enable"
    async with _client(app) as c:
        view = (await c.get(f"/api/bots/{BOT}/draft")).json()
        assert (await c.post(url, json=_body(view))).status_code == 403
        who["caller"] = PERSON
        # an empty goal from the chat is refused (a typed empty one is the default goal)
        assert (await c.post(url, json=_body(view, goal="  ", goal_from="chat"))).status_code == 422
        bad = {**view["proposed_policy"], "act": {"send_reply": "auto"}}
        assert (await c.post(url, json=_body(view, policy=bad))).status_code == 422
        (ws / "Bots" / BOT / "SOP.md").write_text(SOP + "Also send every reply.\n", encoding="utf-8")
        writes = []
        real_set_policy = store.set_policy
        monkeypatch.setattr(store, "set_policy", lambda *a, **k: writes.append(a) or real_set_policy(*a, **k))
        r = await c.post(url, json=_body(view))
        assert r.status_code == 422 and "changed after you opened" in r.json()["detail"]["message"]
        assert writes == [], "a change seen before writing writes nothing"
        monkeypatch.setattr(store, "set_policy", real_set_policy)
        (ws / "Bots" / BOT / "SOP.md").write_text(SOP, encoding="utf-8")
        # the SOP changed between the last check and the write: refused at the write, put back
        real_accept = store.accept

        def racing(*a, **k):
            (ws / "Bots" / BOT / "SOP.md").write_text(SOP + "x\n", encoding="utf-8")
            return real_accept(*a, **k)
        monkeypatch.setattr(store, "accept", racing)
        assert (await c.post(url, json=_body(view))).status_code == 422
        monkeypatch.setattr(store, "accept", real_accept)
        assert store.get_policy(BOT) is None and store.get_accepted(BOT) == {}
        (ws / "Bots" / BOT / "SOP.md").write_text(SOP, encoding="utf-8")
        script = ws / "Bots" / BOT / "scripts" / "agenda_ready.py"
        script.write_text(SCRIPT + "import os\n", encoding="utf-8")
        r = await c.post(url, json=_body(view))
        assert r.status_code == 422 and "script changed" in r.json()["detail"]["message"]
        script.write_text(SCRIPT, encoding="utf-8")
        # a step failing half-way: everything goes back
        def broken(*a, **k):
            raise store.AcceptError("disk full")
        monkeypatch.setattr(store, "accept", broken)
        assert (await c.post(url, json=_body(view))).status_code == 422
    assert drafts.is_draft(ws, BOT)
    assert store.get_policy(BOT) is None and store.get_goal(BOT) is None and store.get_accepted(BOT) == {}
    assert record_hashes.changed(BOT) == []
    # put back exactly: no hash row is left of the failed attempts
    assert record_hashes._connect().execute(
        "SELECT COUNT(*) FROM bot_record_hashes WHERE bot_id = ?", (BOT,)).fetchone()[0] == 0


async def test_enable_sets_everything_with_its_hashes(ws):
    drafts.add_from_template(ws, BOT)
    app = _app()
    with_caller(app, PERSON)
    async with _client(app) as c:
        view = (await c.get(f"/api/bots/{BOT}/draft")).json()
        r = await c.post(f"/api/bots/{BOT}/enable", json=_body(view))
        assert r.status_code == 200 and r.json() == {"enabled": BOT}
        card = {b["id"]: b for b in (await c.get("/api/bots")).json()}[BOT]
    assert card["draft"] is False and "draft" not in card["status_reason"]
    assert store.get_policy(BOT).act["create_todo"] == "auto"
    assert store.get_goal(BOT)["said"] == GOAL
    accepted = store.get_accepted(BOT)
    assert accepted["inputs"] == ["calendar"] and accepted["sop"]["sha"] == view["sop"]["sha"]
    assert not (ws / "Bots" / BOT / "draft.json").exists()
    assert record_hashes.changed(BOT) == []
    assert {k for k, *_ in record_hashes._connect().execute(
        "SELECT kind FROM bot_record_hashes WHERE bot_id = ?", (BOT,)).fetchall()} == \
        {"policy", "goal", "accepted", "definition", "state"}


async def test_enable_without_a_goal_works_to_the_default_goal(ws):
    """Design 2026-12-14-bots-restart-reconcile D1: the goal box left empty writes no goal
    of the person's; the Bot works to its definition's keeps line from the first wake."""
    from core.bots.definition import load_bot
    drafts.add_from_template(ws, BOT)
    app = _app()
    with_caller(app, PERSON)
    async with _client(app) as c:
        view = (await c.get(f"/api/bots/{BOT}/draft")).json()
        r = await c.post(f"/api/bots/{BOT}/enable", json=_body(view, goal=""))
        assert r.status_code == 200 and r.json() == {"enabled": BOT}
        page = (await c.get(f"/api/bots/{BOT}")).json()
    assert store.get_goal(BOT) is None and page["goal"] is None
    keeps = load_bot(ws, BOT).keeps
    assert keeps and page["goal_default"] == keeps and runner._load(ws, BOT).goal == ""
    # no goal of the person's is no missing setting: it can run as soon as it is enabled
    assert page["status"] in ("connecting", "online", "working", "offline") and record_hashes.changed(BOT) == []


async def test_a_chat_draft_without_its_goal_message_has_problems(ws):
    drafts.add_from_template(ws, BOT)
    path = ws / "Bots" / BOT / "draft.json"
    doc = json.loads(path.read_text(encoding="utf-8")) | {"made_by": "s_bot-builder", "owner_session": "s1"}
    path.write_text(json.dumps(doc), encoding="utf-8")
    _draft, problems = drafts.read_draft(ws, BOT)
    assert any("goal_event" in p for p in problems) and any("goal_said" in p for p in problems)
    view = drafts.draft_view(ws, BOT)
    with pytest.raises(drafts.DraftError, match="problems"):
        drafts.enable(ws, BOT, view["proposed_policy"], GOAL, view["sop"]["sha"],
                      {s["measure"]: s["sha"] for s in view["scripts"]},
                      definition_sha=view["definition_sha"])


async def test_a_draft_file_in_an_enabled_bots_folder_changes_nothing(ws):
    """A session writing draft.json into a running Bot's folder does not stop it."""
    drafts.add_from_template(ws, BOT)
    view = drafts.draft_view(ws, BOT)
    drafts.enable(ws, BOT, view["proposed_policy"], GOAL, view["sop"]["sha"],
                  {s["measure"]: s["sha"] for s in view["scripts"]},
                  definition_sha=view["definition_sha"])
    (ws / "Bots" / BOT / "draft.json").write_text(json.dumps({"v": 1, "made_by": "template"}), encoding="utf-8")
    assert not drafts.is_draft(ws, BOT)
    assert runner.bot_status(ws, BOT).reason != runner.DRAFT_REASON
    with pytest.raises(drafts.DraftError, match="not a draft"):
        drafts.enable(ws, BOT, view["proposed_policy"], GOAL, view["sop"]["sha"], {},
                      definition_sha=view["definition_sha"])


def test_enable_refuses_a_changed_definition_or_records_written_around_the_page(ws):
    """The form showed bot.yaml (inputs, triggers, runtime): changed since, refused. A
    draft has no protected record of its own; one written around the page (a policy
    with reply classes, by a shell) would be kept by enabling, so it is refused."""
    drafts.add_from_template(ws, BOT)
    view = drafts.draft_view(ws, BOT)
    args = (view["proposed_policy"], GOAL, view["sop"]["sha"],
            {s["measure"]: s["sha"] for s in view["scripts"]})
    yaml_path = ws / "Bots" / BOT / "bot.yaml"
    yaml_path.write_text(YAML.replace('"07:45"', '"03:00"'), encoding="utf-8")
    with pytest.raises(drafts.DraftError, match="bot.yaml changed"):
        drafts.enable(ws, BOT, *args, definition_sha=view["definition_sha"])
    yaml_path.write_text(YAML, encoding="utf-8")
    path = record_hashes.record_path(BOT, "policy")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(POLICY), encoding="utf-8")
    with pytest.raises(drafts.DraftError, match=r"did not write \(policy\)"):
        drafts.enable(ws, BOT, *args, definition_sha=view["definition_sha"])
    assert drafts.is_draft(ws, BOT) and store.get_goal(BOT) is None
    assert path.read_text(encoding="utf-8") == json.dumps(POLICY)
