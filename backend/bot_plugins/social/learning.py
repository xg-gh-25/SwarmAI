"""What the posts' numbers and comments teach (docs/design/2026-12-31-social-bot.md, "Numbers and learning").
Groups of posts are not compared: with the few posts of the first months a rule finds differences where there are
none.

- ``refresh`` lists what several readers asked: open questions the comment reader put together,
  ``suggested`` and never applied, since their words are a stranger's.
- ``judge`` has one note judged once, at its first read at day ``MATURE_DAY`` or later: one
  structured call without tools over numbers and cover texts, no comment among them.

A question goes by itself once it is not open any more. What the person decided stays as they decided.

Public: ``refresh``, ``judge``, ``mature``, ``by_day``, ``MATURE_DAY``.
"""
from __future__ import annotations

import functools
import json
import logging
import secrets
from typing import Any, Optional

from bot_plugins.social.notes import NotFound, now

logger = logging.getLogger(__name__)

#: our assumption, not measured: from which day after publishing a note's numbers say something
MATURE_DAY = 3
CHANGE_CHARS = 200
FEATURE = "social.judge"


def by_day(reads: list[dict]) -> list[dict]:
    """One read a day, in their order. The platform's page gives only some of the numbers and a
    screenshot the others: of one day the newer number holds, and one it did not say stays."""
    days: dict[Any, dict] = {}
    for r in reads:
        earlier = days.get(r.get("day"), {})
        days[r.get("day")] = {**r, **{k: v for k, v in earlier.items() if r.get(k) is None}}
    return list(days.values())


def mature(note: dict) -> Optional[dict]:
    """The note's latest read at day ``MATURE_DAY`` or later."""
    reads = by_day(note["reads"]) if note["state"] == "published" else []
    return next((r for r in reversed(reads) if (r.get("day") or 0) >= MATURE_DAY), None)


def _groups(note: dict) -> dict[str, Any]:
    return {"line": note["line"], "kind": note["kind"], "cover": note["form"].get("cover"),
            "title": note["form"].get("title")}


def _asked(comments: list[dict]) -> list[dict]:
    """Questions of which two or more are open and were put together."""
    open_ = [c for c in comments if c["state"] == "open" and c.get("kind") == "question"]
    together: dict[str, list[dict]] = {}
    for c in open_:
        together.setdefault(c.get("same_as") or c["id"], []).append(c)
    return [{"about": "asked", "code": "asked", "state": "suggested", "comment_ids": [c["id"] for c in group],
             "params": {"question": group[0]["text"], "n": len(group)}, "root": root,
             "evidence": [{"note_id": i, "value": None} for i in dict.fromkeys(c["note_id"] for c in group)]}
            for root, group in together.items() if len(group) >= 2]


def _new(finding: dict) -> dict:
    return {"id": secrets.token_hex(6), "comment_ids": [], "text": "", "made_at": now().isoformat(),
            "decided_at": None, **finding}


def refresh(store) -> None:
    """Bring what readers asked up to the comments there are now. What the person decided about a question is
    never overwritten."""
    def merge(rows: list[dict]) -> None:
        # read under the same lock: an older look would bring back what was settled meanwhile
        old = {r.get("root"): r for r in rows if r["about"] == "asked"}
        kept = [r for r in rows if r["about"] != "asked" or r.get("decided_at")]
        for f in _asked(store.comments()):
            was = old.get(f["root"])
            if not (was and was.get("decided_at")):
                kept.append({**was, **f} if was else _new(f))
        rows[:] = kept
    store.change("findings", merge)


# ── one note's judgment ──────────────────────────────────────────────────────

_SYSTEM = (
    "You judge how one published post did, for the person who published it. You get its numbers, "
    "those of the other posts and what its cover said. A number that is null is not known: never "
    "treat it as 0. Say only what these numbers carry; with few posts say so. Name at most one "
    "change for the next post, to its line, angle, cover, form of title or format. Never propose "
    "to lower the quality of the text, to sharpen a claim beyond its source, or to ask for likes "
    "or follows. Without a clear reason leave the change empty.")
_SCHEMA = {
    "type": "object", "required": ["judgment", "change"],
    "properties": {
        "judgment": {"type": "string", "description": "How it did against the others, one or two sentences."},
        "change": {"type": "string", "description": f"The one change for the next post, at most {CHANGE_CHARS} "
                                                    "characters, or an empty string."}}}


def _cover_text(note: dict) -> Any:
    return {k: v for k, v in note["cards"][0].items() if k != "type"} if note["cards"] else note["title"]


def _prompt(store, note: dict) -> str:
    def row(n: dict, read: dict) -> dict:
        return {"title": n["title"], **_groups(n), "day": read["day"],
                **{k: read.get(k) for k in ("shown", "cover_rate", "views", "likes", "collects",
                                            "comments", "shares", "follows")}}
    others = [row(n, r) for n in store.notes() if n["id"] != note["id"] and (r := mature(n))]
    lines = [{"id": x["id"], "name": x["name"]} for x in store.settings().get("lines") or []]
    return "\n\n".join([
        f"Answer in this language: {store.settings().get('own_language') or store.settings().get('language')}.",
        "The lines: " + json.dumps(lines, ensure_ascii=False),
        "The post: " + json.dumps({**row(note, mature(note)), "cover_says": _cover_text(note)}, ensure_ascii=False),
        "The others, the newest first: " + json.dumps(others[:30], ensure_ascii=False)])


def _ask(prompt: str) -> dict:
    from jobs import bedrock
    return bedrock.structured(prompt, schema=_SCHEMA, model_id=bedrock.get_model_id(), max_tokens=1000,
                              system=_SYSTEM, name="record_judgment", description="Record the judgment.",
                              feature=FEATURE)


async def judge(store, note_id: str) -> None:
    """Judge the note once (module docstring). Nothing happens before its numbers are old
    enough, or while the model cannot be reached: the next read asks again."""
    from core import executors
    from core.bots import model_gate

    def ready() -> Optional[str]:
        try:
            note = store.note(note_id)
        except NotFound:
            return None
        return _prompt(store, note) if note["judgment"] is None and mature(note) else None

    prompt = None if model_gate.blocked() else await executors.run_in("io", ready)
    if prompt is None:
        return
    try:
        answer = await executors.run_in("llm", functools.partial(_ask, prompt))
    except Exception as exc:  # noqa: BLE001: whatever the call failed with, the next read asks again
        model_gate.note(model_gate.kind_of(exc))
        logger.warning("social: a note could not be judged (%s)", type(exc).__name__)
        return
    words, change = (" ".join(str(answer.get(k) or "").split()) for k in ("judgment", "change"))

    def keep() -> None:
        if store.note(note_id)["judgment"] is not None:
            return
        store.update_note(note_id, judgment=words[:600])
        if change:
            store.change("findings", lambda rows: rows.append(_new({
                "about": "note", "code": "next_note", "params": {}, "text": change[:CHANGE_CHARS],
                "state": "suggested", "evidence": [{"note_id": note_id, "value": None}]})))
    await executors.run_in("io", keep)
