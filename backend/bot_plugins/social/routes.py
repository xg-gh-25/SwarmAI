"""``/api/social``: the Social Bot (docs/design/2026-12-31-social-bot.md, "Routes"). Thin: what a route does is
``service``, and ``posts`` for one post.

Topics, posts, settings and readers' comments are the person's: only they and an owner's chat session read them
(403 for anyone else), and a picture or the film also opens with the ``k`` those two were given
(``posts.media_key``), since a browser loads it without a caller key. Every change needs the person
(``_person``, 403), except the ones marked ``_person_or_chat``: editing a post, adding a finished film, adding a
topic. The settings are the person's too: a chat they are in may prepare a change of them (``POST /settings/change``),
which is written once they approved it on its card (``asked``, ``core.approved_change``). A chat's text is checked as a model's; the person's own for the limits and the banned words. Where the Bot
does not run every change is a 409 ``not_here``.

A change answers with what it changed. A refusal's ``detail`` is ``{"code", "message", "params"}``, with ``field``
for a value that cannot be taken: 404 for what is not there, 409 for the state it is in, 422 for a value. A body of
another shape, one with a field nobody knows among them, is the app's 400 ``VALIDATION_FAILED``, as everywhere.

No path is ever taken from a request, except the film a person or a chat hands over (``POST …/notes``), which is
copied. The routes with a fixed word come before ``/{channel}``; no channel has such an id (``channels``).
"""
from __future__ import annotations

import hmac
import logging
import re
from typing import Annotated, Any, Awaitable, Literal, Optional

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from starlette.datastructures import UploadFile

from bot_plugins.social import asked, posts, service
from bot_plugins.social.codes import PROBLEMS
from bot_plugins.social.notes import ChannelStore, Invalid, NotFound, StoreError
from bot_plugins.social.store import Social
from core import approved_change, caller_identity, executors

router = APIRouter(prefix="/api/social", tags=["social"])

MAX_PICTURES = 4
MAX_PICTURE = 15 * 1024 ** 2


class _NoKey(logging.Filter):
    """The key in a picture's address does not go into the server's access log."""

    def filter(self, record: logging.LogRecord) -> bool:
        args = record.args
        if isinstance(args, tuple) and len(args) > 2 and str(args[2]).startswith("/api/social/"):
            record.args = (*args[:2], re.sub(r"([?&]k=)[^&]*", r"\1-", str(args[2])), *args[3:])
        return True


logging.getLogger("uvicorn.access").addFilter(_NoKey())


# ── who asks, and what is refused ──

def _social() -> Social:
    return Social()


def _store(channel: str, social: Social = Depends(_social)) -> ChannelStore:
    try:
        return social.notes(channel)
    except KeyError:
        raise _gone("no such channel") from None


def _gone(message: str) -> HTTPException:
    return HTTPException(status_code=404, detail={"code": "not_found", "message": message, "params": {}})


def _reads(request: Request) -> None:
    caller_identity.is_person_or_chat(caller_identity.of_request(request), "reading the Social Bot")


def _opens(note_id: str, request: Request, store: ChannelStore = Depends(_store),
           k: str = Query(default="", max_length=64)) -> None:
    """The guard of a picture and the film."""
    if not hmac.compare_digest(k.encode(), posts.media_key(store, note_id).encode()):
        _reads(request)


def _runs_here() -> None:
    try:
        service.need_here()
    except StoreError as exc:
        raise _refusal(exc) from None


def _person_or_chat(request: Request) -> bool:
    by_person = caller_identity.is_person_or_chat(caller_identity.of_request(request), "changing the Social Bot")
    _runs_here()
    return by_person


def _person(request: Request) -> None:
    caller_identity.require_person(caller_identity.of_request(request), "changing the Social Bot")
    _runs_here()


_SETTINGS = "changing the Social Bot"
#: what a chat runs in place of the page's own save
CHANGE = '"$SWARM_BACKEND_BIN" py -m bot_plugins.social.cli settings change --file <json|->'


def _person_settings(request: Request) -> None:
    caller = caller_identity.of_request(request)
    try:
        caller_identity.require_person(caller, _SETTINGS)
    except caller_identity.NotThePerson as exc:
        if caller.kind == "agent" and not caller.restricted:
            raise caller_identity.CallerRefused(f"{exc}. A chat asks them for it, on a card with the exact change: {CHANGE}") from None
        raise
    _runs_here()


async def _asking_chat(request: Request) -> str:
    session = await approved_change.asking_chat(caller_identity.of_request(request), _SETTINGS)
    _runs_here()
    return session


def _refusal(exc: Exception) -> HTTPException:
    """What was refused, as an HTTP answer. The parts that draw and drive the window raise their own errors
    with a ``code``; any other error is a bug and stays one."""
    code = getattr(exc, "code", None)
    if not isinstance(code, str):
        raise exc
    params = dict(getattr(exc, "params", None) or {})
    # a card that cannot be drawn is a value of the request, as what the store calls Invalid
    value = isinstance(exc, Invalid) or (not isinstance(exc, StoreError) and code in PROBLEMS)
    status = 404 if isinstance(exc, NotFound) else 422 if value else 409
    detail = {"code": code, "message": str(exc) if isinstance(exc, StoreError) else code, "params": params}
    if "field" in params:
        detail["field"] = params.pop("field")
    return HTTPException(status_code=status, detail=detail)


async def _done(work: "Awaitable[Any]") -> Any:
    try:
        return await work
    except Exception as exc:
        raise _refusal(exc) from None


def _io(fn, *args) -> "Awaitable[Any]":
    return executors.run_in("io", fn, *args)


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")       # a field nobody knows is never dropped silently


# ── what all channels share ──

@router.get("", dependencies=[Depends(_reads)])
async def get_overview(social: Social = Depends(_social)) -> dict:
    return await _done(_io(service.overview, social))


@router.post("/move", dependencies=[Depends(_person)])
async def post_move(social: Social = Depends(_social)) -> dict:
    return await _done(service.move_again(social))


@router.post("/setup", dependencies=[Depends(_person)])
async def post_setup(social: Social = Depends(_social), body: Any = Body(...)) -> dict:
    return await _done(_io(service.set_up, social, body))


@router.put("/settings", dependencies=[Depends(_person_settings)])
async def put_settings(social: Social = Depends(_social), body: Any = Body(...)) -> dict:
    return await _done(_io(lambda: social.save_settings(body, first=False)))


class ChangeIn(_Strict):
    """Only the fields that change; ``channels``: a platform's own, by its id."""
    shared: "Optional[dict[str, Any]]" = None
    channels: "dict[str, dict[str, Any]]" = Field(default_factory=dict, max_length=40)


@router.post("/settings/change")
async def post_change(body: ChangeIn, session: str = Depends(_asking_chat), social: Social = Depends(_social)) -> dict:
    return await _done(_io(asked.prepare, session, social, body.shared, body.channels))


class TopicIn(_Strict):
    line: str = Field(..., max_length=40)
    title: str = Field(..., min_length=1, max_length=120)
    claim: str = Field("", max_length=600)
    sources: "list[str]" = Field(default_factory=list, max_length=20)


@router.post("/topics", dependencies=[Depends(_person_or_chat)])
async def post_topic(body: TopicIn, social: Social = Depends(_social)) -> dict:
    return await _done(_io(service.add_topic, social, body.model_dump()))


class TopicPatch(_Strict):
    next: bool = False
    out: bool = False
    #: the topic it goes before; null for the end; absent: it stays where it is
    before: Optional[str] = Field(None, max_length=40)
    not_before: Optional[str] = Field(None, max_length=10)
    channels: "Optional[list[str]]" = Field(None, max_length=40)
    at: "dict[str, Literal['open', 'dropped']]" = Field(default_factory=dict, max_length=40)


@router.patch("/topics/{topic_id}", dependencies=[Depends(_person)])
async def patch_topic(topic_id: str, body: TopicPatch, social: Social = Depends(_social)) -> dict:
    return await _done(_io(service.patch_topic, social, topic_id, body.model_dump(exclude_unset=True)))


class AnswersIn(_Strict):
    answers: "dict[str, Optional[str]]" = Field(default_factory=dict, max_length=20)
    #: "write with this": the person waits for no other question
    write: bool = False


@router.put("/topics/{topic_id}/answers", dependencies=[Depends(_person)])
async def put_answers(topic_id: str, body: AnswersIn, social: Social = Depends(_social)) -> dict:
    return await _done(service.answer_topic(social, topic_id, body.answers, write=body.write))


class CoreIn(_Strict):
    #: the core's version the person saw; null (or 0) when there was none
    version: Optional[StrictInt] = Field(...)
    blocks: "list[dict]" = Field(..., max_length=100)


@router.put("/topics/{topic_id}/core", dependencies=[Depends(_person)])
async def put_core(topic_id: str, body: CoreIn, social: Social = Depends(_social)) -> dict:
    return await _done(_io(service.edit_core, social, topic_id, body.version, body.blocks))


class MakeIn(_Strict):
    topic_id: Optional[str] = Field(None, max_length=40)
    channels: "Optional[list[str]]" = Field(None, max_length=40)
    remark: Optional[str] = Field(None, max_length=service.REMARK_CHARS)


@router.post("/make", dependencies=[Depends(_person)])
async def post_make(body: MakeIn = MakeIn(), social: Social = Depends(_social)) -> dict:
    return await _done(service.make_now(social, by="person", topic_id=body.topic_id, channels=body.channels,
                                        remark=(body.remark or "").strip() or None))


# ── one channel ──

@router.get("/{channel}", dependencies=[Depends(_reads)])
async def get_channel(store: ChannelStore = Depends(_store)) -> dict:
    return await _done(_io(service.channel_view, store))


@router.put("/{channel}/settings", dependencies=[Depends(_person_settings)])
async def put_channel_settings(store: ChannelStore = Depends(_store), body: Any = Body(...)) -> dict:
    return await _done(service.save_channel(store, body))


@router.get("/{channel}/notes/{note_id}", dependencies=[Depends(_reads)])
async def get_note(note_id: str, store: ChannelStore = Depends(_store)) -> dict:
    return await _done(_io(posts.view, store, note_id))


@router.get("/{channel}/notes/{note_id}/pages/{n}", response_class=Response, dependencies=[Depends(_opens)])
async def get_page(note_id: str, n: int, store: ChannelStore = Depends(_store),
                   if_none_match: Optional[str] = Header(default=None)) -> Response:
    got = await _done(_io(store.picture, note_id, n))
    if got is None:
        raise _gone("no such page")
    data, etag = got
    # asked again each time: a page is drawn anew under the same address
    headers = {"ETag": etag, "Cache-Control": "private, no-cache", "X-Content-Type-Options": "nosniff"}
    if etag in [t.strip().removeprefix("W/") for t in (if_none_match or "").split(",")]:
        return Response(status_code=304, headers=headers)
    return Response(data, media_type="image/png", headers=headers)


@router.get("/{channel}/notes/{note_id}/film", response_class=FileResponse, dependencies=[Depends(_opens)])
async def get_film(note_id: str, store: ChannelStore = Depends(_store)) -> FileResponse:
    file = await _done(_io(store.film, note_id))
    if file is None:
        raise _gone("no film")
    return FileResponse(file, media_type="video/mp4",       # answers ranges
                        headers={"Cache-Control": "private", "X-Content-Type-Options": "nosniff"})


class NoteEdit(_Strict):
    title: Optional[str] = Field(None, max_length=200)
    body: Optional[str] = Field(None, max_length=10_000)
    tags: "Optional[list[str]]" = Field(None, max_length=30)
    cards: "Optional[list[dict]]" = Field(None, max_length=40)
    posts: "Optional[list[Annotated[str, Field(max_length=10_000)]]]" = Field(None, min_length=1, max_length=6)
    #: the post's ``edited_at`` the writer saw; required, null before the first edit
    edited_at: Optional[str] = Field(..., max_length=64)


def _tags(tags: "list[str]") -> "list[str]":
    return list(dict.fromkeys(t for t in (x.strip().lstrip("#").strip()[:40] for x in tags) if t))


@router.put("/{channel}/notes/{note_id}")
async def put_note(note_id: str, body: NoteEdit, store: ChannelStore = Depends(_store),
                   by_person: bool = Depends(_person_or_chat)) -> dict:
    changes = {k: v for k, v in body.model_dump(exclude={"edited_at"}).items() if v is not None}
    if "tags" in changes:
        changes["tags"] = _tags(changes["tags"])
    return await _done(posts.edit(store, note_id, changes, edited_at=body.edited_at, by_person=by_person))


class FilmIn(_Strict):
    kind: Literal["film"]
    file: str = Field(..., max_length=4096)
    cover: str = Field(..., max_length=4096)
    line: str = Field(..., max_length=40)
    title: str = Field(..., max_length=200)
    body: str = Field(..., max_length=10_000)
    tags: "list[str]" = Field(default_factory=list, max_length=30)


@router.post("/{channel}/notes")
async def post_note(body: FilmIn, store: ChannelStore = Depends(_store), by_person: bool = Depends(_person_or_chat)) -> dict:
    fields = {"line": body.line, "title": body.title.strip(), "body": body.body.strip(), "tags": _tags(body.tags)}
    return await _done(posts.add_film(store, fields, file=body.file, cover=body.cover, by_person=by_person))


class StateIn(_Strict):
    to: Literal["ready", "dropped", "published"]
    #: the state the person saw: "not now" on a page that is a moment old must not take back a post that was
    #: just seen to be out
    seen: Optional[Literal["ready", "uploading", "published", "rejected", "dropped"]] = None


@router.post("/{channel}/notes/{note_id}/state", dependencies=[Depends(_person)])
async def post_state(note_id: str, body: StateIn, store: ChannelStore = Depends(_store)) -> dict:
    return await _done(posts.set_state(store, note_id, body.to, seen=body.seen))


class SentIn(_Strict):
    n: StrictInt = 0
    url: Optional[str] = Field(None, max_length=2000)


@router.post("/{channel}/notes/{note_id}/sent", dependencies=[Depends(_person)])
async def post_sent(note_id: str, body: SentIn, store: ChannelStore = Depends(_store)) -> dict:
    return await _done(posts.sent(store, note_id, body.n, (body.url or "").strip() or None))


@router.post("/{channel}/notes/{note_id}/reveal", dependencies=[Depends(_person)])
async def post_reveal(note_id: str, store: ChannelStore = Depends(_store)) -> dict:
    return await _done(_io(posts.reveal, store, note_id))


@router.post("/{channel}/notes/{note_id}/upload", dependencies=[Depends(_person)])
async def post_upload(note_id: str, store: ChannelStore = Depends(_store)) -> dict:
    return await _done(posts.upload(store, note_id))


@router.post("/{channel}/window/{what}", dependencies=[Depends(_person)])
async def post_window(what: Literal["open", "front", "read"], store: ChannelStore = Depends(_store)) -> dict:
    return await _done(posts.window(store, "home" if what == "open" else what))


# ── its numbers, comments and findings ──

@router.post("/{channel}/notes/{note_id}/reads/screenshot", dependencies=[Depends(_person)])
async def post_screenshot(note_id: str, request: Request, store: ChannelStore = Depends(_store)) -> dict:
    """Multipart, 1 to 4 files ``pictures``: what they say, for the person to confirm."""
    bad = HTTPException(status_code=422, detail={
        "code": "invalid", "field": "pictures", "message": "1 to 4 pictures of at most 15 MB", "params": {}})
    said = request.headers.get("content-length", "")
    if not said.isdigit() or int(said) > MAX_PICTURES * MAX_PICTURE + 100_000:
        raise bad           # before the form is written to disk
    async with request.form(max_files=MAX_PICTURES, max_fields=1) as form:
        files = [f for f in form.getlist("pictures") if isinstance(f, UploadFile)]
        if not files or any((f.size or 0) > MAX_PICTURE for f in files):
            raise bad
        pictures = [await f.read() for f in files]
    return await _done(posts.read_pictures(store, note_id, pictures))


class Numbers(_Strict):
    shown: Optional[StrictInt] = None
    #: a fraction: 0.12 for 12 %
    cover_rate: Optional[float] = None
    views: Optional[StrictInt] = None
    likes: Optional[StrictInt] = None
    collects: Optional[StrictInt] = None
    comments: Optional[StrictInt] = None
    shares: Optional[StrictInt] = None
    follows: Optional[StrictInt] = None


class ReadsIn(_Strict):
    """What the screenshot route answers, as the person corrected it."""
    found: Numbers = Field(default_factory=Numbers)
    comments: "list[str]" = Field(default_factory=list, max_length=100)
    how: Literal["screenshot", "person"] = "person"


@router.post("/{channel}/notes/{note_id}/reads", dependencies=[Depends(_person)])
async def post_reads(note_id: str, body: ReadsIn, store: ChannelStore = Depends(_store)) -> dict:
    return await _done(posts.add_numbers(store, note_id, body.found.model_dump(), body.comments, body.how))


class CommentPatch(_Strict):
    state: Literal["open", "answered", "ignored"]


@router.patch("/{channel}/comments/{comment_id}", dependencies=[Depends(_person)])
async def patch_comment(comment_id: str, body: CommentPatch, store: ChannelStore = Depends(_store)) -> dict:
    return await _done(_io(posts.patch_comment, store, comment_id, body.state))


@router.post("/{channel}/comments/{comment_id}/topic", dependencies=[Depends(_person)])
async def post_comment_topic(comment_id: str, store: ChannelStore = Depends(_store)) -> dict:
    return await _done(_io(lambda: service.topic_view(store.social, posts.comment_topic(store, comment_id))))


class FindingPatch(_Strict):
    state: Literal["applied", "withdrawn", "declined"]


@router.patch("/{channel}/findings/{finding_id}", dependencies=[Depends(_person)])
async def patch_finding(finding_id: str, body: FindingPatch, store: ChannelStore = Depends(_store)) -> dict:
    return await _done(_io(posts.patch_finding, store, finding_id, body.state))
