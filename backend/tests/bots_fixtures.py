"""Shared fakes for the Bots tests: a workspace with Brains and one Bot, an input adapter,
a fake recall and a fake research session. The app data dir is the per-test sandbox the
suite's conftest sets (SWARM_DATA_DIR)."""
from __future__ import annotations

import textwrap
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from core.bots.inputs import BotMessage, BotThread, Participant, PersonalFact

BOT = "inbox-bot"

POLICY = {
    "read": {"brains": "all", "personal": ["counterpart-history"]},
    "act": {"draft_reply": "auto", "create_todo": "auto", "close_aware_item": "auto",
            "notify_self": "auto", "send_reply": "person", "track_item": "auto",
            "close_item": "auto"},
    "escalate": ["only-person-can-decide", "policy-change-request"],
}


def make_workspace(tmp_path: Path, monkeypatch, *, runtime: str = "local",
                   measures: tuple[str, ...] = (), brains: tuple[str, ...] = ("Alpha", "Beta"),
                   runtime_more: str = "") -> Path:
    """A workspace with Brains (Projects/<b>/2-understanding/PRODUCT.md) and Bots/<BOT>.
    *runtime_more*: more ``runtime`` keys, as YAML lines (each indented two spaces)."""
    ws = tmp_path / "ws"
    for b in brains:
        d = ws / "Projects" / b / "2-understanding"
        d.mkdir(parents=True)
        (d / "PRODUCT.md").write_text(f"# {b}\n\nThe {b} product.\n", encoding="utf-8")
    bot = ws / "Bots" / BOT
    (bot / "scripts").mkdir(parents=True)
    for m in measures:
        (bot / "scripts" / f"{m}.py").write_text("print(0.5)\n", encoding="utf-8")
    measure_line = f"measures: [{', '.join(measures)}]\n" if measures else ""
    (bot / "bot.yaml").write_text(textwrap.dedent(f"""\
        name: Inbox Bot
        keeps: nobody who needs a reply is missed
        inputs: [inbox]
        triggers:
          - input: inbox
          - timer: "08:00"
        runtime:
          home: {runtime}
        """) + runtime_more + "report: weekly\n" + measure_line, encoding="utf-8")
    (bot / "SOP.md").write_text("# SOP\n\nRead each thread, prepare what is needed.\n",
                                encoding="utf-8")
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    return ws


def ready_bot(ws: Path, policy: Optional[dict] = None) -> None:
    """Policy, goal and acceptance set, as the person would on the Bot page."""
    from core.bots import store
    store.set_policy(BOT, policy or POLICY)
    store.set_goal(BOT, "Nobody who needs my reply is missed.")
    store.accept(ws, BOT)


def thread(tid: str = "t1", *, external: bool = False, public: bool = False,
           text: str = "Can you review the Alpha launch plan by Friday?") -> BotThread:
    at = datetime(2026, 11, 27, 9, 0, tzinfo=timezone.utc)
    return BotThread(
        id=tid, input="inbox", title=f"Thread {tid}",
        messages=(BotMessage(author_id="u-priya", author_name="Priya", text=text, at=at),),
        participants=(Participant(id="u-me", name="Me", is_owner=True),
                      Participant(id="u-priya", name="Priya", external=external)),
        public=public)


@dataclass
class FakeAdapter:
    threads: list[BotThread] = field(default_factory=list)
    cursor: Any = "c1"
    pending_calls: int = 0
    drafts: list[tuple[str, list]] = field(default_factory=list)
    closed: list[str] = field(default_factory=list)
    personal: list[PersonalFact] = field(default_factory=list)

    async def pending(self, bot_id, cursor):
        self.pending_calls += 1
        return list(self.threads), self.cursor

    async def connect(self):
        return None

    async def outstanding(self, bot_id, cursor):
        """Its threads are outstanding until a wake saved the cursor ``pending`` gives."""
        return 0 if cursor == self.cursor else len(self.threads)

    async def personal_facts(self, thread, kinds):
        return [p for p in self.personal if p.kind in kinds]

    async def draft_reply(self, thread, notes):
        self.drafts.append((thread.id, list(notes)))
        return "draft prepared"

    async def close_item(self, thread):
        self.closed.append(thread.id)
        return "closed"


def install_adapter(monkeypatch, adapter: FakeAdapter) -> FakeAdapter:
    from core.bots import inputs
    monkeypatch.setitem(inputs._ADAPTERS, "inbox", adapter)
    return adapter


@dataclass
class FakeUnit:
    id: str
    path: str
    line: int
    text: str


class FakeHits:
    def __init__(self, units):
        self.units = units
        self.note = ""


def install_recall(monkeypatch, by_brain: dict[str, list[FakeUnit]]) -> list[tuple[str, str]]:
    """``cognition.find_store`` answering from *by_brain*; returns the calls made."""
    from core import cognition
    calls: list[tuple[str, str]] = []

    def find_store(store, query, *, project=None, **_kw):
        assert store == "ddd"
        calls.append((project, query))
        return FakeHits(list(by_brain.get(project, [])))
    monkeypatch.setattr(cognition, "find_store", find_store)
    return calls


def install_reader(monkeypatch, answer: dict) -> list[str]:
    """The reader's model call answering *answer* for every thread; returns the prompts."""
    from core.bots import reader
    prompts: list[str] = []

    def ask(prompt, schema):
        prompts.append(prompt)
        return dict(answer)
    monkeypatch.setattr(reader, "_ask", ask)
    return prompts


@dataclass
class ResearchCall:
    message: str
    kwargs: dict


def install_research(monkeypatch, text, *, reads: Optional[list[dict]] = None,
                     stopped: Optional[str] = None) -> list[ResearchCall]:
    """``run_unattended`` answering *text* (or ``text(message)`` when it is callable);
    returns the calls (message and options)."""
    from core import unattended
    calls: list[ResearchCall] = []

    async def run(message, **kwargs):
        calls.append(ResearchCall(message, kwargs))
        answer = text(message) if callable(text) else text
        return unattended.UnattendedRun(text=answer, session_id=f"sess-{len(calls)}",
                                        stopped=stopped, reads=list(reads or []))
    monkeypatch.setattr(unattended, "run_unattended", run)
    return calls


def actions_block(actions: list[dict], notes: Optional[list[dict]] = None) -> str:
    import json
    return "I looked.\nACTIONS\n" + json.dumps({"actions": actions, "notes": notes or []})


def reset_home_checks(monkeypatch) -> None:
    """No home check left from another test (core/bots/runtime keeps them in memory, and
    the Bots page keeps the checks it runs)."""
    from core.bots import runtime
    from routers import bots as bots_router
    monkeypatch.setattr(runtime, "_CHECKS", {})
    monkeypatch.setattr(bots_router, "_CHECKING", {})
