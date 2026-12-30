"""Which channel tells a topic, and by which way in (docs/design/2026-12-31-social-bot.md, "The day").

One session sees the core, the handbooks of the channels and what each said before. Code checks what
it hands back: a template the channel has, blocks the core has, one of them the person's own, and no two
posts of a topic that lead with the same block while the core has others of the person's. A plan with a
fault goes back once with what is wrong. What stays wrong for one channel is no harm to the others, and two
posts that lead alike are still looked at side by side when they are written (``alike``).

Public: ``Turn``, ``Planned``, ``plan``, ``opening``.
"""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from bot_plugins.publishing import steps
from bot_plugins.publishing.steps import End, one_line
from bot_plugins.social import evidence

logger = logging.getLogger(__name__)

BEFORE = 10             # a channel's last posts a new one is held against
OPENING_CHARS = 160


@dataclass
class Turn:
    """One channel in a run."""
    id: str
    channel: Any                        # channels.Channel
    store: Any
    settings: dict                      # shared and its own together
    kind: str                           # pages | posts
    notes: "list[dict]"                 # the newest first
    asked: bool = False                 # the person asked for it although it was left out
    replaces: Optional[dict] = None     # the post that is ready now and gives way to the new one
    stood: Optional[dict] = None        # its stand at the topic when the run took it
    handbook: dict = field(default_factory=dict)

    def before(self) -> "list[dict]":
        """Its last posts that readers saw or may see, without the one that gives way."""
        return [n for n in self.notes if n["state"] in ("ready", "uploading", "published") and n is not self.replaces][:BEFORE]


@dataclass
class Planned:
    """What the plan says of one channel: ``why`` when it is left out."""
    template: str = ""
    angle: str = ""
    blocks: "list[dict]" = field(default_factory=list)
    why: str = ""


def opening(note: dict) -> str:
    """How a post begins, as its reader meets it."""
    if note["kind"] == "posts":
        return one_line((note.get("posts") or [""])[0])[:OPENING_CHARS]
    return f"{note['title']} / {one_line(note['body'])}"[:OPENING_CHARS]


def _said(note: dict) -> dict:
    return {"opening": opening(note), "template": note.get("template"), "angle": note.get("angle")}


def _lead(note: dict) -> Optional[str]:
    return next((b["id"] for b in note.get("blocks") or []), None)


def learned(store: Any) -> "list[str]":
    """What the person said yes to, as sentences."""
    return [f["text"] for f in store.findings() if f["state"] == "applied" and f["code"] == "next_note" and f.get("text")]


def _brief(work: Path, topic: dict, channels: "list[Turn]", elsewhere: "list[tuple[str, dict]]", *, language: str,
           comments: "list[dict]", remark: Optional[str]) -> None:
    rows = []
    for c in channels:
        folder = work / c.id
        folder.mkdir(parents=True)
        for part in ("guide", "templates"):
            (folder / f"{part}.md").write_text(c.handbook[part], encoding="utf-8")
        rows.append({
            "id": c.id, "name": c.channel.names["en"], "form": c.kind, "language": c.settings["language"],
            "reader": c.settings["reader"].splitlines(), "asked": c.asked, "guide": f"{c.id}/guide.md",
            "templates": f"{c.id}/templates.md", "template_ids": c.handbook["template_ids"], "learned": learned(c.store),
            "said_before": [_said(n) for n in c.before()], "elsewhere": [{"channel": i, **_said(n), "lead": _lead(n)} for i, n in elsewhere if i != c.id],
            **({"remark": remark, "post_before": c.replaces and _said(c.replaces)} if remark else {})})
    evidence.write_brief(work, {
        "language": language, "topic": {k: topic[k] for k in ("title", "claim")},
        "blocks": [evidence.shown(b) for b in topic["core"]["blocks"]],
        "channels": rows, **evidence.from_strangers(comments)})


def _checked(row: Any, turn: Turn, blocks: "dict[str, dict]") -> Optional[Planned]:
    """What the plan says of *turn*, or None when it cannot be followed."""
    if not isinstance(row, dict):
        return None
    if row.get("write") is False:
        return Planned(why=why) if (why := one_line(row.get("why"))) else None
    ids, angle = row.get("blocks"), one_line(row.get("angle"))
    if row.get("write") is not True or row.get("template") not in turn.handbook["template_ids"] or not angle \
            or not isinstance(ids, list) or not all(isinstance(i, str) and i in blocks for i in ids):
        return None
    chosen = [blocks[i] for i in dict.fromkeys(ids)]
    return Planned(row["template"], angle, chosen) if any(b.get("own") for b in chosen) else None


async def plan(work: Path, topic: dict, channels: "list[Turn]", elsewhere: "list[tuple[str, dict]]", *, language: str,
               workspace: Path, comments: "list[dict]", remark: Optional[str]) -> "dict[str, Optional[Planned]]":
    """What each of *channels* does with *topic*; None for one whose plan cannot be followed.
    *elsewhere*: the topic's posts on other channels, as ``(channel, note)``."""
    await steps.io(_brief, work, topic, channels, elsewhere, language=language, comments=comments, remark=remark)
    rules, blocks = await steps.io(steps.rules, "social", "plan"), {b["id"]: b for b in topic["core"]["blocks"]}
    told = {i: lead for i, n in elsewhere if (lead := _lead(n)) and i not in {c.id for c in channels}}

    async def once() -> "tuple[dict, dict[str, Optional[Planned]], list[str]]":
        answer = await steps.ask(work, rules, workspace=workspace, step="plan", answer="plan-json", title=f"social: {topic['title']}")
        rows = answer.get("channels") if isinstance(answer, dict) else None
        if not isinstance(rows, dict):
            raise End("failed", "bad_answer", step="plan")
        planned = {c.id: _checked(rows.get(c.id), c, blocks) for c in channels}
        return rows, planned, _faults(planned, told, blocks)
    rows, planned, faults = await once()
    if faults:
        logger.info("social: the plan goes back: %s", "; ".join(faults))
        await steps.io(_say_faults, work, rows, faults)
        try:
            _, again, _ = await once()
        except End as end:          # the first plan still holds where it could be followed
            if end.result == "waiting":
                raise
            logger.warning("social: the plan was not mended: %s", end.reason)
        else:
            planned = {i: again[i] or planned[i] for i in planned}
    return planned


def _faults(planned: "dict[str, Optional[Planned]]", told: "dict[str, str]", blocks: "dict[str, dict]") -> "list[str]":
    """What is wrong with a plan, in words for the session that made it. *told*: the lead of each post of the
    topic that stands on another channel."""
    faults = [f"{i}: no template of this channel, a block that is not there, none of the person's own, or no angle or why"
              for i, p in planned.items() if p is None]
    leads = dict(told)
    for i, p in planned.items():
        if p is None or p.why:
            continue
        lead = p.blocks[0]["id"]
        other = next((c for c, taken in leads.items() if taken == lead), None)
        free = [b["id"] for b in blocks.values() if b.get("own") and b["id"] not in leads.values()]
        if other and free:
            faults.append(f"{i}: leads with {lead} as {other} does, and could lead with {' or '.join(free)}")
        leads[i] = lead
    return faults


def _say_faults(work: Path, rows: dict, faults: "list[str]") -> None:
    brief = json.loads((work / "brief.json").read_text(encoding="utf-8"))
    evidence.write_brief(work, {**brief, "last_plan": rows, "problems": faults})
