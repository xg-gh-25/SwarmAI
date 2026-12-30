"""One channel's post of a topic: written, reviewed by another session, checked, drawn
(docs/design/2026-12-31-social-bot.md, "The day").

The writer sees the blocks the plan chose and no document, and nothing of another channel's post: its
folder holds neither. What it names as its blocks is kept whole with the note, and the note is held to
those (``checks``). A note is ready once nothing stops it and its pages are in; a rejected
one is kept with why. The post that gives way is put away only then.

Public: ``write``, ``COUNTED``.
"""
from __future__ import annotations

import functools
import json
import logging
import re
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

from bot_plugins.social import cards, checks, evidence, sources, steps
from bot_plugins.social.notes import NotFound, Refused
from bot_plugins.social.steps import End, one_line
from bot_plugins.social.plan import Planned, Turn, learned, opening

logger = logging.getLogger(__name__)

#: how a channel counts the characters of a text (``channels.length``), said to the writer
COUNTED = {"each": "every character is one", "x": "a link is 23, a Chinese, Japanese or Korean character and an emoji "
                                                  "are 2, every other character is 1"}

_draw = functools.partial(steps.on, "first_look")


def _template(templates: str, template_id: str) -> str:
    """The one template of a handbook: from its heading to the next of its kind."""
    found = re.search(rf"^##[ \t]+(?:[^`\n]*`{re.escape(template_id)}`|{re.escape(template_id)}(?![a-z0-9-])).*?(?=^##[ \t]|\Z)",
                      templates, re.M | re.S)
    return found[0].strip() if found else templates


def _limits(turn: Turn) -> dict:
    if turn.kind == "pages":
        return {**turn.store.platform.limits(), "card_types": cards.SPEC, "a_character": cards.COUNTED, "a_page_holds": cards.ROOM}
    return {"text_max": turn.channel.limits["text_max"]["value"], "counted": COUNTED[turn.channel.count]}


def _post_of(note: dict) -> dict:
    return {"posts": note["posts"]} if note["kind"] == "posts" else {"title": note["title"], "body": note["body"], "cards": note["cards"]}


def _fill(work: Path, turn: Turn, topic: dict, planned: Planned, *, language: str, comments: "list[dict]",
          remark: Optional[str]) -> None:
    work.mkdir(parents=True)
    (work / "guide.md").write_text(turn.handbook["guide"], encoding="utf-8")
    (work / "template.md").write_text(_template(turn.handbook["templates"], planned.template), encoding="utf-8")
    settings = turn.settings
    evidence.write_brief(work, {
        "channel": turn.channel.names["en"], "language": settings["language"], "answer_in": language, "claim": topic["claim"],
        "stance": (settings.get("stance") or "").splitlines(), "voice": settings["voice"].splitlines(),
        "reader": settings["reader"].splitlines(), "banned": settings["banned"],
        **({"remark": remark, "post_before": turn.replaces and _post_of(turn.replaces)} if remark else {}),
        "plan": {"template": planned.template, "angle": planned.angle}, "guide": "guide.md", "template": "template.md",
        "blocks": [evidence.shown(b) for b in planned.blocks],
        "openings": [opening(n) for n in turn.before()], "learned": learned(turn.store),
        "red_lines": [r["text"]["en"] for r in turn.channel.red_lines],
        "links": (settings.get("links") or []) if turn.channel.links == "own" else [],
        "limits": _limits(turn), **evidence.from_strangers(comments)})


def _form(answer: Any, kind: str, step: str) -> dict:
    """What a session wrote, as fields of a note; ``blocks`` still the ids it names."""
    if kind == "pages":
        made = steps.form(answer, step)
        try:        # as they are drawn and stored: only the fields of their type
            made["cards"] = [cards.clean(c, n) for n, c in enumerate(made["cards"], 1)]
        except cards.CardProblem:
            pass    # the checks name the card
        return {**made, "posts": []}
    a = answer if isinstance(answer, dict) else {}
    texts, named = a.get("posts"), a.get("blocks")
    if not (isinstance(texts, list) and texts and isinstance(named, list) and isinstance(a.get("title"), str)
            and all(isinstance(v, str) for v in (*texts, *named))):
        raise End("failed", "bad_answer", step=step)
    return {"title": one_line(a["title"]), "body": "", "tags": [], "cards": [], "posts": [cards.plain(t).strip() for t in texts],
            "blocks": list(dict.fromkeys(named)), "form": {"cover": None, "title": None}}


def _sources(store: Any, topic: dict, blocks: "list[dict]") -> "list[dict]":
    """Where the blocks come from, as a note lists its sources. What is no document keeps its words: a feed moves
    on, and an answer or a block the person typed can be changed."""
    asked = {f"{evidence.ANSWER}{q['id']}": q["text"] for q in topic["questions"]}
    out: "dict[str, dict]" = {}
    for b in blocks:
        ref = b["from"]
        title = "" if ref == "person" else asked.get(ref) or sources.title(store, ref)
        row = out.setdefault(ref, {"ref": ref, "title": title or ref.partition(":")[2]})
        if ref == "person" or ref in asked or ref.startswith(sources.SIGNAL):
            row["text"] = "\n".join(filter(None, (row.get("text"), b["text"])))
    return [row for row in out.values() if store.ref_ok(row["ref"])]


async def write(work: Path, turn: Turn, topic: dict, planned: Planned, *, language: str, comments: "list[dict]",
                remark: Optional[str], at: Callable[[str], Awaitable[None]]) -> "tuple[str, Optional[dict], str]":
    """The post of *turn*: ``(result, reason, note id)``. *at* is told each step. Raises ``End``."""
    store = turn.store
    await at("writing")
    if turn.kind == "pages":        # before a model is asked: without it no page can be made
        await steps.runtime(store)
    await steps.io(_fill, work, turn, topic, planned, language=language, comments=comments, remark=remark)

    async def session(role: str, step: str, answer: str) -> Any:
        rules = [await steps.io(steps.rules, name) for name in (role, f"{turn.kind}_form", f"{role}_answer")]
        return await steps.ask(work, "\n\n".join(rules), workspace=store.workspace, step=step, answer=answer,
                               title=f"{turn.id}: {topic['title']}")

    draft = await session("writer", "writing", "post-json")
    if isinstance(draft, dict) and isinstance(draft.get("none"), str):
        raise End("skipped", "sources_dont_carry", why=one_line(draft["none"]))
    _form(draft, turn.kind, "writing")
    await steps.io((work / "draft.json").write_text, json.dumps(draft, ensure_ascii=False, indent=1), encoding="utf-8")

    await at("review")
    note, reason = await _reviewed(session, turn, topic, planned, remark)
    if reason is not None and reason["code"] == "check_failed":
        # good enough, and refused for what a program counts: once, that is mended rather than thrown away
        await steps.io(_hand_back, work, note)
        try:
            first, (note, reason) = note, await _reviewed(session, turn, topic, planned, remark)
            note["review"]["changes"] = [*first["review"]["changes"], *note["review"]["changes"]]
        except End as end:
            if end.result == "waiting":
                raise
            logger.warning("social: %s could not be mended: %s", turn.id, end.reason)
    if turn.kind == "pages" and reason is None:
        await at("pages")
        reason = await _pages(work, turn, note)
    ready = reason is None and turn.kind != "pages"
    stored = await steps.io(store.new_note, {**note, "state": "ready" if ready else "rejected"})
    if reason is not None:
        return "rejected", reason, stored["id"]
    if turn.kind == "pages":        # ready only once its pages are in
        try:
            await steps.io(store.swap_pages, stored["id"], work / "pages", cards=note["cards"])
            await steps.io(store.update_note, stored["id"], expect_state="rejected", state="ready", problems=[])
        except Exception:  # noqa: BLE001: the text is worth keeping, and its pages can be drawn again
            logger.exception("social: the pages of note %s could not be stored", stored["id"])
            return "rejected", {"code": "check_failed", "params": {"problems": note["problems"]}}, stored["id"]
    if turn.replaces and not await steps.io(_gave_way, store, turn.replaces):
        # the person sent or changed the one that is there: theirs stands, and this one is among what was put away
        await steps.io(store.update_note, stored["id"], state="dropped")
        return "skipped", {"code": "yours_stands", "params": {}}, stored["id"]
    return "ready", None, stored["id"]


async def _reviewed(session: Any, turn: Turn, topic: dict, planned: Planned, remark: Optional[str]) -> "tuple[dict, Optional[dict]]":
    """The draft as a reviewer hands it back, as a note, and why it cannot stand."""
    review, store = await session("reviewer", "review", "review-json"), turn.store
    score, changes, why = steps.verdict(review)
    made, given = _form(review.get("note"), turn.kind, "review"), {b["id"]: b for b in planned.blocks}
    unknown, blocks = [i for i in made["blocks"] if i not in given], [given[i] for i in made["blocks"] if i in given]
    note = {**made, "state": "rejected", "kind": turn.kind, "line": topic["line"], "topic_id": topic["id"], "film_s": None,
            "pages": 0, "score": score, "review": {"changes": changes, "reason": why}, "core_version": topic["core"]["version"],
            "blocks": blocks, "sources": await steps.folders("review", _sources, store, topic, blocks),
            "template": planned.template, "angle": planned.angle, "remark": remark, "alike": None, "sent": []}
    # the post that gives way is no other post: it is checked in its place
    note["problems"] = await steps.folders("review", checks.problems, store, {**note, "id": turn.replaces and turn.replaces["id"]}, by_person=False)
    note["problems"] += [{"code": "bad_source", "params": {"ref": i}} for i in unknown]
    reason = None
    if score < turn.settings["min_score"]:
        reason = {"code": "score_low", "params": {"score": score, "min": turn.settings["min_score"], "why": why}}
    elif note["problems"]:
        reason = {"code": "check_failed", "params": {"problems": note["problems"]}}
    return note, reason


def _hand_back(work: Path, note: dict) -> None:
    """*note* as the draft of a second review, with what a program refused in it."""
    draft = {k: note[k] for k in ("title", "body", "tags", "cards", "posts") if note[k]}
    (work / "draft.json").write_text(json.dumps({**draft, "blocks": [b["id"] for b in note["blocks"]]}, ensure_ascii=False, indent=1),
                                     encoding="utf-8")
    brief = json.loads((work / "brief.json").read_text(encoding="utf-8"))
    evidence.write_brief(work, {**brief, "problems": note["problems"]})


def _gave_way(store: Any, note: dict) -> bool:
    """Put *note* away, unless the person sent a text of it, took it out or changed it meanwhile. A platform has one post
    of a topic that waits: with two, the page would hide the one that is half out."""
    try:
        is_now = store.note(note["id"])
        if is_now["edited_at"] != note["edited_at"] or is_now["state"] not in ("ready", "dropped") or is_now["sent"]:
            return False
        if is_now["state"] == "ready":
            store.update_note(note["id"], expect_state="ready", state="dropped")
    except (NotFound, Refused):         # it went out between the two, or is gone
        return not store.note_dir(note["id"]).is_dir()
    return True


async def _pages(work: Path, turn: Turn, note: dict) -> Optional[dict]:
    """Draw the pages of *note*; why they cannot be drawn, when it is the cards' fault."""
    try:
        await _draw(cards.draw, note["cards"], work / "pages", platform=turn.store.platform,
                    language=turn.settings["language"], name=turn.settings["account"])
    except cards.DrawFailed as exc:
        raise End("failed", exc.code, **exc.params) from exc
    except cards.CardProblem as exc:
        note["problems"] = [{"code": exc.code, "params": exc.params}]
        return {"code": "check_failed", "params": {"problems": note["problems"]}}
    note["problems"] = [{"code": "no_pages", "params": {}}]     # until they are in
    return None
