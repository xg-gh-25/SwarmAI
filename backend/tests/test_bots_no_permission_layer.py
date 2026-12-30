"""A Bot has no permission layer of its own (design docs/design/2026-12-16-approval-model-redesign.md
§3.1, "Bot 不另设权限"; core/bots/actions.py).

The one behaviour that remains is the unattended session's: what reaches outside as the
person (sending a reply, publishing or resolving review comments) is left for the person
(publishing review comments unless they chose it for that Bot: tests/test_bots_review_publish.py);
everything else a Bot does itself, with no policy stored. Old stored policies, Brain
visibility marks, record hashes and reply-class proposals load harmlessly and stay as
they are. No route, CLI command, hook, setting or screen of the removed layer is left.
"""
from __future__ import annotations

import asyncio
import hashlib
import importlib
import json
import re
import textwrap
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path

import pytest

from bot_plugins.review import sources as review_inputs
from bot_plugins.inbox import template as inbox_template
from bot_plugins.review import method, review
from core.bots import actions, ledger, record_hashes, research, runner, store
from bot_plugins.review.sources import ReviewComment
from core.bots.inputs import BotThread
from tests import bots_fixtures as bf
from tests.bots_fixtures import BOT, FakeUnit

TODAY = date(2026, 11, 27)
REPO = Path(__file__).resolve().parents[2]


def _wake(ws, bot=BOT, value="inbox"):
    return asyncio.run(runner.wake(bot, {"kind": "input", "value": value}, workspace=ws, today=TODAY))


def _last_wake(bot=BOT):
    return [r for r in ledger.read_ledger(bot) if r["kind"] == "wake"][-1]


@dataclass
class SendingAdapter(bf.FakeAdapter):
    """An input that could send: any call of a send path fails the test."""
    sends: list = field(default_factory=list)

    async def auto_send(self, *a, **k):
        self.sends.append(a)
        raise AssertionError("a Bot sent a reply itself")

    async def reply_class(self, *a, **k):
        raise AssertionError("a reply class was asked for")


def _setup(tmp_path, monkeypatch, *, threads, research_text, personal=()):
    ws = bf.make_workspace(tmp_path, monkeypatch)
    bf.ready_bot(ws)
    adapter = bf.install_adapter(monkeypatch, SendingAdapter(threads=threads, personal=list(personal)))
    bf.install_recall(monkeypatch, {
        "Alpha": [FakeUnit("a1a1a1a1", str(ws / "Projects/Alpha/TECH.md"), 3, "Alpha launches 12-02.")],
        "Beta": [FakeUnit("b2b2b2b2", str(ws / "Projects/Beta/TECH.md"), 7, "Beta's margin.")]})
    bf.install_reader(monkeypatch, {"projects": ["Alpha", "Beta"], "people": ["u-priya"],
                                    "ask_kind": "review", "due": "2026-11-28", "needs_reply": True,
                                    "commitments": []})
    sessions = bf.install_research(monkeypatch, research_text)
    return ws, adapter, sessions


# ── (a) sending is left for the person, with no policy ──────────────────────

def test_send_reply_is_held_for_the_person_without_a_policy(tmp_path, monkeypatch):
    text = bf.actions_block([{"action": "send_reply", "thread": "t1", "args": {"text": "Yes."}},
                             {"action": "draft_reply", "thread": "t1", "args": {}}])
    ws, adapter, _ = _setup(tmp_path, monkeypatch, threads=[bf.thread("t1")], research_text=text)
    assert not (store.bot_store_dir(BOT) / "policy.json").exists()
    assert _wake(ws) == "done", _last_wake()
    rows = {r["action"]: r for r in _last_wake()["actions"]}
    assert rows["send_reply"]["verdict"] == actions.HOLD
    assert rows["send_reply"]["result"] == "prepared for the person"
    # the draft is made; nothing is sent, and no automatic send is even looked at
    assert rows["draft_reply"]["verdict"] == actions.ALLOW and adapter.drafts and adapter.sends == []
    assert set(rows) == {"send_reply", "draft_reply"}


# ── (b) everything else runs, with no policy ────────────────────────────────

def test_other_actions_run_without_a_policy(tmp_path, monkeypatch):
    proposed = [
        {"action": "draft_reply", "thread": "t1", "args": {}},
        {"action": "close_aware_item", "thread": "t1", "args": {}},
        {"action": "notify_self", "thread": "t1", "args": {}},
        {"action": "track_item", "thread": "t1", "args": {"what": "the Alpha plan", "due": "2026-11-28"}},
        {"action": "escalate", "thread": "t1", "args": {"summary": "Which launch date?"}},
        {"action": "propose_sop_change", "args": {"text": "# SOP\nRead first.", "summary": "a new SOP"}},
    ]
    ws, adapter, _ = _setup(tmp_path, monkeypatch, threads=[bf.thread("t1", external=True)],
                            research_text=bf.actions_block(proposed))
    assert _wake(ws) == "done", _last_wake()
    rows = {r["action"]: r for r in _last_wake()["actions"]}
    assert {a["action"] for a in proposed} == set(rows)
    assert all(r["verdict"] == actions.ALLOW for r in rows.values()), rows
    assert [t for t, _ in adapter.drafts] == ["t1"] and adapter.closed == ["t1"]
    assert rows["track_item"]["result"].startswith("tracking ")
    summary = ledger.summary(BOT)
    asks = sorted(e["asks"] for e in summary["open_escalations"])
    assert asks == ["only-person-can-decide", "sop-change-request"]
    assert [p["text"] for p in store.list_proposals(BOT)] == ["# SOP\nRead first."]
    assert not (store.bot_store_dir(BOT) / "policy.json").exists()


#: the ToDo actions a Bot had until 2026-12-24 (the AutoToDo Bot's, and create_todo)
_TODO_ACTIONS = ("create_todo", "hand_off_todo", "close_todo", "update_todo")


@pytest.mark.parametrize("name", _TODO_ACTIONS)
def test_a_bot_has_no_todo_action(name):
    """A Bot never creates or works a ToDo (the person's rule, 2026-12-24): proposed on a
    thread it was shown, or on a ToDo's thread, each is refused as not an action at all."""
    facts = {"threads": {"t1": {"work": "inbox"}, "todo:abc": {"work": "inbox"}}}
    assert name not in actions.ACTIONS
    for thread in ("t1", "todo:abc"):
        got = actions.decide({"action": name, "thread": thread, "args": {"title": "x"}}, facts)
        assert got.verdict == actions.REFUSE and got.reason == f"{name!r} is not an action a Bot can take"
    from core.bots import executor
    assert name not in executor._ACTIONS


def test_a_bots_proposed_todo_writes_nothing(tmp_path, monkeypatch):
    """Through a whole wake: every ToDo action research proposes is refused and no ToDo
    is created (todo_manager.create is never called)."""
    from core import todo_manager as tm_mod
    created = []

    async def create(data, **_kw):
        created.append(data.title)
        return type("T", (), {"id": "todo-1"})()
    monkeypatch.setattr(tm_mod.todo_manager, "create", create)
    proposed = [{"action": n, "thread": "t1", "args": {"title": "Review the Alpha plan"}}
                for n in _TODO_ACTIONS]
    ws, _adapter, _ = _setup(tmp_path, monkeypatch, threads=[bf.thread("t1", external=True)],
                             research_text=bf.actions_block(proposed))
    assert _wake(ws) == "done", _last_wake()
    rows = {r["action"]: r for r in _last_wake()["actions"]}
    assert set(rows) == set(_TODO_ACTIONS)
    assert all(r["verdict"] == actions.REFUSE for r in rows.values()), rows
    assert created == []


def test_a_loops_reminder_and_its_follow_up_draft_are_the_bots_own(tmp_path, monkeypatch):
    from core.bots import executor
    from core.bots.definition import load_bot
    ws = bf.make_workspace(tmp_path, monkeypatch)
    ctx = executor.WakeContext(bot_id=BOT, definition=load_bot(ws, BOT), workspace=ws,
                               wake_id="w1", today=TODAY)
    loop = {"item": "l1", "loop": "waiting", "thread": "t9", "external": True}
    executor.remind_loops(ctx, [loop], datetime(2026, 11, 27, 9, tzinfo=timezone.utc))
    assert ctx.reminders.notify.verdict == actions.ALLOW
    assert ctx.reminders.drafts["l1"].verdict == actions.ALLOW


def test_invalid_actions_are_refused():
    facts = {"threads": {"t1": {}, "cr": {"work": "review"}}}
    for action in ({"action": "push"}, {"action": "propose_policy_change", "args": {}},
                   {"action": "draft_reply", "thread": "not-shown"},
                   {"action": "draft_reply"}, "draft_reply",
                   {"action": "publish_review", "thread": "t1"},
                   {"action": "draft_reply", "thread": "cr"}):
        assert actions.decide(action, facts).verdict == actions.REFUSE, action
    assert actions.decide({"action": "draft_review", "thread": "cr"}, facts).verdict == actions.ALLOW
    for name in ("publish_review", "resolve_review"):
        assert actions.decide({"action": name, "thread": "cr"}, facts).verdict == actions.HOLD
    # the person's own choice lets the comments out, and nothing else
    chosen = {**facts, "publish": True}
    assert actions.decide({"action": "publish_review", "thread": "cr"}, chosen).verdict == actions.ALLOW
    assert actions.decide({"action": "publish_review", "thread": "t1"}, chosen).verdict == actions.REFUSE
    assert actions.decide({"action": "publish_review", "thread": "cr"}, {**facts, "publish": "auto"}).verdict == actions.HOLD
    assert actions.decide({"action": "resolve_review", "thread": "cr"}, chosen).verdict == actions.HOLD
    assert actions.decide({"action": "send_reply", "thread": "t1"}, chosen).verdict == actions.HOLD
    assert actions.decide({"action": "send_reply", "thread": "t1"}, facts).verdict == actions.HOLD
    assert actions.decide({"action": "close_item", "args": {"item": "x"}}, facts).verdict == actions.ALLOW
    assert actions.OUTWARD == {"send_reply", "publish_review", "resolve_review"}


# ── reading: the same Brains whoever the recipient is ───────────────────────

def test_research_reads_the_same_brains_for_any_recipient(tmp_path, monkeypatch):
    threads = [bf.thread("ext", external=True), bf.thread("pub", public=True), bf.thread("int")]
    facts = {t.id: {"projects": ["Beta", "Alpha"]} for t in threads}
    (group,) = research.groups_for(threads, facts)
    assert group.brains == ("Alpha", "Beta") and [t.id for t in group.threads] == ["ext", "pub", "int"]
    # the review scope: every repository the workspace's Brains bind, no policy
    ws = tmp_path / "ws"
    for brain, repo in (("Alpha", "PkgA"), ("Beta", "owner/pkg-b")):
        d = ws / "Projects" / brain
        (d / "2-understanding").mkdir(parents=True)
        (d / "2-understanding" / "PRODUCT.md").write_text(f"# {brain}\n", encoding="utf-8")
        (d / "bindings.yaml").write_text(f"bindings:\n  - repo: {repo}\n", encoding="utf-8")
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    assert method.review_scope(ws) == ["owner/pkg-b", "PkgA"]


def test_an_external_thread_gets_every_named_brain_and_the_persons_facts(tmp_path, monkeypatch):
    from core.bots.inputs import PersonalFact
    personal = [PersonalFact("counterpart-history", "u-priya", "You wrote to Priya 6 times.")]
    ws, _adapter, sessions = _setup(
        tmp_path, monkeypatch, threads=[bf.thread("ext", external=True)],
        research_text=bf.actions_block([]), personal=personal)
    assert _wake(ws) == "done", _last_wake()
    (call,) = sessions
    assert set(call.kwargs["read_scope"].roots) == {
        str(ws / "Projects" / "Alpha"), str(ws / "Projects" / "Beta"), str(ws / "Bots" / BOT)}
    assert "b2b2b2b2" in call.message and "You wrote to Priya 6 times." in call.message
    ctx = _last_wake()["context"]
    assert all("visibility" not in u for u in ctx["units"])


# ── a review drafts; publishing and resolving are the person's ──────────────

REVIEW_BOT = "review-bot"


@dataclass
class FakeReview:
    threads: list = field(default_factory=list)
    posted: list = field(default_factory=list)
    calls: list = field(default_factory=list)
    POLL_EVERY_S = 300

    async def pending(self, bot_id, cursor):
        done = cursor or {}
        return [t for t in self.threads if done.get(review.change_key(t), 0) < t.ref["revision"]], cursor

    async def outstanding(self, bot_id, cursor, *, follow=None, stable_after_s=None):
        return 0

    async def connect(self):
        return None

    async def personal_facts(self, thread, kinds):
        raise AssertionError("a review never takes the person's own facts")

    async def fetch(self, thread, into: Path):
        (into / "change.json").write_text(json.dumps({"id": thread.ref["change"]}), encoding="utf-8")
        (into / "diff.patch").write_text("--- a/src/x.py\n+++ b/src/x.py\n+cache = {}\n", encoding="utf-8")
        return ["change.json", "diff.patch"]

    async def post_drafts(self, thread, comments):
        assert all(isinstance(c, ReviewComment) for c in comments)
        self.posted.append(list(comments))
        return [f"r{thread.ref['revision']}p{i + 1}" for i in range(len(comments))]

    # a source that could publish or resolve: neither may ever be called
    async def publish_drafts(self, *a, **k):
        self.calls.append("publish")
        raise AssertionError("a Bot published")

    async def resolve_comments(self, *a, **k):
        self.calls.append("resolve")
        raise AssertionError("a Bot resolved a comment")


def _review_workspace(tmp_path, monkeypatch) -> Path:
    ws = tmp_path / "ws"
    for brain, pkg in (("Alpha", "PkgA"), ("Beta", "PkgB")):
        d = ws / "Projects" / brain
        (d / "2-understanding").mkdir(parents=True)
        (d / "2-understanding" / "PRODUCT.md").write_text(f"# {brain}\n", encoding="utf-8")
        (d / "bindings.yaml").write_text(f"bindings:\n  - repo: {pkg}\n", encoding="utf-8")
    bot = ws / "Bots" / REVIEW_BOT
    bot.mkdir(parents=True)
    (bot / "bot.yaml").write_text(textwrap.dedent("""\
        name: Review Bot
        keeps: every change I am asked to review gets a careful first look
        inputs: [code_review]
        triggers:
          - input: code_review
        report: none
        """), encoding="utf-8")
    (bot / "SOP.md").write_text("# SOP\n\nReview each change once.\n", encoding="utf-8")
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    return ws


def _change(rev: int) -> BotThread:
    return BotThread(id=f"crux:CR-1@{rev}", input="code_review", title="Fix the cache",
                     ref={"source": "crux", "change": "CR-1", "revision": rev, "packages": ["PkgA"],
                          "url": "https://reviews.example.com/r/CR-1"},
                     facts={"author": "alice", "status": "open", "files": ["PkgA:src/x.py"],
                            "source": "crux"})


def test_review_drafts_and_leaves_publishing_and_resolving_to_the_person(tmp_path, monkeypatch):
    from core import unattended
    from core.bots import inputs
    monkeypatch.setattr(review_inputs, "_REVIEW_SOURCES", {})
    monkeypatch.setattr(inputs, "_HEALTH", {})
    monkeypatch.setattr(inputs, "_ADAPTERS", {k: a for k, a in inputs._ADAPTERS.items() if k != "code_review"})
    ws = _review_workspace(tmp_path, monkeypatch)
    store.accept(ws, REVIEW_BOT, inputs=["code_review"])
    src = FakeReview(threads=[_change(2)])
    review_inputs.register_review_source("crux", src)
    recall_calls = bf.install_recall(monkeypatch, {
        "Alpha": [FakeUnit("a1a1", "Projects/Alpha/TECH.md", 3, "ALPHA-UNIT")],
        "Beta": [FakeUnit("b2b2", "Projects/Beta/TECH.md", 7, "BETA-UNIT")]})
    sessions = []
    finding = {"severity": "blocking", "confidence": 8, "file": "PkgA:src/x.py", "line": 1,
               "end_line": 1, "title": "Unbounded cache", "body": "The cache never evicts.",
               "source": "src/x.py:1"}

    async def run(message, **kwargs):
        sessions.append((message, kwargs))
        body = {"change": "CR-1", "revision": 2, "view": "comments", "summary": "One problem.",
                "findings": [finding]}
        return unattended.UnattendedRun(text="REVIEW\n" + json.dumps(body), session_id="rs-1")
    monkeypatch.setattr(unattended, "run_unattended", run)
    assert not (store.bot_store_dir(REVIEW_BOT) / "policy.json").exists()

    assert _wake(ws, REVIEW_BOT, "code_review") == "done", _last_wake(REVIEW_BOT)
    (done,) = [r for r in ledger.read_ledger(REVIEW_BOT) if r["kind"] == "review" and r.get("stage") == "done"]
    acts = {a["action"]: a for a in done["actions"]}
    assert acts["draft_review"]["verdict"] == actions.ALLOW and done["refs"] == ["r2p1", "r2p2"]
    assert acts["publish_review"]["verdict"] == actions.HOLD and done["published"] is False
    assert done["reason"] == "drafts only: you publish them"
    assert src.posted and src.calls == []
    assert not any(r.get("stage") == "publishing" for r in ledger.read_ledger(REVIEW_BOT))
    # the review read every Brain of the workspace, owner-only or not: there is no mark
    (message, kwargs) = sessions[0]
    assert {str(ws / "Projects" / b) for b in ("Alpha", "Beta")} <= set(kwargs["read_scope"].roots)
    assert {c[0] for c in recall_calls} == {"Alpha", "Beta"} and "BETA-UNIT" in message

    # its own comment looks fixed at a later revision: resolving it is kept for the person
    records = ledger.read_ledger(REVIEW_BOT)
    thread = _change(3)
    rows = review._resolve(thread, [{"ref": "r2p2", "why": "fixed"}],
                           facts={"threads": {thread.id: {"work": "review"}}}, records=records)
    assert [(r["ref"], r["attempted"]) for r in rows] == [("r2p2", False)]
    assert rows[0]["result"].startswith("kept for you")
    assert src.calls == []


def test_no_review_source_can_resolve_or_publish_on_its_own():
    from core.bots import inputs
    from bot_plugins.review.review_sources import crux, github
    for name in ("resolve_comments", "can_resolve"):
        assert not hasattr(review_inputs.ReviewSources, name), name
        assert not hasattr(crux.CruxReviewSource, name), name
        assert not hasattr(github.GitHubReviewSource, name), name
    src = crux.CruxReviewSource({"alias": "me", "host": "code.example.com"})
    for action in ("publish-comments", "resolve-comment"):
        with pytest.raises(crux.CallRefused):
            src._check("CodeReviewWriteActions", {"action": action, "cr": "CR-1", "revision": 2})


def test_crux_own_changes_still_saved():
    from bot_plugins.review.review_sources import crux
    from bot_plugins.review.routes import CruxSourceIn
    assert "own_changes" in CruxSourceIn.model_fields
    url = crux.queue_url("code.example.com", "me", "2026-12-01", "2026-12-08", page=crux.FROM_USER)
    assert crux.CruxReviewSource({"alias": "me", "host": "code.example.com",
                                  "own_changes": True})._url_allowed(url)
    assert not crux.CruxReviewSource({"alias": "me", "host": "code.example.com"})._url_allowed(url)


# ── (c) nothing of the layer is left ─────────────────────────────────────────

def _source_texts(*roots: str, suffixes=(".py", ".ts", ".tsx", ".md", ".json", ".yaml")) -> dict:
    out = {}
    for root in roots:
        base = REPO / root
        paths = [base] if base.is_file() else [p for p in base.rglob("*") if p.is_file()]
        for p in paths:
            rel = p.relative_to(REPO).as_posix()
            if p.suffix not in suffixes or "node_modules" in rel or "/tests/" in rel or "__fixtures__" in rel \
                    or ".test." in rel or "/__tests__/" in rel:
                continue
            out[rel] = p.read_text(encoding="utf-8", errors="replace")
    return out


def test_no_permission_layer_remains():
    from core import hook_builder, human_settings
    from routers import bots as bots_router
    import desktop_main
    # no module
    for name in ("core.bots.policy", "core.bots.ladder", "core.bots.chat_change", "core.bot_change_gate"):
        with pytest.raises(ModuleNotFoundError):
            importlib.import_module(name)
    # no route
    paths = {(sorted(r.methods)[0], r.path) for r in bots_router.router.routes}
    for method_, path in (("PUT", "/api/bots/{bot_id}/policy"), ("GET", "/api/bots/brain-visibility"),
                          ("PUT", "/api/bots/brain-visibility/{brain}"), ("POST", "/api/bots/chat-change"),
                          ("POST", "/api/bots/{bot_id}/reply-classes/approve"),
                          ("POST", "/api/bots/{bot_id}/reply-classes/{class_id}/demote")):
        assert (method_, path) not in paths, path
    assert not any("policy" in p or "visibility" in p or "reply-class" in p or "chat-change" in p
                   for _m, p in paths)
    # no CLI command, no hook
    assert "bots" not in desktop_main._SUBCOMMANDS
    assert "bot_change_gate" not in Path(hook_builder.__file__).read_text(encoding="utf-8")
    # no setting, no protected record kind
    assert not {"bot_policy", "brain_visibility"} & set(human_settings.SETTINGS)
    assert not {"policy", "visibility"} & set(record_hashes.KINDS)
    assert not hasattr(store, "get_policy") and not hasattr(store, "set_brain_visibility")
    # no text that offers or describes it: code, the desktop app, skills, product docs
    texts = _source_texts("backend/core", "backend/routers", "backend/skills", "backend/context", "backend/bot_plugins",
                          "desktop/src", "AGENTS.md")
    banned = re.compile(r"bots change|bot_change_gate|chat[-_]change|reply-classes|brain-visibility"
                        r"|internal-ok|auto_classes|permission ladder|/api/bots/[^\s\"'`]*policy"
                        r"|setPolicy|brainVisibility|BrainVisibility|ReplyClass|core\.bots\.policy"
                        r"|core\.bots\.ladder|STRICTEST_ACT|drafts\.STRICTEST|proposed_policy")
    hits = {rel: sorted(set(banned.findall(t))) for rel, t in texts.items() if banned.search(t)}
    # the one mention allowed: what an older version's draft.json may hold, which is ignored
    if hits.get("backend/core/bots/drafts.py") == ["proposed_policy"]:
        del hits["backend/core/bots/drafts.py"]
    assert hits == {}


# ── (d) old stored data loads harmlessly and stays as it is ─────────────────

OLD_POLICY = {"policy": {"read": {"brains": ["Alpha"], "personal": []},
                         "act": {"draft_reply": "person", "send_reply": "person"},
                         "escalate": ["only-person-can-decide"],
                         "auto_classes": [{"source": "s1", "counterpart": "u-priya", "kind": "dm",
                                           "public": False, "external": False, "audience": "au-1"}],
                         "auto_evidence": 5},
              "at": "2026-11-29T10:00:00+00:00"}


def test_old_stored_policy_loads_harmlessly(tmp_path, monkeypatch):
    text = bf.actions_block([{"action": "draft_reply", "thread": "t1", "args": {}}])
    ws, adapter, _ = _setup(tmp_path, monkeypatch, threads=[bf.thread("t1")], research_text=text)
    folder = store.bot_store_dir(BOT)
    policy_file = folder / "policy.json"
    policy_file.write_text(json.dumps(OLD_POLICY), encoding="utf-8")
    visibility_file = store.bots_root() / "brain_visibility.json"
    visibility_file.write_text(json.dumps({"Alpha": "internal-ok"}), encoding="utf-8")
    before = {p: p.read_bytes() for p in (policy_file, visibility_file)}
    # hash rows an older version wrote, which no longer match the files
    conn = record_hashes._connect()
    try:
        with conn:
            record_hashes._insert(conn, BOT, "policy", "0" * 64)
            record_hashes._insert(conn, "*", "visibility", "1" * 64)
    finally:
        conn.close()
    # an older version's ledger: an open reply-class proposal, a class change, an automatic send
    ledger.append_record(BOT, "escalation", escalation="esc-class", asks="policy-change-request",
                         summary="send Priya's replies yourself",
                         auto_class={"id": "rc-1", "source": "s1", "counterpart": "u-priya"})
    ledger.append_record(BOT, "escalation", escalation="esc-policy", asks="policy-change-request",
                         summary="change the Bot's policy", proposal=None)
    pid = store.add_proposal(BOT, "# SOP v2\n")
    ledger.append_record(BOT, "escalation", escalation="esc-sop", asks="policy-change-request",
                         summary="a new SOP", proposal=pid)
    ledger.append_record(BOT, "class_change", **{"class": "rc-1", "change": "approved", "by": "person"})

    assert record_hashes.changed(BOT) == []
    status = runner.bot_status(ws, BOT)
    assert status.state not in (runner.NOT_STARTED, runner.CHANGED, runner.PAUSED), status
    # neither the reply class nor the policy change can be acted on any more: only the SOP
    assert [e["escalation"] for e in ledger.summary(BOT)["open_escalations"]] == ["esc-sop"]
    assert _wake(ws) == "done", _last_wake()
    assert _last_wake()["actions"][0]["verdict"] == actions.ALLOW and adapter.drafts
    assert {p: p.read_bytes() for p in before} == before


# ── the Inbox Bot's seed, and enabling a draft, need no policy ──────────────

def test_seed_keeps_a_removed_inbox_bot_removed(tmp_path, monkeypatch):
    from core.bots import templates
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    # an older version's Inbox Bot, its folder since removed by the person: only its policy is left
    folder = store.bot_store_dir(inbox_template.INBOX_BOT)
    folder.mkdir(parents=True)
    (folder / "policy.json").write_text(json.dumps(OLD_POLICY), encoding="utf-8")
    assert inbox_template.seed_inbox_bot(ws, calendar=False) is None
    assert not (ws / "Bots" / inbox_template.INBOX_BOT).exists()
    (folder / "policy.json").unlink()
    folder.rmdir()
    # a new install: the seed makes it, accepted and with no policy; removed, it stays removed
    assert inbox_template.seed_inbox_bot(ws, calendar=False) == "created"
    assert store.get_accepted(inbox_template.INBOX_BOT).get("sop")
    assert not (folder / "policy.json").exists()
    import shutil
    shutil.rmtree(ws / "Bots" / inbox_template.INBOX_BOT)
    assert store.has_records(inbox_template.INBOX_BOT)
    assert inbox_template.seed_inbox_bot(ws, calendar=False) is None


def test_enable_without_a_policy(tmp_path, monkeypatch):
    from core.bots import drafts
    ws = tmp_path / "ws"
    ws.mkdir()
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    bot_id = drafts.add_from_template(ws, "inbox")
    view = drafts.draft_view(ws, bot_id)
    assert not {"proposed_policy", "strictest", "brain_visibility", "loosened"} & set(view)
    assert "proposed_policy" not in (view["draft"] or {})
    assert drafts.enable(ws, bot_id, "Nobody who needs my reply is missed.", view["sop"]["sha"],
                         definition_sha=view["definition_sha"]) == {"enabled": bot_id}
    assert not (store.bot_store_dir(bot_id) / "policy.json").exists()
    assert runner.bot_status(ws, bot_id).code != "no_policy"
    assert store.get_goal(bot_id)["said"] == "Nobody who needs my reply is missed."
    assert hashlib.sha256((ws / "Bots" / bot_id / "SOP.md").read_bytes()).hexdigest() == view["sop"]["sha"]
