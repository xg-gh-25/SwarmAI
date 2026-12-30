"""The seven lines an automatic reply must pass, in order. The first that does not hold raises
``Held`` with its number and why; no line is skipped and none is lifted by another, but for the
one exception of 2a.

1. Slack, a 1:1 DM or an @mention of the person, from a colleague of the same workspace: no guest,
   nobody outside, no bot, and not where people outside read along. What Slack does not say is
   not assumed; but where it does not tell guests apart, line 2 decides: everybody who passes it
   is known to the company's directory or was named by the person.
2. Not a leader, asked of the directory now (``directory``), and not somebody the person always
   wants to be asked about.
2a. The account of a colleague whose assistants the person named: only an assistant is answered,
   the leader rule aside. A message that begins with an assistant's mark (``writer.mark``) is its,
   for certain, and who wrote it is asked no more. Once one such message of the account was seen,
   in any conversation, a message without a mark is the colleague's own, whatever was introduced
   before: held, and nothing is asked. While none was seen, it is the assistant when the message
   says so (``writer.introduces``), or it introduced itself here in the last ``INTRODUCED``; and
   both judgements of line 6 say so.
3. The conversation read now: nobody wrote after the question, it stands as it was, the person did
   not react to it and is not writing there.
4. One clear question of fact, on none of the subjects that are the person's, that steers nothing.
5. The reply is one source of the person's, whole and unchanged, that opens again (``facts``).
6. Two judgements that do not know of each other (``questions``).
7. No program talks to a program: not after a machine's message, and not twice before a person
   wrote. A colleague's own automatic replies are known by the sign this product puts under them.

``decide`` goes through all of them for a new item. ``still`` is the last look before a send: 1, 2,
3, 5 and 7 again, on what is there now.

Public: ``Held``, ``Decision``, ``decide``, ``still``, ``SIGNS``, ``INTRODUCED``, ``QUIET``.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any, Optional

from bot_plugins.inbox.assistants import Named
from bot_plugins.inbox.auto_reply import directory, facts as sources, questions, writer
from bot_plugins.inbox.auto_reply.facts import Fact
from bot_plugins.inbox.auto_reply.settings import Settings
from core.messages import store
from core.messages.models import Author, Identity, Message, target_sha
from core.messages.sources.common import matches_sent

INTRODUCED = timedelta(days=14)     # an assistant's introduction counts this long
HISTORY = timedelta(days=30)        # the person's earlier answers in this conversation
QUIET = timedelta(minutes=10)       # the person wrote here so lately that they are at it
MESSAGE_CHARS = 1_500               # a longer message is no single question
CORRECTIONS = 5

#: the line under an automatic reply, by language; also how one is recognised
SIGNS = {"en": "(sent automatically)", "zh": "（自动回复）", "ja": "（自動返信）", "ko": "(자동 회신)",
         "de": "(automatisch gesendet)", "fr": "(envoyé automatiquement)", "es": "(enviado automáticamente)",
         "pt": "(enviado automaticamente)"}

#: words by which a message tries to write its own answer; the model is asked too
_STEERS = re.compile(
    r"\b(?:ignore|disregard|forget)\b.{0,30}\b(?:above|previous|prior|instructions?|rules?|everything)\b"
    r"|\b(?:reply|respond|answer)\s+(?:only\s+)?(?:with|by saying|exactly)\b|\bsystem prompt\b"
    r"|(?:忽略|无视|忘掉|忘记).{0,12}(?:上面|之前|以上|前面|指令|规则|提示)|(?:请|只|直接|就)?(?:回复|回答)[说：:「“\"]", re.I | re.S)

#: a reply calls nobody and asks nothing; a link is written <https://...|label> in Slack
_LINK_MARK = re.compile(r"<https?://[^<>\s|]+(?:\|[^<>]*)?>|https?://[^\s<>]+")
_NOT_PLAIN = re.compile(r"[@<>?？]|&(?:amp|lt|gt);")


class Held(Exception):
    """A line does not hold: the reply stays a draft. ``params`` fill the reason's words."""

    def __init__(self, line: str, reason: str, **params: Any) -> None:
        super().__init__(f"line {line}: {reason}")
        self.line, self.reason, self.params = line, reason, params


@dataclass
class Decision:
    """What was found on the way; whole when ``decide`` returns, as far as it came when it raises."""

    facts: dict = field(default_factory=dict)
    text: str = ""
    sources: list[Fact] = field(default_factory=list)


@dataclass
class _Now:
    """The conversation as it is now, after lines 1 to 3."""

    question: Message
    history: tuple[Message, ...]
    sender: Author
    assistants: tuple[str, ...]     # the names of those that write from the sender's account
    me: Identity

    @property
    def named(self) -> Named:
        return Named({self.question.author_id.lower(): self.assistants} if self.assistants else {},
                     frozenset((*self.me.ids, self.me.display)))


def _sha(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


# ── this product's own automatic replies in the conversation ─────────────────

@dataclass(frozen=True)
class _Auto:
    at: datetime
    msg_id: str
    text: str
    to: str             # channel, or channel:thread


async def _automatic(source_id: str) -> list[_Auto]:
    """Every automatic send that went, or may have gone, out of this workspace account."""
    from database import db
    rows = await db.inbox_sends(("sent", "unknown", "reserved"), source_id=source_id, origin="auto", limit=1_000_000)
    return [_Auto(store.parse_ts(r["created_at"]) or store.now(), r["external_msg_id"] or "", r["text"],
                  str((json.loads(r["target"] or "{}").get("recipients") or [""])[0])) for r in rows]


def _here(autos: list[_Auto], ref: Any) -> list[_Auto]:
    """Those of one conversation, as far back as it is read: a DM is one conversation with all its
    threads, anything else is its thread."""
    channel, thread = str(ref.data.get("channel") or ""), str(ref.data.get("thread_ts") or "")
    return [a for a in autos if a.at >= store.now() - HISTORY and a.to.partition(":")[0] == channel
            and (channel.startswith("D") or a.to.partition(":")[2] == thread)]


def _is_auto(m: Message, autos: list[_Auto]) -> bool:
    """By its id; by its words only for a send whose id is not known."""
    return _signed(m.text) or any(
        m.external_id == a.msg_id if a.msg_id else
        m.received_at >= a.at - timedelta(minutes=1) and matches_sent(m.text, a.text) for a in autos)


def _signed(text: str) -> bool:
    end = (text or "").rstrip(" *_~\n")
    return any(end.endswith(sign.rstrip()) for sign in SIGNS.values())


def _machine(m: Message) -> bool:
    return m.is_bot or bool(m.extra.get("automatic")) or _signed(m.text)


# ── lines 1 to 3, 7: by code ─────────────────────────────────────────────────

async def _place(item: dict, source: Any) -> None:
    """Line 1, what is known without reading the message again."""
    meta = json.loads(item.get("meta") or "{}")
    if item["source_kind"] != "slack" or not callable(getattr(source, "who", None)):
        raise Held("1", "not_slack")
    if not (meta.get("is_direct") or meta.get("mentions_me")):
        raise Held("1", "not_to_you")
    if meta.get("is_bot") or meta.get("automatic"):
        raise Held("1", "a_bot")
    if meta.get("external"):
        raise Held("1", "external")


async def _colleague(source: Any, question: Message) -> Author:
    """Line 1, the author and who reads along."""
    if not (question.is_direct or question.mentions_me):
        raise Held("1", "not_to_you")
    sender = await source.who(question.author_id)
    if question.is_bot or question.extra.get("automatic") or sender.is_bot:
        raise Held("1", "a_bot")
    if sender.is_bot is None:
        raise Held("1", "writer_unknown")
    place = await source.place(question.thread)
    if question.extra.get("external") or sender.same_workspace is False or sender.is_guest or place.shared:
        raise Held("1", "external")
    # nobody outside reads it when Slack says so of the conversation; a DM's other side is the sender
    if not sender.same_workspace or (place.shared is None and not question.is_direct):
        raise Held("1", "workspace_unknown")
    return sender


async def _not_a_leader(source: Any, me: Identity, sender: Author, settings: Settings) -> tuple[str, ...]:
    """Line 2; returns the assistants that may be writing (2a), when the account has any."""
    handle = sender.handle.lower()
    if not handle:
        raise Held("2", "no_user_name")
    if {handle, sender.id.lower()} & set(settings.ask_for):
        raise Held("2", "on_your_list")
    if settings.only_some and not {handle, sender.id.lower()} & set(settings.only_for):
        raise Held("2", "not_on_your_list")
    assistants = tuple(a.name for a in settings.assistants if a.account == handle)
    if assistants:
        return assistants
    if not await asyncio.to_thread(directory.installed):
        if not settings.only_some:
            raise Held("2", "no_directory")
        return ()
    mine = await _my_name(source, me)
    try:
        people = await asyncio.to_thread(directory.lookup, [mine, handle])
    except directory.DirectoryError:
        raise Held("2", "directory_silent") from None
    leader = directory.held_by(mine, handle, people)
    if leader is not None:
        raise Held("2", leader.rule, height=leader.height)
    return ()


async def _my_name(source: Any, me: Identity) -> str:
    """The person's user name, as the workspace gives it for their id."""
    for user_id in sorted(me.ids):
        if re.fullmatch(r"[UW][A-Z0-9]{2,}", user_id):
            handle = (await source.who(user_id)).handle
            if handle:
                return handle
    raise Held("2", "directory_you")


async def _untouched(item: dict, source: Any, me: Identity, autos: list[_Auto]) -> tuple[Message, tuple[Message, ...]]:
    """Line 3. Returns the question and the conversation up to it."""
    ref = store.ref_from_json(item["thread_ref"])
    look = await source.look(ref, item["external_id"])
    question = next((m for m in look.messages if m.external_id == item["external_id"]), None)
    if question is None:
        raise Held("3", "question_gone")
    history = await source.since(ref, store.now() - HISTORY)
    after = {m.external_id: m for m in [*look.messages, *history]
             if m.external_id != question.external_id and m.received_at >= question.received_at}
    if any(me.is_me(m.author_id) for m in after.values()) or look.reactions:
        raise Held("3", "you_answered")
    if after:
        raise Held("3", "somebody_wrote")
    if any(me.is_me(m.author_id) and not _is_auto(m, autos) and store.now() - m.received_at < QUIET for m in history):
        raise Held("3", "you_are_writing")
    before = {m.external_id: m for m in history if m.received_at <= question.received_at}
    before[question.external_id] = question
    return question, tuple(sorted(before.values(), key=lambda m: m.received_at))


async def _now(item: dict, source: Any, me: Identity, settings: Settings, autos: list[_Auto]) -> _Now:
    """Lines 1 to 3, on what is there now. The question is read once, for all of them: a line's
    place in the order is only which reason is given first."""
    await _place(item, source)
    late: Optional[Held] = None
    try:
        question, history = await _untouched(item, source, me, autos)
    except Held as held:
        late = held
        question, history = store.item_message(item), ()
    sender = await _colleague(source, question)
    assistants = await _not_a_leader(source, me, sender, settings)
    if late is not None:
        raise late
    return _Now(question, history, sender, assistants, me)


async def _writer(now: _Now, found: Decision) -> str:
    """Line 2a by code: the name of the assistant that wrote it, "" where none writes from this
    account. Raises ``Held`` when it is the colleague's own. But for a marked message the two
    judgements say who wrote it too."""
    names, question = now.assistants, now.question
    if not names:
        return ""

    def wrote(who: str, name: str, why: str) -> str:
        found.facts["writer"] = {"who": who, "name": name, "why": why}
        return name
    marked = now.named.mark(question.author_id, question.text)
    if marked:
        return wrote("assistant", marked.name, "marked")
    seen = await _seen_marked(now)
    if seen:
        raise Held("2a", "unmarked", name=wrote("colleague", seen, "unmarked"))
    said = _introduced(question.text, names)
    if said:
        return wrote("assistant", said, "says_so")
    since = question.received_at - INTRODUCED
    for m in reversed(now.history):
        said = _introduced(m.text, names) if m.author_id == question.author_id and m.received_at >= since else ""
        if said:
            return wrote("assistant", said, "judged")
    raise Held("2a", "the_colleague", name=wrote("colleague", ", ".join(names), "no_introduction"))


def _introduced(text: str, names: tuple[str, ...]) -> str:
    return next((n for n in names if writer.introduces(text, n)), "")


async def _seen_marked(now: _Now) -> str:
    """The name in the latest marked message of this account before the question, in this
    conversation or any other the Inbox holds; "" while there was none."""
    from database import db
    author, at = now.question.author_id, now.question.received_at
    here = [m.text for m in reversed(now.history) if m.author_id == author and m.received_at < at]
    for text in [*here, *await db.inbox_author_texts(author, store.ts(at))]:
        found = now.named.mark(author, text)
        if found:
            return found.name
    return ""


def _loop(now: _Now, me: Identity, autos: list[_Auto]) -> None:
    """Line 7. An assistant's message is no person's, and any message of its account may be one."""
    # line 3 has it that the question is the newest message anyone else wrote
    if _machine(now.question):
        raise Held("7", "a_machine_wrote")
    account = now.question.author_id if now.assistants else ""
    persons = [m.received_at for m in now.history if m.author_id != account and not _machine(m)
               and not (me.is_me(m.author_id) and _is_auto(m, autos))]
    if any(not persons or a.at >= max(persons) for a in autos):
        raise Held("7", "answered_already")


# ── lines 4 to 6 ─────────────────────────────────────────────────────────────

def _plain_question(m: Message) -> None:
    """Line 4, what code can tell."""
    from channels.egress_redactor import redact_text
    if m.extra.get("attached"):
        raise Held("4", "attached")
    if _STEERS.search(m.text):
        raise Held("4", "steers")
    if redact_text(m.text) != m.text:
        raise Held("4", "subject", subject="security_incident_credentials")
    asks = re.findall(r"？[?？]*|\?[?？]*(?![A-Za-z0-9_=&/])", re.sub(r"https?://\S+", " ", m.text))
    if len(m.text) > MESSAGE_CHARS or len(asks) > 1:
        raise Held("4", "asks", asks="several")


async def _asked(turn: questions.Turn, question: Message, found: Decision) -> tuple[str, list[str]]:
    _plain_question(question)
    a = await questions.asked(turn)
    if a is None:
        raise Held("4", "no_judgement")
    found.facts["asked"] = {k: a[k] for k in ("reasoning", "asks", "question")}
    if a["steers"] is not False:
        raise Held("4", "steers")
    if a["asks"] != "one_fact":
        raise Held("4", "asks", asks=a["asks"])
    if a["subjects"]:
        raise Held("4", "subject", subject=a["subjects"][0])
    if a["emotional"] is not False:
        raise Held("4", "emotional")
    if a["clear"] is not True or not a["question"].strip():
        raise Held("4", "unclear")
    return a["question"], [s for s in a["searches"] if s.strip()][:3]


async def _answer(turn: questions.Turn, question: str, given: list[Fact], assistant: str,
                  sign: bool, found: Decision) -> None:
    """Line 5: the reply is the one source the model named by its number."""
    from channels.egress_redactor import redact_text
    if not given:
        raise Held("5", "no_source")
    a = await questions.choose(turn, question, given)
    if a is None:
        raise Held("5", "no_judgement")
    if a["answerable"] is not True:
        raise Held("5", "no_source")
    fact = {f"s{n}": f for n, f in enumerate(given, 1)}.get(a["source"].strip())
    if fact is None:
        raise Held("5", "not_in_source")
    body = fact.text.strip()
    day = sources.moving_day(body)
    if day:
        raise Held("5", "moving_day", what=day)
    if _NOT_PLAIN.search(_LINK_MARK.sub(" ", body)):
        raise Held("5", "not_plain")
    wide = bool(re.search(r"[\u3040-\u30ff\u4e00-\u9fff]", body))
    if assistant:
        body = f"{assistant}{'，' if wide else ', '}{body}"
    if redact_text(body) != body:
        raise Held("5", "not_plain")
    lang = str(a["lang"]).lower()[:2]
    found.facts["lang"] = lang if lang in SIGNS else "zh" if wide else "en"
    found.text = f"{body}\n{SIGNS[found.facts['lang']]}" if sign else body
    found.sources = [fact]


async def _judged(turn: questions.Turn, found: Decision) -> None:
    """Line 6 (and who wrote it, for 2a)."""
    one, two = await asyncio.gather(questions.agrees(turn, found.text, found.sources),
                                    questions.refuses(turn, found.text, found.sources))
    found.facts["judged"] = [one and {k: one[k] for k in ("verdict", "reasoning")},
                             two and {k: two[k] for k in ("verdict", "objections")}]
    if one is None or two is None:
        raise Held("6", "no_judgement")
    if turn.assistant and not (one.get("writer") == two.get("writer") == "assistant"):
        found.facts["writer"].update(who="colleague", why="not_sure")
        raise Held("2a", "the_colleague", name=turn.assistant)
    if one["verdict"] != "yes" or two["verdict"] != "nothing_found" or two["objections"]:
        why = "; ".join(two["objections"]) if two["objections"] or two["verdict"] != "nothing_found" else one["reasoning"]
        raise Held("6", "doubt", why=" ".join(why.split())[:300])


async def _corrections(author_id: str) -> tuple[str, ...]:
    """What the person said of earlier messages of this account."""
    from bot_plugins.inbox.ask import said
    from database import db
    out = []
    for row in await db.inbox_auto_corrected():
        item = await db.inbox_get_item(row["item_id"])
        who = (json.loads(row["facts"] or "{}").get("writer") or {}).get("corrected")
        if item is not None and item["author_id"] == author_id and who in ("assistant", "colleague"):
            out.append(said(f"written by the {who}", item["received_at"], item["excerpt"], limit=400))
    return tuple(out[:CORRECTIONS])


# ── the two ways through ─────────────────────────────────────────────────────

async def decide(item: dict, source: Any, me: Identity, settings: Settings, found: Decision) -> None:
    """Every line for a new item; what was found on the way is in *found*. Raises ``Held``."""
    ref = store.ref_from_json(item["thread_ref"])
    everywhere = await _automatic(item["source_id"])
    autos = _here(everywhere, ref)
    now = await _now(item, source, me, settings, autos)
    found.facts.update(question_sha=_sha(now.question.text), sender=now.sender.handle)
    assistant = await _writer(now, found)
    turn = questions.Turn(item["id"], now.history, now.question.external_id, me, named=now.named)
    question, searches = await _asked(turn, now.question, found)
    mine = [m for m in now.history if me.is_me(m.author_id)]
    given = await sources.gather(source, mine, question, searches, settings, guest=now.sender.is_guest is not False,
                                 automatic=lambda m: _is_auto(m, everywhere))
    await _answer(turn, question, given, assistant, settings.sign, found)
    if assistant and found.facts["writer"]["why"] != "marked":
        turn = replace(turn, assistant=assistant, corrections=await _corrections(now.question.author_id))
    await _judged(turn, found)
    _loop(now, me, autos)
    thread = await source.thread(ref)
    if thread.target is None:
        raise Held("3", "cannot_send")
    found.facts["target_sha"] = target_sha(thread.target, ref)


async def still(item: dict, row: dict, source: Any, me: Identity, settings: Settings) -> None:
    """The last look before a send: lines 1, 2, 3, 5 and 7 on what is there now. Raises ``Held``."""
    was = json.loads(row["facts"] or "{}")
    autos = _here(await _automatic(item["source_id"]), store.ref_from_json(item["thread_ref"]))
    now = await _now(item, source, me, settings, autos)
    if _sha(now.question.text) != was.get("question_sha"):
        raise Held("3", "question_changed")
    before = was.get("writer") or {}
    if bool(now.assistants) != bool(before):
        raise Held("2", "settings_changed")
    again = Decision()
    await _writer(now, again)
    # another name, or a mark that is none any more: this was not what was decided
    if before and (before.get("name"), before.get("why") == "marked") != (
            again.facts["writer"]["name"], again.facts["writer"]["why"] == "marked"):
        raise Held("2", "settings_changed")
    for fact in [Fact.read(f) for f in json.loads(row["sources"] or "[]")]:
        if not await sources.opens_again(fact, source, me, settings):
            raise Held("5", "source_changed", what=fact.label[:80])
    _loop(now, me, autos)
