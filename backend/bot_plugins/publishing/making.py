"""How a note is made (design docs/design/2026-12-29-publishing-bot.md, "How a note is made").

``make`` is one run: the material is copied into ``work/<run>/``, one sealed session that can
only read that folder writes, another one that did not write it reviews, code checks, and the
pages are drawn. It ends as

- ``ready``: a note with its pages;
- ``rejected``: a note below the person's bar or with a problem a check found, kept with why;
- ``nothing``: no note, for a reason that is no fault;
- ``waiting``: the model cannot be reached, which is no failure: the same run is made later;
- ``failed``: something broke, and no note is kept (what is not foreseen here is raised).

What a session hands back is one fenced JSON block. Its texts are data here: they are checked,
escaped and stored, never used as a path or a command, and a source it names counts only when it
was given to it. The person's bar is applied here, by code, and no session is told it.

``bot_plugins.publishing.service`` starts a run, one at a time, ends one that raised, settles its topic
afterwards and tells the person.

Public: ``make``, ``redraw``.
"""
from __future__ import annotations

import functools
import json
import logging
import secrets
import shutil
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Optional

from bot_plugins.publishing import cards, checks, sources, steps
from bot_plugins.publishing.steps import End, one_line
from bot_plugins.publishing.store import Refused

logger = logging.getLogger(__name__)

KEEP_OPEN = 5                   # fewer open topics than this: a session proposes more
MAX_PROPOSED = 8

_io = steps.io
_draw = functools.partial(steps.on, "first_look")


# ── one run ──────────────────────────────────────────────────────────────────

async def make(store: Any, *, by: str, topic_id: Optional[str] = None) -> dict:
    """Make one note; the ended run. ``bot_plugins.publishing.service`` starts one at a time and ends the run
    of whatever this raises."""
    run = await _io(store.set_run, by=by, topic_id=topic_id, step="material")
    work = store.work_dir / run["id"]
    note_ids: "list[str]" = []
    try:
        await _io(work.mkdir, parents=True)
        try:
            result, reason = await _run(store, work, topic_id=topic_id, note_ids=note_ids)
        except End as end:
            result, reason = end.result, end.reason
            if result == "failed":
                logger.warning("social: making note %s failed: %s", run["id"], reason, exc_info=end.__cause__)
        return await _io(store.set_run, step="done", result=result, reason=reason, note_ids=note_ids)
    finally:
        await _io(shutil.rmtree, work, ignore_errors=True)


async def _run(store: Any, work: Path, *, topic_id: Optional[str],
               note_ids: "list[str]") -> "tuple[str, Optional[dict]]":
    await steps.runtime(store)

    settings = await _io(store.settings)
    docs = await steps.folders("material", sources.documents, store)
    if not docs:
        raise End("nothing", "no_material")
    feed = await sources.signals(store, settings)
    topic, line = await _topic(store, work, settings, docs, feed, topic_id)
    await _io(store.set_run, topic_id=topic["id"])
    try:        # the person may have put it away while new topics were looked for
        await _io(store.update_topic, topic["id"], unless=None if topic["state"] == "dropped" else "dropped", state="writing")
    except Refused as exc:
        raise End("nothing", "no_topic") from exc
    given = await steps.folders("material", _material, store, work, lambda: sources.for_topic(store, docs, topic, line), topic, feed)

    await _io(store.set_run, step="writing")
    draft = await _session(store, work, "writing", "writer", "note-json", topic["title"])
    if isinstance(draft, dict) and isinstance(draft.get("none"), str):
        raise End("nothing", "sources_dont_carry", why=one_line(draft["none"]))
    _note(draft, "writing", given, feed)
    await _io((work / "draft.json").write_text, json.dumps(draft, ensure_ascii=False, indent=1), encoding="utf-8")

    await _io(store.set_run, step="review")
    review = await _session(store, work, "review", "reviewer", "review-json", topic["title"])
    score, changes, why = steps.verdict(review)
    try:        # as they are drawn and stored: only the fields of their type
        review["note"]["cards"] = [cards.clean(c, n) for n, c in enumerate(review["note"]["cards"], 1)]
    except (cards.CardProblem, KeyError, TypeError):
        pass    # the checks name the card, ``_note`` the rest
    note = {"state": "rejected", "kind": "pages", "line": line["id"], "topic_id": topic["id"], "film_s": None,
            **_note(review.get("note"), "review", given, feed), "pages": 0, "score": score,
            "review": {"changes": changes, "reason": why}}
    note["problems"] = await steps.folders("review", checks.problems, store, note, by_person=False)
    was_given = {row["ref"] for row in (*given, *feed)}
    note["problems"] += [p for s in note["sources"] if s["ref"] not in was_given
                         and (p := {"code": "bad_source", "params": {"ref": s["ref"]}}) not in note["problems"]]
    reason = None
    if score < settings["min_score"]:
        reason = {"code": "score_low", "params": {"score": score, "min": settings["min_score"], "why": why}}
    elif note["problems"]:
        reason = {"code": "check_failed", "params": {"problems": note["problems"]}}
    if reason is None:
        await _io(store.set_run, step="pages")
        try:
            await _draw(cards.draw, note["cards"], work / "pages", platform=store.platform,
                        language=settings["language"], name=settings["account"])
        except cards.CardProblem as exc:
            note["problems"] = [{"code": exc.code, "params": exc.params}]
            reason = {"code": "check_failed", "params": {"problems": note["problems"]}}
        except cards.DrawFailed as exc:
            raise End("failed", exc.code, **exc.params) from exc
        else:
            note["problems"] = [{"code": "no_pages", "params": {}}]     # until they are in
    made = await _io(store.new_note, note)
    note_ids.append(made["id"])
    if reason is not None:
        return "rejected", reason
    # ready only once its pages are in: what stops in between leaves the note, rejected with why
    try:
        await _io(store.swap_pages, made["id"], work / "pages", cards=note["cards"])
        await _io(store.update_note, made["id"], expect_state="rejected", state="ready", problems=[])
    except Exception:  # noqa: BLE001: the text is worth keeping, and its pages can be drawn again
        logger.exception("social: the pages of note %s could not be stored", made["id"])
        return "rejected", {"code": "check_failed", "params": {"problems": note["problems"]}}
    return "ready", None


# ── the topic and its material ───────────────────────────────────────────────

async def _topic(store: Any, work: Path, settings: dict, docs: list, feed: "list[dict]",
                 topic_id: Optional[str]) -> "tuple[dict, dict]":
    lines = {line["id"]: line for line in settings["lines"]}

    async def free(*states: str) -> "list[dict]":
        """The topics a note can be made of: their line is still there, their claim not used."""
        topics, notes = await _io(store.topics), await _io(store.notes)
        return [t for state in states for t in topics if t["state"] == state and t["line"] in lines
                and not checks.taken_by({"id": None, "topic_id": t["id"], "title": t["title"]}, notes, topics)]

    if topic_id is not None:        # the person's own pick: what is wrong with it is said before any session
        topics = await _io(store.topics)
        asked = next((t for t in topics if t["id"] == topic_id and t["line"] in lines), None)
        if asked is None:
            raise End("nothing", "no_topic")
        other = checks.taken_by({"id": None, "topic_id": topic_id, "title": asked["title"]}, await _io(store.notes), topics)
        if other:
            raise End("nothing", "check_failed", problems=[{"code": "claim_used", "params": {"title": other["title"]}}])

    async def pick() -> Optional[dict]:
        return asked if topic_id is not None else next(iter(await free("next", "open")), None)

    if len(await free("open")) < KEEP_OPEN:
        try:
            await _propose(store, work, settings, docs, feed)
        except Exception as exc:  # noqa: BLE001: raised again unless there is a topic to go on with
            # a pool that stays small stops nobody who has a topic; a model out of reach does
            if (isinstance(exc, End) and exc.result == "waiting") or await pick() is None:
                raise
            logger.warning("social: no new topics were proposed", exc_info=True)
    topic = await pick()
    if topic is None:
        raise End("nothing", "no_topic")
    return topic, lines[topic["line"]]


async def _propose(store: Any, work: Path, settings: dict, docs: list, feed: "list[dict]") -> None:
    topics, notes = await _io(store.topics), await _io(store.notes)
    used = Counter([s["ref"] for n in notes for s in n["sources"]] + [r for t in topics for r in t["sources"]])
    given = await steps.folders("material", _material, store, work, lambda: sources.for_proposals(docs, settings["lines"], used), None, feed)
    answer = await _session(store, work, "material", "topics", "topics-json", "topics")
    if not isinstance(answer, list):
        raise End("failed", "bad_answer", step="material")
    refs = {d["ref"] for d in given}
    rows = []
    for row in answer:      # the store leaves out what cannot be a topic, and a claim made before
        if not isinstance(row, dict) or not isinstance(row.get("line"), str) or not isinstance(row.get("sources"), list):
            continue
        named = [r for r in row["sources"] if isinstance(r, str) and r in refs]
        if named and (claim := one_line(row.get("claim"))):
            rows.append({"line": row["line"], "title": one_line(row.get("title")), "claim": claim, "sources": named,
                         "from": "sources"})
    try:
        await _io(store.add_topics, rows[:MAX_PROPOSED])
    except Refused:
        logger.warning("social: %d proposed topics have no room beside the open ones", len(rows))


def _material(store: Any, work: Path, choose: "Callable[[], list]", topic: Optional[dict], feed: "list[dict]") -> "list[dict]":
    """Fill the run's folder for one session: the copies and the brief."""
    shutil.rmtree(work / "sources", ignore_errors=True)
    given = sources.copy(store, choose(), work / "sources")
    if not given:
        raise End("nothing", "no_material")
    brief = sources.brief(store, topic=topic, given=given, feed=feed)
    (work / "brief.json").write_text(json.dumps(brief, ensure_ascii=False, indent=1), encoding="utf-8")
    return given


# ── the sessions ─────────────────────────────────────────────────────────────

async def _session(store: Any, work: Path, step: str, rules: str, block: str, about: str) -> Any:
    """One sealed session with the rules *rules*; the JSON of its *block*."""
    text = await _io(steps.rules, "publishing", rules)
    return await steps.ask(work, text, workspace=store.workspace, step=step, answer=block,
                           title=f"{store.platform.id}: {about}")


def _note(answer: Any, step: str, given: "list[dict]", feed: "list[dict]") -> dict:
    """What a session wrote, as a note's fields. A source gets its title, and a feed item all it
    said, from what was given to the session; one that was not given stays a bare name."""
    made = steps.form(answer, step, names="sources")
    known = {**{d["ref"]: {"ref": d["ref"], "title": d["title"]} for d in given},
             **{s["ref"]: {"ref": s["ref"], "title": s["title"], "text": "\n".join((s["title"], s["text"], s["heat"]))} for s in feed}}
    return {**made, "sources": [known.get(r) or {"ref": r, "title": r} for r in made["sources"]]}


# ── drawing again ────────────────────────────────────────────────────────────

async def redraw(store: Any, note_id: str, new: "list[dict]") -> dict:
    """Draw *new* and put the pages and the cards into the note together; the note. Raises
    ``cards.CardProblem`` (a card cannot become a page) or ``cards.DrawFailed`` (this machine
    cannot draw): the note then keeps its old pages and cards."""
    settings = await _io(store.settings)
    work = store.work_dir / f"redraw-{secrets.token_hex(8)}"
    try:
        await _io(work.mkdir, parents=True)
        clean = [cards.clean(c, n) for n, c in enumerate(new, 1)]
        await _draw(cards.draw, clean, work / "pages", platform=store.platform,
                    language=settings["language"], name=settings["account"])
        return await _io(store.swap_pages, note_id, work / "pages", cards=clean)
    finally:
        await _io(shutil.rmtree, work, ignore_errors=True)
