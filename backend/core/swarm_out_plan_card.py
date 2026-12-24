"""The plan card: a dispatch plan in the chat, one card per call that writes or sends it
(design docs/design/2026-11-30-plan-dag-in-chat.md §4.1).

A ``swarm_out_plan`` block, like the dispatch card (core/swarm_out_card) and the Swarm
Run card (core/swarm_run_card): written by the backend after a Bash result, from this
machine's plan record (core/swarm_out_plans) and dispatch log, never from model text,
and persisted as its own row. It holds ids and what this one call did; the desktop card
(PlanCard) reads the plan's live state (``GET /swarm-out/plans?plan=``) and draws its
graph. The packages a call sent get no dispatch card of their own.

Two paths, as for the dispatch card:

1. A literal ``scripts.swarm_out plan write|dispatch`` or ``dispatch-many`` call, or a
   ``dispatch`` with ``--plan`` / ``--new`` (``watched``; text inside a heredoc body is
   not one), through ``cards``. The plan's
   id comes from what the CLI printed (its JSON's ``plan``, the text DAG's head line,
   the ``plan pl_… written`` line ``dispatch-many`` prints before its batch) or the
   command's ``--plan``. What went out comes from the log, never from the text: an item
   the JSON calls sent counts only when the log holds its row, of this plan, sent by this
   session while the call ran, and no other card has it (core/swarm_out_dispatch_index
   ``mark``); so does the row of a package the JSON says may have gone out
   (``maybe_sent``). Another call's rows of the same plan stay that call's. An item that
   did not go out (or may have) is in ``notSent``. A call that printed no JSON (cut off,
   sent to the background), or only the CLI's "no answer in time", is "not sure", with
   every row of the plan written so far. A call that sent nothing of a plan this session
   does not answer for draws nothing (its text alone never brings another session's plan
   into this chat), and ``plan write`` draws a card only for a plan this session answers
   for. ``plan show`` is the agent's and draws none. What a card claimed and could not
   draw is drawn at the session's next Bash result (``undrawn``).
2. Any other call (a wrapper script, a loop): the rows the index claimed for it,
   grouped by plan, through ``card_of_plan`` (core/swarm_out_card ``cards_of_claimed``).
   The rows' ``dispatched_from`` already says this session sent them, so a plan handed
   to another session meanwhile keeps its card.

A plan whose file cannot be read draws, on either path, the dispatch card of each row
(``swarm_out_card.from_row``): the packages are never shown as nothing. Whether a card
is the second of its plan in one turn (``compact``: its head line only) is the streaming
orchestrator's to say: it keeps the turn.

The block carries ``text`` for a channel reply (``channel_text``): what the call did, the
plan's layers from the plan and the log rows alone (``dispatch_plan.derive`` with no
facts, so a sent package reads "sent"; no runs snapshot, no settle record), any files not
sent, and where to follow it. It is not conversation (core/context_injector).

- ``BLOCK_TYPE``, ``watched(command)``, ``cards(command, output, since, session_id)``,
  ``card_of_plan(plan_id, since, sent, log)``, ``channel_text(block, direct)``
"""
from __future__ import annotations

import re
import secrets
import shlex
from datetime import datetime
from typing import Any, Optional

BLOCK_TYPE = "swarm_out_plan"
_PLAN_CMD_RE = re.compile(r"scripts[./]swarm_out(?:\.py)?\s+(?:plan\s+(write|dispatch)|dispatch-many)(?![\w-])")
#: a single ``dispatch``: a plan call when its own arguments name ``--plan`` or ``--new``
#: (it adds a package to a plan, or writes a one-package plan: scripts/swarm_out
#: ``_dispatch_in_plan``)
_ONE_RE = re.compile(r"scripts[./]swarm_out(?:\.py)?\s+dispatch(?![\w-])")
_HEAD_RE = re.compile(r"(?m)^plan (pl_[0-9a-f]{8}) · ")
_WRITTEN_RE = re.compile(r"plan (pl_[0-9a-f]{8}) written")
_DETAIL_MAX = 600
#: at most this many packages named one by one in a head line; more read as a range
_NAMED_MAX = 3


def watched(command: Any) -> bool:
    """A literal ``swarm_out plan write|dispatch`` or ``dispatch-many`` call, or a
    ``dispatch`` that names ``--plan`` / ``--new``."""
    if not isinstance(command, str):
        return False
    from core.swarm_out_card import _without_heredoc_bodies
    return matches(_without_heredoc_bodies(command))


def matches(text: str) -> bool:
    """``watched`` on a command whose heredoc bodies are already removed."""
    return _call_of(text) is not None


def _call_of(text: str) -> Optional[tuple[Optional[str], int]]:
    """The plan call in *text*: ``("write" | "dispatch" | None, where its arguments
    start)`` (None for ``dispatch-many`` and a single ``dispatch`` with ``--plan`` /
    ``--new``), or None when there is none. The flags are read as the shell splits the
    call's own words, so a title that quotes "--new" is not one."""
    m = _PLAN_CMD_RE.search(text)
    if m:
        return m.group(1), m.end()
    for d in _ONE_RE.finditer(text):
        if names_plan(text[d.end():]):
            return None, d.end()
    return None


def names_plan(tail: str) -> bool:
    """Whether the ``dispatch`` whose arguments start *tail* names ``--plan`` or ``--new``
    among its own words (core/swarm_out_card leaves such a dispatch to the plan card)."""
    words = _words(tail)
    return "--new" in words or any(w == "--plan" or w.startswith("--plan=") for w in words)


#: what ends a shell command: ``;``, ``&``, ``|`` (and their doubles), an unquoted newline
_SEPARATOR_CHARS = frozenset(";&|\n")


def _words(tail: str) -> list[str]:
    """The call's own words: *tail* split as the shell does, up to its first separator
    (``;`` / ``&&`` / ``||`` / ``|`` / ``&``, written with or without spaces, or an
    unquoted newline: the next line is another command; a quoted one is part of a word)."""
    lex = shlex.shlex(tail, posix=True, punctuation_chars="();<>|&\n")
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    try:
        words = list(lex)
    except ValueError:
        words = tail.split()
    for i, w in enumerate(words):
        if w and set(w) <= _SEPARATOR_CHARS:
            return words[:i]
    return words


def _plan_arg(tail: str) -> Optional[str]:
    """The ``--plan`` the call names, up to the first shell separator."""
    words = _words(tail)
    for i, w in enumerate(words):
        if w in ("&&", "||", ";", "|"):
            break
        if w == "--plan" and i + 1 < len(words):
            return words[i + 1]
        if w.startswith("--plan="):
            return w.split("=", 1)[1]
    return None


def _plan_id(got: Optional[dict], output: str, tail: str) -> Optional[str]:
    """The plan the call wrote or sent, from what the CLI printed, else its ``--plan``."""
    from core import swarm_out_plans
    found = [got.get("plan") if isinstance(got, dict) else None]
    for rx in (_HEAD_RE, _WRITTEN_RE):
        m = rx.search(output or "")
        found.append(m.group(1) if m else None)
    found.append(_plan_arg(tail))
    return next((p for p in found if swarm_out_plans.valid_id(p)), None)


def cards(command: str, output: str, since: Optional[float], session_id: Optional[str]) -> list[dict]:
    """The card of a literal plan call's result (see the module doc), ``[]`` when it
    wrote or sent nothing this card may show. Reads the plan and the dispatch log
    before it claims anything; what it claimed is kept for the session's next Bash
    result when the card cannot be drawn (``swarm_out_dispatch_index.undrawn``). Call
    it off the event loop."""
    import time
    from core import swarm_out, swarm_out_card, swarm_out_dispatch_index as index, swarm_out_plans
    from core.swarm_out_card import _json_head, _s, _sent_at, _without_heredoc_bodies
    text = _without_heredoc_bodies(command or "")
    call = _call_of(text)
    if not call or not session_id or swarm_out_card._USAGE_RE.search(output or ""):
        return []
    kind, at = call
    got = _json_head(output)
    pid = _plan_id(got, output, text[at:])
    if pid is None:
        return []
    doc = swarm_out_plans.load(pid)
    if kind == "write":
        if (got is not None and got.get("ok") is False) or doc is None or swarm_out_plans.owner(doc) != session_id:
            return []
        did = "rewrote" if _plan_arg(text[at:]) else "wrote"
        return [_block(doc, did, [], [], swarm_out._read_log())]
    items = None
    if got is not None:
        items = got.get("results") if isinstance(got.get("results"), list) else got.get("dispatched")
        if not isinstance(items, list):
            if got.get("maybe_sent") is not True:
                return []                 # refused before anything was sent: the agent says why
            items = None                  # no answer in time (the CLI's _timed_out): not sure
    t0 = since if since is not None else time.time()
    log = swarm_out._read_log()

    def window(log: list[dict]) -> list[dict]:
        """This plan's rows the session sent while the call ran, whatever card has them."""
        return [r for r in log if isinstance(r, dict) and r.get("plan") == pid
                and r.get("dispatched_from") == session_id and not r.get("parent_run")
                and (at := _sent_at(r)) is not None and at >= t0 - index.SKEW_S]
    not_sent: list[dict] = []
    titles: dict[str, str] = {}
    held: list[tuple[str, str]] = []      # (wp, dispatch id) this card claimed or marked
    try:
        if items is None:
            # no answer: this card stands for every row of the plan written so far
            _ids, _runs, claimed = index.claim(session_id, t0, time.time(), plan=pid)
            held = [pair for _p, _s0, pairs in claimed for pair in pairs]
            picked = [d for _wp, d in held]
            if any(d not in {r.get("dispatch_id") for r in log} for d in picked):
                log = swarm_out._read_log()   # indexed after the read above
        else:
            listed: list[str] = []
            maybe: set[str] = set()
            for it in items:
                if not isinstance(it, dict):
                    continue
                if it.get("ok") is True and isinstance(it.get("dispatch_id"), str):
                    listed.append(it["dispatch_id"])
                elif it.get("ok") is not True:
                    wp = _s(it.get("wp"), 32) or "?"
                    titles[wp] = _s(it.get("title"), 300) or wp
                    not_sent.append({"wp": wp, "detail": _s(it.get("detail"), _DETAIL_MAX) or "",
                                     "maybeSent": it.get("maybe_sent") is True})
                    if it.get("maybe_sent") is True:
                        maybe.add(wp)
            if any(d not in {r.get("dispatch_id") for r in log} for d in listed):
                log = swarm_out._read_log()   # indexed after the read above
            mine = window(log)
            # what this call sent: the ids it printed, checked in the log (this plan, this
            # session), and a row of a package it says may have gone out; never another
            # call's rows of the same plan, which that call's own card shows
            wp_of = {r.get("dispatch_id"): str(r.get("wp") or "") for r in mine}
            candidates = [d for d in dict.fromkeys(listed) if d in wp_of]
            candidates += [r["dispatch_id"] for r in mine if r.get("wp") in maybe and r["dispatch_id"] not in candidates]
            for d in candidates:
                if index.mark(session_id, d):
                    held.append((wp_of[d], d))
            picked = [d for _wp, d in held]
        by_id = {r.get("dispatch_id"): r for r in log if isinstance(r, dict)}
        at = {r.get("dispatch_id"): i for i, r in enumerate(log) if isinstance(r, dict)}
        rows = sorted((by_id[d] for d in picked if d in by_id), key=lambda r: at.get(r.get("dispatch_id"), 0))
        went = {str(r.get("wp") or "") for r in window(log)}
        not_sent = [n for n in not_sent if not (n["maybeSent"] and n["wp"] in went)]
        did = "sent" if items is not None else "unsure"
        # a plan this session neither answers for nor sent anything of draws nothing:
        # the call's text alone never puts another session's plan in this chat
        if not rows and doc is None and not_sent and got is not None and got.get("plan_kept") is False:
            # the call's own new plan, removed because nothing of it went out
            # (scripts/swarm_out ``_forget``): each item it could not send, from its own answer
            return [swarm_out_card.failure(n["detail"] or "not dispatched", titles.get(n["wp"]) or n["wp"], None, None,
                                           maybe_sent=n["maybeSent"]) for n in not_sent]
        if not rows and (doc is None or swarm_out_plans.owner(doc) != session_id):
            return []
        if not rows and not not_sent and did != "unsure":
            return []
        if doc is None:
            return [swarm_out_card.from_row(r) for r in rows] + [
                swarm_out_card.failure(n["detail"] or "not dispatched", titles.get(n["wp"]) or n["wp"], None, None,
                                       maybe_sent=n["maybeSent"]) for n in not_sent]
        return [_block(doc, did, rows, not_sent, log)]
    except Exception:
        # claimed but not drawn: the session's next Bash result draws them
        if held:
            index.undrawn(session_id, [], [], [(pid, t0, held)])
        raise


def card_of_plan(plan_id: str, since: Optional[float], sent: list[tuple[str, str]], log: list[dict]) -> list[dict]:
    """The card of a plan's rows the index claimed for a call (``sent``: ``(wp,
    dispatch_id)`` in sent order), from *log* (the dispatch log, read once by the
    caller); when the plan cannot be read, each row's dispatch card. An id the log does
    not hold draws nothing. *since* is the call's (unused: every claimed row is new)."""
    from core import swarm_out_card, swarm_out_plans
    by_id = {r.get("dispatch_id"): r for r in log if isinstance(r, dict)}
    rows = [by_id[d] for _wp, d in sent if d in by_id]
    if not rows:
        return []
    doc = swarm_out_plans.load(plan_id)
    if doc is None:
        return [swarm_out_card.from_row(r) for r in rows]
    return [_block(doc, "sent", rows, [], log)]


def _dirty(row: dict) -> int:
    return sum(n.get("dirty") for n in row.get("repo_notes") or []
               if isinstance(n, dict) and isinstance(n.get("dirty"), int) and n.get("dirty") > 0)


def _block(doc: dict, did: str, rows: list[dict], not_sent: list[dict], log: list[dict]) -> dict:
    """The block: ids and what this call did (``did``: sent / wrote / rewrote / unsure);
    each sent package's ``attempt`` counted now, from the plan's rows in *log*."""
    from core.swarm_out_card import _s
    pid = str(doc.get("plan"))
    title = _s(doc.get("title"), 120) or pid
    plan_rows = [r for r in log if isinstance(r, dict) and r.get("plan") == pid and not r.get("parent_run")]
    sent = []
    for r in rows:
        wp = str(r.get("wp") or "")
        ids = [x.get("dispatch_id") for x in plan_rows if x.get("wp") == wp]
        sent.append({"wp": wp, "dispatchId": r.get("dispatch_id"),
                     "attempt": ids.index(r.get("dispatch_id")) + 1 if r.get("dispatch_id") in ids else 1})
    dirty = [{"wp": str(r.get("wp") or ""), "count": n} for r in rows if (n := _dirty(r)) > 0]
    block = {"type": BLOCK_TYPE, "cardId": "pc_" + secrets.token_hex(6), "planId": pid, "title": title,
             "did": did, "sent": sent, "notSent": not_sent, "dirty": dirty, "compact": False,
             "at": datetime.now().astimezone().isoformat()}
    block["text"] = _text(block, doc, plan_rows)
    return block


def _named(wps: list[str]) -> str:
    return f"{wps[0]}–{wps[-1]}" if len(wps) > _NAMED_MAX else ", ".join(wps)


def _status(b: dict) -> str:
    """What this call did, in one line (the desktop card's head bar says the same)."""
    sent = [s["wp"] for s in b["sent"]]
    unsure = [n["wp"] for n in b["notSent"] if n.get("maybeSent")]
    failed = [n["wp"] for n in b["notSent"] if not n.get("maybeSent")]
    if b["did"] == "wrote":
        return "✓ Plan written, nothing dispatched yet"
    if b["did"] == "rewrote":
        return "✓ Plan rewritten"
    if b["did"] == "unsure" or unsure:
        return f"? Not sure it was dispatched: {_named(unsure or sent) or 'see Swarm Out'}"
    if not sent:
        return f"✕ Not dispatched: {_named(failed)}"
    again = [s for s in b["sent"] if s["attempt"] > 1]
    head = (f"↻ Dispatched {_named(sent)} again (attempt {max(s['attempt'] for s in again)})" if again
            else f"✓ Dispatched {_named(sent)} to Hives")
    return head + (f" · ✕ {_named(failed)} not dispatched" if failed else "")


def _text(b: dict, doc: dict, plan_rows: list[dict]) -> str:
    """The card as plain lines for a channel reply, with no channel markup."""
    from core import dispatch_plan
    from core.swarm_out_card import _plain
    pid, title = b["planId"], b["title"]
    packages = [c for c in doc.get("packages") or [] if isinstance(c, dict) and c.get("wp")]
    n = len(packages)
    lines = [f"{_status(b)} · plan {pid} · {title} · {n} package" + ("" if n == 1 else "s")]
    try:
        v = dispatch_plan.derive(packages, plan_rows, {})
        lines += dispatch_plan.render_text({**v, "kind": "plan", "plan": pid, "title": title}).split("\n")[1:]
    except (dispatch_plan.PlanError, KeyError, TypeError, ValueError):
        pass                              # a plan kept before the checks: its head line only
    lines += [f"⚠ {d['wp']}: {d['count']} uncommitted files here were not sent" for d in b["dirty"]]
    lines.append(f"Progress and results: Swarm Out in SwarmAI (plan {pid})")
    return _plain("\n".join(lines))


def channel_text(b: dict, direct: bool) -> str:
    """What a channel reply carries: the whole card in a direct message; in a group,
    channel or thread its first and last line (what the call did and where to follow
    it), so the plan's layers are not posted to everyone there. A compact card (the
    second of its plan in one turn) carries its first line only."""
    text = b.get("text") if isinstance(b.get("text"), str) else ""
    lines = text.split("\n")
    if not text or b.get("compact"):
        return lines[0] if text else ""
    if direct:
        return text
    return "\n".join([lines[0], lines[-1]] if len(lines) > 1 else lines)
