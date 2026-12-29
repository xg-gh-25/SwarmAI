"""Canvas review: the versions of a session's outputs and the comments on them (contract:
docs/design/2026-12-27-canvas-review-in-place.md §6; stores: core/output_versions,
core/canvas_comments).

    GET    /api/canvas/session/{sid}/versions?path=        newest first
    GET    /api/canvas/versions/{id}/content               415 when not text
    GET    /api/canvas/versions/{id}/raw                   headers of /workspace/file/raw
    POST   /api/canvas/versions/{id}/restore               409 when the file changed
    GET    /api/canvas/session/{sid}/comments
    POST   /api/canvas/session/{sid}/comments              create, or change a pending one
    DELETE /api/canvas/session/{sid}/comments/{id}
    POST   /api/canvas/session/{sid}/comments/sent         the message with them left
    POST   /api/canvas/session/{sid}/comments/clear        drop the settled ones
    GET    /api/canvas/session/{sid}/messages/{client_id}  did the message leave
    GET    /api/canvas/pictures/{sha256}                   a picture sent in a chat
    POST   /api/canvas/pictures                            a chat picture as a file: its path

What may be read is GET /workspace/file's rule (``workspace_api.readable_path``) on the
version's own file: a version outside the home folder needs the ``session_id`` that
surfaced it, and one that only the person's key opens has no versions; the person may comment on
it all the same. What may be written back is PUT /workspace/file's
(``workspace_api.restorable_path``), without the files outside the workspace. A write with
no caller is refused by the middleware (401), as everywhere. The comments are the person's
words, sent as theirs, so only the person changes them (``require_person``: 403 for an
agent or a job). Every store call runs on the ``canvas_session`` pool.
"""
from __future__ import annotations

import asyncio
import base64
import binascii
import logging
import mimetypes
from pathlib import Path as FsPath
from typing import Literal, Optional, Union

from fastapi import APIRouter, HTTPException, Path, Query, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator

from core import caller_identity, canvas_comments, canvas_turn, message_attachments, output_versions
from routers import workspace_api

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/canvas", tags=["canvas"])


class Anchor(BaseModel):
    """Where on the file the comment is (design §3). Lines and pages count from 1."""
    model_config = ConfigDict(extra="ignore")
    kind: Literal["text", "block", "region", "cell", "file"]
    quote: Optional[str] = Field(None, max_length=canvas_comments.MAX_TEXT)
    line_start: Optional[int] = Field(None, ge=1, le=10**9)
    line_end: Optional[int] = Field(None, ge=1, le=10**9)
    element_path: Optional[str] = Field(None, max_length=2000)
    page: Optional[int] = Field(None, ge=1, le=10**6)
    box: Optional[list[float]] = Field(None, min_length=4, max_length=4)
    #: the picture's width and height in pixels when the box was drawn: what its pixels are of
    size: Optional[tuple[int, int]] = None
    row: Optional[int] = Field(None, ge=0, le=10**9)
    column: Optional[Union[int, str]] = Field(None)
    #: the section heading above the lines, for the message that carries the comment
    heading: Optional[str] = Field(None, max_length=200)
    #: a comment made on a line of a diff: which side it is on. A removed line has no place
    #: in the file now, so it has ``old_line`` and no ``line_start``.
    diff: Optional[Literal["added", "removed", "unchanged"]] = None
    old_line: Optional[int] = Field(None, ge=1, le=10**9)

    @model_validator(mode="after")
    def _consistent(self) -> "Anchor":
        if self.line_end is not None and (self.line_start is None or self.line_end < self.line_start):
            raise ValueError("line_end needs a line_start before it")
        if self.box is not None and not all(0 <= v <= 1 for v in self.box):   # NaN fails too
            raise ValueError("box is [x, y, w, h] as fractions of the page")
        if self.size is not None and not all(1 <= v <= 10**6 for v in self.size):
            raise ValueError("size is [width, height] in pixels")
        if isinstance(self.column, str) and len(self.column) > 200:
            raise ValueError("column is too long")
        return self


class CommentIn(BaseModel):
    """What the app sets. The rest of a Comment (state, batch, times) is the backend's and
    is ignored when sent back."""
    model_config = ConfigDict(extra="ignore")
    id: Optional[str] = Field(None, pattern=r"^[A-Za-z0-9_-]{1,64}$")
    path: str = Field(min_length=1, max_length=4096)
    text: str = Field(min_length=1, max_length=canvas_comments.MAX_TEXT)
    anchor: Anchor


class PutComment(BaseModel):
    comment: CommentIn


class SentComments(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=canvas_comments.MAX_COMMENTS)
    client_id: str = Field(min_length=1, max_length=128)


class RestoreVersion(BaseModel):
    expected_revision: str = Field(max_length=64)


async def _pooled(fn, *args):
    try:
        return await canvas_turn.pooled(fn, *args)
    except canvas_comments.CommentRefused as exc:
        raise HTTPException(status_code=exc.status, detail=str(exc))


async def _persons_session(http: Request, session_id: str) -> None:
    caller_identity.require_person(caller_identity.of_request(http), "changing review comments")
    await _known_session(session_id)


async def _known_session(session_id: str) -> None:
    from database import db
    if not await db.sessions.get(session_id):
        raise HTTPException(status_code=404, detail="unknown session")


async def _readable(path: str, session_id: Optional[str], http: Optional[Request] = None) -> FsPath:
    if "\x00" in path:
        raise HTTPException(status_code=400, detail="Invalid path")
    return await workspace_api.readable_path(path, session_id, http)


async def _version(version_id: str) -> output_versions.Version:
    found = await _pooled(output_versions.find, version_id)
    if found is None:
        raise HTTPException(status_code=404, detail="Version not found")
    return found


# ── versions ─────────────────────────────────────────────────────────────────

@router.get("/session/{session_id}/versions")
async def list_versions(http: Request, session_id: str = Path(..., min_length=1, max_length=128),
                        path: str = Query(..., min_length=1, max_length=4096)):
    """The file's versions, newest first (also when the file is gone); ``revision``, what the
    file is now, which a restore is checked against; ``restorable``, whether the restore route
    writes this file at all. Asked right after a turn, it answers once that turn's versions
    are made (core/canvas_turn ``passed``)."""
    await _known_session(session_id)
    target = await _readable(path, session_id)
    await canvas_turn.passed(session_id)
    versions, revision = await _pooled(output_versions.history_now, str(target))
    return {"versions": versions, "revision": revision,
            "restorable": bool(versions) and await _restorable(http, target)}


async def _restorable(http: Request, target: FsPath) -> bool:
    """What the restore route would say of this caller and file; it asks again itself."""
    try:
        await workspace_api.restorable_path(http, str(target))
    except (HTTPException, caller_identity.CallerRefused):   # a context file is the person's to write
        return False
    return True


async def _readable_version(version_id: str, session_id: Optional[str]) -> output_versions.Version:
    found = await _version(version_id)
    await _readable(found.path, session_id)
    return found


_SESSION = Query(None, max_length=128, description="The session that lists the file: needed "
                                                   "for a file outside the home folder")


@router.get("/versions/{version_id}/content")
async def version_content(version_id: str = Path(..., max_length=64),
                          session_id: Optional[str] = _SESSION):
    """{content, encoding} of a text version; 415 when it is not text."""
    found = await _readable_version(version_id, session_id)
    try:
        data = await _pooled(found.content.read_bytes)
        if b"\x00" in data:
            raise HTTPException(status_code=415, detail="binary")
        return {"content": data.decode("utf-8"), "encoding": "utf-8"}
    except UnicodeDecodeError:
        raise HTTPException(status_code=415, detail="binary")
    except FileNotFoundError:                 # pruned since it was found
        raise HTTPException(status_code=404, detail="Version not found")


@router.get("/versions/{version_id}/raw")
async def version_raw(version_id: str = Path(..., max_length=64),
                      session_id: Optional[str] = _SESSION):
    """The version's bytes, with the type of its file and the headers and sandbox CSP of
    GET /workspace/file/raw."""
    found = await _readable_version(version_id, session_id)
    if not await _pooled(found.content.is_file):
        raise HTTPException(status_code=404, detail="Version not found")
    return workspace_api.raw_response(found.content, FsPath(found.path).name)


@router.post("/versions/{version_id}/restore")
async def restore_version(body: RestoreVersion, http: Request,
                          version_id: str = Path(..., max_length=64)):
    """Put the version back over its file: {revision, version} (the new newest version).
    409 when the file is not at ``expected_revision`` ("" for a file that is gone), 413
    when its current content is too large to keep, so the restore could not be undone."""
    from core.ingestion.api import StaleRevision, apply_user_edit
    from core.memory_guard import MemoryGuardError
    found = await _version(version_id)
    target, actor = await workspace_api.restorable_path(http, found.path)
    if str(target) != found.path:
        raise HTTPException(status_code=409, detail="The file's path leads to another file now")
    write = None
    if await asyncio.to_thread(workspace_api._cdf_is_governed, target):
        def write(data: bytes) -> None:
            apply_user_edit(target, data, expected_revision=body.expected_revision, actor=actor)

    def run() -> dict:
        return output_versions.restore(version_id, body.expected_revision, write=write,
                                       by="person" if actor == "user" else "swarm")
    try:
        out = await _pooled(run)
    except LookupError:
        raise HTTPException(status_code=404, detail="Version not found")
    except (output_versions.Stale, StaleRevision, output_versions.SourceChanged):
        raise HTTPException(status_code=409, detail="The file changed on disk. Reload it before restoring.")
    except output_versions.NotVersioned as exc:
        raise HTTPException(status_code=413, detail=f"Not restored: {exc}, so its current content "
                                                    "could not be kept")
    except MemoryGuardError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except OSError:
        logger.warning("restoring %s failed", version_id, exc_info=True)
        raise HTTPException(status_code=500, detail="The file could not be written")
    workspace_api._invalidate_tree_cache()
    return out


# ── comments ─────────────────────────────────────────────────────────────────

@router.get("/session/{session_id}/messages/{client_id}")
async def message_state(session_id: str = Path(..., min_length=1, max_length=128),
                        client_id: str = Path(..., min_length=1, max_length=128)):
    """{state: "left" | "waiting" | "none"} of the chat message *client_id*. The app asks for
    a message that was queued, or whose fate it did not see (it was closed): its comments are
    ``sent`` once it left and pending again when there is no such message."""
    from database import db
    await _known_session(session_id)
    return {"state": await db.messages.send_state(session_id, client_id)}


@router.get("/session/{session_id}/comments")
async def list_comments(session_id: str = Path(..., min_length=1, max_length=128)):
    """The session's comments, oldest first, and the workspace's folder: a comment names its
    file from there or by its whole path. Asked right after a turn, it answers once that
    turn's comments have their outcome."""
    await _known_session(session_id)
    await canvas_turn.passed(session_id)
    return {"comments": await _pooled(canvas_comments.read, session_id),
            "root": await workspace_api._get_workspace_path()}


@router.post("/session/{session_id}/comments")
async def put_comment(body: PutComment, http: Request,
                      session_id: str = Path(..., min_length=1, max_length=128)):
    """Create a comment, or change the pending one with this id. 409 for one already sent
    and past the session's limit."""
    await _persons_session(http, session_id)
    c = body.comment
    await _readable(c.path, session_id, http)
    return {"comment": await _pooled(canvas_comments.put, session_id, c.path, c.text,
                                     c.anchor.model_dump(exclude_none=True), c.id)}


@router.delete("/session/{session_id}/comments/{comment_id}")
async def delete_comment(http: Request, session_id: str = Path(..., min_length=1, max_length=128),
                         comment_id: str = Path(..., max_length=64)):
    await _persons_session(http, session_id)
    await _pooled(canvas_comments.remove, session_id, comment_id)
    return {"deleted": comment_id}


@router.post("/session/{session_id}/comments/sent")
async def comments_sent(body: SentComments, http: Request,
                        session_id: str = Path(..., min_length=1, max_length=128)):
    """These comments left with the chat message ``client_id``. Call it when the send's
    receipt arrived, never before. A version of each file is taken first; when the message was
    read already, they are about the version of that moment. Repeating the request changes
    nothing. 409 when there is no such message (any more): it was cancelled, or handed back to
    the app, while this ran, and the comments stay pending. When the turn that read the message is over, they settle now (core/canvas_turn
    ``comments_left``): read their state from the answer."""
    await _persons_session(http, session_id)
    versions: dict = {}
    targets: dict = {}
    for c in await _pooled(canvas_comments.sendable, session_id, body.ids, body.client_id):
        if c["path"] in versions:
            continue
        try:
            targets[c["path"]] = str(await _readable(c["path"], session_id))
        except HTTPException:                 # it has no versions: read no more, or by the person only
            versions[c["path"]] = None
            continue
        versions[c["path"]] = await _pooled(output_versions.save_for_comments, targets[c["path"]])
    # asked after the last copy: still waiting now, so no copy holds the agent's answer to it;
    # read, so the comments are about what each file was then
    read_at = await canvas_turn.read_at(session_id, body.client_id) if targets else None
    if read_at is not None:
        for path, target in targets.items():
            versions[path] = await _pooled(output_versions.version_at, target, read_at)
    sent = await _pooled(canvas_comments.mark_sent, session_id, body.ids, body.client_id, versions)
    # after the mark: a cancel removes the message first and takes its comments back then, so
    # one of the two sees the other
    if await canvas_turn.gone(session_id, body.client_id):
        raise HTTPException(status_code=409, detail="There is no such message")
    await canvas_turn.comments_left(session_id, body.client_id)
    chosen = {c["id"] for c in sent}
    return {"comments": [c for c in await _pooled(canvas_comments.read, session_id) if c["id"] in chosen]}


@router.post("/session/{session_id}/comments/clear")
async def clear_comments(http: Request, session_id: str = Path(..., min_length=1, max_length=128)):
    """Drop the settled comments; answers with those left."""
    await _persons_session(http, session_id)
    return {"comments": await _pooled(canvas_comments.clear, session_id)}


# ── pictures of the chat ─────────────────────────────────────────────────────
#: the app's own limit for an attached image (desktop types SIZE_LIMITS.image)
MAX_PICTURE = 20 * 1024 * 1024
#: pictures the message box takes whose first bytes are not looked at (picture_type)
_OTHER_PICTURES = frozenset({"image/svg+xml", "image/bmp", "image/tiff", "image/heic", "image/heif",
                             "image/avif", "image/x-icon", "image/vnd.microsoft.icon"})


class Picture(BaseModel):
    """A picture of the chat: one that was sent, by its reference (core/message_attachments),
    or one in the message box, which is only in the app, by its bytes."""
    model_config = ConfigDict(extra="ignore")
    name: str = Field("", max_length=255)
    sha256: Optional[str] = Field(None, pattern=r"^[0-9a-f]{64}$")
    data: Optional[str] = Field(None, max_length=MAX_PICTURE * 4 // 3 + 4)
    media_type: str = Field("", max_length=100)

    @model_validator(mode="after")
    def _one(self) -> "Picture":
        if (self.sha256 is None) == (self.data is None):
            raise ValueError("sha256 or data")
        return self


def _sent_picture(sha256: str) -> tuple[FsPath, str]:
    """The kept file of a sent picture and its type. 404 when it is gone, or no picture:
    the same store has the documents people attach."""
    from core.session_pending import _get_db_path
    found = message_attachments.stored(sha256, message_attachments.attachments_dir(_get_db_path()))
    if found is not None:
        with open(found, "rb") as f:
            kind = message_attachments.picture_type(f.read(16))
        if kind:
            return found, kind
    raise HTTPException(status_code=404, detail="Picture not found")


@router.get("/pictures/{sha256}")
async def chat_picture(sha256: str = Path(..., pattern=r"^[0-9a-f]{64}$")):
    """A picture that was sent in a chat, for the message that shows it."""
    found, kind = await asyncio.to_thread(_sent_picture, sha256)
    return FileResponse(found, media_type=kind, headers={
        "X-Content-Type-Options": "nosniff", "Cache-Control": "private, max-age=31536000, immutable"})


@router.post("/pictures")
async def keep_picture(body: Picture):
    """{path} of a chat picture as a file of the workspace, to open it in the Canvas: where
    the chat keeps its attachments, the file that is there already when there is one."""
    def run() -> dict:
        name, kind = FsPath(body.name).name, body.media_type
        if body.sha256:
            found, kind = _sent_picture(body.sha256)
            raw = found.read_bytes()
        else:
            try:
                raw = base64.b64decode(body.data or "", validate=True)
            except (binascii.Error, ValueError):
                raise HTTPException(status_code=400, detail="data is not base64")
            kind = message_attachments.picture_type(raw) or (kind if kind in _OTHER_PICTURES else "")
        if not raw or not kind.startswith("image/"):
            raise HTTPException(status_code=415, detail="not a picture")
        # the name says how the Canvas shows it, so it must be a picture's
        if name and not (mimetypes.guess_type(name)[0] or "").startswith("image/"):
            name += message_attachments.extension_of(kind)
        return {"path": str(message_attachments.keep_in_workspace(root, name, kind, raw).relative_to(root))}
    root = FsPath(await workspace_api._get_workspace_path())
    try:
        return await asyncio.to_thread(run)
    except OSError:
        logger.warning("keeping a chat picture failed", exc_info=True)
        raise HTTPException(status_code=500, detail="The picture could not be kept")
