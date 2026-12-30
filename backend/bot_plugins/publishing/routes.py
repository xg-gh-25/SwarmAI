"""``/api/social/{platform}``: the publishing Bot (docs/design/2026-12-29-publishing-bot.md,
"Routes"). Thin: what a route does is ``bot_plugins.publishing.service``.

Drafts, settings and readers' comments are the person's: only they and an owner's chat session
read them (403 for anyone else), and a picture or the film also opens with the ``k`` those two
were given (``service.media_key``), since a browser loads it without a caller key. Every change
needs the person (``require_person``, 403), except the ones marked ``_person_or_chat``, which an
owner's chat session may also make: editing a note, adding a finished film, adding a topic. A
chat's text is checked as a model's; the person's own for the limits and the banned words. Where
the Bot does not run (``service.need_here``) every change is a 409 ``not_here``.

A change answers with what it changed: the settings, the note (whole, with its comments), the
topic, the comment, the finding, the run or the window's state. A refusal's ``detail`` is
``{"code", "message", "params"}``, with ``field`` for a value that cannot be taken: 404 for
what is not there, 409 for the state it is in, 422 for a value. A body of another shape is the
app's 400 ``VALIDATION_FAILED``, as everywhere.

A picture and the film are files the store finds from the note's id; no path is ever taken from
a request, except the film a person or a chat hands over (``POST /notes``), which is copied.
"""
from __future__ import annotations

import hmac
import logging
import re
from typing import Any, Awaitable, Literal, Optional

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from starlette.datastructures import UploadFile

from core import caller_identity, executors
from bot_plugins.publishing import service
from bot_plugins.publishing.codes import PROBLEMS
from bot_plugins.publishing.store import DRAFT_CHARS, Invalid, NotFound, Store, StoreError

router = APIRouter(prefix="/api/social/{platform}", tags=["social"])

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


def _store(platform: str) -> Store:
    try:
        return Store(platform)
    except KeyError:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "no such platform",
                                                     "params": {}}) from None


def _reads(request: Request) -> None:
    caller_identity.is_person_or_chat(caller_identity.of_request(request), "reading the publishing Bot")


def _opens(note_id: str, request: Request, store: Store = Depends(_store),
           k: str = Query(default="", max_length=64)) -> None:
    """The guard of a picture and the film."""
    if not hmac.compare_digest(k.encode(), service.media_key(store, note_id).encode()):
        _reads(request)


def _person_or_chat(request: Request, store: Store = Depends(_store)) -> bool:
    by_person = caller_identity.is_person_or_chat(caller_identity.of_request(request), "changing the publishing Bot")
    _runs_here(store)
    return by_person


def _person(request: Request, store: Store = Depends(_store)) -> None:
    caller_identity.require_person(caller_identity.of_request(request), "changing the publishing Bot")
    _runs_here(store)


def _runs_here(store: Store) -> None:
    try:
        service.need_here(store)
    except StoreError as exc:
        raise _refusal(exc) from None


def _refusal(exc: Exception) -> HTTPException:
    """What was refused, as an HTTP answer. The parts that draw and drive the window raise their
    own errors with a ``code``; any other error is a bug and stays one."""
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


async def _done(work: Awaitable[Any]) -> Any:
    try:
        return await work
    except Exception as exc:
        raise _refusal(exc) from None


def _io(fn, *args) -> Awaitable[Any]:
    return executors.run_in("io", fn, *args)


# ── the page and its settings ──

@router.get("", dependencies=[Depends(_reads)])
async def get_overview(store: Store = Depends(_store)) -> dict:
    return await _done(_io(service.overview, store))


@router.post("/setup", dependencies=[Depends(_person)])
async def setup(store: Store = Depends(_store), body: Any = Body(...)) -> dict:
    return await _done(_io(lambda: store.save_settings(body, first=True)))


@router.put("/settings", dependencies=[Depends(_person)])
async def put_settings(store: Store = Depends(_store), body: Any = Body(...)) -> dict:
    return await _done(_io(lambda: store.save_settings(body, first=False)))


# ── notes ──

@router.get("/notes/{note_id}", dependencies=[Depends(_reads)])
async def get_note(note_id: str, store: Store = Depends(_store)) -> dict:
    return await _done(_io(service.note_view, store, note_id))


@router.get("/notes/{note_id}/pages/{n}", response_class=Response, dependencies=[Depends(_opens)])
async def get_page(note_id: str, n: int, store: Store = Depends(_store),
                   if_none_match: Optional[str] = Header(default=None)) -> Response:
    got = await _done(_io(store.picture, note_id, n))
    if got is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "no such page", "params": {}})
    data, etag = got
    # asked again each time: a page is drawn anew under the same address
    headers = {"ETag": etag, "Cache-Control": "private, no-cache", "X-Content-Type-Options": "nosniff"}
    if etag in [t.strip().removeprefix("W/") for t in (if_none_match or "").split(",")]:
        return Response(status_code=304, headers=headers)
    return Response(data, media_type="image/png", headers=headers)


@router.get("/notes/{note_id}/film", response_class=FileResponse, dependencies=[Depends(_opens)])
async def get_film(note_id: str, store: Store = Depends(_store)) -> FileResponse:
    file = await _done(_io(store.film, note_id))
    if file is None:
        raise HTTPException(status_code=404, detail={"code": "not_found", "message": "no film", "params": {}})
    return FileResponse(file, media_type="video/mp4",       # answers ranges
                        headers={"Cache-Control": "private", "X-Content-Type-Options": "nosniff"})


class NoteEdit(BaseModel):
    title: Optional[str] = Field(None, max_length=200)
    body: Optional[str] = Field(None, max_length=10_000)
    tags: Optional[list[str]] = Field(None, max_length=30)
    cards: Optional[list[dict]] = Field(None, max_length=40)
    #: the note's ``edited_at`` the writer saw; required, null before the first edit
    edited_at: Optional[str] = Field(..., max_length=64)


def _tags(tags: list[str]) -> list[str]:
    return list(dict.fromkeys(t for t in (x.strip().lstrip("#").strip()[:40] for x in tags) if t))


@router.put("/notes/{note_id}")
async def put_note(note_id: str, body: NoteEdit, store: Store = Depends(_store),
                   by_person: bool = Depends(_person_or_chat)) -> dict:
    changes = {k: v for k, v in body.model_dump(exclude={"edited_at"}).items() if v is not None}
    if "tags" in changes:
        changes["tags"] = _tags(changes["tags"])
    return await _done(service.edit_note(store, note_id, changes, edited_at=body.edited_at, by_person=by_person))


class FilmIn(BaseModel):
    kind: Literal["film"]
    file: str = Field(..., max_length=4096)
    cover: str = Field(..., max_length=4096)
    line: str = Field(..., max_length=40)
    title: str = Field(..., max_length=200)
    body: str = Field(..., max_length=10_000)
    tags: list[str] = Field(default_factory=list, max_length=30)


@router.post("/notes")
async def post_note(body: FilmIn, store: Store = Depends(_store),
                    by_person: bool = Depends(_person_or_chat)) -> dict:
    fields = {"line": body.line, "title": body.title.strip(), "body": body.body.strip(), "tags": _tags(body.tags)}
    return await _done(service.add_film(store, fields, file=body.file, cover=body.cover, by_person=by_person))


class StateIn(BaseModel):
    to: Literal["ready", "dropped", "published"]
    #: the state the person saw: "not now" on a page that is a moment old must not take back a
    #: post that was just seen to be out
    seen: Optional[Literal["ready", "uploading", "published", "rejected", "dropped"]] = None


@router.post("/notes/{note_id}/state", dependencies=[Depends(_person)])
async def post_state(note_id: str, body: StateIn, store: Store = Depends(_store)) -> dict:
    return await _done(service.set_note_state(store, note_id, body.to, seen=body.seen))


# ── the window ──

@router.post("/notes/{note_id}/upload", dependencies=[Depends(_person)])
async def post_upload(note_id: str, store: Store = Depends(_store)) -> dict:
    return await _done(service.start_upload(store, note_id))


@router.post("/window/{what}", dependencies=[Depends(_person)])
async def post_window(what: Literal["open", "front", "read"], store: Store = Depends(_store)) -> dict:
    return await _done(service.window(store, "home" if what == "open" else what))


# ── numbers ──

@router.post("/notes/{note_id}/reads/screenshot", dependencies=[Depends(_person)])
async def post_screenshot(note_id: str, request: Request, store: Store = Depends(_store)) -> dict:
    """Multipart, 1 to 4 files ``pictures``: what they say, for the person to confirm."""
    bad = HTTPException(status_code=422, detail={
        "code": "invalid", "field": "pictures", "message": "1 to 4 pictures of at most 15 MB", "params": {}})
    said = request.headers.get("content-length", "")
    if not said.isdigit() or int(said) > MAX_PICTURES * MAX_PICTURE + 100_000:
        raise bad           # before the form is written to disk
    async with request.form(max_files=MAX_PICTURES, max_fields=1) as form:
        sent = [f for f in form.getlist("pictures") if isinstance(f, UploadFile)]
        if not sent or any((f.size or 0) > MAX_PICTURE for f in sent):
            raise bad
        pictures = [await f.read() for f in sent]
    return await _done(service.read_pictures(store, note_id, pictures))


class Numbers(BaseModel):
    model_config = ConfigDict(extra="forbid")       # a number under another name is never dropped silently
    shown: Optional[StrictInt] = None
    #: a fraction: 0.12 for 12 %
    cover_rate: Optional[float] = None
    views: Optional[StrictInt] = None
    likes: Optional[StrictInt] = None
    collects: Optional[StrictInt] = None
    comments: Optional[StrictInt] = None
    shares: Optional[StrictInt] = None
    follows: Optional[StrictInt] = None


class ReadsIn(BaseModel):
    """What the screenshot route answers, as the person corrected it."""
    model_config = ConfigDict(extra="forbid")
    found: Numbers = Field(default_factory=Numbers)
    comments: list[str] = Field(default_factory=list, max_length=100)
    how: Literal["screenshot", "person"] = "person"


@router.post("/notes/{note_id}/reads", dependencies=[Depends(_person)])
async def post_reads(note_id: str, body: ReadsIn, store: Store = Depends(_store)) -> dict:
    return await _done(service.add_numbers(store, note_id, body.found.model_dump(), body.comments, body.how))


# ── topics, making, comments, findings ──

class TopicIn(BaseModel):
    line: str = Field(..., max_length=40)
    title: str = Field(..., min_length=1, max_length=120)
    claim: str = Field("", max_length=600)
    sources: list[str] = Field(default_factory=list, max_length=20)


@router.post("/topics", dependencies=[Depends(_person_or_chat)])
async def post_topic(body: TopicIn, store: Store = Depends(_store)) -> dict:
    return await _done(_io(service.add_topic, store, body.model_dump()))


class TopicPatch(BaseModel):
    state: Optional[Literal["open", "next", "dropped"]] = None
    #: the topic it goes before; null for the end; absent: it stays where it is
    before: Optional[str] = Field(None, max_length=40)


@router.patch("/topics/{topic_id}", dependencies=[Depends(_person)])
async def patch_topic(topic_id: str, body: TopicPatch, store: Store = Depends(_store)) -> dict:
    return await _done(_io(service.patch_topic, store, topic_id, body.model_dump(exclude_unset=True)))


class MakeIn(BaseModel):
    topic_id: Optional[str] = Field(None, max_length=40)


@router.post("/make", dependencies=[Depends(_person)])
async def post_make(body: MakeIn = MakeIn(), store: Store = Depends(_store)) -> dict:
    return await _done(service.make_now(store, by="person", topic_id=body.topic_id))


class CommentPatch(BaseModel):
    state: Optional[Literal["open", "answered", "ignored"]] = None
    draft: Optional[str] = Field(None, max_length=DRAFT_CHARS)


@router.patch("/comments/{comment_id}", dependencies=[Depends(_person)])
async def patch_comment(comment_id: str, body: CommentPatch, store: Store = Depends(_store)) -> dict:
    return await _done(_io(service.patch_comment, store, comment_id, body.model_dump(exclude_none=True)))


@router.post("/comments/{comment_id}/topic", dependencies=[Depends(_person)])
async def post_comment_topic(comment_id: str, store: Store = Depends(_store)) -> dict:
    return await _done(_io(service.comment_topic, store, comment_id))


class FindingPatch(BaseModel):
    state: Literal["applied", "withdrawn", "declined"]


@router.patch("/findings/{finding_id}", dependencies=[Depends(_person)])
async def patch_finding(finding_id: str, body: FindingPatch, store: Store = Depends(_store)) -> dict:
    return await _done(_io(service.patch_finding, store, finding_id, body.state))
