"""What the tests of the publishing Bot share: a workspace, a set-up store, and small fakes of
the parts that write, draw and drive the window (core/social/{making,checks,window,read,
screenshot}.py), by the signatures of docs/design/2026-12-29-publishing-bot.md."""
from __future__ import annotations

import sys
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace

import core.social as social
from core.social import store as store_module
from core.social.store import Store, now

PLATFORM = "xiaohongshu"


def settings(folder: Path, **changes) -> dict:
    return {"lines": [{"id": "craft", "name": "Craft", "about": "how it is made"},
                      {"id": "people", "name": "People", "about": "who makes it"}],
            "sources": [{"path": str(folder), "pattern": "*.md"}], "banned": ["miracle"],
            "at": "12:00", "language": "en", **changes}


def set_up(tmp_path: Path, **changes) -> Store:
    folder = tmp_path / "material"
    folder.mkdir(exist_ok=True)
    (folder / "a.md").write_text("a source")
    store = Store(PLATFORM, tmp_path / "ws")
    store.save_settings(settings(folder, **changes))
    return store


def note(store: Store, state: str = "ready", **fields) -> dict:
    """A note brought to *state* by the moves a real one makes."""
    made = store.new_note({"line": "craft", "title": "A title of a note", "body": "b", "tags": ["one"],
                           "cards": [{"type": "big", "tag": "t", "lines": ["x"]}],
                           "form": {"cover": "big", "title": "claim"},
                           "state": "rejected" if state == "rejected" else "ready", **fields})
    if state not in ("ready", "rejected"):
        made = store.update_note(made["id"], state=state)
    return made


def published(store: Store, days: int, read: dict | None = None, **fields) -> dict:
    """A note published *days* ago, with one read now."""
    made = note(store, "published", **fields)
    made = store.update_note(made["id"], published_at=(now() - timedelta(days=days, hours=1)).isoformat())
    if read is not None:
        store.add_read(made["id"], {"how": "page", **read})
    return store.note(made["id"])


def draw(folder: Path, n: int = 2) -> Path:
    folder.mkdir(parents=True)
    for i in range(1, n + 1):
        (folder / f"{i:02d}.png").write_bytes(b"\x89PNG " + str(i).encode())
    return folder


class CardProblem(Exception):
    def __init__(self, code, params):
        super().__init__(code)
        self.code, self.params = code, params


class Parts:
    """The fakes, and what was asked of them."""

    def __init__(self) -> None:
        self.made: list[tuple] = []
        self.drawn: list[list] = []
        self.opened: list[tuple] = []
        self.checked: list[bool] = []
        self.result: dict = {"result": "ready"}
        self.problems: list[dict] = []
        self.card_problem: CardProblem | None = None
        self.gate = None            # an asyncio.Event a run waits for
        self.found: list[dict] = []
        self.found_comments: list[dict] = []

    async def make(self, store, *, by, topic_id=None):
        self.made.append((by, topic_id))
        if self.gate is not None:
            await self.gate.wait()
        if isinstance(self.result, Exception):
            raise self.result
        fields = dict(self.result)
        topic = topic_id or fields.pop("picks", None)
        if topic:
            store.update_topic(topic, state="writing")
        store.set_run(by=by, topic_id=topic, step="writing")
        ids = [note(store, fields["result"])["id"]] if fields["result"] in ("ready", "rejected") else []
        return store.set_run(ended_at=store_module.now().isoformat(), note_ids=ids, **fields)

    async def redraw(self, store, note_id, cards):
        if self.card_problem:
            raise self.card_problem
        self.drawn.append(cards)
        return store.swap_pages(note_id, draw(store.work_dir / f"draw-{len(self.drawn)}", len(cards)), cards=cards)

    def check(self, store, note, *, by_person):
        self.checked.append(by_person)
        return list(self.problems)

    def window_of(self, store):
        async def open_(for_, note_id=None):
            self.opened.append((for_, note_id))
            return {"open": True, "for": for_, "note_id": note_id}

        async def front():
            self.opened.append(("front", None))
        return SimpleNamespace(open=open_, front=front, state=lambda: {"open": False, "for": None})

    async def from_pictures(self, platform, note, pictures):
        return {"found": {"views": len(pictures)}, "comments": []}


def install(monkeypatch) -> Parts:
    parts = Parts()
    for name, fake in {
        "making": SimpleNamespace(make=parts.make, redraw=parts.redraw),
        "checks": SimpleNamespace(problems=parts.check),
        "window": SimpleNamespace(of=parts.window_of),
        "screenshot": SimpleNamespace(from_pictures=parts.from_pictures),
        "read": SimpleNamespace(
            notes_from_payloads=lambda platform, payloads: parts.found,
            comments_from_payloads=lambda platform, payloads: parts.found_comments,
            match=lambda notes, found: [(n["id"], f) for f in found for n in notes if n["title"] == f["title"]]),
    }.items():
        monkeypatch.setitem(sys.modules, f"core.social.{name}", fake)
        monkeypatch.setattr(social, name, fake, raising=False)
    return parts
