"""The /api/inbox routes (routers/inbox.py, bot_plugins/signals/routes.py) against their contracts
(schemas/inbox.py, and what the feeds' routes say of themselves).

- Every route the contract lists exists with its method (read from the contract's own
  route list, so a route dropped from the router turns this red).
- Each read returns its model's shape; the draft is made on first read (once) and
  redraft adds one; later / dismiss / done move the item.
- Feed configuration under /api/inbox/feeds keeps the status codes the Community page's
  routes had (pinned below) and writes config.yaml, for the person and for an agent; a
  job's caller is refused every feed write (a feed is a scheduled job's work).
- The person-only routes (send, not-sent, resend, draft shown, the source writes) answer
  403 to every other caller and change nothing.
- The draft's history holds the person's own messages only: the thread's and, when the
  source offers them, those to the same counterparty; another person's never.
- The 409 of the sending routes are SendRefusalOut bodies.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Union

import pytest
import yaml

from bot_plugins.signals import routes as feeds_routes, schemas as feeds_contract
from core.messages import drafts, runner, store
from core.messages.models import Lane
from routers.inbox import router
from schemas import inbox as contract
from tests import inbox_fakes as fx
from tests.caller_helpers import AGENT, JOB, NOT_PERSON, PERSON


#: the messages' own routes, and those of the Bot of the feeds beside them
ROUTES = [*router.routes, *feeds_routes.router.routes]


def _contract_routes() -> set[tuple[str, str]]:
    doc = contract.__doc__ + feeds_routes.__doc__
    routes = set()
    for method, path in re.findall(r"``(GET|POST|PUT|PATCH|DELETE)\s+(/api/inbox/[^`?\s]+)", doc):
        routes.add((method, path))
    feeds = re.search(r"``GET/POST /api/inbox/feeds``, ``PUT/DELETE /api/inbox/feeds/\{id\}``,"
                      r"\s+``POST/DELETE /api/inbox/feeds/\{id\}/members``", doc)
    assert feeds, "the contract's feed route line changed: update this test"
    routes |= {("GET", "/api/inbox/feeds"), ("POST", "/api/inbox/feeds"),
               ("PUT", "/api/inbox/feeds/{id}"), ("DELETE", "/api/inbox/feeds/{id}"),
               ("POST", "/api/inbox/feeds/{id}/members"), ("DELETE", "/api/inbox/feeds/{id}/members")}
    return routes


def _norm(path: str) -> str:
    return re.sub(r"\{[^}]+\}", "{id}", path)


def test_every_contract_route_exists():
    served = {(m, _norm(r.path)) for r in ROUTES for m in r.methods}
    expected = {(m, _norm(p)) for m, p in _contract_routes()}
    assert len(expected) >= 25
    assert {("PATCH", "/api/inbox/sources/{id}"), ("DELETE", "/api/inbox/sources/{id}"),
            ("POST", "/api/inbox/sources"), ("POST", "/api/inbox/sources/available"),
            ("POST", "/api/inbox/sources/{id}/secret")} <= expected
    assert expected - served == set()


def test_routes_return_the_contract_models():
    by_route = {(m, _norm(r.path)): r.response_model for r in ROUTES for m in r.methods}
    assert by_route[("GET", "/api/inbox/counts")] is contract.InboxCounts
    assert by_route[("GET", "/api/inbox/items")] == Union[list[contract.ItemOut], list[contract.ItemBrief]]
    assert by_route[("GET", "/api/inbox/items/{id}")] is contract.ItemOut
    assert by_route[("GET", "/api/inbox/items/{id}/target")] is contract.TargetOut
    assert by_route[("GET", "/api/inbox/items/{id}/draft")] is contract.DraftOut
    assert by_route[("POST", "/api/inbox/items/{id}/redraft")] is contract.DraftOut
    assert by_route[("POST", "/api/inbox/items/{id}/send")] is contract.SendOut
    assert by_route[("POST", "/api/inbox/items/{id}/action")] is contract.ItemOut
    assert by_route[("GET", "/api/inbox/sends")] is contract.SendsOut
    assert by_route[("POST", "/api/inbox/sends/{id}/not-sent")] is contract.SendOut
    assert by_route[("POST", "/api/inbox/sends/{id}/resend")] is contract.SendOut
    assert by_route[("GET", "/api/inbox/trends/summary")] is feeds_contract.TrendSummaryOut
    assert by_route[("GET", "/api/inbox/sources")] == list[contract.SourceOut]
    assert by_route[("POST", "/api/inbox/sources/{id}/retry")] is contract.SourceOut
    assert by_route[("POST", "/api/inbox/refresh")] is contract.InboxCounts
    assert by_route[("GET", "/api/inbox/feeds")] is feeds_contract.FeedsOut
    assert by_route[("POST", "/api/inbox/sources/available")] == list[contract.AvailableSourceOut]
    assert by_route[("POST", "/api/inbox/sources")] is contract.SourceOut
    assert by_route[("PATCH", "/api/inbox/sources/{id}")] is contract.SourceOut
    assert by_route[("DELETE", "/api/inbox/sources/{id}")] is contract.SourceDeletedOut
    assert by_route[("POST", "/api/inbox/sources/{id}/secret")] is contract.SourceOut
    declared = {(m, _norm(r.path)): r.responses for r in ROUTES for m in r.methods}
    for path in ("/api/inbox/items/{id}/send", "/api/inbox/sends/{id}/not-sent", "/api/inbox/sends/{id}/resend"):
        assert declared[("POST", path)][409]["model"] is contract.SendRefusalBody


@pytest.fixture
async def env(monkeypatch, tmp_path):
    await fx.clear()
    fake = fx.install(fx.FakeSource())
    await fx.add_source(config={"watched_channels": ["C1", "C2"]})
    cfg = tmp_path / "config.yaml"
    cfg.write_text("feeds: []\n")
    import jobs.config_io
    import jobs.paths
    monkeypatch.setattr(jobs.config_io, "CONFIG_FILE", cfg)
    monkeypatch.setattr(jobs.paths, "CONFIG_FILE", cfg)
    made = []

    async def make_draft(thread, me, history):
        made.append((thread.ref, [m.external_id for m in history]))
        return drafts.DraftText(text=f"draft {len(made)}", lang="en", note="from the thread")

    monkeypatch.setattr(drafts, "make_draft", make_draft)
    async with fx.client() as http:
        yield fake, http, made, cfg


async def test_reads_return_their_shapes(env):
    fake, http, _made, _cfg = env
    item = await fx.add_item(lane="reply")
    await fx.add_item(external_id="e2", lane="aware", thread=2)
    counts = contract.InboxCounts(**(await http.get("/api/inbox/counts")).json())
    assert (counts.sends_need_you, counts.updated_at) == (0, None)
    lanes = await store.counts()
    assert (lanes["reply"], lanes["aware"], lanes["proposed"]) == (1, 1, 0)
    items = [contract.ItemOut(**x) for x in (await http.get("/api/inbox/items?lane=reply")).json()]
    assert [i.id for i in items] == [item["id"]]
    assert items[0].channel_label == "fake" and items[0].where == "fake DM"
    assert (await http.get("/api/inbox/items?lane=skip")).status_code == 422
    target = contract.TargetOut(**(await http.get(f"/api/inbox/items/{item['id']}/target")).json())
    assert target.recipients == ["priya@example.com"] and target.can_send
    sends = contract.SendsOut(**(await http.get("/api/inbox/sends")).json())
    assert sends.need_you == [] and sends.sent == []
    sources = [contract.SourceOut(**s) for s in (await http.get("/api/inbox/sources")).json()]
    assert [(s.id, s.health, s.identity, s.detail) for s in sources] == [("s1", "ok", "@me", "watching 2 channels")]
    summary = feeds_contract.TrendSummaryOut(**(await http.get("/api/inbox/trends/summary")).json())
    assert summary.points == [] and summary.feeds == 0
    assert (await http.get("/api/inbox/items/nope/target")).status_code == 404


async def test_draft_is_made_on_first_read_only(env):
    fake, http, made, _cfg = env
    item = await fx.add_item()
    fake.thread_messages = [fx.msg("e1"), fx.msg("mine", author="U_ME", minutes=3)]
    one = contract.DraftOut(**(await http.get(f"/api/inbox/items/{item['id']}/draft")).json())
    two = contract.DraftOut(**(await http.get(f"/api/inbox/items/{item['id']}/draft")).json())
    assert one.id == two.id and one.text == "draft 1" and len(made) == 1
    assert made[0][1] == ["mine"], "history is the person's own messages of this thread"
    http.caller["caller"] = AGENT            # a write that needs only a credential
    three = await http.post(f"/api/inbox/items/{item['id']}/redraft")
    assert three.json()["text"] == "draft 2"
    latest = (await http.get(f"/api/inbox/items/{item['id']}/draft")).json()
    assert latest["id"] == three.json()["id"]


async def test_a_quiet_list_says_what_its_rows_show_and_an_item_the_rest(env):
    """``brief``: no message text, link or sender id in the list; the item's own read has them."""
    _fake, http, _made, _cfg = env
    item = await fx.add_item(lane="aware")
    whole = (await http.get("/api/inbox/items?lane=aware")).json()[0]
    row = (await http.get("/api/inbox/items?lane=aware&brief=1")).json()[0]
    assert set(row) == set(contract.ItemBrief.model_fields) and row == {k: whole[k] for k in row}
    assert not {"excerpt", "url", "author_id"} & set(row)
    one = (await http.get(f"/api/inbox/items/{item['id']}")).json()
    assert one == whole and one["excerpt"]
    assert (await http.get("/api/inbox/items/nope")).status_code == 404


async def test_a_draft_says_who_it_was_written_for_without_asking_the_source(env):
    """The recipient the draft kept comes with it; the source is not opened for it. A send with
    its fingerprint is checked against the source like any other: the same recipient goes out,
    a changed one is refused and sends nothing."""
    from core.messages import store
    fake, http, _made, _cfg = env
    item = await fx.add_item()
    await http.get(f"/api/inbox/items/{item['id']}/draft")
    live = (await http.get(f"/api/inbox/items/{item['id']}/target")).json()
    asked = []
    real = store.open_source

    async def counted(row):
        asked.append(row["id"])
        return await real(row)
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(store, "open_source", counted)
        known = (await http.get(f"/api/inbox/items/{item['id']}/draft")).json()["target"]
        assert known == live and asked == []
        body = {"text": "x", "target_sha": known["target_sha"]}
        was = fake.target
        fake.target = fx.ReplyTarget(label="Other", recipients=("other@example.com",))
        refused = await http.post(f"/api/inbox/items/{item['id']}/send", json=body)
        assert refused.status_code == 409 and refused.json()["detail"]["code"] == "target_changed"
        assert not fake.replied
        fake.target = was
        assert (await http.post(f"/api/inbox/items/{item['id']}/send", json=body)).json()["status"] == "sent"


async def test_a_signed_out_source_and_an_older_draft(env):
    from database import db
    _fake, http, _made, _cfg = env
    item = await fx.add_item()
    first = (await http.get(f"/api/inbox/items/{item['id']}/draft")).json()
    for health in ("auth_failed", "read_only"):
        await db.inbox_update_source("s1", "2026-01-01T00:00:00+00:00", health=health)
        assert (await http.get(f"/api/inbox/items/{item['id']}/draft")).json()["target"]["can_send"] is False
    # a draft from before drafts kept their recipient
    row = {**await db.inbox_get_draft(first["id"]), "id": "dr_old", "created_at": "2099-01-01T00:00:00+00:00",
           "target": "{}", "target_sha": "", "shown_at": None, "shown_sha": None}
    await db.inbox_insert_draft(row)
    got = (await http.get(f"/api/inbox/items/{item['id']}/draft")).json()
    assert got["id"] == "dr_old" and got["target"] is None


async def test_draft_history_is_own_messages_to_the_counterparty(env):
    fake, http, made, _cfg = env
    item = await fx.add_item()
    fake.thread_messages = [fx.msg("e1"), fx.msg("mine", author="U_ME", minutes=3),
                            fx.msg("e2", author="U_PRIYA", minutes=4)]
    asked = []

    async def own_messages_to(thread, limit):
        asked.append(([m.external_id for m in thread.messages], limit))
        # a source that also returns someone else's message must not leak it into the draft
        return [fx.msg("dm-mine", author="U_ME", thread=7, minutes=-60),
                fx.msg("dm-theirs", author="U_PRIYA", thread=7, minutes=-61),
                fx.msg("dm-third", author="U_EVE", thread=7, minutes=-62)]

    fake.own_messages_to = own_messages_to
    r = await http.get(f"/api/inbox/items/{item['id']}/draft")
    assert r.status_code == 200, r.text
    assert asked == [(["e1", "mine", "e2"], drafts.HISTORY_MESSAGES)], "the source is asked with the thread itself"
    assert sorted(made[0][1]) == ["dm-mine", "mine"], "only the person's own words reach the draft"


async def test_draft_without_counterparty_history_still_drafts_when_it_fails(env):
    fake, http, made, _cfg = env
    item = await fx.add_item()
    fake.thread_messages = [fx.msg("e1"), fx.msg("mine", author="U_ME", minutes=3)]

    async def broken(thread, limit):
        raise RuntimeError("search is down")

    fake.own_messages_to = broken
    assert (await http.get(f"/api/inbox/items/{item['id']}/draft")).status_code == 200
    assert made[0][1] == ["mine"]


async def test_send_refusals_are_send_refusal_out_bodies(env, monkeypatch):
    fake, http, _made, _cfg = env
    item = await fx.add_item()
    sha = (await http.get(f"/api/inbox/items/{item['id']}/target")).json()["target_sha"]
    fake.target = fx.ReplyTarget(label="Other", recipients=("other@example.com",))
    changed = await http.post(f"/api/inbox/items/{item['id']}/send", json={"text": "x", "target_sha": sha})
    body = contract.SendRefusalBody(**changed.json()).detail
    assert changed.status_code == 409 and body.code == "target_changed"
    assert body.target is not None and body.target.recipients == ["other@example.com"]
    http.caller["caller"] = AGENT
    refused = await http.post(f"/api/inbox/items/{item['id']}/send", json={"text": "x", "target_sha": sha})
    assert refused.status_code == 403
    assert refused.json() == {"detail": "sending a message is the person's decision (asked by: agent)",
                              "code": "not_the_person"}


#: every person-only route, with a body it validates
_PERSON_ONLY = [
    ("post", "/api/inbox/items/{item}/send", {"text": "x", "target_sha": "0" * 64}),
    ("post", "/api/inbox/items/{item}/draft/shown", {"draft_id": "d-1", "text_sha": "0" * 64}),
    ("post", "/api/inbox/sends/snd-1/not-sent", None),
    ("post", "/api/inbox/sends/snd-1/resend", None),
    ("post", "/api/inbox/sources", {"kind": "fake", "backend": "fake"}),
    ("patch", "/api/inbox/sources/s1", {"enabled": False}),
    ("delete", "/api/inbox/sources/s1", None),
    ("post", "/api/inbox/sources/s1/secret", {"name": "user_token", "value": "xoxp-1"}),
]


@pytest.mark.parametrize("who", NOT_PERSON, ids=lambda c: c.kind)
async def test_person_only_routes_refuse_every_other_caller(env, who):
    from database import db
    fake, http, _made, _cfg = env
    item = await fx.add_item()
    http.caller["caller"] = who
    for method, path, body in _PERSON_ONLY:
        url = path.format(item=item["id"])
        r = await (getattr(http, method)(url, json=body) if body is not None else getattr(http, method)(url))
        assert r.status_code == 403, url
        assert "the person's decision" in r.json()["detail"] and who.kind in r.json()["detail"], url
    assert fake.calls.get("reply", 0) == 0 and await db.inbox_sends(("sent", "failed", "unknown")) == []
    assert [s["id"] for s in await db.inbox_list_sources()] == ["s1"]
    assert (await db.inbox_get_source("s1"))["enabled"]


async def test_item_actions(env):
    from database import db
    fake, http, _made, _cfg = env
    a = await fx.add_item("s1", "a")
    b = await fx.add_item("s1", "b", thread=2)
    c = await fx.add_item("s1", "c", thread=3)
    r = await http.post(f"/api/inbox/items/{a['id']}/action", json={"action": "later"})
    assert r.json()["state"] == "snoozed"
    assert (await http.post(f"/api/inbox/items/{b['id']}/action", json={"action": "dismiss"})).json()["state"] == "dismissed"
    assert (await http.post(f"/api/inbox/items/{c['id']}/action", json={"action": "done"})).json()["state"] == "done"
    assert (await http.post(f"/api/inbox/items/{c['id']}/action", json={"action": "done"})).status_code == 409
    fb = await db.inbox_recent_feedback("s1")
    assert [f["action"] for f in fb] == ["dismiss"]
    assert (await store.counts())["reply"] == 0
    # a snoozed item comes back once its time has passed
    await db.inbox_update_item(a["id"], "2026-01-01T00:00:00.000000+00:00",
                               snooze_until="2026-01-01T00:00:00.000000+00:00")
    assert (await store.counts())["reply"] == 1


async def test_refresh_and_retry_pull_now(env, monkeypatch):
    from core.messages import triage
    fake, http, _made, _cfg = env
    monkeypatch.setattr(triage, "rule_lane", lambda m, me, c, quiet=frozenset(): triage.RuleVerdict(Lane.REPLY, Lane.AWARE))

    async def no_triage(candidates, context):
        raise triage.TriageRejected("later")

    monkeypatch.setattr(triage, "triage", no_triage)
    fake.messages = [fx.msg("e1")]
    http.caller["caller"] = AGENT            # a write that needs only a credential
    counts = (await http.post("/api/inbox/refresh")).json()
    assert (await store.counts())["reply"] == 1 and counts["updated_at"]
    retry = (await http.post("/api/inbox/sources/s1/retry")).json()
    assert retry["id"] == "s1" and fake.calls["pull"] == 2
    assert (await http.post("/api/inbox/sources/none/retry")).status_code == 404


_FEED_STEPS = [
    ("post", "/feeds", {"id": "ai", "name": "AI", "type": "rss", "config": {"urls": ["https://a.example/feed"]}}),
    ("post", "/feeds", {"id": "ai", "name": "AI", "type": "rss"}),
    ("post", "/feeds", {"id": "x", "name": "X", "type": "nope"}),
    ("post", "/feeds", {"id": "y", "name": "Y", "type": "rss", "config": {"urls": ["http://10.0.0.1/x"]}}),
    ("put", "/feeds/ai", {"enabled": False}),
    ("put", "/feeds/missing", {"enabled": True}),
    ("post", "/feeds/ai/members", {"value": "https://b.example/feed"}),
    ("post", "/feeds/ai/members", {"value": "https://b.example/feed"}),
    ("post", "/feeds/ai/members", {"value": "http://insecure.example/feed"}),
    ("post", "/feeds/ai/members", {"value": "  "}),
    ("delete", "/feeds/ai/members", {"value": "https://a.example/feed"}),
    ("delete", "/feeds/ai/members", {"value": "https://a.example/feed"}),
    ("delete", "/feeds/missing", None),
    ("delete", "/feeds/ai", None),
]


# the status codes the deleted Community page's feed routes gave for _FEED_STEPS (the
# member count after a successful member add is listed after its 200)
_FEED_CODES = [200, 409, 422, 422, 200, 404, 200, 1, 409, 422, 422, 200, 200, 200, 200]


async def _apply(http, prefix: str, headers: dict | None = None) -> list[int]:
    codes = []
    for method, path, body in _FEED_STEPS:
        if method == "delete" and body is not None:
            r = await http.request("DELETE", prefix + path, json=body, headers=headers)
        elif body is None:
            r = await getattr(http, method)(prefix + path, headers=headers)
        else:
            r = await getattr(http, method)(prefix + path, json=body, headers=headers)
        codes.append(r.status_code)
        if path == "/feeds/ai/members" and method == "post" and r.status_code == 200:
            codes.append(len((await http.get(prefix + "/feeds")).json()["sources"]))
    return codes


@pytest.mark.parametrize("who", (PERSON, AGENT), ids=lambda c: c.kind)
async def test_feed_routes_keep_their_status_codes(env, who):
    fake, http, _made, inbox_cfg = env
    http.caller["caller"] = who
    assert await _apply(http, "/api/inbox") == _FEED_CODES
    assert (yaml.safe_load(inbox_cfg.read_text()) or {}).get("feeds") == []


async def test_a_job_writes_no_feed(env):
    fake, http, _made, inbox_cfg = env
    before = inbox_cfg.read_text()
    http.caller["caller"] = JOB
    assert set(await _apply(http, "/api/inbox")) == {403}
    r = await http.post("/api/inbox/feeds", json={"id": "hn", "name": "HN", "type": "hacker-news"})
    assert r.json() == {"detail": "a job may not create or change a feed's job", "code": "caller_refused"}
    assert inbox_cfg.read_text() == before, "a refused write never touches config.yaml"


async def test_feed_list_and_the_feed_source(env):
    from database import db
    fake, http, _made, cfg = env
    assert (await http.post("/api/inbox/feeds", json={"id": "hn", "name": "HN", "type": "hacker-news"})).status_code == 200
    listed = (await http.get("/api/inbox/feeds")).json()
    assert [s["id"] for s in listed["sources"]] == ["hn"]
    sources = {s["id"]: s for s in (await http.get("/api/inbox/sources")).json()}
    assert sources["feed"]["detail"] == "1 feed" and sources["feed"]["interval_s"] == 21600
    await http.put("/api/inbox/feeds/hn", json={"enabled": False})
    await http.get("/api/inbox/sources")
    assert (await db.inbox_get_source("feed"))["enabled"] == 0, "no enabled feed: the source is off"


def test_router_module_is_served_by_main():
    src = (Path(__file__).resolve().parents[1] / "main.py").read_text(encoding="utf-8")
    assert "from routers.inbox import router as inbox_router" in src
    assert "app.include_router(inbox_router" in src


def test_runner_is_importable_for_refresh():
    assert callable(runner.pull_now)
