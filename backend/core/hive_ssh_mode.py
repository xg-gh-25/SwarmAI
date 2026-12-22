"""The Hive backend on an SSH machine (design docs/design/2026-11-24-swarm-out-ssh-machine.md §5.2).

The mode is on when ``SWARMAI_CARRIER=ssh`` and ``SWARMAI_MODE=hive`` (``active``); the Host's
installer (hive/ssh_provisioner) writes both into the container's environment file. Inert
outside the mode: the EC2 Hive, the AgentCore Hive and the desktop behave exactly as before.

What the mode changes, and where:

- ``core/swarm_out_bridge``: the Hive's name, bucket and region come from the environment
  (``identity``: ``SWARMAI_HIVE_NAME``, ``SWARMAI_HIVE_BUCKET``, ``AWS_REGION``). IMDS is never
  read: on a Cloud Desktop it answers with the company account's role, whose name is not
  ``SwarmAI-Hive-<name>``, and the bridge would turn itself off.
- ``routers/chat`` ``admission-state``: ``ssh_cert_valid_until``, the end of the latest SSH
  certificate in ``~/.ssh/*-cert.pub`` (``cert_valid_until``). The Host does not give this
  machine new tasks once it has passed (on a Cloud Desktop the certificate is Midway's: git
  and brazil stop working with it). No certificate: None, nothing is blocked. And
  ``ssh_cert_unreadable`` (``cert_unreadable``): a certificate file is there but none can be
  used, because one at least is empty or damaged (a renewal on a full disk wrote an empty
  file) and no other is readable and still valid; the Host then blocks the machine
  (``cert_unreadable``, core/carriers/ssh). An ``ssh-keygen`` that timed out or could not run
  says nothing about a file, so it never counts as damaged: a busy machine does not block
  itself. And ``ssh_cert_missing`` (``cert_state``): ``~/.ssh`` holds no ``*-cert.pub`` at all.
  The container signs in to internal git with the certificate FILE next to its key, never the
  SSH agent (which it cannot reach): a sign-in that put its certificate only in the agent
  leaves such a machine unable to clone any internal repository. The Host then sends it no
  task that needs the private network or names it, when it knows the machine signs in with a
  certificate; other tasks still go there (``cert_missing``, core/carriers/ssh
  ``uses_certificates``). A folder that cannot be read says nothing.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import threading
import time
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

CARRIER = "ssh"
NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]{0,62}$")
BUCKET_RE = re.compile(r"^[a-z0-9.-]{3,63}$")
REGION_RE = re.compile(r"^[a-z]{2}(-[a-z]+)+-\d$")
#: ``ssh-keygen -L``'s validity, in its four forms (local time of the machine): ``Valid: from
#: 2026-11-24T01:33:52 to 2026-11-24T13:33:52``, ``Valid: before <t>`` (no start), ``Valid: after
#: <t>`` (no end) and ``Valid: forever``
_VALID_RE = re.compile(r"Valid:\s+(?:forever|after\s+\S+|before\s+(\S+)|from\s+\S+\s+to\s+(\S+))")
#: any validity line at all: a certificate ssh-keygen read (its form may be one not read here)
_VALID_LINE_RE = re.compile(r"^\s*Valid:", re.MULTILINE)
#: hang guard for one ``ssh-keygen -L``
KEYGEN_TIMEOUT_S = 5

_cache_lock = threading.Lock()
#: path -> (mtime_ns, size, valid-to, DAMAGED, or None when not known)
_cache: dict[str, tuple[int, int, Any]] = {}
#: what ``_read_one`` answers for a file that is not a certificate ssh-keygen can read: empty,
#: or ssh-keygen ran and refused it, or printed no validity
DAMAGED = "damaged"


def active() -> bool:
    return os.environ.get("SWARMAI_CARRIER") == CARRIER and os.environ.get("SWARMAI_MODE") == "hive"


def identity() -> Optional[tuple[str, str, str]]:
    """(hive name, bucket, region) from the environment, or None when a part is missing or
    has the wrong shape (they all go into S3 keys and the S3 endpoint)."""
    name = os.environ.get("SWARMAI_HIVE_NAME", "")
    bucket = os.environ.get("SWARMAI_HIVE_BUCKET", "")
    region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or ""
    if not NAME_RE.fullmatch(name) or not BUCKET_RE.fullmatch(bucket) or not REGION_RE.fullmatch(region):
        return None
    return name, bucket, region


def _valid_to(text: str) -> Optional[float]:
    """The end of ``ssh-keygen -L``'s Valid line as Unix seconds: ``forever`` and ``after <t>``
    (no end) are infinity, ``before <t>`` and ``from <s> to <t>`` are *t*; an end that is not a
    local ``YYYY-MM-DDTHH:MM:SS``, or no such line, is None."""
    m = _VALID_RE.search(text)
    if not m:
        return None
    to = m.group(1) or m.group(2)
    if to is None or to == "forever":
        return float("inf")
    try:
        return time.mktime(time.strptime(to, "%Y-%m-%dT%H:%M:%S"))
    except ValueError:
        return None


def _read_one(path: Path) -> Any:
    """The end of the certificate in *path* (Unix seconds, infinity when it has none), DAMAGED
    when the file is empty or ``ssh-keygen`` read it and found no certificate in it (it exited
    non-zero, or printed no Valid line at all), None when not known: the file could not be
    looked at, ``ssh-keygen`` timed out or could not run (that says nothing about the file), or
    its Valid line has a form not read here. Cached by the file's mtime and size, except a
    timeout or a failure to run ``ssh-keygen``, which is asked again next time."""
    try:
        st = path.stat()
    except OSError:
        return None
    key = str(path)
    with _cache_lock:
        hit = _cache.get(key)
        if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
            return hit[2]
    if st.st_size == 0:
        got: Any = DAMAGED
    else:
        try:
            res = subprocess.run(["ssh-keygen", "-L", "-f", str(path)], capture_output=True, text=True,  # noqa: S603,S607 — fixed command # lifetime: ssh-keygen -L reads one file, a short one-shot
                                 timeout=KEYGEN_TIMEOUT_S, check=False)
        except (OSError, subprocess.TimeoutExpired) as e:
            logger.info("hive_ssh_mode: reading %s failed (%s)", path.name, type(e).__name__)
            return None
        if res.returncode != 0 or not _VALID_LINE_RE.search(res.stdout or ""):
            got = DAMAGED
        else:
            got = _valid_to(res.stdout)
    with _cache_lock:
        _cache[key] = (st.st_mtime_ns, st.st_size, got)
    return got


def _reads(home: Optional[Path]) -> Optional[list[Any]]:
    """What ``_read_one`` says of each ``~/.ssh/*-cert.pub`` ([] when there is none, also when
    ``~/.ssh`` does not exist); None when the folder cannot be read."""
    d = (home or Path.home()) / ".ssh"
    # listed directly, not with Path.glob: glob reads a folder it may not open as an empty one
    try:
        with os.scandir(d) as it:
            paths = sorted(d / e.name for e in it if e.name.endswith("-cert.pub"))
    except FileNotFoundError:
        return []
    except OSError:                        # not readable, or not a folder: nothing is known
        return None
    return [_read_one(p) for p in paths]


def cert_valid_until(home: Optional[Path] = None) -> Optional[float]:
    """The latest end among the SSH certificates in ``~/.ssh/*-cert.pub`` (Unix seconds;
    a certificate valid forever counts as far in the future), or None when there is none
    or none can be read. Blocking (``ssh-keygen``, cached by file): call it off the loop."""
    return _latest([v for v in (_reads(home) or []) if isinstance(v, float)])


def _latest(ends: list[float]) -> Optional[float]:
    if not ends:
        return None
    best = max(ends)
    return 4102444800.0 if best == float("inf") else best      # 2100-01-01: JSON has no infinity


def cert_state(home: Optional[Path] = None, now: Optional[float] = None) -> dict[str, Any]:
    """``admission-state``'s certificate fields: ``ssh_cert_valid_until`` (``cert_valid_until``),
    ``ssh_cert_unreadable``, True when at least one certificate file is DAMAGED and no
    certificate is readable and still valid at *now*, and ``ssh_cert_missing``, True when
    ``~/.ssh`` was read and holds no certificate file at all (module doc). A file not known
    (``ssh-keygen`` timed out) is none of them; a folder that cannot be read is not missing.
    Blocking: call it off the loop."""
    got = _reads(home)
    reads = got or []
    ends = [v for v in reads if isinstance(v, float)]
    now = time.time() if now is None else now
    unreadable = any(v == DAMAGED for v in reads) and not any(e > now for e in ends)
    return {"ssh_cert_valid_until": _latest(ends), "ssh_cert_unreadable": unreadable,
            "ssh_cert_missing": got == []}
