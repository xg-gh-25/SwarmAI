"""What the notes' numbers teach (docs/design/2026-12-29-publishing-bot.md, "What is learned").

- ``refresh`` compares, in code only. The rate of a note is taken from its latest read at day
  ``MATURE_DAY`` or later that knows its numbers; a group's rate is the mean of its notes' rates, so one widely shown
  note weighs as much as any other. A difference holds when both sides have ``MIN_NOTES`` such
  notes, one rate is at least ``FACTOR`` times the other, and that stays so without any single
  note. What holds is ``applied``; a group with too few notes is ``waiting``.
- ``refresh`` also lists what several readers asked: open questions the comment reader put
  together, ``suggested`` and never applied, since their words are a stranger's.
- ``judge`` has one note judged once, at its first read at day ``MATURE_DAY`` or later: one
  structured call without tools over numbers and cover texts, no comment among them.

A finding goes by itself once it no longer holds. One the person withdrew or declined stays in
the file, so it does not come back for the same group and rate.

Public: ``refresh``, ``judge``, ``mature``, ``by_day``, ``rate``, ``MIN_NOTES``, ``FACTOR``, ``MATURE_DAY``.
"""
from __future__ import annotations

import functools
import json
import logging
import secrets
from statistics import fmean
from typing import Any, Optional

from bot_plugins.publishing.store import NotFound, now

logger = logging.getLogger(__name__)

#: our assumptions, not measured: how many notes a side needs, how large a difference counts,
#: and from which day after publishing a note's numbers say something
MIN_NOTES = 4
FACTOR = 1.3
MATURE_DAY = 3

#: rate -> (its number, per how many views); the cover's click rate comes as a rate
RATES = {"collects": ("collects", 100), "follows": ("follows", 1000), "cover_rate": ("cover_rate", None)}
_CLOSED = ("withdrawn", "declined")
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


def _mature(note: dict) -> list[dict]:
    return [r for r in by_day(note["reads"]) if (r.get("day") or 0) >= MATURE_DAY] if note["state"] == "published" else []


def mature(note: dict) -> Optional[dict]:
    """The note's latest read at day ``MATURE_DAY`` or later."""
    return next(reversed(_mature(note)), None)


def rate(read: dict, metric: str) -> Optional[float]:
    """One rate of a read; None when a number it needs is not known."""
    field, per = RATES[metric]
    value, views = read.get(field), read.get("views")
    if value is None or (per and not views):
        return None
    return value * per / views if per else float(value)


def _newest_rate(note: dict, metric: str) -> Optional[float]:
    """The rate of the latest mature read that can say it: a later one may not know its number."""
    return next((v for r in reversed(_mature(note)) if (v := rate(r, metric)) is not None), None)


def _groups(note: dict) -> dict[str, Any]:
    return {"line": note["line"], "kind": note["kind"], "cover": note["form"].get("cover"),
            "title": note["form"].get("title")}


def _side(mine: list[float], rest: list[float]) -> int:
    """1 when *mine* is better, -1 when it is worse, 0 when the difference does not count."""
    a, b = fmean(mine), fmean(rest)
    slack = 1e-9 * max(a, b)        # 0.13 is 1.3 times 0.1, whatever the binary fractions say
    if a > b and a + slack >= FACTOR * b:
        return 1
    return -1 if b > a and b + slack >= FACTOR * a else 0


def _holds(mine: list[float], rest: list[float]) -> int:
    """``_side``, when both sides are large enough and it is the same without any one note."""
    if min(len(mine), len(rest)) < MIN_NOTES:
        return 0
    side = _side(mine, rest)
    without = [(mine[:i] + mine[i + 1:], rest) for i in range(len(mine))]
    without += [(mine, rest[:i] + rest[i + 1:]) for i in range(len(rest))]
    return side if side and all(_side(a, b) == side for a, b in without) else 0


def _compare(notes: list[dict]) -> list[dict]:
    read = [n for n in notes if mature(n)]
    out = []
    for about in ("line", "kind", "cover", "title"):
        groups = {g for n in read if (g := _groups(n)[about])}
        for group in sorted(groups):
            of = [_groups(n)[about] == group for n in read]
            if sum(of) < MIN_NOTES:
                out.append({"about": about, "code": "not_enough", "state": "waiting", "evidence": [],
                            "params": {"group": group, "have": sum(of), "need": MIN_NOTES}})
                continue
            for metric in RATES:
                known = [(n["id"], v, mine) for n, mine in zip(read, of)
                         if (v := _newest_rate(n, metric)) is not None]
                mine, rest = [v for _, v, m in known if m], [v for _, v, m in known if not m]
                side = _holds(mine, rest)
                if side:
                    out.append({"about": about, "code": "better" if side > 0 else "worse", "state": "applied",
                                "params": {"group": group, "metric": metric, "rate": fmean(mine),
                                           "rest": fmean(rest), "n": len(mine), "n_rest": len(rest)},
                                "evidence": [{"note_id": i, "value": v} for i, v, m in known if m]})
    return out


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


def _key(finding: dict) -> tuple:
    """What a finding is about, whichever way it points."""
    params = finding.get("params") or {}
    if finding["about"] == "asked":
        return "asked", finding.get("root")
    return finding["about"], params.get("group"), params.get("metric")


def _new(finding: dict) -> dict:
    return {"id": secrets.token_hex(6), "comment_ids": [], "text": "", "made_at": now().isoformat(),
            "decided_at": None, **finding}


def refresh(store, *, compare: bool = True) -> None:
    """Bring the comparisons and the questions up to the notes and comments there are now. Without
    *compare* no groups are compared, and of the comparisons there were, those the person decided
    about stay as they decided. What they decided about anything is never overwritten."""
    def merge(rows: list[dict]) -> None:
        # read under the same lock: an older look would bring back what was settled meanwhile
        found = (_compare(store.notes()) if compare else []) + _asked(store.comments())
        closed = {_key(r) for r in rows if r["state"] in _CLOSED}
        old = {_key(r): r for r in rows if r["about"] != "note" and r["state"] not in _CLOSED}
        kept = [r for r in rows if r["about"] == "note" or r["state"] in _CLOSED
                or not compare and r.get("decided_at")]
        for f in found:
            if _key(f) in closed or not compare and old.get(_key(f), {}).get("decided_at"):
                continue
            was = old.get(_key(f))
            kept.append({**was, **f} if was and was["code"] == f["code"] else _new(f))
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
