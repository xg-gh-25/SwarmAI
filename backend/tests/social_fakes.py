"""What the tests of the Social Bot share (bot_plugins/social/): one channel of it with the handbook that ships and a
folder of material, posts brought to a state, made-up handbooks in the shape of
docs/design/2026-12-31-social-bot.md, a set-up Bot, an installation of the publishing Bot from before it, and a
stand-in for ``making.make`` by its signature."""
from __future__ import annotations

import json
import shutil
import sys
from datetime import datetime, timedelta
from pathlib import Path
from types import MappingProxyType, SimpleNamespace

import bot_plugins.social as plugin
from bot_plugins.social import channels, checks, move, notes, posts, service, store as store_module
# loaded here, not by the service when it is first asked: loaded under a ``Clock`` it kept that clock for every test after
from bot_plugins.social import making as real_making
from bot_plugins.social.notes import ChannelStore
from bot_plugins.social.store import Social

PLATFORM = "xiaohongshu"
COVER = {"type": "big", "tag": "标签", "lines": ["瓶颈没有消失", "只是搬了家"], "note": "先看清它搬到了哪里。"}
PAGE = {"type": "text", "title": "等的时间更长", "paras": ["写得快了 85 倍，读的人没有变多。"]}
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


# ── one channel, with the handbook that ships ────────────────────────────────

def installed_runtime() -> str:
    """The folder of the pinned drawing runtime when this machine has it ("" when not); installs
    nothing."""
    from core.feature_map import runtime
    try:
        return str(runtime.ensure(install=False).folder)
    except runtime.RuntimeUnavailable:
        return ""


def one_channel(tmp_path: Path, **changes) -> ChannelStore:
    """The channel of pictures, set up over a folder with one text of the person's."""
    folder = tmp_path / "material"
    folder.mkdir(exist_ok=True)
    (folder / "a.md").write_text("a source")
    social = Social(tmp_path / "ws")
    social.save_settings({"lines": LINES, "sources": [{"path": str(folder), "pattern": "*.md"}], "banned": ["miracle"], **changes}, first=True)
    social.save_channel(PLATFORM, {})
    return social.notes(PLATFORM)


def write(store, name: str, text: str) -> str:
    """A file in the first folder of material; its source ref."""
    source = store.settings()["sources"][0]
    Path(source["path"], name).write_text(text, encoding="utf-8")
    return f"{source['id']}:{name}"


def note(store: ChannelStore, state: str = "ready", **fields) -> dict:
    return post(store.social, store.platform_id, state, **{"title": "A title of a note", "tags": ["one"], "form": {"cover": "big", "title": "claim"}, **fields})


def published(store: ChannelStore, days: int, read: "dict | None" = None, **fields) -> dict:
    """A note published *days* ago, with one read now."""
    made = note(store, "published", **fields)
    store.update_note(made["id"], published_at=(notes.now() - timedelta(days=days, hours=1)).isoformat())
    if read is not None:
        store.add_read(made["id"], {"how": "page", **read})
    return store.note(made["id"])


def draw(folder: Path, n: int = 2) -> Path:
    folder.mkdir(parents=True)
    for i in range(1, n + 1):
        (folder / f"{i:02d}.png").write_bytes(b"\x89PNG " + str(i).encode())
    return folder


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
    fake = SimpleNamespace(make=played.make, due=real_making.due)      # whether a day has a post is not played
    monkeypatch.setitem(sys.modules, "bot_plugins.social.making", fake)
    monkeypatch.setattr(plugin, "making", fake, raising=False)
    return played


def let_pass(monkeypatch, problems=()) -> None:
    """The checks say *problems* of every text: they are another part's."""
    monkeypatch.setattr(checks, "problems", lambda store, note, *, by_person: list(problems))


class Clock:
    def __init__(self, monkeypatch) -> None:
        self.set(9)
        for module in (service, store_module, posts, notes, real_making):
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
    """All of it in one folder, as the publishing Bot left it."""
    social = Social(tmp_path / "ws")
    home, posts_of = social.root / OLD, social.notes(OLD)
    notes._write(home / "settings.json", {**OLD_SETTINGS, "sources": [{"id": "s-abcd", "path": str(material(tmp_path)), "pattern": "*.md"}], **settings})
    new = {"posts", "core_version", "blocks", "template", "angle", "remark", "alike", "sent"}

    def old_note(**fields) -> str:
        made = {**{k: v for k, v in notes._NOTE.items() if k not in new}, "id": notes._new_id(), "made_at": notes.now().isoformat(), **fields}
        notes._write(posts_of.note_dir(made["id"]) / "note.json", made)
        return made["id"]
    out = old_note(state="published", published_at=notes.now().isoformat(), published_by="person", line="line-2", topic_id="topic-1", title="Pots are enough",
                   body="b" * 200, tags=["pots"], cards=[{"type": "big", "tag": "t", "lines": ["x"]}], sources=[{"ref": "s-abcd:a.md", "title": "A"}],
                   reads=[{"at": notes.now().isoformat(), "day": 1, "how": "page", "views": 640, "likes": 31}])
    old_note(state="rejected", topic_id="topic-9", title="Sent back", cards=[{"type": "big", "tag": "t", "lines": ["y"]}], problems=[{"code": "link", "params": {}}])
    pages = posts_of.note_dir(out) / "pages"
    pages.mkdir()
    (pages / "01.png").write_bytes(b"\x89PNG one")
    notes._write(home / "topics.json", old_topics())
    notes._write(home / "comments.json", [{"id": "comment-1", "note_id": out, "text": "why?", "at": None, "kind": "question",
                                           "same_as": None, "state": "open", "draft": "Because.", "how": "page"}])
    notes._write(home / "findings.json", [
        {"id": "f1", "about": "line", "code": "better", "state": "applied", "params": {"group": "line-1", "metric": "collects"}, "evidence": [], "decided_at": None},
        {"id": "f2", "about": "cover", "code": "worse", "state": "withdrawn", "params": {"group": "big", "metric": "follows"}, "evidence": [], "decided_at": "2026-05-02T08:00:00+08:00"},
        {"id": "f3", "about": "note", "code": "next_note", "text": "Say the number first.", "state": "applied", "params": {}, "evidence": [], "decided_at": "2026-05-03T08:00:00+08:00"}])
    notes._write(home / "run.json", {"id": "run-old", "by": "timer", "step": "done", "result": "ready", "timer_day": "2026-05-04",
                                      "started_at": "2026-05-04T07:30:00+08:00", "ended_at": "2026-05-04T07:50:00+08:00"})
    (home / "work" / "cut").mkdir(parents=True)
    (home / "work" / "cut" / "brief.json").write_text("{")
    return social


def files(folder: Path) -> "dict[str, bytes]":
    return {p.relative_to(folder).as_posix(): p.read_bytes() for p in folder.rglob("*") if p.is_file()}


def forget_backups() -> None:
    from core import store_backup
    shutil.rmtree(store_backup.stores_root(), ignore_errors=True)
