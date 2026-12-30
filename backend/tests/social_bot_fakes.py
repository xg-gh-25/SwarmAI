"""What the tests of the Social Bot share (bot_plugins/social/): made-up handbooks in the shape of
docs/design/2026-12-31-social-bot.md, a set-up Bot, an installation of the publishing Bot from before it, and a
stand-in for ``making.make`` by its signature."""
from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime
from pathlib import Path
from types import MappingProxyType, SimpleNamespace

import bot_plugins.social as plugin
from bot_plugins.publishing import checks, store as engine
from bot_plugins.social import channels, move, posts, service, store as store_module
from bot_plugins.social.store import Social

REAL_CHECKS = checks.problems
RULE = {"source": "https://example.org/rules", "checked": "2026-12-30"}
LINES = [{"id": "craft", "name": "Craft", "about": "how it is made"}, {"id": "people", "name": "People", "about": ""}]
#: a channel of threads, one of pictures that has a window in code, and a made-up one of films
BOOKS = {
    "x": {"names": {"en": "X", "zh": "X"}, "language": "en", "kinds": ["posts"], "ways": ["intent", "by_hand"], "count": "x",
          "limits": {"text_max": {"value": 280, "stops": True, **RULE}}, "links": "own",
          "publish_url": "https://x.com/compose/post", "home_url": "https://x.com/home", "numbers": ["views", "likes", "comments"]},
    "xiaohongshu": {"names": {"en": "Xiaohongshu", "zh": "小红书"}, "language": "zh", "kinds": ["pages", "film"], "ways": ["by_hand"],
                    "count": "each", "limits": {"title_max": {"value": 20, "stops": True, **RULE},
                                                "body_min": {"value": 120, "stops": False, **RULE, "checked": "2026-11-02"}},
                    "links": "none", "publish_url": "https://creator.xiaohongshu.com/publish/publish",
                    "home_url": "https://creator.xiaohongshu.com/new/home", "numbers": ["views", "likes", "collects"]},
    "clips": {"names": {"en": "Clips", "zh": "短片"}, "language": "en", "kinds": ["film"], "ways": ["by_hand"], "count": "each",
              "limits": {"title_max": {"value": 40, "stops": True, **RULE}}, "links": "none",
              "publish_url": "https://clips.example/upload", "home_url": "https://clips.example", "numbers": ["views", "likes"]},
}
TEMPLATES = "# Templates\n\n## failure-first: What went wrong\n…\n\n## Which one to take\n…\n\n## `one-number` One number\n…\n"


def book(root: Path, cid: str, **changes) -> Path:
    """A handbook in *root*; its folder."""
    doc = {"ai_label": {"must": True, "say": {"en": "Made with AI", "zh": "含 AI 内容"}, **RULE},
           "red_lines": [{"text": {"en": "No contact details.", "zh": "不留联系方式。"}, **RULE}], **BOOKS.get(cid, BOOKS["clips"]), **changes}
    folder = root / cid
    folder.mkdir(parents=True, exist_ok=True)
    (folder / "handbook.json").write_text(json.dumps(doc), encoding="utf-8")
    (folder / "guide.md").write_text("Who reads here.")
    (folder / "templates.md").write_text(TEMPLATES)
    return folder


def install_channels(monkeypatch, root: Path, *ids: str) -> None:
    folders = [book(root, cid) for cid in ids or BOOKS]
    monkeypatch.setattr(channels, "HANDBOOKS", root)
    monkeypatch.setattr(channels, "CHANNELS", MappingProxyType({f.name: channels.read(f) for f in folders}))


def fresh_service(monkeypatch, *, here: bool = True) -> None:
    monkeypatch.setattr(service, "_state", service._State(here=here))
    monkeypatch.setattr(move, "_failed", set())


def material(tmp_path: Path) -> Path:
    folder = tmp_path / "material"
    folder.mkdir(exist_ok=True)
    (folder / "a.md").write_text("# Craft\nIt is 85 times faster, measured on 2026.12.01.")
    return folder


def set_up(tmp_path: Path, on: "tuple[str, ...]" = ("x", "xiaohongshu"), **changes) -> Social:
    social = Social(tmp_path / "ws")
    social.save_settings({"lines": LINES, "sources": [{"path": str(material(tmp_path)), "pattern": "*.md"}], **changes}, first=True)
    for channel in on:
        social.save_channel(channel, {})
    social.set_timer_day(None)
    return social


def ref(social: Social, name: str = "a.md") -> str:
    return f"{social.settings()['sources'][0]['id']}:{name}"


def topic(social: Social, claim: str = "a claim", **more) -> dict:
    return social.add_topics([{"line": "craft", "title": f"About {claim}", "claim": claim, "sources": [], "from": "person", **more}])[0]


def post(social: Social, channel: str, state: str = "ready", **fields) -> dict:
    """A post of the channel's form, brought to *state* by the moves a real one makes."""
    kind = channels.get(channel).kinds[0]
    form = {"posts": {"body": "", "cards": [], "posts": ["one", "two", "three"]}, "film": {"body": "b", "cards": []},
            "pages": {"body": "b", "cards": [{"type": "big", "tag": "t", "lines": ["x"]}]}}[kind]
    store = social.notes(channel)
    made = store.new_note({"kind": kind, "line": "craft", "title": "A title", "tags": [], **form,
                           "state": "rejected" if state == "rejected" else "ready", **fields})
    return made if state in ("ready", "rejected") else store.update_note(made["id"], state=state)


# ── making, played ───────────────────────────────────────────────────────────

class Making:
    """``making.make``: writes a post for each channel asked for, or ends as *ends* says."""

    def __init__(self) -> None:
        self.asked: "list[dict]" = []
        self.ends: "dict | Exception" = {"result": "made"}
        self.gate = None                # an asyncio.Event a run waits for
        self.meanwhile = None           # called when it has begun

    async def make(self, social, *, by, topic_id=None, channels=None, remark=None):
        self.asked.append({"by": by, "topic_id": topic_id, "channels": channels, "remark": remark})
        picked = channels or ["x"]
        run = social.set_run(by=by, topic_id=topic_id, step="channels", channels={c: {} for c in picked})
        if topic_id:
            for c in picked:
                social.stand(topic_id, c, "writing")
        if self.meanwhile:
            self.meanwhile(social)
        if self.gate is not None:
            await self.gate.wait()
        if isinstance(self.ends, Exception):
            raise self.ends
        if self.ends["result"] != "made":
            return social.set_run(step="done", **self.ends)
        for c in picked:
            made = post(social, c, topic_id=topic_id, title=f"Made for {c}")
            social.set_run(channels={c: {"step": "done", "result": "ready", "note_id": made["id"]}})
            if topic_id:
                social.stand(topic_id, c, "written", note_id=made["id"])
        assert social.run()["id"] == run["id"]
        return social.set_run(step="done", **self.ends)


def install_making(monkeypatch) -> Making:
    played = Making()
    fake = SimpleNamespace(make=played.make)
    monkeypatch.setitem(sys.modules, "bot_plugins.social.making", fake)
    monkeypatch.setattr(plugin, "making", fake, raising=False)
    return played


def let_pass(monkeypatch, problems=()) -> None:
    """The checks say *problems* of every text: they are another part's."""
    monkeypatch.setattr(checks, "problems", lambda store, note, *, by_person: list(problems))


class Clock:
    def __init__(self, monkeypatch) -> None:
        self.set(9)
        for module in (service, store_module, posts, engine):
            monkeypatch.setattr(module, "now", lambda: self.at)

    def set(self, hour: int, minute: int = 0, day: int = 4) -> None:
        self.at = datetime(2026, 5, day, hour, minute).astimezone()


# ── an installation from before ──────────────────────────────────────────────

OLD = "xiaohongshu"
OLD_SETTINGS = {"lines": [{"id": "line-1", "name": "Pots", "about": "What a pot grows"}, {"id": "line-2", "name": "Soil", "about": ""}],
                "voice": "Plain.\n\nWhat failed is said.", "reader": "People with a balcony", "use_signals": False,
                "banned": ["miracle", "绝对"], "min_score": 9, "at": "07:30", "enabled": True, "notify": False, "language": "zh",
                "account": "A gardener"}


def old_topics() -> "list[dict]":
    def one(n: int, state: str, **more) -> dict:
        return {"id": f"topic-{n}", "line": f"line-{n % 2 + 1}", "title": f"Title {n}", "claim": f"Claim {n}", "sources": ["s-abcd:a.md"],
                "from": "sources", "comment_ids": [], "state": state, "created_at": f"2026-05-0{n}T08:00:00+08:00", **more}
    return [one(7, "next"), one(1, "written"), one(2, "open"),
            one(3, "dropped", reason={"code": "sources_dont_carry", "params": {"why": "thin"}}),
            one(4, "open", **{"from": "comments", "comment_ids": ["comment-1"]}), one(5, "writing", was="open"),
            one(6, "dropped"), one(8, "open", **{"from": "person", "sources": []}), one(9, "written", odd="kept")]


def old_installation(tmp_path: Path, **settings) -> Social:
    """All of it in one folder, written the way the publishing Bot writes it."""
    social = Social(tmp_path / "ws")
    home, engine_store = social.root / OLD, engine.Store(OLD, tmp_path / "ws")
    engine._write(home / "settings.json", {**OLD_SETTINGS, "sources": [{"id": "s-abcd", "path": str(material(tmp_path)), "pattern": "*.md"}], **settings})
    out = engine_store.new_note({"state": "ready", "line": "line-2", "topic_id": "topic-1", "title": "Pots are enough", "body": "b" * 200,
                                 "tags": ["pots"], "cards": [{"type": "big", "tag": "t", "lines": ["x"]}],
                                 "sources": [{"ref": "s-abcd:a.md", "title": "A"}]})
    engine_store.update_note(out["id"], state="published")
    engine_store.add_read(out["id"], {"how": "page", "views": 640, "likes": 31})
    engine_store.new_note({"state": "rejected", "topic_id": "topic-9", "title": "Sent back", "cards": [{"type": "big", "tag": "t", "lines": ["y"]}],
                           "problems": [{"code": "link", "params": {}}]})
    pages = engine_store.note_dir(out["id"]) / "pages"
    pages.mkdir()
    (pages / "01.png").write_bytes(b"\x89PNG one")
    engine._write(home / "topics.json", old_topics())
    engine._write(home / "comments.json", [{"id": "comment-1", "note_id": out["id"], "text": "why?", "at": None, "kind": "question",
                                            "same_as": None, "state": "open", "draft": "Because.", "how": "page"}])
    engine._write(home / "findings.json", [
        {"id": "f1", "about": "line", "code": "better", "state": "applied", "params": {"group": "line-1", "metric": "collects"}, "evidence": [], "decided_at": None},
        {"id": "f2", "about": "cover", "code": "worse", "state": "withdrawn", "params": {"group": "big", "metric": "follows"}, "evidence": [], "decided_at": "2026-05-02T08:00:00+08:00"},
        {"id": "f3", "about": "note", "code": "next_note", "text": "Say the number first.", "state": "applied", "params": {}, "evidence": [], "decided_at": "2026-05-03T08:00:00+08:00"}])
    engine._write(home / "run.json", {"id": "run-old", "by": "timer", "step": "done", "result": "ready", "timer_day": "2026-05-04",
                                      "started_at": "2026-05-04T07:30:00+08:00", "ended_at": "2026-05-04T07:50:00+08:00"})
    (home / "work" / "cut").mkdir(parents=True)
    (home / "work" / "cut" / "brief.json").write_text("{")
    return social


def files(folder: Path) -> "dict[str, bytes]":
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def forget_backups() -> None:
    from core import store_backup
    shutil.rmtree(store_backup.stores_root(), ignore_errors=True)
