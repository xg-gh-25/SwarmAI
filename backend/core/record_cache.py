"""record_cache: what was read from a settled run's record files, kept while the file is
unchanged.

Every refresh of the Swarm Out runs (core/swarm_out ``_compute_runs``) reads each run's
settle, result and hive_return records. Nearly every run in a long log settled long ago, so
the same files were parsed again every minute. ``read`` keeps what one of them said, keyed by
its path, while the file's inode, mtime and size are the ones it was read at.

The rules a caller keeps:

- only a settled run's record is kept (the caller's ``keep``): a run that can still change is
  read from disk each time;
- an empty value is never kept, whatever ``keep`` says: it is what the records' loaders
  answer for a file they could not read (too many open files, an I/O error); kept, it
  would stand for the file until the file changed;
- a kept value is shared by every later reader: **never change it**. A caller about to change
  a record (``swarm_out_settle._update``, ``swarm_out_results.save``) reads it with the
  module's own ``load``, which never comes from here.

A settled run's file can still be rewritten (its Hive told again to release the workspace,
an older record that takes its end). Every writer replaces the file with a fresh one, so the
stat differs and the next read is from disk.

Bounded by the size of the files read (MAX_BYTES). Past it the entry added last makes room:
the refresh reads the same files in the same order every time, and dropping the oldest entry
instead would drop each one just before it is asked for again.

Exports: read, clear, MAX_BYTES.
"""
from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import Any, Callable, Optional, TypeVar

T = TypeVar("T")

#: the files' own bytes; what was read from them takes about 1.8 times that in memory
#: (measured: 21 MB for 709 runs, 120 MB when full). A run's records are about 20 KB
#: together, so this holds some 3000 runs
MAX_BYTES = 64 * 1024 * 1024

#: path -> (the file's stamp, its size, what was read)
_KEPT: dict[str, tuple[tuple[int, int, int], int, Any]] = {}
_LOCK = threading.Lock()
_held = 0


def _stamp(path: str) -> Optional[tuple[int, int, int]]:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return st.st_ino, st.st_mtime_ns, st.st_size


def _drop(path: str) -> None:
    """Forget *path*. The lock is held."""
    global _held
    old = _KEPT.pop(path, None)
    if old is not None:
        _held -= old[1]


def read(path: "Path | str", load: Callable[[], T], keep: Callable[[T], bool]) -> T:
    """What *load* says of the file at *path*: the kept value while the file is unchanged,
    else ``load()``, kept when it is not empty and *keep* says so. The value is shared: never change it. Blocking."""
    global _held
    key = str(path)
    stamp = _stamp(key)
    with _LOCK:
        got = _KEPT.get(key)
        if got is not None:
            if got[0] == stamp:
                return got[2]
            _drop(key)
    # kept under the stamp from before the read: a file replaced meanwhile has another one,
    # and the next read is from disk
    value = load()
    if stamp is None or stamp[2] > MAX_BYTES or not value or not keep(value):
        return value
    size = stamp[2]
    with _LOCK:
        _drop(key)
        while _KEPT and _held + size > MAX_BYTES:
            _drop(next(reversed(_KEPT)))
        _KEPT[key] = (stamp, size, value)
        _held += size
    return value


def clear() -> None:
    """Forget everything (tests)."""
    global _held
    with _LOCK:
        _KEPT.clear()
        _held = 0
