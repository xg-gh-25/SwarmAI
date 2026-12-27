"""saved_copies — what every store of whole-file copies needs, once.

Two stores keep copies of files outside the workspace: ``core/preserve`` (the safety
copies: irreplaceable) and ``core/output_versions`` (the Canvas versions: a convenience).
They share how a copy is made and put back, and nothing else: each has its own directory,
its own index and its own limits, so neither can count against or evict the other.

- ``sha256_file``    the digest of a file's bytes, read in chunks
- ``copy_verified``  copy, then read the copy back: ``SourceChanged`` when it is not the
                     content the digest was taken of (a writer was at work)
- ``put_back``       a saved copy over its file, in one step: the bytes wait next to the
                     target before anything else happens, *before* runs (save the current
                     file, check its revision), then one rename
- ``locked``         one writer of a store at a time, across threads and processes

Only the standard library and ``utils.file_lock``: macOS, Linux, Windows, Hive.
"""
from __future__ import annotations

import hashlib
import os
import secrets
import shutil
from contextlib import contextmanager
from pathlib import Path
from typing import Callable, Iterator, Optional


class SourceChanged(Exception):
    """The file changed while it was being copied."""

    def __init__(self) -> None:
        super().__init__("the file changed while it was being copied")


def sha256_file(path: "str | Path") -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def copy_verified(src: "str | Path", dst: "str | Path", digest: str) -> None:
    """Copy *src* to *dst*; ``SourceChanged`` unless the copy's digest is *digest*. The
    caller removes *dst* on any error."""
    shutil.copyfile(src, dst)
    if sha256_file(dst) != digest:
        raise SourceChanged()


def put_back(copy: "str | Path", target: str, *, mode: int,
             before: Optional[Callable[[], object]] = None) -> None:
    """Replace *target* with the bytes of *copy*. *before* runs once the bytes are next to
    the target (so nothing it prunes can take them away) and stops the restore by raising.
    A failure leaves the target as it was and no temporary file."""
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    tmp = target + f".swarm-restore-{secrets.token_hex(3)}"
    try:
        # the owner's only until the final mode: the file may be a private one
        os.close(os.open(tmp, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600))
        shutil.copyfile(copy, tmp)
        if before is not None:
            before()
        try:
            os.chmod(tmp, mode)
        except OSError:
            pass
        os.replace(tmp, target)
    except BaseException:
        # never leave the full-size temporary copy next to the person's file
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


@contextmanager
def locked(lock_file: "str | Path") -> Iterator[None]:
    """Hold *lock_file* (created with its directory). Not re-entrant."""
    from utils.file_lock import flock_exclusive, flock_unlock
    p = Path(lock_file)
    p.parent.mkdir(parents=True, exist_ok=True)
    with open(p, "w") as fd:
        flock_exclusive(fd)
        try:
            yield
        finally:
            flock_unlock(fd)
