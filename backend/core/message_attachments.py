"""Attachment bytes live in files, message rows hold a reference.

An image/document block arrives as ``{"type": "image"|"document", "source":
{"type": "base64", "media_type": ..., "data": <base64>}}``. Storing that
verbatim put every attachment's base64 into ``messages.content`` (and, before
``core/message_search_text.py``, into the search index too). Nothing reads
those bytes back from a sent row: the chat view renders text blocks only and
resume writes ``[image attachment]``. The one real reader is the pending-
message drain, which must re-send the original block to the model.

So on write the bytes go to ``<data dir>/attachments/<sha256>`` (decoded,
content-addressed, so a repeated attachment is stored once) and the row keeps

    {"type": "image", "source": {"type": "attachment_ref",
     "media_type": "image/png", "sha256": "...", "bytes": 12345}}

and the drain turns the reference back into the base64 block. A reference whose
file is gone becomes a text block saying so, never a block the model rejects.

The files a person and an agent see are ``<workspace>/Attachments/<day>/<name>``: every
attachment is written there when its message is delivered (core/session_router), and a chat
picture the person opens in the Canvas when it is not there yet (routers/canvas_review).
Both go through ``keep_in_workspace``, which takes the file that is there for the same name
and bytes, so the path a comment names is the one the agent was given.

Public:
- ``attachments_dir(db_path)`` -- where the files go for a database file.
- ``externalize_attachments(content, store_dir)`` -- write side.
- ``rehydrate_attachments(content, store_dir)`` -- drain side.
- ``keep_in_workspace(ws, name, media_type, raw)`` -- the file under ``Attachments/``.
- ``extension_of(media_type)`` -- the file extension of an attachment's type.
- ``picture_type(raw)`` -- the type of a picture the chat shows, from its bytes.
- ``stored(digest, store_dir)`` -- the file of a reference.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import json
import logging
import os
import re
import tempfile
from datetime import date
from pathlib import Path
from typing import Any
from uuid import uuid4

logger = logging.getLogger(__name__)

REF_TYPE = "attachment_ref"
_KINDS = ("image", "document")


def attachments_dir(db_path: str | os.PathLike) -> Path:
    return Path(db_path).parent / "attachments"


_EXTENSIONS = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "application/pdf": ".pdf",
    # Office documents
    "application/vnd.openxmlformats-officedocument.presentationml.presentation": ".pptx",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document": ".docx",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx",
    "application/vnd.ms-powerpoint": ".ppt",
    "application/msword": ".doc",
    "application/vnd.ms-excel": ".xls",
    # Audio/video
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "audio/wav": ".wav",
    "audio/ogg": ".ogg",
    "audio/flac": ".flac",
    "audio/aac": ".aac",
    "audio/webm": ".weba",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "video/x-msvideo": ".avi",
    "video/x-matroska": ".mkv",
    "video/webm": ".webm",
    # Text (large text files also come through base64 path now)
    "text/plain": ".txt",
    "text/csv": ".csv",
    "application/csv": ".csv",
    "text/html": ".html",
    "text/markdown": ".md",
    "application/json": ".json",
    "application/xml": ".xml",
    "text/xml": ".xml",
    "application/x-yaml": ".yaml",
}


def extension_of(media_type: str) -> str:
    return _EXTENSIONS.get(media_type, ".bin")


def picture_type(raw: bytes) -> str | None:
    """The media type of a PNG, JPEG, GIF or WebP by its first bytes, else None: what a
    browser only shows, whatever the sender called it."""
    if raw.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if raw.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if raw.startswith((b"GIF87a", b"GIF89a")):
        return "image/gif"
    if raw[:4] == b"RIFF" and raw[8:12] == b"WEBP":
        return "image/webp"
    return None


def stored(digest: str, store_dir: Path) -> Path | None:
    """The file a reference names; None when *digest* is not one or its file is gone."""
    path = store_dir / digest if re.fullmatch(r"[0-9a-f]{64}", digest) else None
    return path if path is not None and path.is_file() else None


_DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def _kept(root: Path, name: str, ext: str, raw: bytes) -> Path | None:
    """The file already under ``Attachments/`` for this name (or the name a second file of
    that name got) and these bytes, the newest day first."""
    stem, own = Path(name).stem, Path(name).suffix
    same = re.compile(rf"{re.escape(stem)}(_[0-9a-f]{{6}})?({re.escape(own)}|{re.escape(ext)})")
    try:
        days = sorted((d for d in root.iterdir() if _DAY.fullmatch(d.name)), reverse=True)
    except OSError:
        return None
    for day in days:
        try:
            for f in sorted(day.iterdir()):
                if (same.fullmatch(f.name) and f.is_file() and not f.is_symlink()
                        and f.stat().st_size == len(raw) and f.read_bytes() == raw):
                    return f
        except OSError:
            continue
    return None


#: what ends a line or a code span where the name is written, and what no file name can hold
_UNSAFE = re.compile("[\x00-\x1f\x7f-\x9f`\u2028\u2029\ud800-\udfff]")


#: files the agent's harness takes for its own guidance when it reads beside them
_GUIDANCE = re.compile(r"(claude(\.local)?|agents)\.md", re.IGNORECASE)
#: bytes of a name: file systems take 255, and a second file of a name gets a longer one
_MAX_NAME = 200


def _file_name(name: str) -> str:
    """The sender's name as one a file can have; "" when nothing is left of it."""
    name = _UNSAFE.sub("-", Path(name).name) if name else ""
    if name == "..":
        return ""
    if _GUIDANCE.fullmatch(name):
        name = f"attached-{name}"
    if len(name.encode()) > _MAX_NAME:
        end = Path(name).suffix if len(Path(name).suffix.encode()) <= 16 else ""
        name = name.encode()[:_MAX_NAME - len(end.encode())].decode(errors="ignore") + end
    return name


def keep_in_workspace(ws: Path, name: str, media_type: str, raw: bytes) -> Path:
    """The attachment as a file under ``<ws>/Attachments/``: the one that is there, or a new
    one in today's folder. Never writes over a file: a second one of that name gets a suffix."""
    ext = extension_of(media_type)
    root = Path(ws) / "Attachments"
    name = _file_name(name)
    if name and (found := _kept(root, name, ext, raw)):
        return found
    day = root / date.today().isoformat()
    day.mkdir(parents=True, exist_ok=True)
    path = day / (name or f"{uuid4()}{ext}")
    while True:
        try:
            with open(path, "xb") as f:
                f.write(raw)
            return path
        except FileExistsError:
            path = day / f"{Path(name).stem}_{uuid4().hex[:6]}{ext}"


def _as_blocks(content: Any) -> list | None:
    if isinstance(content, list):
        return content
    if isinstance(content, str):
        try:
            parsed = json.loads(content)
        except (ValueError, TypeError):
            return None
        return parsed if isinstance(parsed, list) else None
    return None


def _write_blob(store_dir: Path, raw: bytes) -> str:
    digest = hashlib.sha256(raw).hexdigest()
    path = store_dir / digest
    if path.exists():
        return digest
    store_dir.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=store_dir, prefix=".tmp-")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(raw)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return digest


def externalize_attachments(content: Any, store_dir: Path) -> Any:
    """Return ``content`` with base64 image/document data moved to files.

    Never mutates its input. Content that is not a block list, or has no
    base64 attachment, is returned unchanged (same object).
    """
    blocks = _as_blocks(content)
    if not blocks:
        return content
    out: list = []
    changed = False
    for block in blocks:
        source = block.get("source") if isinstance(block, dict) else None
        if (isinstance(source, dict) and block.get("type") in _KINDS
                and source.get("type") == "base64"
                and isinstance(source.get("data"), str) and source["data"]):
            try:
                raw = base64.b64decode(source["data"], validate=True)
            except (binascii.Error, ValueError):
                out.append(block)  # not real base64: leave it alone
                continue
            digest = _write_blob(store_dir, raw)
            out.append({**block, "source": {
                "type": REF_TYPE,
                "media_type": source.get("media_type", ""),
                "sha256": digest,
                "bytes": len(raw),
            }})
            changed = True
        else:
            out.append(block)
    if not changed:
        return content
    return out if isinstance(content, list) else json.dumps(out, ensure_ascii=False)


def rehydrate_attachments(content: list | None, store_dir: Path) -> list | None:
    """Turn ``attachment_ref`` blocks back into base64 blocks for re-sending."""
    if not content:
        return content
    out: list = []
    for block in content:
        source = block.get("source") if isinstance(block, dict) else None
        if not (isinstance(source, dict) and source.get("type") == REF_TYPE):
            out.append(block)
            continue
        digest = str(source.get("sha256") or "")
        try:
            path = stored(digest, store_dir)
            if path is None:
                raise FileNotFoundError(digest)
            raw = path.read_bytes()
        except OSError:
            logger.warning("attachment %s missing from %s", digest[:12], store_dir)
            out.append({"type": "text",
                        "text": f"[{block.get('type', 'attachment')} attachment unavailable]"})
            continue
        out.append({**block, "source": {
            "type": "base64",
            "media_type": source.get("media_type", ""),
            "data": base64.b64encode(raw).decode("ascii"),
        }})
    return out
