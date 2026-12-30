"""The topics the person picks from: their order, the one that is next, and the claims that
were used (docs/design/2026-12-29-publishing-bot.md). Pure rules over the list of topics,
called by ``bot_plugins.publishing.store`` under its lock; ``from_comment`` is the one that goes over
the store.

The order in the list is the order they are written in, so the one marked ``next`` is always
the first. A claim is used once, also when its topic was dropped or its note rejected.

Public: ``claim_key``, ``used_claims``, ``fresh``, ``put``, ``change``, ``from_comment``.
"""
from __future__ import annotations

import re
from typing import Any, Iterable, Optional

OPEN, NEXT, WRITING, WRITTEN, DROPPED = "open", "next", "writing", "written", "dropped"
#: what the person may make of a topic; a topic being written or written is not theirs to move
PERSON_STATES = (OPEN, NEXT, DROPPED)
MAX_OPEN = 200
TITLE_CHARS = 120
CLAIM_CHARS = 600
MAX_SOURCES = 20


def claim_key(text: Any) -> str:
    """A claim without what does not change it: case, spaces and punctuation."""
    return re.sub(r"[\W_]+", "", str(text or "").casefold())


def used_claims(topics: Iterable[dict], notes: Iterable[dict]) -> set[str]:
    """Every claim made so far: the topics', whatever became of them, and the notes' titles."""
    return ({claim_key(t.get("claim") or t.get("title")) for t in topics}
            | {claim_key(n.get("title")) for n in notes}) - {""}


def fresh(rows: Iterable[dict], used: set[str]) -> list[dict]:
    """The *rows* whose claim nobody made, each claim once. A topic made from comments is told
    apart by its comments, which the store takes only once."""
    seen, out = set(used), []
    for row in rows:
        keys = {claim_key(row["claim"]), claim_key(row["title"])} - {""}
        if row["from"] != "comments" and (not keys or keys & seen):
            continue
        seen |= keys
        out.append(row)
    return out


def _first(topics: list[dict]) -> None:
    topics.sort(key=lambda t: t["state"] != NEXT)     # stable: the others keep their order


def put(topics: list[dict], topic_id: str, state: str) -> None:
    """Set the state of one topic. A second ``next`` never stands: the earlier one is open
    again; a topic that goes back to ``next`` after its run gives way to the person's pick."""
    topic = next(t for t in topics if t["id"] == topic_id)
    other = next((t for t in topics if t["state"] == NEXT and t is not topic), None)
    if state == NEXT and other is not None:
        if topic["state"] == WRITING:
            state = OPEN
        else:
            other["state"] = OPEN
    if state == WRITING and topic["state"] != WRITING:
        topic["was"] = topic["state"]
    elif state != WRITING:
        topic.pop("was", None)
    topic["state"] = state
    _first(topics)


def change(topics: list[dict], topic_id: str, state: Optional[str], move: bool,
           before: Optional[str]) -> None:
    """The person's change: a state, and with *move* the place before the topic *before*
    (None: the end). Both ids are in the list."""
    if state is not None:
        put(topics, topic_id, state)
    if move and before != topic_id:
        topic = next(t for t in topics if t["id"] == topic_id)
        topics.remove(topic)
        at = next((i for i, t in enumerate(topics) if t["id"] == before), len(topics))
        topics.insert(at, topic)
    _first(topics)


_ASKED = {
    "en": ("Readers asked under “{note}”", "Answer what readers asked under “{note}” (comment {id})."),
    "zh": ("读者在《{note}》下的提问", "回答读者在《{note}》下提出的问题（评论 {id}）。"),
}


def from_comment(store, comment_id: str) -> dict:
    """The person made a topic of a comment, and of the open ones like it. Its title and claim
    are our own words, since they go into the writer's brief as they are: the comments' words
    stay in the comments, where the brief fences them."""
    comment = store.comment(comment_id)
    note = store.note(comment["note_id"])
    root = comment.get("same_as") or comment_id
    alike = [c["id"] for c in store.comments()
             if c["state"] == "open" and root in (c["id"], c.get("same_as"))]
    language = store.settings().get("own_language") or store.settings().get("language", "")
    title, claim = _ASKED["zh" if language.startswith("zh") else "en"]
    lines = [x["id"] for x in store.settings().get("lines") or []]
    name, room = note["title"], TITLE_CHARS - len(title.format(note=""))
    name = name if len(name) <= room else f"{name[:room - 1].rstrip()}…"      # a title may be longer than a topic's
    # the settings may have changed since the note: a line or a source that went is left out
    return store.take_comments([comment_id, *(c for c in alike if c != comment_id)], {
        "line": note["line"] if note["line"] in lines else next(iter(lines), None),
        "title": title.format(note=name),
        "claim": claim.format(note=note["title"], id=comment_id),
        "sources": [s["ref"] for s in note["sources"] if store.ref_ok(s["ref"])], "from": "comments"})
