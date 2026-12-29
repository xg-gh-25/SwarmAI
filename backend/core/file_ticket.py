"""file_ticket — an address that opens one file outside the home folder, for what cannot carry a key.

Why: the person's key opens a file anywhere on this computer (``routers/workspace_api``
``_elsewhere``), but a picture, a page's frame, a player and the PDF view load by address: they
send no header, and the key is never put into an address (``core/caller_identity``). So GET
/workspace/file/meta and /content-url, asked with the key, give such a file's ticket, and the
address that carries it is answered for exactly that file.

A page shown in the Canvas can read its own address, so its ticket. That opens the page itself
and nothing else: the ticket is an HMAC of the file's resolved path under a secret of this
process. Nothing is stored; a restart of the backend ends every ticket, and the app asks again
when it reads the file again or a picture is refused. No ticket exists on a Hive, where none is given out.

Public: ``issue``, ``opens``.
"""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
from pathlib import Path

_SECRET = secrets.token_bytes(32)


def issue(target: Path) -> str:
    """The ticket of *target*, a resolved path the caller was just allowed to read."""
    return hmac.new(_SECRET, os.fsencode(target), hashlib.sha256).hexdigest()


def opens(ticket: str, target: Path) -> bool:
    """Whether *ticket* is the one of *target*, resolved."""
    return hmac.compare_digest(ticket.encode("utf-8", "replace"), issue(target).encode("ascii"))
