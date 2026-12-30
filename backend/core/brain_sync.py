"""Brain sync to a Hive (design docs/design/2026-10-28-project-agent-flow.md §6).

The host is the only writer; a Hive's copy of a Brain (``Projects/<brain>``) is a cache
of the newest version it was sent, beside which it keeps the older versions turns still
read until they end (``core.brain_versions``). One module holds both sides so they share
one allowlist and one digest:

- **What travels** (``allowlisted``): a Brain's ``AGENTS.md``, ``SYSTEM_PROMPT.md``,
  ``CONTEXT.md``, ``REFRESHER.md``, ``project-agent.yaml``,
  ``bindings.yaml``, ``aim.json``, ``.project.json``; ``2-understanding/**/*.md`` (the
  ``*-archive*.md`` files included) and ``assets/data-source/data-contract/**/*.md`` -- every
  file ``core.addressing`` reads into a DDD's unit table, so ``knowledge find`` on the Hive
  sees the same units (and the same ``unit_id`` values) as on the host; every
  file of ``3-gates/`` and of each domain skill under ``4-capabilities/`` (byte caches
  and archives excluded). The General Brain is ``Knowledge/Library``: its ``**/*.md``
  plus its definition. Private context, ``.artifacts/``, code graphs,
  binary assets and anything a secret-name rule matches never travel.
- **Internal toolchain skills** (``stays_home``: ``internal_toolkit.is_internal_skill``)
  need the private network and the person's own sign-in, which only an SSH machine has
  (the person's own machine inside their network, design
  docs/design/2026-11-24-swarm-out-ssh-machine.md): an EC2 Hive or Elastic Workers never
  receives them. The ones a Brain's Project Agent names (``project_agent.internal_skills``)
  travel in its package, the others stay out of it, so a Brain's package and digest are the
  same whichever Hive it goes to (such a machine gets every toolkit skill with the toolkit
  itself, core/toolkit_sync, and the person's own user and plugin skills with their
  settings, core/host_sync); the host pushes such a package only to a Hive
  its own record says is an SSH machine that reaches the private network
  (``brain_sync_host.receives_internal``), and refuses it for any other. A Hive keeps
  them only when it is such a machine itself (``keeps_internal_here``: the
  ``SWARMAI_CARRIER=ssh`` the host's installer writes into its environment); any other
  Hive drops them after the digest check, as it always did.
- **What the person keeps home** (``HIVE_IGNORE_FILE``): a ``.hive-ignore`` at the
  Brain's root lists files that stay on this machine although the allowlist would send
  them (personal or internal documents). One glob per line, matched with ``fnmatch``
  against the path relative to the Brain (``*`` also crosses ``/``), ignoring case (a
  name typed in the wrong case on a case-insensitive disk still stays home; matching
  more only keeps more home) and a leading ``./`` or ``/``; blank lines are skipped, and
  a line starting with ``#`` matches no file name, so it serves as a comment. The file
  never travels itself (a dot file). One that cannot be read stops the package (a list
  that cannot be read could leak what it names). A Hive's copy of an ignored file is
  deleted by the next install, like any allowlisted file the package no longer has.
  The Project Agent's revision and gates digest leave ignored files out too
  (``project_agent._tree_files``), so the host and the Hive, which has neither the list
  nor the files, compute the same values.
- **The digest** (``content_digest``): sha256 over the sorted (path, sha256(bytes))
  pairs, so the same content always has the same digest, however it is packed, and a
  Hive can recompute it from the files on its disk.
- **Host** (``collect`` → ``pack``): read the allowlisted files (and the internal
  toolchain skills the Project Agent names); a document whose
  ``.md.lock`` is held (being written) stops the package; ``bindings.yaml`` travels
  without its machine-local ``worktree`` paths. ``pack`` is a deterministic tar.gz.
- **Hive** (``unpack`` → ``install``): refuse a package over the size limits, with any
  member that is not a regular file, whose path leaves the allowlist, or
  whose digest is not the one sent (an internal toolchain skill sent to a Hive that is
  not an SSH machine is dropped after the digest check, not refused, and install
  deletes the copies an earlier install wrote). Install writes each file through directory file
  descriptors opened without following links (a symlink placed in the Brain cannot
  redirect a write or a delete), deletes allowlisted files the package no longer has,
  leaves everything else alone and records ``.brain.json``
  ``{digest, revision, installed_at, files: {path: sha256}}``.
"""
from __future__ import annotations

import gzip
import hashlib
import io
import json
import logging
import os
import re
import secrets
import stat
import tarfile
import threading
import time
import zlib
from pathlib import Path
from typing import Any, Optional

import yaml

from core.brain_bootstrap.repo_read import is_secret_path

logger = logging.getLogger(__name__)

MAX_PACKAGE_BYTES = 20 * 1024 * 1024
MAX_UNPACKED_BYTES = 64 * 1024 * 1024
MAX_MEMBERS = 5000
_TAR_SLACK = MAX_MEMBERS * 1536        # tar headers and padding on top of the file bytes
BRAIN_NAME_RE = re.compile(r"[A-Za-z0-9_-]{1,64}")
STATE_FILE = ".brain.json"
TOP_FILES = frozenset({"AGENTS.md", "SYSTEM_PROMPT.md", "CONTEXT.md", "REFRESHER.md",
                       "project-agent.yaml", "bindings.yaml",
                       "aim.json", ".project.json"})
GENERAL_FILES = frozenset({"project-agent.yaml"})
#: files an older host shipped that a Brain install removes (the retired confirmation's
#: source check)
RETIRED_FILES = (".project-agent-check.json",)
HIVE_IGNORE_FILE = ".hive-ignore"
_HIVE_IGNORE_MAX_BYTES = 64 * 1024
_SKIP_PARTS = frozenset({"__pycache__", ".git", "node_modules", ".DS_Store"})
_SKIP_SUFFIXES = (".pyc", ".pyo", ".lock", ".tmp")


class SyncError(ValueError):
    """The package cannot be made or installed; ``status`` is the HTTP answer."""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def _skipped(parts: list[str]) -> bool:
    name = parts[-1]
    return (any(p in _SKIP_PARTS for p in parts) or name.endswith(_SKIP_SUFFIXES)
            or name.startswith(".") and name != ".project.json")


def keeps_internal_here() -> bool:
    """True on a Hive that is an SSH machine (``core.hive_ssh_mode.active``): the one kind
    of Hive that keeps a Brain's internal toolchain skills (``stays_home``). The host
    decides from its own record whether to send them (``brain_sync_host``); this is the
    Hive's own side of the same rule, so a cloud Hive drops them even if they are sent."""
    from core import hive_ssh_mode
    return hive_ssh_mode.active()


def allowlisted(rel: str, general: bool, internal: bool = False) -> bool:
    """True when *rel* (``/``-separated, relative to the Brain) travels to a Hive.
    *internal*: the internal toolchain skills (``stays_home``) are included."""
    if not rel or rel.startswith("/") or "\\" in rel:
        return False
    parts = rel.split("/")
    if any(p in ("", ".", "..") for p in parts) or _skipped(parts) or is_secret_path(rel):
        return False
    if general:
        # deliverables/: files Hive runs brought back (core/hive_files), never sent out again
        return rel in GENERAL_FILES or (rel.endswith(".md") and "-archive" not in parts[-1]
                                        and parts[0] != "deliverables")
    if len(parts) == 1:
        return rel in TOP_FILES
    head = parts[0]
    if head == "2-understanding":
        return rel.endswith(".md")
    if head == "3-gates":
        return "-archive" not in parts[-1]
    if head == "assets":       # the data-source contract (ddd_paths.data_contract_dir)
        return parts[1:3] == ["data-source", "data-contract"] and len(parts) >= 4 and rel.endswith(".md")
    if head == "4-capabilities":
        from core.ddd_skill_registry import _is_enablement
        return (len(parts) >= 3 and not _is_enablement(parts[1])
                and (internal or not stays_home(rel)) and "-archive" not in parts[-1])
    return False


def stays_home(rel: str) -> bool:
    """True when *rel* is a file of an internal toolchain skill
    (``core.internal_toolkit.is_internal_skill``: a private-prefixed name, which every skill
    an internal toolkit gives a Brain has). It needs the private network and the person's
    own sign-in, so it never travels to an EC2 Hive or Elastic Workers: only to an SSH
    machine that reaches the private network, and only in the package of a Brain whose
    Project Agent names it (see the module doc). A Hive that is not an SSH machine drops
    such files from a package instead of refusing it (``unpack``)."""
    parts = rel.split("/")
    if len(parts) < 3 or parts[0] != "4-capabilities":
        return False
    from core.internal_toolkit import is_internal_skill
    return is_internal_skill(parts[1])


def content_digest(files: dict[str, bytes]) -> str:
    h = hashlib.sha256()
    for rel in sorted(files):
        h.update(rel.encode("utf-8") + b"\0" + hashlib.sha256(files[rel]).hexdigest().encode() + b"\n")
    return h.hexdigest()


def _walk(root: Path, general: bool, internal: bool = False) -> list[str]:
    """Allowlisted regular files under *root* (never through a symlink), sorted."""
    out: list[str] = []
    if not root.is_dir() or root.is_symlink():
        return out
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        base = Path(dirpath)
        dirnames[:] = sorted(d for d in dirnames if d not in _SKIP_PARTS and not (base / d).is_symlink())
        for name in sorted(filenames):
            p = base / name
            rel = p.relative_to(root).as_posix()
            if not p.is_symlink() and p.is_file() and allowlisted(rel, general, internal):
                out.append(rel)
    return sorted(out)


def _home_files(root: Path) -> list[str]:
    """The files of internal toolchain skills (``stays_home``) in this copy of a Brain
    (on a Hive that keeps none of them: written by an install from before that rule);
    never through a symlink."""
    from core.internal_toolkit import is_internal_skill
    caps = root / "4-capabilities"
    out: list[str] = []
    if not caps.is_dir() or caps.is_symlink() or root.is_symlink():
        return out
    for top in sorted(caps.iterdir()):
        if top.is_symlink() or not top.is_dir() or not is_internal_skill(top.name):
            continue
        for dirpath, dirnames, filenames in os.walk(top, followlinks=False):
            base = Path(dirpath)
            dirnames[:] = [d for d in dirnames if not (base / d).is_symlink()]
            out.extend((base / f).relative_to(root).as_posix() for f in filenames
                       if not (base / f).is_symlink())
    return sorted(out)


def _strip_worktrees(raw: bytes) -> bytes:
    """``bindings.yaml`` without the machine-local ``worktree`` of each binding (the
    Hive clones repositories under its own directory)."""
    try:
        doc = yaml.safe_load(raw.decode("utf-8"))
    except (UnicodeError, yaml.YAMLError):
        raise SyncError("bindings.yaml cannot be read") from None
    if isinstance(doc, dict) and isinstance(doc.get("bindings"), list):
        for b in doc["bindings"]:
            if isinstance(b, dict):
                b.pop("worktree", None)
    return yaml.safe_dump(doc, sort_keys=False, allow_unicode=True).encode("utf-8")


def _read_plain(p: Path, limit: int) -> bytes:
    """The bytes of *p*, opened without following a link and only if it is a regular
    file (a file swapped for a link after the walk is not followed)."""
    try:
        fd = os.open(str(p), os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0))
    except OSError as exc:
        raise SyncError(f"{p.name} cannot be read ({exc.strerror})", 409) from None
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise SyncError(f"{p.name} is not a regular file", 409)
        if st.st_size > limit:
            raise SyncError("the Brain is larger than a Hive accepts", 413)
        chunks, n = [], 0
        while True:
            b = os.read(fd, 1 << 20)
            if not b:
                break
            n += len(b)
            if n > limit:
                raise SyncError("the Brain is larger than a Hive accepts", 413)
            chunks.append(b)
        return b"".join(chunks)
    finally:
        os.close(fd)


def old_layout(root: Path) -> bool:
    """True when a canonical doc sits at the Brain's root instead of 2-understanding/
    (a Brain not yet migrated). The allowlist knows the numbered layout only, so such
    a Brain does not travel: its Hive copy would miss the docs."""
    from core.ddd_paths import UNDERSTANDING_DIR
    from core.project_registry import DDD_CANONICAL_DOCS
    return any((Path(root) / d).is_file() and not (Path(root) / UNDERSTANDING_DIR / d).is_file()
               for d in DDD_CANONICAL_DOCS)


def hive_ignore_patterns(root: Path) -> list[str]:
    """The globs of the Brain's ``.hive-ignore``, lower-cased (``[]`` when it has none).
    A file that is there but cannot be read as UTF-8 text raises ``SyncError``: the
    package stops."""
    p = Path(root) / HIVE_IGNORE_FILE
    if not os.path.lexists(p):
        return []
    try:
        raw = _read_plain(p, _HIVE_IGNORE_MAX_BYTES)
    except SyncError:
        raise SyncError(f"{HIVE_IGNORE_FILE} cannot be read; fix it, then sync again", 409) from None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise SyncError(f"{HIVE_IGNORE_FILE} is not UTF-8 text; fix it, then sync again", 409) from None
    out = []
    for line in text.splitlines():
        pat = line.strip()
        while pat.startswith(("./", "/")):
            pat = pat[2:] if pat.startswith("./") else pat[1:]
        if pat:
            out.append(pat.lower())
    return out


def is_ignored(rel: str, patterns: list[str]) -> bool:
    """True when *rel* (relative to the Brain) matches one of the ``.hive-ignore``
    globs from ``hive_ignore_patterns`` (already lower-cased)."""
    from fnmatch import fnmatchcase
    low = rel.lower()
    return any(fnmatchcase(low, pat) for pat in patterns)


_collect_locks: dict[str, threading.Lock] = {}
_collect_locks_guard = threading.Lock()


def _collect_lock(root: Path) -> threading.Lock:
    key = os.path.realpath(root)
    with _collect_locks_guard:
        return _collect_locks.setdefault(key, threading.Lock())


def internal_named(root: Path, general: bool) -> frozenset[str]:
    """The internal toolchain skills (``stays_home``) the Brain at *root* travels with:
    the ones its Project Agent names (``project_agent.internal_skills``), without which no
    Hive could pin it; any other stays home. A package with any goes only to an SSH
    machine that reaches the private network (``brain_sync_host``)."""
    if general:
        return frozenset()
    from core.project_agent import internal_skills
    return frozenset(internal_skills(Path(root)))


def internal_members(data: bytes) -> list[str]:
    """The internal toolchain skill files (``stays_home``) in a package (host side: what
    ``brain_sync_host.sync`` checks before it pushes a package, a Swarm Run's frozen one
    included, to a Hive). A package that cannot be read raises SyncError."""
    try:
        with tarfile.open(fileobj=io.BytesIO(data), mode="r:gz") as tar:
            return sorted(m.name for m in tar if m.isreg() and stays_home(m.name))
    except (tarfile.TarError, EOFError, OSError, zlib.error):
        raise SyncError("the package is not a tar.gz") from None


def collect(root: Path, general: bool) -> dict[str, bytes]:
    """The files of the Brain at *root* that travel, as they travel (host side): the
    allowlisted ones, less those its ``.hive-ignore`` keeps home. Two packagings of one
    Brain in this process run one after the other: each takes every document's
    ``.md.lock`` without waiting, so side by side the second read the first's lock as a
    writer's ("being written") and two dispatches of one Brain refused each other."""
    with _collect_lock(root):
        return _collect(root, general)


def _collect(root: Path, general: bool) -> dict[str, bytes]:
    from utils.file_lock import md_lock
    if not general and old_layout(root):
        raise SyncError("this Brain is in the old layout (docs at its root); migrate it to "
                        "2-understanding/ first", 409)
    ignored = hive_ignore_patterns(Path(root))
    files: dict[str, bytes] = {}
    total = 0
    named = internal_named(Path(root), general)
    for rel in _walk(Path(root), general, bool(named)):
        if is_ignored(rel, ignored) or (stays_home(rel) and rel.split("/")[1] not in named):
            continue
        p = Path(root) / rel
        if rel.endswith(".md"):
            with md_lock(p, blocking=False) as got:
                if not got:
                    raise SyncError(f"{rel} is being written; sync again in a moment", 409)
                data = _read_plain(p, MAX_UNPACKED_BYTES)
        else:
            data = _read_plain(p, MAX_UNPACKED_BYTES)
        if rel == "bindings.yaml" and not general:
            data = _strip_worktrees(data)
        total += len(data)
        if total > MAX_UNPACKED_BYTES or len(files) >= MAX_MEMBERS:
            raise SyncError("the Brain is larger than a Hive accepts", 413)
        files[rel] = data
    return files


def installed_files(root: Path, general: bool) -> dict[str, bytes]:
    """The allowlisted files a Hive has for a Brain, as they are on its disk (a file
    that is not a regular file, or vanished, is left out: it counts as changed).
    Internal toolchain skills count where this Hive keeps them (``keeps_internal_here``)."""
    internal = keeps_internal_here()
    out: dict[str, bytes] = {}
    for rel in _walk(Path(root), general, internal):
        try:
            out[rel] = _read_plain(Path(root) / rel, MAX_UNPACKED_BYTES)
        except SyncError:
            continue
    return out


#: a path in a task's text: at least one ``/``, ended by a space, a quote or a mark of the text
#: (also a full-width one)
_NAMED_PATH = re.compile(r"(?<![\w:/.~-])(?:~/|/)?[\w.@+-]+(?:/[\w.@+-]+)+/?")
_LEFT_BEHIND_MAX = 10


def _spelled_so(p: Path, below: Path) -> bool:
    """True when each part of *p* under *below* has this very case on disk: on a disk that ignores
    case, a repository's ``knowledge/README.md`` would else be the workspace's ``Knowledge/``."""
    at = below
    for part in p.relative_to(below).parts:
        if part not in os.listdir(at):
            return False
        at = at / part
    return True


def left_behind(text: str, ws: Path, root: Path, general: bool = False) -> list[str]:
    """The files and folders of this workspace that *text* (a task's) names and that do not
    travel with the Brain at *root* (of the workspace *ws*), as the text names them, at most ``_LEFT_BEHIND_MAX``. A
    Hive gets the allowlisted files only, so a mockup under ``deliverables/`` or a report under
    ``Knowledge/`` is not there when the task looks for it: said before the dispatch, since a
    task that found out there built without it and had to do the work again. A path is read
    from the workspace, the Brain or the home folder; one that is not here, lies outside the
    workspace or starts with a dot (``.git/config``: a repository's) is not judged."""
    ws, root = Path(ws).resolve(), Path(root).resolve()
    ignored = hive_ignore_patterns(root)

    def travels(p: Path) -> bool:
        if not p.is_relative_to(root):
            return False
        if p.is_dir():
            return p == root or any(q.is_file() and travels(q) for q in p.rglob("*"))
        rel = p.relative_to(root).as_posix()
        return allowlisted(rel, general, internal=True) and not is_ignored(rel, ignored)

    out: list[str] = []
    for named in dict.fromkeys(m.rstrip("./") for m in _NAMED_PATH.findall(text)
                               if not m.startswith(".")):
        for base in (ws, root):
            try:
                p = (base / Path(named).expanduser()).resolve()
                there = p.exists() and p.is_relative_to(ws) and p != ws and _spelled_so(p, ws)
            except (OSError, RuntimeError, ValueError):
                continue
            if there:
                if not travels(p):
                    out.append(named)
                break
    return out[:_LEFT_BEHIND_MAX]


def left_behind_note(named: list[str]) -> str:
    """What to do about *named* (``left_behind``), for whoever is about to send the task."""
    return (f"Not on the Hive: the task names {', '.join(named)}, which stay on this machine (a Hive gets "
            "the Brain's documents, 3-gates and 4-capabilities, and the repositories). If the task has "
            "to read one, copy it into the Brain's 3-gates/ and name it there, or put what it says into "
            "the task; else leave it.")


def pack(files: dict[str, bytes]) -> bytes:
    """A deterministic tar.gz of *files* (sorted, no times, owners or modes)."""
    buf = io.BytesIO()
    with gzip.GzipFile(fileobj=buf, mode="wb", mtime=0) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as tar:
            for rel in sorted(files):
                info = tarfile.TarInfo(rel)
                info.size = len(files[rel])
                info.mtime = 0
                info.mode = 0o644
                tar.addfile(info, io.BytesIO(files[rel]))
    return buf.getvalue()


def unpack(data: bytes, general: bool, digest: str) -> dict[str, bytes]:
    """The files of a package (Hive side), after every check; raises SyncError.
    The internal toolchain skills it carries stay where this Hive keeps them
    (``keeps_internal_here``); otherwise they are dropped after the digest check."""
    internal = keeps_internal_here()
    if len(data) > MAX_PACKAGE_BYTES:
        raise SyncError("the package is larger than 20 MB", 413)
    try:
        d = zlib.decompressobj(16 + zlib.MAX_WBITS)
        raw = d.decompress(data, MAX_UNPACKED_BYTES + _TAR_SLACK)
        if d.unconsumed_tail or not d.eof:
            raise SyncError("the package unpacks to more than a Hive accepts", 413)
    except zlib.error:
        raise SyncError("the package is not a tar.gz") from None
    files: dict[str, bytes] = {}
    home: set[str] = set()       # never installed on a Hive that keeps none (stays_home)
    total = 0
    try:
        with tarfile.open(fileobj=io.BytesIO(raw), mode="r:") as tar:
            for i, m in enumerate(tar):
                if i >= MAX_MEMBERS:
                    raise SyncError("the package has too many files", 413)
                rel = m.name               # allowlisted() refuses "", ".", "..", "/x", "a\\b"
                if m.isreg() and not general and not internal and stays_home(rel) \
                        and not any(x in ("", ".", "..") for x in rel.split("/")):
                    home.add(rel)
                elif not m.isreg() or not allowlisted(rel, general, internal):
                    raise SyncError(f"the package has a member that is not accepted: {m.name[:120]!r}")
                total += m.size
                if total > MAX_UNPACKED_BYTES:
                    raise SyncError("the package unpacks to more than a Hive accepts", 413)
                f = tar.extractfile(m)
                body = f.read() if f is not None else b""
                if len(body) != m.size or rel in files:
                    raise SyncError(f"the package member {rel!r} is malformed")
                files[rel] = body
    except (tarfile.TarError, EOFError, OSError, gzip.BadGzipFile, zlib.error):
        raise SyncError("the package is not a tar.gz") from None
    if content_digest(files) != digest:
        raise SyncError("the package does not match its digest")
    for rel in home:
        del files[rel]
    return files


# ── Hive: write through directory descriptors that never follow a link ───────

_DIR_FLAGS = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0)


def _open_dir(parent_fd: int, name: str, create: bool) -> int:
    try:
        return os.open(name, _DIR_FLAGS, dir_fd=parent_fd)
    except FileNotFoundError:
        if not create:
            raise
        os.mkdir(name, 0o755, dir_fd=parent_fd)
        return os.open(name, _DIR_FLAGS, dir_fd=parent_fd)
    except OSError as exc:      # ELOOP / ENOTDIR: a link or a file where a directory belongs
        raise SyncError(f"{name} in the Brain is not a plain directory ({exc.strerror})", 409) from None


def _walk_to(root_fd: int, rel: str, create: bool) -> tuple[int, str]:
    """(fd of the directory holding *rel*, its file name); the caller closes the fd."""
    parts = rel.split("/")
    fd = os.dup(root_fd)
    try:
        for part in parts[:-1]:
            nxt = _open_dir(fd, part, create)
            os.close(fd)
            fd = nxt
    except BaseException:
        os.close(fd)
        raise
    return fd, parts[-1]


def _write(root_fd: int, rel: str, data: Any) -> None:
    """Write ``data`` (bytes, or a binary file object read in 1 MiB chunks) to ``rel``
    under ``root_fd`` through a fresh exclusive temporary name, then rename it in."""
    dfd, name = _walk_to(root_fd, rel, create=True)
    tmp = None
    try:
        try:
            st = os.stat(name, dir_fd=dfd, follow_symlinks=False)
            if stat.S_ISDIR(st.st_mode):
                raise SyncError(f"{rel} is a directory on this Hive", 409)
        except FileNotFoundError:
            pass
        # a fresh random name, created exclusively: an entry planted under the name
        # (a link, a hard link to a file elsewhere) is never opened
        for _attempt in range(5):
            cand = f".{name}.sync-{secrets.token_hex(8)}.tmp"
            try:
                fd = os.open(cand, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0),
                             0o644, dir_fd=dfd)
            except FileExistsError:
                continue
            tmp = cand
            break
        else:
            raise SyncError(f"no temporary name could be created for {rel}", 409)
        try:
            chunks = iter(lambda: data.read(1 << 20), b"") if hasattr(data, "read") else (data,)
            for chunk in chunks:
                view = memoryview(chunk)
                while view:
                    view = view[os.write(fd, view):]
            os.fsync(fd)
        finally:
            os.close(fd)
        os.replace(tmp, name, src_dir_fd=dfd, dst_dir_fd=dfd)
    finally:
        if tmp is not None:
            try:
                os.unlink(tmp, dir_fd=dfd)
            except FileNotFoundError:
                pass
        os.close(dfd)


def _remove(root_fd: int, rel: str) -> None:
    try:
        dfd, name = _walk_to(root_fd, rel, create=False)
    except (FileNotFoundError, SyncError):
        return
    try:
        os.unlink(name, dir_fd=dfd)
    except FileNotFoundError:
        pass
    finally:
        os.close(dfd)


def brain_root(workspace: Path, brain: str) -> tuple[Path, bool]:
    """(the Brain's directory on this machine, is it the General Brain); refuses a bad
    name, the General Brain's name in another case, and a name that differs from an
    existing Brain only in case."""
    from core.project_agent import GENERAL_BRAIN, general_brain_dir, is_general_name
    if not isinstance(brain, str) or not BRAIN_NAME_RE.fullmatch(brain):
        raise SyncError(f"not a Brain name: {brain!r}")
    if brain == GENERAL_BRAIN:
        return general_brain_dir(workspace), True
    if is_general_name(brain):        # "general", "GENERAL": never a Projects/ Brain
        raise SyncError(f"{brain} is the {GENERAL_BRAIN} Brain's name in another case", 409)
    projects = Path(workspace) / "Projects"
    if projects.is_dir():
        for p in projects.iterdir():
            if p.name != brain and p.name.lower() == brain.lower():
                raise SyncError(f"{brain} differs from the Brain {p.name} only in case", 409)
    return projects / brain, False


def install(workspace: Path, brain: str, files: dict[str, bytes], digest: str) -> dict[str, Any]:
    """Install a checked package into this Hive's copy of *brain*; returns the
    ``.brain.json`` record. The caller holds the Brain's lock. Internal toolchain skills
    are kept only where ``keeps_internal_here`` says so."""
    internal = keeps_internal_here()
    root, general = brain_root(workspace, brain)
    parent = root.parent
    parent.mkdir(parents=True, exist_ok=True)
    try:                       # O_NOFOLLOW: a linked Projects/ or Brain dir is refused
        pfd = os.open(str(parent), _DIR_FLAGS)
    except OSError as exc:
        raise SyncError(f"the directory of {brain} is not a plain directory ({exc.strerror})", 409) from None
    try:
        root_fd = _open_dir(pfd, root.name, create=True)
    finally:
        os.close(pfd)
    try:
        # a failed install leaves no record (the Brain then reads "not synced" and is not
        # dispatchable), and a link or file where a directory belongs fails here, before
        # any file of the new version is written
        _remove(root_fd, STATE_FILE)
        for rel in sorted(files):
            dfd, _name = _walk_to(root_fd, rel, create=True)
            os.close(dfd)
        for rel in sorted(files):
            _write(root_fd, rel, files[rel])
        for rel in _walk(root, general, internal):
            if rel not in files:
                _remove(root_fd, rel)
        for rel in RETIRED_FILES:          # no longer shipped, so _walk no longer sees it
            _remove(root_fd, rel)
        if not internal:
            for rel in _home_files(root):  # never kept on this Hive: not allowlisted here
                _remove(root_fd, rel)
        from core.project_agent import revision
        record = {"digest": digest, "revision": revision(root),
                  "installed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                  "files": {rel: hashlib.sha256(files[rel]).hexdigest() for rel in sorted(files)}}
        _write(root_fd, STATE_FILE, json.dumps(record, indent=1).encode("utf-8"))
    finally:
        os.close(root_fd)
    _journal_install(root)
    return record


def _journal_install(root: Path) -> None:
    """Record the install as a sync in the CDF journal, so the baseline holds the
    installed bytes and the next CDF write to the Brain plans against them (a write
    the journal does not know reads as an unknown edit). Only governed files count,
    so an install outside the live workspace records nothing. The files are already
    installed: a failed record is
    logged, and CDF's own precondition still refuses to write over bytes it did not
    expect."""
    from core.app_role import is_worker
    if is_worker():
        return      # a worker Hive's CDF writes nothing, so nothing plans against the files
    from config import get_swarmws
    from core.ingestion.governed_edit import apply_sync, sync_baseline_revision, sync_revision_of
    from core.ingestion.materializer import iter_governed_files
    from core.ingestion.writer import ensure_baseline
    try:
        baseline = ensure_baseline()
        brain = root.resolve()
        live = Path(get_swarmws()).resolve()      # baseline names are relative to it
        # what the Brain has now, and what the baseline had (a file the package dropped)
        paths = {p.resolve() for p in iter_governed_files() if brain in p.resolve().parents}
        paths |= {live / name for name in baseline.get("files", {})
                  if brain in (live / name).parents}
        if not paths:
            return
        before = {str(p): sync_baseline_revision(p, baseline) for p in paths}
        after = {str(p): sync_revision_of(p) for p in paths}
        apply_sync(sorted(paths), before, after, "brain-sync")
    except Exception:  # noqa: BLE001 - logged, see docstring
        logger.exception("brain sync: recording the install of %s in the CDF journal failed", root.name)


def installed_state(workspace: Path, brain: str) -> Optional[dict[str, Any]]:
    """What this Hive has for *brain*: the recorded digest, revision and time, and
    how many allowlisted files differ from what was installed (changed, added or
    missing). None when it was never installed."""
    root, general = brain_root(workspace, brain)
    try:
        rec = json.loads(_read_plain(root / STATE_FILE, 4 << 20).decode("utf-8"))
    except (SyncError, ValueError):
        return None
    if not isinstance(rec, dict):
        return None
    want = rec.get("files") if isinstance(rec.get("files"), dict) else {}
    on_disk = installed_files(root, general)
    have = {rel: hashlib.sha256(data).hexdigest() for rel, data in on_disk.items()}
    changed = sum(1 for rel in set(want) | set(have) if want.get(rel) != have.get(rel))
    return {"brain": brain, "digest": rec.get("digest"), "revision": rec.get("revision"),
            "installed_at": rec.get("installed_at"), "changed_files": changed,
            "current_digest": content_digest(on_disk)}
