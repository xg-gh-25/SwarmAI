"""The permission ladder (design 2026-11-27-bots §6.3, B5): when a Bot may send a reply itself.

The person's decision: a reply class they keep sending unedited may become "send it
automatically and tell me after", only once they approve it; one mistake takes it back.
This module is pure (no I/O): the executor and the Bot page feed it what the input and the
ledger hold, and act on what it answers.

**A reply class** (``ReplyClass``) is decided from the input's own fields and nothing
else: the source the thread is on, the counterpart's id there (the author of the item a
reply answers), whether it is a direct message or a thread with more people, and whether
the reply's target is public (``ReplyTarget.public``); and, so that approval earned with
one audience never carries to another, whether the counterpart is outside the person's
organisation (``external``) and who the reply reaches (``audience``: a fingerprint of the
target's recipients, the same for every reply in one DM, channel or address list). No
model output and no message text is part of it. The reader's ``ask_kind`` can only narrow
an approved class (an entry's ``ask_kinds``), never make a draft automatic: a draft whose
fields match no approved entry is not automatic, whatever its ask_kind, and an entry
cannot be made of ask_kinds alone (``policy.parse_auto_class``). ``correction`` is never
automatic.

**Automatic or not** (``auto_decision``): None when the draft's class is not approved (the
draft waits for the person, as before); otherwise ``hold`` when the research context the
draft was made with could reach ``owner-only`` Brain content (the ledger's context record,
``policy._owner_only_used``) or, for a thread or class that reaches outside the organisation,
held the person's own facts, the thread reaches outside the organisation (``BotThread.external``) while the class was
earned inside it, or the ask_kind is not one the entry covers, else ``allow``. The executor
asks again with the policy as stored right before it sends (a class demoted while the wake
ran is not sent), and then sends only through the Inbox send path's checks
(``core.inbox.send.send_prepared``).

**Evidence** (``Evidence``, from the input: ``InboxAdapter.reply_evidence``): each draft
the Bot prepared, with its class and how it ended (``outcome``): ``unedited`` (the person
sent it from the app as drafted), ``edited``, ``failed`` (a send of it failed or its
outcome is unknown), ``not_sent`` (the item was answered, dismissed or closed another way),
``pending`` (not settled yet: not counted), ``auto`` (the Bot sent it: never evidence),
``sent_unread`` (the person pressed Send under its line on the Bot's Slack DM, design §18,
where the draft's text is not shown: sending it says nothing of the text, so it is not
counted, and does not break a run either).

**A proposal** (``proposals_due``): a class not approved and with no open proposal whose
last ``policy.auto_evidence`` (default 10) settled drafts since its marker were all
``unedited``. The marker (``class_markers``) is the class's last approval or demotion
(``class_change`` ledger records) or the closing of its last proposal without an approval:
after any of them, the next proposal needs that many fresh sends. The executor records a
due proposal as the Bot's ``escalation`` (``policy-change-request``, only when the policy
escalates that kind), its Needs You REVIEW item; the Bot page approves it through a
caller-checked route.

Public: ``ReplyClass``, ``Evidence``, ``OUTCOMES``, ``MAYBE_SENT``, ``class_of``,
``audience_of``, ``entry_for``, ``auto_decision``, ``class_markers``, ``open_proposals``,
``draft_ask_kinds``, ``streak_holds``, ``proposals_due``, ``auto_sends``, ``class_views``,
``when``.
"""
from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Iterable, Optional

from core.bots.policy import ALLOW, HOLD, Decision, Policy, _owner_only_used

UNEDITED, EDITED, FAILED, NOT_SENT, PENDING, AUTO, SENT_UNREAD = (
    "unedited", "edited", "failed", "not_sent", "pending", "auto", "sent_unread")
OUTCOMES = (UNEDITED, EDITED, FAILED, NOT_SENT, PENDING, AUTO, SENT_UNREAD)
#: what counts toward a class's streak (pending, the Bot's own sends and the person's
#: presses of Send on the Slack DM do not)
_SETTLED = frozenset({UNEDITED, EDITED, FAILED, NOT_SENT})
LAST_AUTO_SENDS = 20
#: an ``auto_send`` row result that means the reply went out, or may have (an unknown
#: outcome is never resent and may have reached the thread: it is told and demotable)
MAYBE_SENT = ("sent", "maybe sent")
MAX_VIEWS = 50
_NEVER = datetime.min.replace(tzinfo=timezone.utc)


def when(value: Any) -> datetime:
    """An ISO time as an aware datetime (a naive one is UTC); the earliest time for
    anything unreadable. The ledger and the Inbox write ISO times of different widths, so
    times are compared as times, never as strings."""
    try:
        dt = datetime.fromisoformat(str(value))
    except (TypeError, ValueError):
        return _NEVER
    return dt if dt.tzinfo else dt.replace(tzinfo=timezone.utc)


@dataclass(frozen=True)
class ReplyClass:
    source: str
    counterpart: str
    kind: str           # "dm" | "thread"
    public: bool
    external: bool
    audience: str       # ``audience_of`` the target's recipients

    @property
    def id(self) -> str:
        raw = json.dumps([self.source, self.counterpart, self.kind, bool(self.public),
                          bool(self.external), self.audience])
        return "rc-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:12]

    def to_dict(self) -> dict:
        return {"source": self.source, "counterpart": self.counterpart, "kind": self.kind,
                "public": bool(self.public), "external": bool(self.external),
                "audience": self.audience}

    @classmethod
    def from_dict(cls, raw: Any) -> Optional["ReplyClass"]:
        if not isinstance(raw, dict):
            return None
        try:
            return class_of(raw["source"], raw["counterpart"], raw["kind"] == "dm",
                            raw["public"] is True, raw["external"] is True, raw["audience"])
        except (KeyError, TypeError):
            return None


def audience_of(recipients: Any) -> str:
    """Who a reply reaches, as a fingerprint of its target's recipients (order and case
    do not matter); '' when there are none."""
    if not isinstance(recipients, (list, tuple)):
        return ""
    ids = sorted({str(r).strip().lower() for r in recipients if str(r).strip()})
    if not ids:
        return ""
    return "au-" + hashlib.sha256(json.dumps(ids).encode("utf-8")).hexdigest()[:12]


def class_of(source: Any, counterpart: Any, is_direct: bool, public: bool,
             external: bool, audience: Any) -> Optional[ReplyClass]:
    """The class of a reply on *source* to *counterpart* reaching *audience*; None when
    any of the three is unknown (such a reply is never automatic)."""
    for value in (source, counterpart, audience):
        if not isinstance(value, str) or not value.strip():
            return None
    return ReplyClass(source=source, counterpart=counterpart,
                      kind="dm" if is_direct else "thread", public=bool(public),
                      external=bool(external), audience=audience)


@dataclass(frozen=True)
class Evidence:
    """One draft the Bot prepared and how it ended (module docstring)."""
    draft: str
    item: str
    created_at: str
    cls: Optional[ReplyClass]
    outcome: str
    who: str = ""
    send: Optional[str] = None
    sent_at: Optional[str] = None


def entry_for(policy: Policy, cls: Optional[ReplyClass]) -> Optional[dict]:
    """The approved entry of *cls* in the policy, matched on all four fields; None."""
    if cls is None:
        return None
    want = cls.to_dict()
    for entry in policy.auto_classes:
        if all(entry.get(k) == v for k, v in want.items()):
            return entry
    return None


def auto_decision(cls: Optional[ReplyClass], ask_kind: Any, context_record: Any,
                  policy: Policy, *, thread_external: bool = False) -> Optional[Decision]:
    """Whether the executor sends a draft it just prepared (module docstring). None: the
    class is not approved, the draft waits for the person."""
    from core.bots.reader import NEVER_AUTO_ASK_KINDS
    entry = entry_for(policy, cls)
    if entry is None:
        return None
    reaches_out = bool(thread_external or cls.external or cls.public)
    if _owner_only_used(context_record, external=reaches_out):
        return Decision(HOLD, "its research held an owner-only Brain"
                              + (" or your own facts" if reaches_out else "") + ": kept for you")
    if thread_external and not cls.external:
        return Decision(HOLD, "the thread reaches outside your organisation, the class you "
                              "approved does not: kept for you")
    if ask_kind in NEVER_AUTO_ASK_KINDS:
        return Decision(HOLD, "the newest message corrects something: kept for you")
    kinds = entry.get("ask_kinds")
    if kinds and ask_kind not in kinds:
        return Decision(HOLD, f"a {ask_kind or 'different'} ask is not in the class you approved")
    return Decision(ALLOW, "in a reply class you approved")


# ── what the ledger says about classes ───────────────────────────────────────

def _proposal_class(record: dict) -> Optional[str]:
    auto = record.get("auto_class")
    return auto.get("id") if isinstance(auto, dict) and isinstance(auto.get("id"), str) else None


def class_markers(records: Iterable[dict]) -> dict[str, datetime]:
    """``{class id: when}``: the class's last approval or demotion, or the last closing of
    its proposal that was not an approval. Evidence counts only drafts made after it."""
    proposals: dict[str, str] = {}
    marks: dict[str, datetime] = {}
    for r in records:
        kind, at = r.get("kind"), when(r.get("at"))
        if kind == "escalation":
            cid = _proposal_class(r)
            if cid:
                proposals[str(r.get("escalation"))] = cid
        elif kind == "escalation_closed" and r.get("why") != "approved":
            cid = proposals.get(str(r.get("escalation")))
            if cid:
                marks[cid] = max(marks.get(cid, _NEVER), at)
        elif kind == "class_change" and isinstance(r.get("class"), str):
            marks[r["class"]] = max(marks.get(r["class"], _NEVER), at)
    return marks


def open_proposals(open_escalations: Iterable[dict]) -> dict[str, dict]:
    """``{class id: escalation record}`` of the class proposals still open."""
    out: dict[str, dict] = {}
    for e in open_escalations:
        cid = _proposal_class(e)
        if cid and cid not in out:
            out[cid] = e
    return out


def draft_ask_kinds(records: Iterable[dict]) -> dict[str, str]:
    """``{draft id: the reader's ask_kind of its thread}`` from the wakes that made them."""
    out: dict[str, str] = {}
    for r in records:
        if r.get("kind") != "wake":
            continue
        facts = r.get("facts") if isinstance(r.get("facts"), dict) else {}
        for a in r.get("actions") or ():
            if isinstance(a, dict) and a.get("action") == "draft_reply" and a.get("draft"):
                kind = (facts.get(a.get("thread")) or {}).get("ask_kind")
                if isinstance(kind, str):
                    out[str(a["draft"])] = kind
    return out


def _streak(rows: list[Evidence], since: datetime) -> list[Evidence]:
    """The newest run of unedited drafts among the settled drafts made after *since*,
    oldest first."""
    settled = sorted((e for e in rows if e.outcome in _SETTLED and when(e.created_at) > since),
                     key=lambda e: (when(e.created_at), e.draft))
    tail: list[Evidence] = []
    for e in reversed(settled):
        if e.outcome != UNEDITED:
            break
        tail.append(e)
    return list(reversed(tail))


def _by_class(evidence: Iterable[Evidence]) -> dict[str, tuple[ReplyClass, list[Evidence]]]:
    out: dict[str, tuple[ReplyClass, list[Evidence]]] = {}
    for e in evidence:
        if e.cls is None:
            continue
        out.setdefault(e.cls.id, (e.cls, []))[1].append(e)
    return out


def streak_holds(evidence: Iterable[Evidence], records: list[dict], policy: Policy,
                 class_id: str) -> bool:
    """Whether class *class_id*'s newest settled drafts since its marker are still
    ``policy.auto_evidence`` unedited sends: what its proposal rests on."""
    group = _by_class(evidence).get(class_id)
    if group is None:
        return False
    return len(_streak(group[1], class_markers(records).get(class_id, _NEVER))) >= policy.auto_evidence


def proposals_due(evidence: Iterable[Evidence], records: list[dict],
                  open_escalations: Iterable[dict], policy: Policy) -> list[dict]:
    """The classes to propose now (module docstring): each ``{class, sends, ask_kinds,
    who}`` with exactly ``policy.auto_evidence`` sends, oldest first."""
    n = policy.auto_evidence
    marks = class_markers(records)
    pending = open_proposals(open_escalations)
    asked = draft_ask_kinds(records)
    from core.bots.reader import NEVER_AUTO_ASK_KINDS
    due = []
    for cid, (cls, rows) in sorted(_by_class(evidence).items()):
        if cid in pending or entry_for(policy, cls) is not None:
            continue
        tail = _streak(rows, marks.get(cid, _NEVER))
        if len(tail) < n:
            continue
        sends = tail[-n:]
        kinds = sorted({asked[e.draft] for e in sends if e.draft in asked}
                       - set(NEVER_AUTO_ASK_KINDS))
        who = next((e.who for e in reversed(sends) if e.who), cls.counterpart)
        due.append({"class": cls, "sends": sends, "ask_kinds": kinds, "who": who})
    return due


def auto_sends(records: Iterable[dict]) -> list[dict]:
    """The Bot's automatic replies that went out, newest first: ``{at, wake, thread,
    class, send, draft, who}``."""
    out = []
    for r in records:
        if r.get("kind") != "wake":
            continue
        for a in r.get("actions") or ():
            if (isinstance(a, dict) and a.get("action") == "auto_send" and a.get("send")
                    and str(a.get("result") or "").startswith(MAYBE_SENT)):
                out.append({"at": r.get("at"), "wake": r.get("wake"), "thread": a.get("thread"),
                            "class": a.get("class"), "send": a.get("send"),
                            "draft": a.get("draft"), "who": a.get("who") or ""})
    out.sort(key=lambda s: when(s.get("at")), reverse=True)
    return out[:LAST_AUTO_SENDS]


def class_views(evidence: Iterable[Evidence], records: list[dict],
                open_escalations: Iterable[dict], policy: Policy) -> list[dict]:
    """The Bot page's rows: every class with evidence or approved, automatic ones first,
    then those with a proposal, then by their run of unedited sends."""
    n = policy.auto_evidence
    marks = class_markers(records)
    pending = open_proposals(open_escalations)
    groups = _by_class(evidence)
    for entry in policy.auto_classes:
        cls = ReplyClass.from_dict(entry)
        if cls is not None and cls.id not in groups:
            groups[cls.id] = (cls, [])
    last_change: dict[str, dict] = {}
    for r in records:
        if r.get("kind") == "class_change" and isinstance(r.get("class"), str):
            last_change[r["class"]] = {"change": r.get("change"), "why": r.get("why") or "",
                                       "at": r.get("at"), "by": r.get("by") or ""}
    views = []
    for cid, (cls, rows) in groups.items():
        entry = entry_for(policy, cls)
        tail = _streak(rows, marks.get(cid, _NEVER))
        who = next((e.who for e in sorted(rows, key=lambda e: when(e.created_at), reverse=True) if e.who),
                   cls.counterpart)
        proposal = pending.get(cid)
        views.append({**cls.to_dict(), "id": cid, "who": who, "automatic": entry is not None,
                      "ask_kinds": list((entry or {}).get("ask_kinds") or []),
                      "unedited": min(len(tail), n), "needed": n,
                      "drafts": sum(1 for e in rows if e.outcome != PENDING),
                      "proposal": proposal.get("escalation") if proposal else None,
                      "last_change": last_change.get(cid)})
    views.sort(key=lambda v: (not v["automatic"], v["proposal"] is None, -v["unedited"], v["who"]))
    return views[:MAX_VIEWS]
