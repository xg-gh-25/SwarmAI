"""Save what a tool call is about to overwrite or discard, so it can be put back.

These call it before they let a call through (design: the user's 2026-12-03 split,
"save first, then allow" only where the target is a fact, never a guess; design
2026-12-16-approval-model-redesign §3.2):

- ``governance``-free file writes: a Write / Edit / MultiEdit / NotebookEdit that
  overwrites an EXISTING file under the workspace's ``Projects/``,
  ``Knowledge/Library/`` or ``.context/`` (``core.security_hooks``
  ``create_overwrite_preserve_hook``). The path is the tool call's own
  ``file_path``: nothing is inferred from text. ``preserve_file`` copies the file
  into the app data dir.
- git discards of uncommitted work (``reset --hard``, ``checkout -- f``,
  ``restore``, ``clean -f``, ...) and ``git stash drop`` / ``clear``: the exec-time git
  shim (core/exec_shims → core/exec_guard) on the repository git itself names, or, for a
  call that bypasses the shim, ``dangerous_command_gate`` when it runs in the session's
  own directory. Whatever the command discards, ``preserve_git_worktree`` keeps the WHOLE repository's uncommitted state
  (index, tracked changes and untracked files) as one stash-shaped commit at
  ``refs/swarm-preserved/<id>``; ``preserve_git_stashes`` keeps every current stash
  entry's commit at ``refs/swarm-preserved/<id>-stash-<n>``. The shared stash list
  (``refs/stash``) is never touched: every worktree and session of a repository
  shares it, and a sibling's ``git stash pop`` would take a preservation entry; a
  save the shim cannot make refuses the discard.
- Bash writes to a store file whose path the command text fixes (``cp`` / ``tee`` /
  ``truncate`` / ``rm`` / ``mv`` / ``dd of=`` / ``find -delete`` under ``Projects/``,
  ``Knowledge/Library/``, ``.context/``): dangerous_command_gate saves each such file with
  ``preserve_file`` (the function the file-tool hook uses) before the command runs; a target
  the text does not fix is refused, never guessed (design
  2026-12-16-approval-model-redesign §3.2).

Every entry has a manifest at ``<app data>/preserved/<id>/manifest.json``. Restore
with ``python -m core.preserve restore <id>`` (``"$SWARM_BACKEND_BIN" py -m
core.preserve restore <id>``); ``list`` shows the entries. A restore never
overwrites a file that changed since the save without ``--force``, and with
``--force`` it saves the current state first, so a restore is itself undoable.

Limits: a file over ``MAX_FILE_BYTES`` or untracked files over ``MAX_UNTRACKED_BYTES``
are not saved (``PreserveError``; the caller decides what that means). After each save
the store is pruned, git refs included: entries older than ``MAX_AGE_DAYS``, past
``MAX_ENTRIES``, past ``MAX_COPIES_PER_FILE`` copies of one file, and then the oldest
until the copies fit ``MAX_STORE_BYTES``, so a busy store keeps saving the newest
overwrites instead of refusing them. An entry being restored is never pruned.

Copying a file and putting it back are ``core/saved_copies``, shared with the Canvas
versions (``core/output_versions``), a store of its own: nothing it does counts against
or prunes an entry here.

Only the standard library and the ``git`` executable: macOS, Linux, Windows, Hive.

Public: ``PreserveError``, ``Entry``, ``preserve_file``, ``preserve_git_worktree``,
``preserve_git_stashes``, ``restore``, ``list_entries``, ``prune``, ``store_dir``,
``restore_command``, ``main``.
"""
from __future__ import annotations

import argparse
import json
import logging
import os
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from core.saved_copies import SourceChanged, copy_verified, put_back, sha256_file

logger = logging.getLogger(__name__)

MAX_FILE_BYTES = 50 * 1024 * 1024
MAX_STORE_BYTES = 2 * 1024 * 1024 * 1024
MAX_UNTRACKED_BYTES = 200 * 1024 * 1024
MAX_AGE_DAYS = 30
MAX_ENTRIES = 2000
MAX_COPIES_PER_FILE = 20
REF_PREFIX = "refs/swarm-preserved/"
#: identity for the internal stash-shaped commits: a repo without user.name must not
#: make the save fail
_GIT_IDENTITY = {"GIT_AUTHOR_NAME": "SwarmAI preserve", "GIT_AUTHOR_EMAIL": "preserve@swarmai.local",
                 "GIT_COMMITTER_NAME": "SwarmAI preserve",
                 "GIT_COMMITTER_EMAIL": "preserve@swarmai.local"}


class PreserveError(Exception):
    """The save could not be made; ``str(exc)`` says why, in one short clause."""


@dataclass
class Entry:
    id: str
    kind: str                       # "file" | "git-worktree" | "git-stash"
    target: str                     # the file, or the repository's top directory
    refs: list = field(default_factory=list)
    detail: dict = field(default_factory=dict)


# ── store ────────────────────────────────────────────────────────────────────

def store_dir() -> Path:
    """``<app data>/preserved`` (``SWARM_PRESERVE_DIR`` overrides, for tests)."""
    override = os.environ.get("SWARM_PRESERVE_DIR")
    if override:
        return Path(override)
    from config import get_app_data_dir
    return get_app_data_dir() / "preserved"


def _new_id() -> str:
    return time.strftime("%Y%m%dT%H%M%S") + "-" + secrets.token_hex(3)


def restore_command(entry_id: str) -> str:
    """The one-line command that puts entry *entry_id* back, in backticks (a note
    ends the sentence after it)."""
    return f'`"$SWARM_BACKEND_BIN" py -m core.preserve restore {entry_id}`'


def _write_manifest(tmp: Path, entry: Entry, extra: dict) -> dict:
    """Write the entry's manifest.json and return what it holds."""
    data = {"id": entry.id, "kind": entry.kind, "target": entry.target, "refs": entry.refs,
            "created": time.time(), **entry.detail, **extra}
    (tmp / "manifest.json").write_text(json.dumps(data, ensure_ascii=False, indent=1),
                                       encoding="utf-8")
    return data


def _commit_entry(tmp: Path, entry_id: str) -> Path:
    """Move a finished entry directory into place: a crash before this leaves only a
    ``.tmp-`` directory, never a manifest that names a half-made copy."""
    final = store_dir() / entry_id
    os.replace(tmp, final)
    return final


def _tmp_dir() -> Path:
    root = store_dir()
    root.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=".tmp-", dir=root))


def _read_manifest(d: Path) -> "dict | None":
    try:
        data = json.loads((d / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def list_entries() -> list:
    """Every entry's manifest, oldest first."""
    root = store_dir()
    if not root.is_dir():
        return []
    out = []
    for d in root.iterdir():
        if d.name.startswith(".") or not d.is_dir():
            continue
        m = _read_manifest(d)
        if m:
            out.append(m)
    # ids made in the same second differ only in their random part: order by the time
    return sorted(out, key=lambda m: (float(m.get("created") or 0), str(m.get("id"))))


def _copy_bytes(m: dict) -> int:
    """The bytes an entry holds in the store (a file copy; a git entry's objects live
    in its repository)."""
    return int(m.get("size") or 0) if m.get("kind") == "file" else 0


def _remove_entry(root: Path, m: dict) -> None:
    for ref in m.get("refs") or []:
        top = m.get("target") or ""
        if top and os.path.isdir(top):
            try:
                _git(top, ["update-ref", "-d", ref], check=False)
            except PreserveError:
                pass
    shutil.rmtree(root / str(m["id"]), ignore_errors=True)


def prune(now: "float | None" = None, *, protect: "set | frozenset" = frozenset(),
          need_bytes: int = 0, entries: "list | None" = None) -> list:
    """Remove, oldest first: entries older than ``MAX_AGE_DAYS``; those past
    ``MAX_ENTRIES``; copies of one file past ``MAX_COPIES_PER_FILE``; then entries until
    the stored copies plus *need_bytes* fit ``MAX_STORE_BYTES``. Ids in *protect* stay.
    A git entry's refs are deleted with it (when its repository still exists).
    Leftover ``.tmp-`` directories older than an hour go too. Returns the removed ids."""
    now = time.time() if now is None else now
    root = store_dir()
    if not root.is_dir():
        return []
    for d in root.iterdir():
        if d.name.startswith(".tmp-"):
            try:
                if now - d.stat().st_mtime > 3600:
                    shutil.rmtree(d, ignore_errors=True)
            except OSError:
                pass
    entries = list_entries() if entries is None else list(entries)
    drop: set = set()
    keep_from = max(0, len(entries) - MAX_ENTRIES)
    per_target: dict = {}
    for i, m in enumerate(entries):
        if i < keep_from or now - float(m.get("created") or 0) > MAX_AGE_DAYS * 86400:
            drop.add(m["id"])
        if m.get("kind") == "file":
            per_target.setdefault(m.get("target"), []).append(m["id"])
    for ids in per_target.values():
        drop.update(ids[:-MAX_COPIES_PER_FILE] if len(ids) > MAX_COPIES_PER_FILE else [])
    drop -= set(protect)
    total = need_bytes + sum(_copy_bytes(m) for m in entries if m["id"] not in drop)
    for m in entries:                     # oldest first, until the copies fit
        if total <= MAX_STORE_BYTES:
            break
        if m["id"] in drop or m["id"] in protect or not _copy_bytes(m):
            continue
        drop.add(m["id"])
        total -= _copy_bytes(m)
    removed = []
    for m in entries:
        if m["id"] in drop:
            _remove_entry(root, m)
            removed.append(m["id"])
    return removed


# ── files ────────────────────────────────────────────────────────────────────

def _latest_file_entry(entries: list, path: str) -> "dict | None":
    for m in reversed(entries):
        if m.get("kind") == "file" and m.get("target") == path:
            return m
    return None


def preserve_file(path: "str | Path", *, why: str = "",
                  _protect: "frozenset | set" = frozenset()) -> Entry:
    """Copy the existing regular file *path* (symlinks followed: the content a write
    would replace) into a new entry and return it. When the newest entry of the same
    path already holds the same bytes, that entry is returned and nothing is copied
    (repeated Edits of an unchanged file make one entry). Older entries are pruned to
    make room (``prune``; ids in *_protect* stay). Raises ``PreserveError`` when the
    file is missing or not a regular file, over ``MAX_FILE_BYTES``, or on any OS
    error."""
    p = os.path.abspath(os.fspath(path))
    try:
        st = os.stat(p)
    except OSError as exc:
        raise PreserveError(f"cannot read the file ({exc.strerror or exc})") from exc
    if not stat.S_ISREG(st.st_mode):
        raise PreserveError("not a regular file")
    if st.st_size > MAX_FILE_BYTES:
        raise PreserveError(f"the file is over the {MAX_FILE_BYTES // (1024 * 1024)} MB limit")
    try:
        digest = sha256_file(p)
        entries = list_entries()
        last = _latest_file_entry(entries, p)
        if last and last.get("sha256") == digest:
            return Entry(last["id"], "file", p, detail={"sha256": digest, "reused": True})
        if st.st_size > MAX_STORE_BYTES:
            raise PreserveError("the file is larger than the whole preserve store")
        # make room first: the oldest copies go, never this save
        gone = set(prune(protect=set(_protect), need_bytes=st.st_size, entries=entries))
        entry = Entry(_new_id(), "file", p, detail={"sha256": digest, "size": st.st_size,
                                                    "mode": stat.S_IMODE(st.st_mode)})
        tmp = _tmp_dir()
        try:
            copy_verified(p, tmp / "content", digest)
            made = _write_manifest(tmp, entry, {"why": why[:300]})
            _commit_entry(tmp, entry.id)
        except BaseException:
            shutil.rmtree(tmp, ignore_errors=True)
            raise
    except PreserveError:
        raise
    except SourceChanged as exc:
        raise PreserveError(str(exc)) from exc
    except OSError as exc:
        raise PreserveError(f"copy failed ({exc.strerror or exc})") from exc
    try:
        # the listing read before the save, less what that prune removed, plus this
        # entry: one manifest listing per save. An entry another process saved in
        # between is not in it, so under concurrent saves a limit can hold one save
        # late (the next save's prune counts it); nothing is removed wrongly.
        after = [m for m in entries if m["id"] not in gone] + [made]
        prune(protect={entry.id} | set(_protect), entries=after)
    except Exception as exc:  # noqa: BLE001 — a failed prune never undoes a made save
        logger.warning("preserve: prune after saving %s failed: %s", entry.id, exc)
    return entry


def _restore_file(m: dict) -> str:
    """Copy the saved content back over the file. A current file that differs is
    saved first (as a new entry), so the restore itself can be undone."""
    target = str(m["target"])
    copy = store_dir() / str(m["id"]) / "content"
    if not copy.is_file():
        raise PreserveError(f"entry {m['id']} has no saved content")
    if os.path.lexists(target) and not os.path.isfile(target):
        raise PreserveError(f"{target} is not a regular file now; not overwritten")
    if os.path.lexists(target) and sha256_file(target) == m.get("sha256"):
        return f"{target} already holds the saved content; nothing changed"
    msg = ""

    def save_current() -> None:
        nonlocal msg
        if os.path.lexists(target):
            current = preserve_file(target, why=f"before restoring {m['id']}",
                                    _protect={m["id"]})
            msg = f"saved the current {target} as {current.id} first; "

    put_back(copy, target, mode=int(m.get("mode") or 0o644), before=save_current)
    return msg + f"restored {target} from {m['id']}"


# ── git ──────────────────────────────────────────────────────────────────────

class _Deadline:
    def __init__(self, seconds: "float | None"):
        self.end = None if seconds is None else time.monotonic() + seconds

    def left(self) -> "float | None":
        if self.end is None:
            return None
        rest = self.end - time.monotonic()
        if rest <= 0:
            raise PreserveError("timed out")
        return rest


def _git(cwd: str, args: list, *, env: "dict | None" = None, stdin: "bytes | None" = None,
         check: bool = True, deadline: "_Deadline | None" = None) -> bytes:
    full_env = dict(os.environ)
    full_env.update(_GIT_IDENTITY)
    full_env.update(env or {})
    full_env.setdefault("GIT_TERMINAL_PROMPT", "0")
    try:
        cp = subprocess.run(  # lifetime: a short local git command; starts no long-lived children
            ["git", "-c", "core.fsmonitor=false", "-c", "core.quotepath=off", *args],
            cwd=cwd, env=full_env, input=stdin, capture_output=True,
            timeout=deadline.left() if deadline else 60)
    except subprocess.TimeoutExpired as exc:
        raise PreserveError("git timed out") from exc
    except OSError as exc:
        raise PreserveError(f"cannot run git ({exc.strerror or exc})") from exc
    if check and cp.returncode != 0:
        err = cp.stderr.decode("utf-8", "replace").strip().splitlines()
        raise PreserveError(f"git {args[0]} failed: {err[-1] if err else cp.returncode}")
    return cp.stdout


def _out(b: bytes) -> str:
    return b.decode("utf-8", "replace").strip()


def _top(repo_dir: str, deadline=None) -> str:
    return os.path.realpath(_out(_git(repo_dir, ["rev-parse", "--show-toplevel"],
                                      deadline=deadline)))


def _untracked(top: str, deadline, env: "dict | None" = None) -> list:
    raw = _git(top, ["ls-files", "--others", "--exclude-standard", "-z"], env=env,
               deadline=deadline)
    # an untracked nested repository is listed as "dir/": git cannot add it, and
    # `git clean -fd` does not remove it (only -ff does)
    return [p for p in raw.decode("utf-8", "surrogateescape").split("\0")
            if p and not p.endswith("/")]


def _nul(lines) -> bytes:
    """*lines* as git's ``-z`` input: each ends with a NUL, so any path is safe in it."""
    return "".join(line + "\0" for line in lines).encode("utf-8", "surrogateescape")


def _index_entries(raw: bytes) -> list:
    """``[(path, stage, mode, blob sha)]`` from the output of ``git ls-files -s -z`` or
    ``-u -z``."""
    out = []
    for rec in raw.decode("utf-8", "surrogateescape").split("\0"):
        if rec:
            meta, path = rec.split("\t", 1)
            mode, sha, stage = meta.split()
            out.append((path, stage, mode, sha))
    return out


def preserve_git_worktree(repo_dir: str, *, why: str = "",
                          timeout: "float | None" = 15.0,
                          _protect: "frozenset | set" = frozenset()) -> "Entry | None":
    """Keep the whole repository's uncommitted state as one stash-shaped commit at
    ``refs/swarm-preserved/<id>`` (parents: the base, the index commit and, when there
    are untracked files, a commit of them, so ``git stash apply`` also reads it). The
    base is HEAD, or, in a repository with no commit yet, a parentless commit of the
    empty tree. Returns None when there is nothing uncommitted (no ref is made).

    Read-only on the repository: the save adds git objects and its own ref, and nothing
    else. Every git command after the index's path is found runs with
    ``GIT_INDEX_FILE`` on a temporary copy (or on a path never created), so no call can
    read or write the real index; the copies keep its mtime, so git's racy-clean check
    reads them as it reads the real one, and ``core.splitIndex`` is off for them, so no
    shared index file is written. The real index file, the working tree, HEAD, the other
    refs and the stash list stay byte for byte as they were. A missing index file (a
    ``clone --no-checkout``) is read as the empty index, as git reads it, and is not
    created.

    Any state a discard can meet is saved, never refused for its shape: an empty or
    missing index, no commit yet, a merge conflict (the work tree is kept, conflict
    markers included; the index part keeps every staged entry and, for a conflicted
    path, our side; ``detail["conflicted"]`` says so, and ``detail["stages"]`` names a commit
    of every version git holds of the conflicted paths, so a restore makes them conflicted
    again, ``_lost_stages``), a linked worktree, a detached HEAD. Ignored
    files, untracked nested repositories and the work inside submodules are not kept.
    Raises ``PreserveError`` only when the state cannot be kept: not a repository, a
    HEAD naming a commit the repository does not have,
    untracked files over ``MAX_UNTRACKED_BYTES``, ``submodule.recurse`` on in a
    repository with submodules (a discard then resets work this save does not hold),
    git failing or passing *timeout*."""
    dl = _Deadline(timeout)
    top = _top(repo_dir, dl)
    if os.path.exists(os.path.join(top, ".gitmodules")) and _out(_git(
            top, ["config", "--type=bool", "--get", "submodule.recurse"], check=False,
            deadline=dl)) == "true":
        # a discard then also resets each submodule's work tree, which is not kept here
        raise PreserveError("submodule.recurse is on: work inside submodules would not "
                            "be saved")
    # without GIT_INDEX_FILE: with it set, --git-path index answers that variable
    index_path = _out(_git(top, ["rev-parse", "--git-path", "index"], deadline=dl))
    index_path = os.path.join(top, index_path) if not os.path.isabs(index_path) else index_path
    # temporary indexes beside the real one: a split index finds its shared file there
    idx_dir = os.path.dirname(index_path)
    tmp_i = os.path.join(idx_dir, f"swarm-preserve-{secrets.token_hex(4)}.index")
    tmp_w = tmp_i.replace(".index", "-w.index")
    tmp_u = tmp_i.replace(".index", "-u.index")
    tmp_none = tmp_i.replace(".index", "-none.index")      # never created

    def g(args: list, index: str = tmp_none, **kw) -> bytes:
        """Every git command of this save, on a temporary index: the real one cannot be
        read or written by a call here, whatever the call is. A split real index stays
        split, but nothing written here makes a shared index file of its own."""
        env = {"GIT_INDEX_FILE": index, "GIT_CONFIG_COUNT": "1",
               "GIT_CONFIG_KEY_0": "core.splitIndex", "GIT_CONFIG_VALUE_0": "false"}
        return _git(top, args, env=env, deadline=dl, **kw)

    head = _out(g(["rev-parse", "--verify", "-q", "HEAD^{commit}"], check=False))
    if not head:
        # no commit yet only when HEAD names a branch that does not exist; a detached
        # HEAD or a branch whose commit is missing is a broken repository
        ref = _out(g(["symbolic-ref", "-q", "HEAD"], check=False))
        if not ref or _out(g(["show-ref", "--verify", ref], check=False)):
            raise PreserveError("HEAD names a commit the repository does not have")
    empty_tree = _out(g(["hash-object", "-t", "tree", "--stdin"], stdin=b""))  # not written
    head_tree = _out(g(["rev-parse", "HEAD^{tree}"])) if head else empty_tree

    conflicted = False
    u_commit = stages = ""
    try:
        if os.path.exists(index_path):
            # copy2 keeps the index file's mtime: git trusts an entry's stat data only
            # when the file is older than the index, so a fresh mtime would hide an edit
            # made in the same second as the index was written (racy git)
            shutil.copy2(index_path, tmp_i)
        else:                                  # git reads a missing index as an empty one
            g(["read-tree", "--empty"], tmp_i)
        unmerged = g(["ls-files", "-u", "-z"], tmp_i)
        conflicted = bool(unmerged)
        if conflicted:
            # a conflicted index has no tree: its staged (stage 0) entries are kept as
            # they are, and each conflicted path as our side (stage 2), or left out when
            # our side deleted it; the work tree, conflict markers and all, is the
            # work-tree part
            entries = _index_entries(unmerged)
            g(["update-index", "--force-remove", "-z", "--stdin"], tmp_i,
              stdin=_nul(sorted({path for path, *_ in entries})))
            ours = [f"{mode} {sha}\t{path}" for path, stage, mode, sha in entries
                    if stage == "2"]
            if ours:
                g(["update-index", "-z", "--index-info"], tmp_i, stdin=_nul(ours))
            g(["read-tree", "--empty"], tmp_u)
            g(["update-index", "-z", "--index-info"], tmp_u,
              stdin=_nul(f"{mode} {sha}\t{stage}/{path}" for path, stage, mode, sha in entries))
            stages = _out(g(["commit-tree", _out(g(["write-tree"], tmp_u)), "-m",
                             "the versions of the conflicted paths: <stage>/<path>"]))
        index_tree = _out(g(["write-tree"], tmp_i))
        untracked = _untracked(top, dl, {"GIT_INDEX_FILE": tmp_i})
        size = 0
        for rel in untracked:
            try:
                size += os.lstat(os.path.join(top, rel)).st_size
            except OSError:
                pass
        if size > MAX_UNTRACKED_BYTES:
            raise PreserveError(f"untracked files total over the "
                                f"{MAX_UNTRACKED_BYTES // (1024 * 1024)} MB limit")
        if os.path.exists(index_path):
            shutil.copy2(index_path, tmp_w)    # the real index, conflicts included
        else:
            g(["read-tree", "--empty"], tmp_w)
        # no pathspec: since git 2.0 `add -u` covers the whole work tree; `-- ':/'` fails
        # "did not match any file" on an empty index. On a conflicted index it stages the
        # work tree's file, conflict markers and all.
        g(["add", "-u"], tmp_w)
        work_tree = _out(g(["write-tree"], tmp_w))
        if untracked:
            g(["read-tree", "--empty"], tmp_u)
            g(["update-index", "--add", "-z", "--stdin"], tmp_u,
              stdin="\0".join(untracked).encode("utf-8", "surrogateescape") + b"\0")
            u_tree = _out(g(["write-tree"], tmp_u))
            u_commit = _out(g(["commit-tree", u_tree, "-m", "untracked files"]))
    finally:
        for t in (tmp_i, tmp_w, tmp_u, tmp_none):
            for f in (t, t + ".lock"):
                try:
                    os.unlink(f)
                except OSError:
                    pass
    if work_tree == head_tree and index_tree == head_tree and not u_commit and not conflicted:
        return None
    branch = _out(g(["symbolic-ref", "-q", "--short", "HEAD"], check=False)) or "HEAD"
    if not head:
        # no commit yet: a parentless commit of the empty tree is the base a restore
        # compares against (every saved file is then new)
        g(["mktree"], stdin=b"")                                 # writes the empty tree
        head = _out(g(["commit-tree", empty_tree, "-m", f"no commit yet on {branch}"]))
    msg = f"SwarmAI preserved on {branch}: {why[:200]}"
    # the stages hang on the index commit, so the save stays one ref and one stash shape
    i_commit = _out(g(["commit-tree", index_tree, "-p", head, *(["-p", stages] if stages else []),
                       "-m", f"index on {branch}"]))
    parents = ["-p", head, "-p", i_commit] + (["-p", u_commit] if u_commit else [])
    w_commit = _out(g(["commit-tree", work_tree, *parents, "-m", msg]))
    detail = {"commit": w_commit, "head": head, "untracked": len(untracked)}
    if conflicted:
        detail.update(conflicted=True, stages=stages)
        merging = _out(g(["rev-parse", "-q", "--verify", "MERGE_HEAD"], check=False))
        if merging:
            detail["merge_head"] = merging
    entry = Entry(_new_id(), "git-worktree", top, detail=detail)
    ref = REF_PREFIX + entry.id
    g(["update-ref", ref, w_commit, ""])                         # create-only
    entry.refs = [ref]
    try:
        tmp = _tmp_dir()
        _write_manifest(tmp, entry, {"why": why[:300]})
        _commit_entry(tmp, entry.id)
    except OSError as exc:
        # the ref holds the save; without a manifest `restore` cannot find it by id
        raise PreserveError(f"saved as {ref} but its manifest failed "
                            f"({exc.strerror or exc})") from exc
    try:
        prune(protect={entry.id} | set(_protect))
    except Exception as exc:  # noqa: BLE001 — a failed prune never undoes a made save
        logger.warning("preserve: prune after saving %s failed: %s", entry.id, exc)
    return entry


def preserve_git_stashes(repo_dir: str, *, why: str = "",
                         timeout: "float | None" = 15.0) -> "Entry | None":
    """Keep every current stash entry's commit at ``refs/swarm-preserved/<id>-stash-<n>``
    (n = its ``stash@{n}`` position). None when the stash list is empty."""
    dl = _Deadline(timeout)
    top = _top(repo_dir, dl)
    raw = _out(_git(top, ["stash", "list", "--format=%H%x00%gs"], check=False, deadline=dl))
    stashes = [line.split("\0", 1) for line in raw.splitlines() if line.strip()]
    if not stashes:
        return None
    entry = Entry(_new_id(), "git-stash", top)
    made = []
    try:
        for n, (sha, _subject) in enumerate(stashes):
            ref = f"{REF_PREFIX}{entry.id}-stash-{n}"
            _git(top, ["update-ref", ref, sha, ""], deadline=dl)
            made.append(ref)
    except PreserveError:
        for ref in made:
            _git(top, ["update-ref", "-d", ref], check=False)
        raise
    entry.refs = made
    entry.detail = {"stashes": [{"commit": s, "subject": (rest[0] if rest else "")}
                                for s, *rest in stashes]}
    try:
        tmp = _tmp_dir()
        _write_manifest(tmp, entry, {"why": why[:300]})
        _commit_entry(tmp, entry.id)
    except OSError as exc:
        raise PreserveError(f"saved as {made[0]}… but its manifest failed "
                            f"({exc.strerror or exc})") from exc
    try:
        prune(protect={entry.id})
    except Exception as exc:  # noqa: BLE001 — a failed prune never undoes a made save
        logger.warning("preserve: prune after saving %s failed: %s", entry.id, exc)
    return entry


def _blob(top: str, sha: str) -> bytes:
    return _git(top, ["cat-file", "blob", sha])


def _file_bytes(path: str) -> "bytes | None":
    try:
        if os.path.islink(path):
            return os.readlink(path).encode("utf-8", "surrogateescape")
        with open(path, "rb") as fh:
            return fh.read()
    except FileNotFoundError:
        return None
    except OSError:               # a directory (IsADirectoryError; PermissionError on Windows)
        return b"\0<not a file>"


def _tree_files(top: str, treeish: str) -> dict:
    """``{path: (mode, blob sha)}`` of every file in *treeish*."""
    raw = _git(top, ["ls-tree", "-r", "-z", "--full-tree", treeish])
    out = {}
    for rec in raw.decode("utf-8", "surrogateescape").split("\0"):
        if not rec:
            continue
        meta, path = rec.split("\t", 1)
        mode, _typ, sha = meta.split()
        out[path] = (mode, sha)
    return out


def _write_snapshot(top: str, rel: str, mode: str, sha: str) -> None:
    target = os.path.join(top, rel)
    data = _blob(top, sha)
    os.makedirs(os.path.dirname(target) or ".", exist_ok=True)
    if os.path.lexists(target) and (os.path.islink(target) or not os.path.isdir(target)):
        os.unlink(target)
    if mode == "120000" and os.name != "nt":
        os.symlink(data.decode("utf-8", "surrogateescape"), target)
        return
    with open(target, "wb") as fh:
        fh.write(data)
    if mode == "100755" and os.name != "nt":
        os.chmod(target, os.stat(target).st_mode | 0o111)


def _lost_stages(top: str, m: dict, base: dict) -> "tuple[list, list]":
    """``(paths to make conflicted again, those of them whose index entry was changed since
    the save)`` for a save made in a merge conflict. A discard leaves such a path with the
    entry of the saved HEAD, or with none; any other entry is work staged since."""
    if not m.get("stages"):
        return [], []
    want: dict = {}
    for name, (mode, sha) in _tree_files(top, str(m["stages"])).items():
        stage, path = name.split("/", 1)
        want.setdefault(path, {})[stage] = (mode, sha)
    have: dict = {}
    for path, stage, mode, sha in _index_entries(_git(top, ["ls-files", "-s", "-z"])):
        if path in want:
            have.setdefault(path, {})[stage] = (mode, sha)
    lost = [(path, want[path]) for path in sorted(want) if have.get(path) != want[path]]
    # (no entry where the saved HEAD has the path: a deletion staged since)
    changed = [path for path, _ in lost
               if have.get(path, {}) != ({"0": base[path]} if path in base else {})]
    return lost, changed


def _put_stages_back(top: str, lost: list) -> None:
    """Make each path of *lost* conflicted again: its entries go, its saved stages come."""
    lines = []
    for path, stages in lost:
        zero = "0" * len(next(iter(stages.values()))[1])
        lines.append(f"0 {zero}\t{path}")
        lines += [f"{mode} {sha} {stage}\t{path}" for stage, (mode, sha) in sorted(stages.items())]
    _git(top, ["update-index", "-z", "--index-info"], stdin=_nul(lines))


def _restore_git_worktree(m: dict, force: bool) -> str:
    top = str(m["target"])
    commit = str(m["commit"])
    if _out(_git(top, ["cat-file", "-t", commit], check=False)) != "commit":
        raise PreserveError(f"the saved commit {commit[:12]} is gone from {top}")
    snap = _tree_files(top, commit)
    base = _tree_files(top, str(m["head"]))
    parents = _out(_git(top, ["rev-list", "--parents", "-n", "1", commit])).split()
    if len(parents) >= 4:
        snap.update(_tree_files(top, parents[3]))      # untracked files
    paths = sorted(set(snap) | set(base))
    todo, conflicts, same = [], [], 0
    for rel in paths:
        want = snap.get(rel)
        old = base.get(rel)
        if want == old:
            continue                                     # unchanged at save time
        cur = _file_bytes(os.path.join(top, rel))
        want_bytes = _blob(top, want[1]) if want else None
        if cur == want_bytes:
            same += 1
            continue
        old_bytes = _blob(top, old[1]) if old else None
        # what a discard leaves: the HEAD version, or no file (an untracked one removed)
        if cur == old_bytes or cur is None:
            todo.append((rel, want))
        else:
            conflicts.append((rel, want))
    lost, restaged = _lost_stages(top, m, base)
    changed = sorted({r for r, _ in conflicts} | set(restaged))
    if changed and not force:
        return (f"not restored: {len(changed)} file(s) changed since the save "
                f"({', '.join(changed[:10])}"
                f"{' …' if len(changed) > 10 else ''}); nothing was written. Rerun with "
                f"--force to overwrite them (their current state is saved first).")
    note = ""
    if changed:
        cur = preserve_git_worktree(top, why=f"before restoring {m['id']} --force",
                                    _protect={m["id"]})
        note = f"saved the current state as {cur.id} first; " if cur else ""
        todo += conflicts
    for rel, want in todo:
        target = os.path.join(top, rel)
        if want is None:
            if os.path.lexists(target) and not os.path.isdir(target):
                os.unlink(target)
        else:
            _write_snapshot(top, rel, want[0], want[1])
    if lost:
        _put_stages_back(top, lost)
    done = (note + f"restored {len(todo)} file(s) in {top} from {m['id']}"
            + (f" ({same} already matched)" if same else ""))
    if lost:
        done += f"; {len(lost)} path(s) are conflicted again, with the versions git had of them"
    if m.get("merge_head") and lost and not _git(
            top, ["rev-parse", "-q", "--verify", "MERGE_HEAD"], check=False).strip():
        done += (f". The merge itself has ended (it was with {str(m['merge_head'])[:12]}): a "
                 "commit now would not record it as merged, so start the merge again for that")
    return (done + "; the " + ("rest of the " if lost else "") + "index (staged state) is not "
            "changed: it is kept as the commit's second parent")


def _restore_git_stash(m: dict) -> str:
    top = str(m["target"])
    present = set(_out(_git(top, ["stash", "list", "--format=%H"], check=False)).split())
    restored = 0
    # oldest first, so the newest ends on top as stash@{0} again
    for s in reversed(m.get("stashes") or []):
        if s["commit"] in present:
            continue
        _git(top, ["stash", "store", "-m", (s.get("subject") or "restored") + " (restored)",
                   s["commit"]])
        restored += 1
    return f"put {restored} stash entr{'y' if restored == 1 else 'ies'} back in {top}"


def restore(entry_id: str, *, force: bool = False) -> str:
    """Put entry *entry_id* back and return what was done, in one line. Raises
    ``PreserveError`` when the entry is unknown or cannot be restored."""
    # an id copied from a sentence may carry its punctuation ("… restore <id>.")
    entry_id = os.path.basename(str(entry_id).strip().strip(".,;:!?)]}'\"`"))
    d = store_dir() / entry_id
    m = _read_manifest(d)
    if not m:
        raise PreserveError(f"no preserved entry {entry_id}")
    kind = m.get("kind")
    try:
        if kind == "file":
            return _restore_file(m)
        if kind == "git-worktree":
            return _restore_git_worktree(m, force)
        if kind == "git-stash":
            return _restore_git_stash(m)
    except OSError as exc:
        raise PreserveError(f"restore of {entry_id} failed ({exc.strerror or exc})") from exc
    raise PreserveError(f"entry {entry_id} has an unknown kind {kind!r}")


# ── CLI ──────────────────────────────────────────────────────────────────────

def main(argv: "Optional[list]" = None) -> int:
    ap = argparse.ArgumentParser(prog="core.preserve",
                                 description="List or restore what SwarmAI saved before "
                                             "an overwrite or a git discard.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("list", help="list the saved entries, newest last")
    r = sub.add_parser("restore", help="put a saved entry back")
    r.add_argument("id")
    r.add_argument("--force", action="store_true",
                   help="overwrite files that changed since the save (saved first)")
    ns = ap.parse_args(argv)
    if ns.cmd == "list":
        for m in list_entries():
            when = time.strftime("%Y-%m-%d %H:%M", time.localtime(float(m.get("created") or 0)))
            print(f"{m['id']}  {when}  {m.get('kind')}  {m.get('target')}  {m.get('why', '')}")
        return 0
    try:
        print(restore(ns.id, force=ns.force))
    except PreserveError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
