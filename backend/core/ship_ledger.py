"""ship_ledger — the landings on a repository's branch, and who owns each (design
docs/design/2026-12-01-ship-loop.md §3, §4.1, §4.5, §5.3).

A **landing** is one forward move of the branch on this machine: one reflog entry whose
old value is an ancestor of its new one. Its commits are ``git rev-list --first-parent
onto..new`` (a merge commit is one commit of its landing; what it merged in is not). Its
**owner** is read from what git already holds, first match wins:

1. the ``swarm-land`` stamp in the reflog message (``core/session_landings.stamp``,
   parsed by its ``_STAMP``) with a real session key; ``session=none`` does not match;
2. a ``Hive-Dispatch: <id>`` trailer on the landing's commits (``core/hive_return``) →
   the session that answers for that dispatch (``swarm_out._log_row_of`` +
   ``swarm_run.owner_of``); with no ``Hive-Dispatch`` trailer on any of them, the
   dispatch the stamp ``swarm-land hive/<id>`` names;
3. an ``Agent-Run: <id>`` trailer (``core/run_protocol/landing.run_trailer``) → that
   pipeline run's owner session (``swarm_run.lead``); with no ``Agent-Run`` trailer on
   any of them, the run the stamp ``swarm-land run/<id>`` names;
4. ``swarm-commit session=<key>`` in the reflog message: a commit made under
   ``session_landings.commit_action``'s ``GIT_REFLOG_ACTION``. The reader is ready; no
   session sets it yet (the session_landings module doc says why), so a direct commit
   is an outside landing today;
5. otherwise ``outside`` (a merge the person made, a terminal commit).

``owner`` is ``{"kind": "session"|"dispatch"|"run"|"outside", "id": str|None,
"session": str|None}``. A trailer is text any commit author writes (a pulled commit can carry a copied
``Hive-Dispatch`` line), so 2 and 3 count only on a move this machine's landing code
made for that same id: its reflog message starts ``swarm-land hive/<id> `` (return-land)
or ``swarm-land run/<id> `` (a pipeline run's landing). A pull, a merge or a commit
carrying such a trailer is outside, and so is a landing stamped for one id whose commits
name another. A repository whose Brain turned attribution off (core/repo_attribution)
lands without the trailers: there the stamp alone names the owner
(``session_landings.run_landing``). The reflog is local: it never leaves this machine.

``session`` is always the 12-hex session key
(``core.app_session_id.session_key``), the one form a stamp carries; ``id`` is the
session key, the dispatch id or the run id (None for outside). A dispatch or run whose
owner cannot be read keeps its kind with ``session`` None.

**The ledger** is one JSON file per repository, ``state/ship/<repo-key>.json`` under the
app data dir; the key is the repository's normalized ``origin`` URL (``repo_key``); a
repository whose origin was once not read as one (an ``ssh://`` URL) was keyed by its
checkout's path, and each store keyed so moves to the origin key (``earlier_key``). It
belongs to one checkout (``repo``): a write through another checkout of the same origin
is refused, and ``bound_repos`` keeps the first one it meets. The
daemon is its only writer: every write is a read-modify-write under a per-repo lock (a
thread lock and an flock on the sibling ``.lock`` file, which ``os.replace`` never swaps;
re-entrant in its thread, ``repo_lock``) and lands with temp file + rename. A file that cannot be read is renamed
``<name>.corrupt-<ts>`` (never deleted) and the ledger is rebuilt from the reflog; a file
of a NEWER schema version is left alone and refused. Landing states are ``STATES``.

``refresh`` reads local refs only (no fetch, no network): the branch's reflog (the raw
lines of the files backend, which name each entry's old id exactly; ``git reflog show``
chained for reftable), resolves only the entries after the ledger's cursor, never changes
a recorded landing's owner or commits, and marks a landing ``pushed`` when
``refs/remotes/origin/<branch>`` contains it.

**A landing that left the branch** (its commits rewritten away by a reset, a rebase or a
re-land with another message) stays in the ledger, as the reflog does. ``refresh`` decides
once per origin tip whether its change reached origin anyway (``_reconcile_left``): every
one of its commits' ``git patch-id --stable`` is among origin's commits since a day before
it landed (``LEFT_MARGIN_S``, at most ``LEFT_MAX_ORIGIN_COMMITS``), or merging its change
into origin's tip leaves origin's tree as it is (``git merge-tree --write-tree``). Then it
is ``shipped``, its why naming how and an engine's hold on it dropped; one its owner holds
keeps its state and hold (only the owner or the person releases it, as on origin) with
``reached``, the why, and is closed once released. Otherwise its state stays and it is
marked ``left_branch`` (its work may be lost), with ``left_checked``, the origin tip it was
decided against; it is decided again against each new origin tip until
``LEFT_RECHECK_S`` after it landed, at most ``LEFT_MAX_PER_PASS`` landings a pass, newest
first (never-decided ones before re-checks). ``unshipped`` answers what is still unshipped
for the status readers (core/ship_ci and core/ship_engine ``status``, and through them the
desktop), and for the wake's own fix landing; the readers that act only on the branch's own
work (Needs You, scan facts, the held landings a wake names) keep to ``on_branch``, the same
branch test. The Swarm Out refresh loop calls
``refresh_bound`` each pass: every bound main checkout's binding branch, on the
``ship_ledger`` executor pool (never the event loop or the default pool); it never raises.
After each repo's refresh the same pass runs ``core.ship_ci.watch``: CI on the branch's
pushed shas (part C).

Public (parts C and D of the design build on these; the shapes are the contract):

- ``refresh(repo, branch) -> Ledger``; ``load(repo) -> Ledger``; ``ledger_path(repo)``
- ``record_push(repo, sha, at, branch=None)``, ``record_ci(repo, sha, runs, state,
  branch=None)`` (``branch``: only that branch's landings),
  ``set_state(repo, landing_id, state, why)``, ``hold(repo, landing_id, why, by="owner",
  session=None, facts=None)`` (``HOLD_BY``, never one of ``RETIRED_HOLD_BY``),
  ``release_hold(repo, landing_id)``,
  ``mark_fix(repo, landing_id, red_sha)``, ``record_ship(repo, branch, facts,
  scans=None)``, ``record_delivery(repo, branch, landing_ids, record)`` (a command
  delivery SHIP accepted: ``delivered`` on each landing, ``deliveries[branch]``),
  ``record_delivery_failure(repo, branch, failure)`` (one it stopped:
  ``pending_delivery[branch]``), ``record_hand_delivery(repo, branch, landing_ids,
  review, session)`` (one the owner session delivered itself: ``delivered`` with ``by:
  hand``), ``clear_hand_delivery(repo, branch, landing_ids)`` (that mark withdrawn) — each
  returns the written Ledger; ``pin_url(repo, url) -> str|None`` (the URL SHIP fetches
  from and pushes to for a grant given before the grant recorded one: the first pass's,
  kept as ``url``); ``count(repo, landing_id, kind,
  add=1) -> int``; ``repo_lock(repo)`` (the lock across a SHIP pass, re-entrant)
- ``reached_origin(repo, landings, origin)`` (whether origin holds each one's change),
  ``landings_in_range(ledger, last_green_sha, red_sha)``,
  ``steward_for(ledger, red_range_owners, live_sessions) -> str|None``,
  ``on_branch(repo, branch, landings)`` (those the local branch still holds),
  ``unshipped(repo, branch, landings)`` (those not shipped yet, each with ``left_branch``)
- ``repo_key(repo)``, ``origin_url(repo)``, ``state_dir()``, ``bound_repos()``, ``refresh_all()``,
  ``refresh_bound()``; ``STATES``, ``CI_STATES``, ``COUNT_KINDS``, ``OWNER_KINDS``,
  ``HOLD_BY``, ``RETIRED_HOLD_BY``, ``SCHEMA_VERSION``, ``LedgerError``
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import subprocess
import threading
import time
import uuid
from collections import OrderedDict
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterable, Iterator, Optional, TypedDict

logger = logging.getLogger(__name__)

SCHEMA_VERSION = 1
#: a landing's states (design §4.2 / §5.2); the one list every writer checks against
STATES = ("landed", "pushed", "shipped", "red", "infra", "held")
#: a CI result's states as ``record_ci`` takes them (design §4.2's conclusions table)
CI_STATES = ("wait", "shipped", "superseded", "red", "infra")
#: ``revert``: the times a landing was reverted by a landing SHIP counted as the fix of a
#: red (core/ship_engine ``_is_fix``, at most ``ship_ci.MAX_FIX_ROUNDS``)
COUNT_KINDS = ("fix", "rerun", "revert")
OWNER_KINDS = ("session", "dispatch", "run", "outside")

GIT_TIMEOUT_S = 30.0
LOCK_TIMEOUT_S = 30.0
#: a refresh slower than this is logged (it runs on its own pool every pass)
SLOW_MS = 500
MAX_REFLOG_CHARS = 300
MAX_WHY_CHARS = 2000

_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_ZERO = re.compile(r"0+")
_BRANCH = re.compile(r"[A-Za-z0-9][A-Za-z0-9._/-]{0,199}")
_KEY = re.compile(r"[0-9a-f]{12}")
#: a raw reflog line's head (before the TAB): old new ident timestamp tz
_RAW = re.compile(r"([0-9a-f]{40,64}) ([0-9a-f]{40,64}) .* (\d+) [+-]\d{4}")
_GIT_ENV = {"GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C", "GIT_TERMINAL_PROMPT": "0"}
_DROP_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
             "GIT_OBJECT_DIRECTORY", "GIT_REFLOG_ACTION")
_LOG_FORMAT = ("%H%x1f%P%x1f%(trailers:key=Hive-Dispatch,valueonly,separator=%x2C)"
               "%x1f%(trailers:key=Agent-Run,valueonly,separator=%x2C)%x1e")


class LedgerError(Exception):
    """The ledger or the repository could not be read or written; the message is safe
    to show."""


class Owner(TypedDict):
    kind: str            # OWNER_KINDS
    id: Optional[str]    # session key, dispatch id or run id; None for outside
    session: Optional[str]   # 12-hex session key, or None


class Landing(TypedDict, total=False):
    id: str              # "l_" + 16 hex, stable across refreshes
    branch: str
    onto: str            # the branch before the move
    new: str             # the branch after it
    shas: list           # first-parent commits onto..new, oldest first
    owner: Owner
    at: int              # the reflog entry's time (unix seconds)
    reflog: str          # the reflog message (capped)
    # the ledger's own fields (refresh adds them)
    state: str           # STATES
    why: Optional[str]
    on_remote: bool      # refs/remotes/origin/<branch> was seen to contain ``new``
    pushes: list         # [{"sha", "at"}]: the record_push calls that carried it
    ci: list             # [{"sha", "state"}]: the record_ci results on shas containing it
    counts: dict         # {"fix": int, "rerun": int}
    hold: Optional[dict]     # {"why", "at", "from"} while held
    history: list        # [{"at", "state", "why"}]
    # absent on a ledger an older daemon wrote, and on a landing never off the branch
    left_branch: bool    # its commits left the branch and its change was not on origin
    left_checked: Optional[str]  # the origin tip that decision was made against
    reached: str         # an owner-held landing off the branch whose change origin holds


# ── git ─────────────────────────────────────────────────────────────────────

def _env() -> dict:
    env = {k: v for k, v in os.environ.items()
           if k not in _DROP_ENV and not k.startswith("GIT_CONFIG")}
    env.update(_GIT_ENV)
    return env


def _git(repo: Path, *args: str, ok=(0,), input_text: Optional[str] = None) -> "tuple[int, str]":
    env = _env()
    try:
        r = subprocess.run(["git", "-C", str(repo), "-c", "core.quotepath=off", *args],  # lifetime: a short local git command; starts no long-lived children
                           capture_output=True, timeout=GIT_TIMEOUT_S, env=env,
                           input=input_text.encode() if input_text is not None else None,
                           stdin=None if input_text is not None else subprocess.DEVNULL)
    except subprocess.TimeoutExpired:
        raise LedgerError(f"git {args[0]} timed out in {repo.name}") from None
    except OSError as e:
        raise LedgerError(f"git could not run in {repo.name} ({type(e).__name__})") from None
    if r.returncode not in ok:
        raise LedgerError(f"git {args[0]} failed in {repo.name} ({r.returncode})")
    return r.returncode, r.stdout.decode("utf-8", "replace")


def _check_branch(branch: str) -> str:
    if (not isinstance(branch, str) or not _BRANCH.fullmatch(branch) or ".." in branch
            or "//" in branch or branch.endswith((".lock", "/", "."))):
        raise LedgerError(f"not a branch name: {str(branch)[:80]!r}")
    return branch


def _real(repo: "str | Path") -> Path:
    return Path(os.path.realpath(str(repo)))


def _own_git_dir(repo: Path) -> Optional[Path]:
    """*repo*'s ``.git`` when it is a directory holding everything of the repository itself
    (what ``rev-parse --git-path`` names is then inside it); None for a linked worktree or a
    submodule (a file), a bare repository, or one that takes its data from another."""
    git = repo / ".git"
    return git if git.is_dir() and not (git / "commondir").exists() else None


def _exists(repo: Path, sha: str) -> bool:
    return _git(repo, "cat-file", "-e", f"{sha}^{{commit}}", ok=(0, 1, 128))[0] == 0


# ── the reflog ──────────────────────────────────────────────────────────────

def _entries(repo: Path, branch: str) -> "list[tuple[str, str, int, str]]":
    """The branch's reflog, oldest first: (old, new, at, message). The raw lines of the
    files backend name each entry's old id; under reftable the old id is the entry
    before's new one (an expired entry can make that one wrong; reftable has no raw
    lines to read instead)."""
    ref = f"refs/heads/{branch}"
    if _git(repo, "reflog", "exists", ref, ok=(0, 1))[0] != 0:
        return []
    own = _own_git_dir(repo)
    if own is not None:
        path = own / "logs" / ref
    else:
        raw = _git(repo, "rev-parse", "--git-path", f"logs/{ref}")[1].strip()
        path = Path(raw) if os.path.isabs(raw) else repo / raw
    if path.is_file():
        out = []
        for line in path.read_text("utf-8", "replace").splitlines():
            head, _tab, msg = line.partition("\t")
            m = _RAW.fullmatch(head)
            if m:
                out.append((m.group(1), m.group(2), int(m.group(3)), msg))
        return out
    text = _git(repo, "reflog", "show", "--date=unix", "--format=%H%x00%gs%x00%gd", ref, "--")[1]
    rows = []
    for line in text.splitlines():
        parts = line.split("\0")
        if len(parts) != 3 or not _SHA.fullmatch(parts[0]):
            continue
        at = re.search(r"@\{(\d+)\}$", parts[2])
        rows.append((parts[0], int(at.group(1)) if at else 0, parts[1]))
    rows.reverse()
    zero = "0" * 40
    return [(rows[i - 1][0] if i else zero, new, at, msg) for i, (new, at, msg) in enumerate(rows)]


def _commits(repo: Path, old: str, new: str) -> "Optional[list[tuple[str, str, list, list]]]":
    """The first-parent commits of a forward move old→new, newest first, as (sha, first
    parent, Hive-Dispatch values, Agent-Run values); None when the move is not forward
    (backwards, a rewrite, no move) or its commits are gone."""
    if old == new or _ZERO.fullmatch(old) or not _SHA.fullmatch(old) or not _SHA.fullmatch(new):
        return None
    rc, out = _git(repo, "log", "--first-parent", f"--format={_LOG_FORMAT}", f"{old}..{new}", "--",
                   ok=(0, 128))
    if rc != 0:
        if not (_exists(repo, old) and _exists(repo, new)):
            return None          # pruned: nothing to attribute
        raise LedgerError(f"git log failed in {repo.name}")
    recs = []
    for rec in out.split("\x1e"):
        fields = rec.strip("\n").split("\x1f")
        if len(fields) != 4 or not _SHA.fullmatch(fields[0]):
            continue
        split = lambda v: [x.strip() for x in v.split(",") if x.strip()]  # noqa: E731
        parent = (fields[1].split() or [""])[0]
        recs.append((fields[0], parent, split(fields[2]), split(fields[3])))
    if not recs:
        return None              # new is an ancestor of old: a move backwards
    if recs[-1][1] != old and _git(repo, "merge-base", "--is-ancestor", old, new,
                                   ok=(0, 1))[0] != 0:
        return None              # a rewrite: old is not in new's history
    return recs


def _session_owner(key: str) -> Owner:
    return {"kind": "session", "id": key, "session": key}


def _key_of(session_id: Any) -> Optional[str]:
    from core.app_session_id import session_key, valid_app_session_id
    return session_key(session_id) if valid_app_session_id(session_id) else None


def _dispatch_session(dispatch_id: str) -> Optional[str]:
    from core import swarm_out, swarm_run
    try:
        row = swarm_out._log_row_of(dispatch_id)
    except Exception as e:  # noqa: BLE001 — no such row: the dispatch answers for nobody
        logger.debug("ship_ledger: dispatch %s unreadable (%s)", dispatch_id, type(e).__name__)
        return None
    return _key_of(swarm_run.owner_of(row))


def _run_session(run_id: str) -> Optional[str]:
    from core import swarm_run
    try:
        found = swarm_run.lead(run_id)
    except Exception as e:  # noqa: BLE001 — an unreadable run answers for nobody
        logger.debug("ship_ledger: run %s unreadable (%s)", run_id, type(e).__name__)
        return None
    return _key_of(found.owner) if found is not None else None


def _owner(message: str, commits: "list[tuple[str, str, list, list]]") -> Owner:
    """The landing's owner (the module doc's order; first match wins). *commits* newest
    first: the newest commit naming a dispatch or run is the one that counts."""
    from core.session_landings import _COMMIT, _STAMP
    from core.swarm_out_results import DISPATCH_ID_RE
    from core.swarm_run import RUN_ID_RE
    m = _STAMP.match(message)
    if m:
        return _session_owner(m.group(2))
    # a trailer counts only on the move this machine's landing code made for its id
    for _sha, _p, dispatches, _runs in commits:
        for did in dispatches:
            if DISPATCH_ID_RE.fullmatch(did) and message.startswith(f"swarm-land hive/{did} "):
                return {"kind": "dispatch", "id": did, "session": _dispatch_session(did)}
    # no trailer of that kind at all (a repo with attribution off): the stamp names it
    from core.session_landings import run_landing
    landed = run_landing(message)
    if landed and landed[0] == "hive" and DISPATCH_ID_RE.fullmatch(landed[1]) \
            and not any(d for _s, _p, d, _r in commits):
        return {"kind": "dispatch", "id": landed[1], "session": _dispatch_session(landed[1])}
    for _sha, _p, _d, runs in commits:
        for rid in runs:
            if RUN_ID_RE.fullmatch(rid) and message.startswith(f"swarm-land run/{rid} "):
                return {"kind": "run", "id": rid, "session": _run_session(rid)}
    if landed and landed[0] == "run" and RUN_ID_RE.fullmatch(landed[1]) \
            and not any(r for _s, _p, _d, r in commits):
        return {"kind": "run", "id": landed[1], "session": _run_session(landed[1])}
    m = _COMMIT.match(message)
    if m:
        return _session_owner(m.group(1))
    return {"kind": "outside", "id": None, "session": None}


def _landing_id(branch: str, old: str, new: str, at: int, message: str) -> str:
    """Stable across refreshes (a reflog selector shifts as entries are added), one per
    entry: a reset away and back again within one second is two entries."""
    raw = f"{branch}\0{old}\0{new}\0{at}\0{message}".encode("utf-8", "replace")
    return "l_" + hashlib.sha256(raw).hexdigest()[:16]


def _first_parent(repo: Path, sha: str) -> Optional[str]:
    rc, out = _git(repo, "rev-parse", "--verify", "--quiet", f"{sha}^1", ok=(0, 1, 128))
    out = out.strip()
    return out if rc == 0 and _SHA.fullmatch(out) else None


def _amended_onto(repo: Path, old: str, new: str, msg: str) -> Optional[str]:
    """The commit an amend replaced *old* on, when the entry is ``git commit --amend``
    (git's own reflog action) and *new* sits on the same first parent as *old*; None for
    any other rewrite. An amend replaces the branch's last commit, so its landing is the
    amended commit onto that parent: without it the amended commit is on no landing and
    never ships, while the landing of the commit it replaced has left the branch."""
    if not msg.startswith("commit (amend): ") or not (_SHA.fullmatch(old) and _SHA.fullmatch(new)):
        return None
    parent = _first_parent(repo, new)
    return parent if parent and parent == _first_parent(repo, old) else None


def _landing(repo: Path, branch: str, entry: "tuple[str, str, int, str]") -> Optional[Landing]:
    old, new, at, msg = entry
    commits = _commits(repo, old, new)
    if commits is None:
        onto = _amended_onto(repo, old, new, msg)
        commits = _commits(repo, onto, new) if onto else None
        if commits is None:
            return None
        old = onto
    return {"id": _landing_id(branch, entry[0], new, at, msg), "branch": branch, "onto": old, "new": new,
            "shas": [c[0] for c in reversed(commits)], "owner": _owner(msg, commits),
            "at": at, "reflog": msg[:MAX_REFLOG_CHARS]}


# ── the ledger file ─────────────────────────────────────────────────────────

def state_dir() -> Path:
    from config import get_app_data_dir
    d = Path(get_app_data_dir()) / "state" / "ship"
    d.mkdir(parents=True, exist_ok=True)
    return d


#: (checkout, its .git/config's inode, mtime and size) -> its origin URL: one pass and one
#: attention read ask for it dozens of times per repository, and git is asked again only
#: once the config file changed
_ORIGINS: "dict[tuple, str]" = {}
_ORIGINS_MAX = 256
#: where git says a value came from when it is the checkout's own config file
_OWN_CONFIG = "file:.git/config"


def origin_url(repo: "str | Path") -> Optional[str]:
    """*repo*'s ``origin`` URL, None when it has none; LedgerError when git cannot answer
    (never read as "no origin": a key made from that loses the repository's holds, reds and
    grant). Kept per checkout while its ``.git/config`` is unchanged, and only when git says
    the URL is written in that file itself, which then holds no include and has no
    ``config.worktree`` beside it: a URL from anywhere else (an included file, another config
    level) is asked again every time, as is a linked worktree's (its ``.git`` is a file) and
    "no origin" (another config level can add one)."""
    real = _real(repo)
    cfg = real / ".git" / "config"
    key: Optional[tuple] = None
    try:
        st = cfg.stat()
        # looked for on every read: it can appear with .git/config unchanged
        if not (cfg.parent / "config.worktree").exists():
            key = (str(real), st.st_ino, st.st_mtime_ns, st.st_size)
    except OSError:
        pass
    kept = _ORIGINS.get(key) if key is not None else None
    if kept is not None:
        return kept
    rc, out = _git(real, "config", "--show-origin", "--get", "remote.origin.url", ok=(0, 1))
    where, _, url = out.strip().partition("\t") if rc == 0 else ("", "", "")
    value = url.strip() or None
    if key is not None and value is not None and where == _OWN_CONFIG and _no_include(cfg):
        if len(_ORIGINS) >= _ORIGINS_MAX:
            _ORIGINS.clear()
        _ORIGINS[key] = value
    return value


def _no_include(cfg: Path) -> bool:
    """Whether the config file *cfg* pulls in no other file (no ``[include`` /
    ``[includeIf`` section): then its own state is all that can change the origin it holds."""
    try:
        text = cfg.read_text(encoding="utf-8", errors="replace").lower()
    except OSError:
        return False
    return "[include" not in text.replace(" ", "")


def repo_key(repo: "str | Path") -> str:
    """The file name of *repo*'s ledger: its ``origin`` URL normalized as Hive repos are
    (core/task_repos: host lowercased, ``.git``, the port, the ssh user and the https /
    ``git@`` / ``ssh://`` spelling dropped) as a slug plus 8 hex of it; with no usable
    origin, ``local-<dir>-<8 hex of its real path>`` (``_local_key``). LedgerError when git
    cannot say what the origin is (``origin_url``)."""
    real = _real(repo)
    return url_key(origin_url(real)) or _local_key(real)


def url_key(url: Optional[str]) -> Optional[str]:
    """``repo_key``'s key of a repository URL (normalized as Hive repos are), or None when
    *url* is not one a repository is reached at."""
    from core import task_repos
    if not isinstance(url, str) or not url.strip():
        return None
    try:
        host, segs = task_repos._split(task_repos._origin_key(url.strip()))
    except task_repos.TaskRepoError:
        return None
    canon = "/".join([host, *segs])
    slug = re.sub(r"[^A-Za-z0-9._-]+", "-", canon.replace("/", "-"))[:80]
    return f"{slug}-{hashlib.sha256(canon.encode()).hexdigest()[:8]}"


def _local_key(real: Path) -> str:
    base = re.sub(r"[^A-Za-z0-9._-]+", "-", real.name).strip(".-")[:40] or "repo"
    return f"local-{base}-{hashlib.sha256(str(real).encode()).hexdigest()[:8]}"


def earlier_key(repo: "str | Path", key: Optional[str] = None) -> Optional[str]:
    """The key *repo*'s stores had before its origin was read as a repository: its path
    key (an ``ssh://`` origin before core/task_repos read that form); None when *key*
    (its ``repo_key``) is that path key. Each store keyed by ``repo_key`` carries what it
    kept there over (this ledger, core/ship_ci's record, core/ship_policy's grant)."""
    real = _real(repo)
    local = _local_key(real)
    return None if (key or repo_key(real)) == local else local


def move_earlier(path: Path, earlier: Optional[Path]) -> bool:
    """Under *path*'s store lock: rename the file kept under the earlier key to *path*
    when only that one exists (never copied, never overwriting); whether it moved."""
    if earlier is None or path.exists() or not earlier.is_file():
        return False
    os.replace(earlier, path)
    logger.info("ship_ledger: %s now keyed by its origin, %s", earlier.name, path.name)
    return True


def read_moving(parse, path: Path, earlier: Optional[Path]):
    """``parse(path)``, else ``parse(earlier)`` for a store read without its lock while
    ``move_earlier`` may rename it: read once more at *path* when the earlier one is gone
    by then, so a store being moved never reads as absent."""
    got = parse(path)
    if got is None and earlier is not None:
        got = parse(earlier)
        if got is None:
            got = parse(path)
    return got


def ledger_path(repo: "str | Path") -> Path:
    return state_dir() / f"{repo_key(repo)}.json"


def _empty(repo: Path) -> dict:
    return {"version": SCHEMA_VERSION, "repo": str(repo), "key": repo_key(repo),
            "cursors": {}, "landings": [], "pushes": [], "ci": {}, "updated_at": None}


class _Unreadable(Exception):
    pass


def _parse(path: Path) -> Optional[dict]:
    """The ledger at *path*; None when there is none. ``_Unreadable`` when it is not a
    ledger; LedgerError when it is one of a newer schema (never touched)."""
    try:
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError) as e:
        raise _Unreadable(type(e).__name__) from None
    try:
        data = json.loads(text)
    except ValueError:
        raise _Unreadable("not JSON") from None
    if not isinstance(data, dict) or not isinstance(data.get("version"), int):
        raise _Unreadable("not a ledger")
    if data["version"] > SCHEMA_VERSION:
        raise LedgerError(f"{path.name} is ledger version {data['version']}, newer than "
                          f"{SCHEMA_VERSION}: left as it is")
    if (data["version"] < 1 or not isinstance(data.get("landings"), list)
            or not all(isinstance(lg, dict) and isinstance(lg.get("id"), str)
                       for lg in data["landings"])
            or not isinstance(data.get("cursors"), dict) or not isinstance(data.get("ci"), dict)
            or not isinstance(data.get("pushes"), list)):
        raise _Unreadable("not a ledger")
    return data


def load(repo: "str | Path") -> dict:
    """The ledger of *repo* as written (no lock: every write is one rename). An absent or
    unreadable file reads as an empty ledger; the next write sets an unreadable one aside."""
    real = _real(repo)
    key = repo_key(real)
    ek = earlier_key(real, key)
    try:
        return read_moving(_parse, state_dir() / f"{key}.json",
                           state_dir() / f"{ek}.json" if ek else None) or _empty(real)
    except _Unreadable:
        return _empty(real)


_THREAD_LOCKS: "dict[str, threading.Lock]" = {}
_THREAD_LOCKS_GUARD = threading.Lock()
#: the keys this thread holds, with how deep (``_locked`` is re-entrant per thread)
_HELD = threading.local()


@contextmanager
def _locked(key: str) -> Iterator[None]:
    """The per-repo lock: a thread lock (flock does not order threads of one process on
    every platform) and an flock on ``<key>.json.lock``, the sibling the rename never
    swaps. Re-entrant in the thread that holds it, so the SHIP pass (core/ship_engine)
    holds it across its decision and push and still calls the writers below; a nested
    writer reads the file fresh, so no ``_update`` block may call another writer."""
    from utils.file_lock import flock_exclusive_nb, flock_unlock
    held = getattr(_HELD, "keys", None)
    if held is None:
        held = _HELD.keys = {}
    if held.get(key):
        held[key] += 1
        try:
            yield
        finally:
            held[key] -= 1
        return
    with _THREAD_LOCKS_GUARD:
        tl = _THREAD_LOCKS.setdefault(key, threading.Lock())
    if not tl.acquire(timeout=LOCK_TIMEOUT_S):
        raise LedgerError(f"the ledger {key} is busy")
    try:
        fd = open(state_dir() / f"{key}.json.lock", "a+")
        try:
            end = time.monotonic() + LOCK_TIMEOUT_S
            while True:
                try:
                    flock_exclusive_nb(fd)
                    break
                except (BlockingIOError, OSError):
                    if time.monotonic() > end:
                        raise LedgerError(f"the ledger {key} is busy") from None
                    time.sleep(0.05)
            held[key] = 1
            try:
                yield
            finally:
                held.pop(key, None)
                flock_unlock(fd)
        finally:
            fd.close()
    finally:
        tl.release()


@contextmanager
def repo_lock(repo: "str | Path") -> Iterator[None]:
    """Hold *repo*'s ledger lock across several reads and writes (the SHIP pass: its
    decision and push happen with no hold, release or other write in between). Every
    writer of this module takes it again in the same thread without waiting."""
    with _locked(repo_key(_real(repo))):
        yield


def _load_locked(repo: Path, path: Path) -> dict:
    """Under the lock: the ledger, an unreadable file renamed aside first (never deleted:
    the reflog still holds every landing it had, and the rebuild reads them again)."""
    try:
        return _parse(path) or _empty(repo)
    except _Unreadable as why:
        aside = path.with_name(f"{path.name}.corrupt-{time.strftime('%Y%m%dT%H%M%S')}"
                               f"-{uuid.uuid4().hex[:6]}")
        os.replace(path, aside)
        logger.warning("ship_ledger: %s unreadable (%s); set aside as %s and rebuilt from the "
                       "reflog", path.name, why, aside.name)
        return _empty(repo)


def _same_checkout(led: dict, real: Path) -> None:
    """The ledger is *real*'s: refused when it is another checkout's that still exists;
    taken over when that checkout is gone (the folder was moved). On a Hive the ledger
    follows the newest work order's clone of the origin (``hive_bound_repos``): an older
    order's clone, still there until the Host releases it, gives it up."""
    was = led.get("repo")
    if was and was != str(real):
        older_order = os.environ.get("SWARMAI_MODE") == "hive" and any(
            str(p) == str(real) for p, _b in hive_bound_repos())
        if Path(was).is_dir() and not older_order:
            raise LedgerError(f"this ledger belongs to the checkout {Path(was).name}, "
                              f"another checkout of the same origin than {real.name}")
        led["repo"] = str(real)


def _write(path: Path, data: dict) -> None:
    from core.run_lock import atomic_write_json
    data["updated_at"] = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    atomic_write_json(path, data)


@contextmanager
def _update(repo: "str | Path") -> Iterator[dict]:
    """Locked read-modify-write of *repo*'s ledger: the dict yielded is written when the
    block changed it."""
    real = _real(repo)
    key = repo_key(real)
    path = state_dir() / f"{key}.json"
    with _locked(key):
        ek = earlier_key(real, key)
        # its landings, holds and cursors move with it (renamed, never copied or lost)
        move_earlier(path, state_dir() / f"{ek}.json" if ek else None)
        led = _load_locked(real, path)
        _same_checkout(led, real)
        before = json.dumps(led, sort_keys=True)
        if led.get("key") != key:
            # the scan logs it prunes are named by its key (core/ship_engine
            # ``_prune_logs``): the ones written under the earlier key are pruned too
            if led.get("key"):
                led["key_before"] = led["key"]
            led["key"] = key
        yield led
        if json.dumps(led, sort_keys=True) != before:
            _write(path, led)


def _now() -> int:
    return int(time.time())


def _new_record(lg: Landing) -> Landing:
    return {**lg, "state": "landed", "why": None, "on_remote": False, "pushes": [], "ci": [],
            "counts": {k: 0 for k in COUNT_KINDS}, "hold": None, "history": []}


def _reached_origin(lg: dict, why: str) -> None:
    """*lg* is on origin now. A scan hold on it is dropped: the scan checks what SHIP is
    about to push, and a landing origin already holds (pushed outside SHIP, by the person
    or an older daemon's way out of a hold) is never scanned again, so the hold could only
    stay forever. An owner's hold stays the owner's to release."""
    lg["on_remote"] = True
    held = lg.get("hold") or {}
    if lg.get("state") == "held" and held.get("by") == "scan":
        lg["hold"] = None
        _set(lg, "pushed", f"{why}: the scan hold is moot once origin holds it")
    elif lg.get("state") == "landed":
        _set(lg, "pushed", why)


def _set(lg: dict, state: str, why: Optional[str]) -> None:
    lg["state"] = state
    lg["why"] = why
    lg.setdefault("history", []).append({"at": _now(), "state": state, "why": why})


#: (checkout, tip) -> [the pack stamp *tip* was last seen under, {candidate: contained}]
#: (``_contained``), the least recently used tips dropped above ``_ANSWERS_MAX`` tips and
#: answers together
_ANSWERS: "OrderedDict[tuple[str, str], list]" = OrderedDict()
_ANSWERS_MAX = 100_000
_ANSWERS_COUNT = [0]
_ANSWERS_LOCK = threading.Lock()
#: what in the daemon's environment points git at another history than the repository's own
_HISTORY_ENV = ("GIT_GRAFT_FILE", "GIT_SHALLOW_FILE", "GIT_REPLACE_REF_BASE",
                "GIT_ALTERNATE_OBJECT_DIRECTORIES")
#: files of a repository that make git read a commit's parents as others than it names
#: (a shallow boundary, a graft), or that hide from ``_history`` whether something does or
#: whether a commit is still there (refs in a reftable, objects of another repository)
_HISTORY_FILES = ("shallow", "info/grafts", "reftable", "objects/info/alternates")
#: checkout -> (its packed-refs file's state, whether that file holds a replace ref)
_PACKED_REPLACE: "dict[str, tuple[tuple, bool]]" = {}


def _history(repo: Path) -> "Optional[tuple]":
    """The state of *repo*'s pack directory when each commit there has, for good, the
    parents it names, so what a commit contains never changes; None when that can change
    (a shallow clone, a graft, a replace ref) or cannot be told from its files."""
    git = _own_git_dir(repo)
    if git is None or any(k in os.environ for k in _HISTORY_ENV):
        return None
    try:
        if any(os.path.lexists(git / f) for f in _HISTORY_FILES):
            return None
        if (git / "refs" / "replace").is_dir() and os.listdir(git / "refs" / "replace"):
            return None
        packed = git / "packed-refs"
        try:
            st = packed.stat()
            state = (st.st_ino, st.st_mtime_ns, st.st_size)
            kept = _PACKED_REPLACE.get(str(repo))
            if kept is None or kept[0] != state:
                kept = _PACKED_REPLACE[str(repo)] = (state, b" refs/replace/" in packed.read_bytes())
            if kept[1]:
                return None
        except FileNotFoundError:
            pass
        st = (git / "objects" / "pack").stat()
        return st.st_dev, st.st_ino, st.st_mtime_ns
    except OSError:
        return None


def _is_loose(repo: Path, sha: str) -> bool:
    return (repo / ".git" / "objects" / sha[:2] / sha[2:]).is_file()


def _keep_answers(repo: Path, tip: str, packs: tuple, answers: "dict[str, bool]") -> None:
    """Keep *answers* about *tip*, which git just read. A tip held as a loose object is
    looked for there next time; a packed one is there while no pack came or went."""
    stamp = None if _is_loose(repo, tip) else packs
    with _ANSWERS_LOCK:
        entry = _ANSWERS.get((str(repo), tip))
        if entry is None:
            entry = _ANSWERS[str(repo), tip] = [stamp, {}]
            _ANSWERS_COUNT[0] += 1
        before = len(entry[1])
        entry[0] = stamp
        entry[1].update(answers)
        _ANSWERS.move_to_end((str(repo), tip))
        _ANSWERS_COUNT[0] += len(entry[1]) - before
        while _ANSWERS_COUNT[0] > _ANSWERS_MAX:
            _ANSWERS_COUNT[0] -= 1 + len(_ANSWERS.popitem(last=False)[1][1])


def _contained(repo: Path, news: Iterable[str], tip: str) -> "set[str]":
    """The shas among *news* that *tip* contains (one rev-list: what the candidates
    reach that tip does not; a candidate not listed is in tip's history). A gone candidate
    is not contained; LedgerError when git cannot answer for the rest.

    For two commits the repository has, the answer never changes, so it is kept
    (``_ANSWERS``) and git is asked only about the others. Never kept or used: an answer
    about a commit that is not there (a fetch can bring it), and any answer while
    ``_history`` says a commit's parents can change. *tip* itself must still be there (a
    prune can take it), which its object file or the unchanged pack directory shows without
    git; what it contains then is too."""
    repo = _real(repo)
    cands = sorted({n for n in news if _SHA.fullmatch(n)})
    if not cands or not _SHA.fullmatch(tip):
        return set()
    packs = _history(repo)
    known: "dict[str, bool]" = {}
    there = False
    if packs is not None:
        with _ANSWERS_LOCK:
            entry = _ANSWERS.get((str(repo), tip))
            if entry is not None:
                _ANSWERS.move_to_end((str(repo), tip))
                known = {c: entry[1][c] for c in cands if c in entry[1]}
                there = entry[0] == packs
        there = entry is not None and (there or _is_loose(repo, tip))
    if not there and not _exists(repo, tip):
        return set()
    ask = [c for c in cands if c not in known]
    fresh = _ask_contained(repo, ask, tip) if ask else {}
    if packs is not None and (fresh or not there) and _history(repo) == packs:
        _keep_answers(repo, tip, packs, fresh)
    return {c for c, held in {**known, **fresh}.items() if held}


def _ask_contained(repo: Path, cands: "list[str]", tip: str) -> "dict[str, bool]":
    """git's answer for each of *cands* this repository has (``_contained``)."""
    rc, out = _git(repo, "rev-list", "--stdin", ok=(0, 128),
                   input_text="\n".join([*cands, f"^{tip}"]) + "\n")
    if rc != 0:      # a candidate is gone: ask again without the gone ones
        gone = _missing(repo, cands)
        cands = [c for c in cands if c not in gone]
        if not cands:
            return {}
        rc, out = _git(repo, "rev-list", "--stdin", ok=(0, 128),
                       input_text="\n".join([*cands, f"^{tip}"]) + "\n")
        if rc != 0:      # not a gone commit: git cannot answer, so nothing is decided
            raise LedgerError(f"git rev-list failed in {repo.name}")
    outside = set(out.split())
    return {c: c not in outside for c in cands}


def _missing(repo: Path, shas: Iterable[str]) -> "set[str]":
    """The commits among *shas* this repository does not have (one ``cat-file``)."""
    cands = sorted({s for s in shas if _SHA.fullmatch(s)})
    if not cands:
        return set()
    out = _git(repo, "cat-file", "--batch-check=%(objectname) %(objecttype)",
               input_text="\n".join(f"{c}^{{commit}}" for c in cands) + "\n")[1]
    have = {ln.split()[0] for ln in out.splitlines()
            if len(ln.split()) == 2 and ln.split()[1] == "commit"}
    return {c for c in cands if c not in have}


def on_branch(repo: "str | Path", branch: str, landings: Iterable[dict]) -> "list[dict]":
    """The landings among *landings* whose new commit the local *branch* still holds, in
    order. A landing whose commits left the branch (history rewritten by a reset or a
    rebase) stays in the ledger, as the reflog does, but nothing waits on it: it is never
    shipped (floor 4), shown as waiting, woken about or asked of the person (``unshipped``
    shows it as ``left_branch``). None of them when the branch is unreadable. Blocking (a
    rev-parse, and what ``_contained`` still has to ask)."""
    real = _real(repo)
    rows = list(landings)
    rc, out = _git(real, "rev-parse", "--verify", "--quiet",
                   f"refs/heads/{_check_branch(branch)}^{{commit}}", ok=(0, 1, 128))
    tip = out.strip()
    if rc != 0 or not _SHA.fullmatch(tip):
        return []
    held = _contained(real, [str(lg.get("new") or "") for lg in rows], tip)
    return [lg for lg in rows if lg.get("new") in held]


def unshipped(repo: "str | Path", branch: str, landings: Iterable[dict]) -> "list[dict]":
    """What is still unshipped of *branch*, the predicate of the status readers (core/ship_ci
    ``status``, core/ship_engine ``status``, and through them the desktop's ship chip and
    ship line): the landings among *landings* of *branch* that are not ``shipped`` and whose
    change origin was not found to hold (``reached``), in order, each a copy with
    ``left_branch``. Such a landing is on origin (``on_remote``: its CI has not shipped it
    yet), or the local branch holds it (waiting to ship), or neither: its commits left the
    branch and ``refresh`` did not find its change on origin (``_reconcile_left`` closes the
    ones whose change reached it), so ``left_branch`` is True and its work may be lost. It is
    never pushed, woken about or asked of the person (``on_branch``), only shown. Blocking
    (``on_branch``)."""
    rows = [lg for lg in landings if lg.get("branch") == branch and lg.get("state") != "shipped"]
    off = [lg for lg in rows if not lg.get("on_remote")]
    held = {lg.get("new") for lg in on_branch(repo, branch, off)} if off else set()
    out = []
    for lg in rows:
        off_branch = not lg.get("on_remote") and lg.get("new") not in held
        if off_branch and lg.get("reached"):
            continue          # its change is on origin: only its owner's hold is left of it
        out.append({**lg, "left_branch": off_branch})
    return out


def _remote_tip(repo: Path, branch: str) -> Optional[str]:
    rc, out = _git(repo, "rev-parse", "--verify", "--quiet",
                   f"refs/remotes/origin/{branch}^{{commit}}", ok=(0, 1, 128))
    tip = out.strip()
    return tip if rc == 0 and _SHA.fullmatch(tip) else None


# ── refresh ─────────────────────────────────────────────────────────────────

#: a refresh writes its progress after this many new landings (a first build of a long
#: reflog keeps what it resolved when a later entry fails)
CHUNK = 200


def refresh(repo: "str | Path", branch: str) -> dict:
    """Merge *branch*'s new landings into *repo*'s ledger and mark ``pushed`` what
    ``refs/remotes/origin/<branch>`` contains; returns the ledger. Only entries after
    the ledger's cursor are resolved (git and the owner readers run outside the lock),
    and the progress is written every ``CHUNK`` landings and when an entry fails (then
    the error is raised and the next pass goes on from there); a recorded landing is
    never changed but by its state, by the release of a hold of a kind no daemon raises
    any more (``RETIRED_HOLD_BY``: an older daemon's), and by the decision on a landing
    that left the branch (``_reconcile_left``). Local refs only."""
    real = _real(repo)
    _check_branch(branch)
    seen = load(real)
    _same_checkout(seen, real)
    cursor = (seen.get("cursors") or {}).get(branch)
    known = {lg["id"] for lg in seen["landings"]}
    entries = _entries(real, branch)
    start = 0
    if isinstance(cursor, dict):
        for i in range(len(entries) - 1, -1, -1):
            e = entries[i]
            if (e[0], e[1], e[2]) == (cursor.get("old"), cursor.get("new"), cursor.get("at")):
                start = i + 1
                break
    tip = _remote_tip(real, branch)
    # origin unchanged since the last pass: only the new landings can be on it now
    state = {"recheck": tip != (cursor.get("remote") if isinstance(cursor, dict) else None)}
    fresh: "list[Landing]" = []
    last = None
    try:
        for entry in entries[start:]:
            if _landing_id(branch, *entry) not in known:
                lg = _landing(real, branch, entry)
                if lg is not None:
                    fresh.append(lg)
            last = entry
            if len(fresh) >= CHUNK:
                _merge(real, branch, fresh, last, tip, state)
                fresh, last = [], None
    finally:
        led = _merge(real, branch, fresh, last, tip, state)
    return _reconcile_left(real, branch, tip) or led


def _merge(real: Path, branch: str, fresh: "list[Landing]", last, tip: Optional[str],
           state: dict) -> dict:
    """Write *fresh* landings and the cursor at entry *last* (None: the cursor stays),
    with the remote marks: every unmarked landing of *branch* is checked against *tip*
    the first time origin moved, the fresh ones every time."""
    cands = list(fresh)
    if state["recheck"] and tip:
        cands += load(real)["landings"]
    pending = [lg["new"] for lg in cands
               if lg.get("branch") == branch and not lg.get("on_remote")]
    on_remote = _contained(real, pending, tip) if tip else set()
    with _update(real) as led:
        ids = {lg["id"] for lg in led["landings"]}
        led["landings"].extend(_new_record(lg) for lg in fresh if lg["id"] not in ids)
        cur = led["cursors"].get(branch)
        if last is not None:
            led["cursors"][branch] = {"old": last[0], "new": last[1], "at": last[2],
                                      "remote": tip}
        elif isinstance(cur, dict):
            cur["remote"] = tip
        for lg in led["landings"]:
            held = lg.get("hold") or {}
            if (lg.get("branch") == branch and lg.get("state") == "held"
                    and held.get("by") in RETIRED_HOLD_BY):
                # an older daemon's hold whose floor is gone: back to where it was held from
                lg["hold"] = None
                back = held.get("from")
                _set(lg, back if back in STATES and back != "held" else "landed",
                     "hold released: its kind is no longer raised")
        for lg in led["landings"]:
            if lg.get("branch") != branch:
                continue
            if lg["new"] in on_remote and not lg.get("on_remote"):
                _reached_origin(lg, f"refs/remotes/origin/{branch} contains it")
            elif (lg.get("on_remote") and lg.get("state") == "held"
                    and (lg.get("hold") or {}).get("by") == "scan"):
                # marked on origin by an older daemon that kept the scan hold
                _reached_origin(lg, f"refs/remotes/origin/{branch} contains it")
    state["recheck"] = False
    return led


# ── landings that left the branch ───────────────────────────────────────────

#: how long before a landing origin's commits are read for its patch-ids: a re-land or a
#: rebase gives the commits a committer time after the landing; the margin is for clocks
LEFT_MARGIN_S = 86400
#: at most this many of origin's newest commits are read for patch-ids per pass (a landing
#: older than the window still gets the tree check)
LEFT_MAX_ORIGIN_COMMITS = 2000
#: a landing found lost is decided again against each new origin tip until this long after
#: it landed; then its last decision stands (it stays ``left_branch``, shown)
LEFT_RECHECK_S = 14 * 86400
#: at most this many landings are decided a pass, newest first
LEFT_MAX_PER_PASS = 50
#: one diff form on both sides of a patch-id comparison, whatever the person's git config
_PATCH_LOG = ("log", "-p", "--no-color", "--no-renames", "--no-ext-diff", "--no-textconv",
              "--format=commit %H")
_LEFT = "its commits left the branch"


def _patch_ids(repo: Path, log_args: "list[str]", revs: Optional[str] = None) -> "dict[str, str]":
    """``{commit: patch-id}`` of ``git log -p <log_args>`` streamed into ``git patch-id
    --stable`` as bytes (two processes for the whole set; *revs* is the log's stdin). A
    commit without a diff (a merge, an empty commit) has none. LedgerError when either
    fails or runs out of time."""
    env = _env()
    base = ["git", "-C", str(repo), "-c", "core.quotepath=off"]
    try:
        log = subprocess.Popen([*base, *_PATCH_LOG, *log_args, "--"],  # lifetime: ended below (wait / kill)
                               stdin=subprocess.PIPE if revs is not None else subprocess.DEVNULL,
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, env=env)
    except OSError as e:
        raise LedgerError(f"git could not run in {repo.name} ({type(e).__name__})") from None
    pid = None
    try:
        try:
            pid = subprocess.Popen([*base, "patch-id", "--stable"],  # lifetime: ended below (communicate / kill)
                                   stdin=log.stdout, stdout=subprocess.PIPE,
                                   stderr=subprocess.DEVNULL, env=env)
        except OSError as e:
            raise LedgerError(f"git could not run in {repo.name} ({type(e).__name__})") from None
        log.stdout.close()
        if revs is not None:
            def feed() -> None:
                try:
                    log.stdin.write(revs.encode())
                    log.stdin.close()
                except (BrokenPipeError, OSError):
                    pass
            threading.Thread(target=feed, daemon=True, name="ship-ledger-revs").start()
        try:
            out, _ = pid.communicate(timeout=GIT_TIMEOUT_S)
            rc = log.wait(timeout=GIT_TIMEOUT_S)
        except subprocess.TimeoutExpired:
            raise LedgerError(f"git patch-id timed out in {repo.name}") from None
        if rc != 0 or pid.returncode != 0:
            raise LedgerError(f"git log -p failed in {repo.name} ({rc}/{pid.returncode})")
    finally:
        for proc in (log, pid):
            if proc is not None and proc.poll() is None:
                proc.kill()
                proc.wait()
    ids: "dict[str, str]" = {}
    for line in out.decode("ascii", "replace").splitlines():
        parts = line.split()
        if len(parts) == 2 and _SHA.fullmatch(parts[0]) and _SHA.fullmatch(parts[1]):
            ids.setdefault(parts[1], parts[0])
    return ids


def _decide_left(real: Path, todo: "list[dict]", origin: Optional[str],
                 gone: "set[str]") -> "dict[str, Optional[str]]":
    """Whether each landing of *todo* (which left the branch) reached origin: ``{id: why}``,
    the why of a landing whose change *origin* holds, None for one it does not. A shared
    patch-id pass over all of them, then at most one ``merge-tree`` per landing the
    patch-ids did not settle. A git failure decides nothing closed: the landing stays
    visible as ``left_branch``."""
    out: "dict[str, Optional[str]]" = {lg["id"]: None for lg in todo}
    whole = [lg for lg in todo if origin and lg.get("shas")
             and all(_SHA.fullmatch(str(s)) for s in (lg.get("onto"), lg.get("new"), *lg["shas"]))
             and not ({lg.get("onto"), lg.get("new"), *lg["shas"]} & gone)]
    if not whole:
        return out
    mine: "dict[str, str]" = {}
    theirs: "dict[str, str]" = {}
    try:
        mine = _patch_ids(real, ["--no-walk=unsorted", "--stdin"],
                          revs="".join(f"{s}\n" for lg in whole for s in lg["shas"]))
        since = min(int(lg.get("at") or 0) for lg in whole) - LEFT_MARGIN_S
        for sha, pid in _patch_ids(real, ["--no-merges", f"--since=@{max(since, 0)}",
                                          f"--max-count={LEFT_MAX_ORIGIN_COMMITS}", origin]).items():
            theirs.setdefault(pid, sha)      # newest first: the newest origin commit with it
    except LedgerError as e:
        logger.info("ship_ledger: patch-ids of %s unread (%s); the tree check decides", real.name, e)
    tree = None
    for lg in whole:
        pids = [mine.get(s) for s in lg["shas"]]
        if all(p and p in theirs for p in pids):
            out[lg["id"]] = f"{_LEFT}; its change reached origin as {theirs[pids[-1]][:12]}"
            continue
        try:
            if tree is None:
                tree = _git(real, "rev-parse", "--verify", f"{origin}^{{tree}}")[1].strip()
            rc, merged = _git(real, "merge-tree", "--write-tree", f"--merge-base={lg['onto']}",
                              origin, lg["new"], ok=(0, 1))
        except LedgerError as e:
            logger.info("ship_ledger: whether landing %s reached origin is unknown (%s)", lg["id"], e)
            continue
        if rc == 0 and (merged.splitlines() or [""])[0].strip() == tree:
            out[lg["id"]] = f"{_LEFT}; its change is in origin's tree ({origin[:12]})"
    return out


def _settled(lg: dict, origin: Optional[str], now: int) -> bool:
    """Whether the landing (off the branch) needs no decision this pass: one decided lost
    against *origin* already, or past ``LEFT_RECHECK_S`` (its last decision stands); one its
    owner holds whose change origin holds (``reached``), until the hold is released."""
    if "left_checked" not in lg:
        return False
    if lg.get("reached"):
        return lg.get("state") == "held"
    if lg.get("left_branch"):
        return lg["left_checked"] == origin or now - int(lg.get("at") or 0) > LEFT_RECHECK_S
    return False


def _owner_held(lg: dict) -> bool:
    return lg.get("state") == "held" and ((lg.get("hold") or {}).get("by") or "owner") == "owner"


def _reconcile_left(real: Path, branch: str, origin: Optional[str]) -> Optional[dict]:
    """Decide the landings of *branch* that left the branch (module doc): close as
    ``shipped`` the ones whose change *origin* (``refs/remotes/origin/<branch>``) holds (one
    its owner holds keeps its hold and gets ``reached``), mark the others ``left_branch``
    with ``left_checked`` = *origin*, and unmark one that is back on the branch. A landing
    ``_settled`` is not decided again; at most ``LEFT_MAX_PER_PASS`` are decided a pass,
    never-decided ones first, then newest first (the rest wait for the next pass, shown as
    ``left_branch`` meanwhile). Git
    runs outside the lock (one rev-parse, what ``_contained`` still has to ask, and for the
    landings to decide one existence batch, the patch-id pass and at most one merge-tree
    each); under the lock nothing is written
    when the local branch moved since, and a landing whose hold changed since is left for
    the next pass. It writes only the ledger: never a ref, the index or the working tree
    (merge-tree writes objects only). The ledger written, or None when nothing changed; a
    git failure is logged and decides nothing."""
    rows = [lg for lg in load(real)["landings"]
            if lg.get("branch") == branch and not lg.get("on_remote")
            and lg.get("state") != "shipped" and _SHA.fullmatch(str(lg.get("new") or ""))]
    if not rows:
        return None
    now = _now()
    ref = f"refs/heads/{branch}^{{commit}}"
    try:
        rc, local = _git(real, "rev-parse", "--verify", "--quiet", ref, ok=(0, 1, 128))
        local = local.strip()
        if rc != 0 or not _SHA.fullmatch(local):
            return None          # an unreadable branch decides nothing
        held = _contained(real, [lg["new"] for lg in rows], local)
        back = {lg["id"] for lg in rows if lg["new"] in held
                and (lg.get("left_branch") or lg.get("reached"))}
        # never decided first, then newest first: by time, then by reflog order (the ledger
        # keeps it), so re-checks against a new origin tip never starve a first decision
        todo = [lg for _i, lg in sorted(
            ((i, lg) for i, lg in enumerate(rows)
             if lg["new"] not in held and not _settled(lg, origin, now)),
            key=lambda il: ("left_checked" not in il[1], int(il[1].get("at") or 0), il[0]),
            reverse=True)][:LEFT_MAX_PER_PASS]
        gone = _missing(real, [s for lg in todo
                               for s in (lg.get("onto") or "", lg["new"], *(lg.get("shas") or ()))])
        decided = _decide_left(real, todo, origin, gone) if todo else {}
    except LedgerError as e:
        logger.warning("ship_ledger: the landings that left %s of %s are undecided (%s)",
                       branch, real.name, e)
        return None
    if not back and not decided:
        return None
    seen = {lg["id"]: json.dumps(lg.get("hold"), sort_keys=True) for lg in todo}
    with _update(real) as led:
        try:
            rc, still = _git(real, "rev-parse", "--verify", "--quiet", ref, ok=(0, 1, 128))
        except LedgerError:
            rc, still = 1, ""
        if rc != 0 or still.strip() != local:
            return None          # the branch moved meanwhile: the next pass decides
        for lg in led["landings"]:
            if (lg.get("branch") != branch or lg.get("on_remote")
                    or lg.get("state") == "shipped"):
                continue
            if lg.get("id") in back:
                lg["left_branch"] = False
                lg.pop("left_checked", None)
                lg.pop("reached", None)
                lg.setdefault("history", []).append(
                    {"at": _now(), "state": lg.get("state"), "why": "back on the branch"})
                continue
            if lg.get("id") not in decided or json.dumps(lg.get("hold"), sort_keys=True) != seen[lg["id"]]:
                continue
            why = decided[lg["id"]]
            was_left = bool(lg.get("left_branch"))
            lg["left_checked"] = origin
            if why is not None:
                lg["left_branch"] = False
            if why is not None and _owner_held(lg):
                # an owner's hold stays the owner's to release (as on origin, _reached_origin);
                # once released, the next pass closes it
                if lg.get("reached") != why:
                    lg["reached"] = why
                    lg.setdefault("history", []).append(
                        {"at": _now(), "state": "held",
                         "why": f"{why}; its owner's hold stays until the owner releases it"})
                continue
            if why is not None:
                hold = lg.get("hold") or {}
                if hold:
                    why += f": the {hold.get('by')} hold is moot once origin holds its change"
                lg["hold"] = None
                lg.pop("reached", None)
                _set(lg, "shipped", why)
                continue
            lg.pop("reached", None)
            if not was_left:
                lg.setdefault("history", []).append(
                    {"at": _now(), "state": lg.get("state"),
                     "why": f"{_LEFT} and its change is not on origin: its work may be lost"})
            lg["left_branch"] = True
    return led


# ── the update API (parts C and D) ──────────────────────────────────────────

def _find(led: dict, landing_id: str) -> dict:
    for lg in led["landings"]:
        if lg.get("id") == landing_id:
            return lg
    raise LedgerError(f"no landing {str(landing_id)[:40]!r} in this ledger")


def _why(why: Any) -> Optional[str]:
    return None if why is None else str(why)[:MAX_WHY_CHARS]


def record_push(repo: "str | Path", sha: str, at: Any, branch: Optional[str] = None) -> dict:
    """A push of *sha* to the branch: every landing *sha* contains (of *branch* only, when
    given) gets the push (``pushes``), ``on_remote``, and ``pushed`` when it was ``landed``."""
    if not isinstance(sha, str) or not _SHA.fullmatch(sha):
        raise LedgerError("record_push needs a full commit sha")
    real = _real(repo)
    with _update(real) as led:
        entry = {"sha": sha, "at": at}
        if entry not in led["pushes"]:
            led["pushes"].append(entry)
        mine = [lg for lg in led["landings"] if branch is None or lg.get("branch") == branch]
        hit = _contained(real, [lg["new"] for lg in mine], sha)
        for lg in mine:
            if lg["new"] not in hit:
                continue
            if entry not in lg.setdefault("pushes", []):
                lg["pushes"].append(entry)
            _reached_origin(lg, f"pushed in {sha[:12]}")
        return led


def pin_url(repo: "str | Path", url: Optional[str]) -> Optional[str]:
    """The URL SHIP fetches from and pushes to for *repo* when the person's grant was given
    before core/ship_policy recorded the origin with it: the one this ledger keeps
    (``url``), else *url* (the checkout's origin as the first such pass read it), kept from
    then on. None when neither is set. Only the daemon writes this file (core/protected_paths
    ``ship_ledger_rule``); a grant given again records its own URL, which wins."""
    with _update(_real(repo)) as led:
        kept = led.get("url")
        if isinstance(kept, str) and kept:
            return kept
        if isinstance(url, str) and url:
            led["url"] = url
            return url
        return None


def record_ci(repo: "str | Path", sha: str, runs: "list[dict]", state: str,
              branch: Optional[str] = None) -> dict:
    """The CI result on *sha* (``CI_STATES``) with its *runs*: kept per sha (``ci``) and on
    every landing *sha* contains (of *branch* only, when given). ``shipped`` ships every
    contained landing that is not held: a fact about a sha already on the remote (design
    §3 "Shipped"; a later success ships the earlier landings it contains), so a landing
    above a hold that reached it is shipped too. Keeping a hold and what is above it off
    the remote is the push's floor (design §5.2), not this record's. Any other state
    changes no landing's state (who owns a red is ``landings_in_range``'s question)."""
    if state not in CI_STATES:
        raise LedgerError(f"CI state {str(state)[:20]!r} is not one of {', '.join(CI_STATES)}")
    if not isinstance(sha, str) or not _SHA.fullmatch(sha):
        raise LedgerError("record_ci needs a full commit sha")
    if not isinstance(runs, list) or not all(isinstance(r, dict) for r in runs):
        raise LedgerError("record_ci needs runs as a list of objects")
    try:
        runs = json.loads(json.dumps(runs))
    except (TypeError, ValueError):
        raise LedgerError("record_ci runs are not JSON") from None
    real = _real(repo)
    with _update(real) as led:
        led["ci"][sha] = {"state": state, "runs": runs, "at": _now()}
        mine = [lg for lg in led["landings"] if branch is None or lg.get("branch") == branch]
        hit = _contained(real, [lg["new"] for lg in mine], sha)
        for lg in mine:
            if lg["new"] not in hit:
                continue
            lg["ci"] = [c for c in lg.get("ci") or [] if c.get("sha") != sha]
            lg["ci"].append({"sha": sha, "state": state})
            if state == "shipped" and lg.get("state") not in ("shipped", "held"):
                _set(lg, "shipped", f"CI green on {sha[:12]}")
        return led


def set_state(repo: "str | Path", landing_id: str, state: str, why: Any) -> dict:
    """Set a landing's state (``STATES``). ``held`` is set only by ``hold`` (it records
    what to go back to); moving a held landing to another state ends its hold."""
    if state not in STATES:
        raise LedgerError(f"state {str(state)[:20]!r} is not one of {', '.join(STATES)}")
    if state == "held":
        raise LedgerError("a landing is held with hold(), which records what it goes back to")
    with _update(repo) as led:
        lg = _find(led, landing_id)
        lg["hold"] = None
        _set(lg, state, _why(why))
        return led


#: who holds a landing: its owner (``ship hold``: kept until released), or the SHIP
#: engine (core/ship_engine) for a fact it found, which it checks again every pass: a
#: failing exposure scan (``scan``). ``ship_change`` is read so a ledger an older daemon
#: wrote still loads (``RETIRED_HOLD_BY``)
HOLD_BY = ("owner", "scan", "ship_change")
#: hold kinds no daemon raises any more, kept in ``HOLD_BY`` for the ledgers that carry
#: them: ``ship_change`` held a landing that changed the push rules until the person
#: confirmed it, a floor that was removed. ``hold`` refuses them; ``refresh`` releases one
#: (every SHIP pass runs it, and the refresh loop runs it for every bound repository,
#: whatever its grant)
RETIRED_HOLD_BY = ("ship_change",)


def hold(repo: "str | Path", landing_id: str, why: Any, by: str = "owner",
         session: Optional[str] = None, facts: Optional[dict] = None) -> dict:
    """The landing is ``held`` (it and what is above it wait, design §5.2) until
    ``release_hold``. *by* is one of ``HOLD_BY``; *session* the session key that asked
    (an owner's hold); *facts* what an engine's hold rests on, as data its readers use
    instead of the *why* text (a scan hold: ``{origin, tip, missing, looked, logs, not_run}``,
    ``not_run`` absent on a hold an older daemon wrote; read by
    core/ship_ci ``open_facts``), kept as ``hold.facts``. An owner's hold is never turned
    into an engine's: a landing the owner holds stays the owner's to release."""
    if by not in HOLD_BY or by in RETIRED_HOLD_BY:
        live = [b for b in HOLD_BY if b not in RETIRED_HOLD_BY]
        raise LedgerError(f"a hold is by one of {', '.join(live)}")
    facts = json.loads(json.dumps(facts)) if facts is not None else None
    with _update(repo) as led:
        lg = _find(led, landing_id)
        prev = lg.get("hold") or {}
        if (lg.get("state") == "held" and prev.get("by", "owner") == by
                and prev.get("why") == _why(why) and prev.get("session") == session
                and prev.get("facts") == facts):
            return led               # the same hold again (an engine's, every pass): unchanged
        keep_owner = prev.get("by", "owner") == "owner" and bool(prev) and by != "owner"
        lg["hold"] = {"why": prev.get("why") if keep_owner else _why(why), "at": _now(),
                      "from": prev.get("from") or lg.get("state") or "landed",
                      "by": "owner" if keep_owner else by,
                      "session": prev.get("session") if keep_owner else session,
                      "facts": prev.get("facts") if keep_owner else facts}
        if lg.get("state") != "held":
            _set(lg, "held", lg["hold"]["why"])
        else:
            lg["why"] = lg["hold"]["why"]
        return led


def release_hold(repo: "str | Path", landing_id: str) -> dict:
    """Back to the state the landing had when it was held."""
    with _update(repo) as led:
        lg = _find(led, landing_id)
        held = lg.get("hold")
        lg["hold"] = None
        if lg.get("state") == "held":
            back = (held or {}).get("from")
            _set(lg, back if back in STATES and back != "held" else "landed", "hold released")
        return led


def mark_fix(repo: "str | Path", landing_id: str, red_sha: str) -> dict:
    """Record the landing as a fix (or revert) of the red on *red_sha*: while the line
    is red, a push whose tip contains such a landing ships (design §5.2 floor 5)."""
    if not isinstance(red_sha, str) or not _SHA.fullmatch(red_sha):
        raise LedgerError("a fix names the red commit by its full sha")
    with _update(repo) as led:
        lg = _find(led, landing_id)
        fixes = lg.setdefault("fix_for", [])
        if red_sha not in fixes:
            fixes.append(red_sha)
        return led


#: how many scan results the ledger keeps (``record_ship``), newest first
MAX_SCAN_RESULTS = 50


def record_ship(repo: "str | Path", branch: str, facts: dict,
                scans: Optional[dict] = None) -> dict:
    """What the last SHIP pass on *branch* found (``ship[branch]``: its outcome, the
    origin and local tips, a divergence and whose landings it stops) and the scan
    results it computed (``ship_scans``, by key, at most ``MAX_SCAN_RESULTS``). Written
    only when something but the time changed."""
    _check_branch(branch)
    facts = json.loads(json.dumps(facts))
    with _update(repo) as led:
        ship = led.setdefault("ship", {})
        old = dict(ship.get(branch) or {})
        if {k: v for k, v in old.items() if k != "at"} != {k: v for k, v in facts.items() if k != "at"}:
            ship[branch] = facts
        if scans:
            cache = led.setdefault("ship_scans", {})
            cache.update(json.loads(json.dumps(scans)))
            if len(cache) > MAX_SCAN_RESULTS:
                keep = sorted(cache, key=lambda k: cache[k].get("at") or 0)[-MAX_SCAN_RESULTS:]
                led["ship_scans"] = {k: cache[k] for k in keep}
        return led


#: the deliveries kept per branch (``record_delivery``), newest last
MAX_DELIVERIES = 50


def record_delivery(repo: "str | Path", branch: str, landing_ids: "list[str]",
                    record: dict) -> dict:
    """A command delivery SHIP accepted (core/ship_engine ``_deliver``, or a set's,
    core/ship_sets, whose *record* also names the set's repositories as ``set``): each
    landing of *landing_ids* gets ``delivered`` (``{review, tip, at}``), which a later pass reads so it
    never delivers that landing again (a review puts no local commit on origin, so the
    landing stays above it), and *record* (``review``, ``origin``, ``tip``, ``local``,
    ``commits``, ``rebased_past_build``) is appended to ``deliveries[branch]``, at most
    ``MAX_DELIVERIES``."""
    _check_branch(branch)
    record = json.loads(json.dumps(record))
    with _update(repo) as led:
        at = _now()
        mark = {"review": record.get("review"), "tip": record.get("tip"), "at": at}
        for landing_id in landing_ids:
            _find(led, landing_id)["delivered"] = dict(mark)
        rows = led.setdefault("deliveries", {}).setdefault(branch, [])
        rows.append({**record, "landings": list(landing_ids), "at": at})
        del rows[:-MAX_DELIVERIES]
        (led.get("pending_delivery") or {}).pop(branch, None)
        return led


def record_hand_delivery(repo: "str | Path", branch: str, landing_ids: "list[str]",
                         review: Optional[str], session: Optional[str]) -> dict:
    """The session that answers for these landings (or the person) delivered them itself,
    in *review* (a reference, shown only; None when it gave none): each landing of
    *landing_ids* gets ``delivered`` ``{review, tip, at, by: "hand", session}``, so no SHIP
    pass delivers it again (core/ship_engine ``owner_delivered`` checks who asks and what
    may be marked), and one row ``{review, landings, by: "hand", session, at}`` is
    appended to ``deliveries[branch]``. The mark can only stop a delivery, never send one:
    nothing of it reaches the person's commands. A landing already delivered keeps its
    mark (LedgerError). A delivery SHIP stopped (``pending_delivery[branch]``) whose
    landings are all delivered now is dropped: nothing of it is left to deliver, so its
    Needs You item goes."""
    _check_branch(branch)
    with _update(repo) as led:
        at = _now()
        rows = [_find(led, landing_id) for landing_id in landing_ids]
        for lg in rows:
            if lg.get("delivered"):
                raise LedgerError(f"landing {lg['id']} is already delivered")
        for lg in rows:
            lg["delivered"] = {"review": review, "tip": lg.get("new"), "at": at, "by": "hand",
                               "session": session}
        out = led.setdefault("deliveries", {}).setdefault(branch, [])
        out.append({"review": review, "landings": list(landing_ids), "by": "hand",
                    "session": session, "at": at})
        del out[:-MAX_DELIVERIES]
        stopped = (led.get("pending_delivery") or {}).get(branch)
        if isinstance(stopped, dict):
            ids = [x.get("id") for x in stopped.get("landings") or () if isinstance(x, dict)]
            by_id = {lg.get("id"): lg for lg in led["landings"]}
            if ids and all((by_id.get(i) or {}).get("delivered") for i in ids):
                led["pending_delivery"].pop(branch, None)
        return led


def record_close(repo: "str | Path", branch: str, landing_id: str, commits: "list[str]",
                 session: Optional[str]) -> dict:
    """Close a landing whose commits left the branch as ``shipped``: its change reached origin
    as *commits*, which neither the patch-ids nor the tree check could match (a re-land that
    changed the content, as after an exposure-scan hold). core/ship_engine ``owner_close``
    checks who asks and that *commits* are on origin and change every file the landing
    changed; here only that it is of *branch* and not on origin. Its hold (a scan's, or an
    owner's the engine let close) is cleared; ``closed`` ``{as, session, at, was: {state,
    hold}}`` keeps what it was (*session* None: the person). Nothing is pushed or delivered:
    a landing that left the branch never is."""
    _check_branch(branch)
    with _update(repo) as led:
        lg = _find(led, landing_id)
        if lg.get("branch") != branch:
            raise LedgerError(f"landing {lg['id']} is not of {branch}")
        if lg.get("state") == "shipped" or lg.get("on_remote"):
            raise LedgerError(f"landing {lg['id']} is already on origin")
        hold = lg.get("hold") or {}
        who = "the person" if session is None else f"session {session}"
        why = f"{_LEFT}; its change reached origin as {', '.join(c[:12] for c in commits)} (closed by {who})"
        if hold:
            why += f": the {hold.get('by') or 'owner'} hold is moot once origin holds its change"
        lg["closed"] = {"as": list(commits), "session": session, "at": _now(),
                        "was": {"state": lg.get("state"), "hold": lg.get("hold")}}
        lg["hold"] = None
        lg["left_branch"] = False
        lg.pop("reached", None)
        _set(lg, "shipped", why)
        return led


def clear_hand_delivery(repo: "str | Path", branch: str, landing_ids: "list[str]") -> dict:
    """Withdraw the hand-delivery marks of *landing_ids* (a mistaken ``ship delivered``,
    or a hand review that was abandoned): each is SHIP's to deliver again, and one row
    ``{landings, by: "hand", withdrawn: true, at}`` is appended to ``deliveries[branch]``;
    a stopped delivery that waited on such a mark (step ``by_hand``) is dropped, so the
    next pass delivers instead of keeping that stop. A landing whose mark is not a hand
    delivery's (SHIP's own, or none) is refused (LedgerError) and nothing is written."""
    _check_branch(branch)
    with _update(repo) as led:
        rows = [_find(led, landing_id) for landing_id in landing_ids]
        for lg in rows:
            if (lg.get("delivered") or {}).get("by") != "hand":
                raise LedgerError(f"landing {lg['id']} is not recorded delivered by hand")
        for lg in rows:
            lg.pop("delivered", None)
        if ((led.get("pending_delivery") or {}).get(branch) or {}).get("step") == "by_hand":
            led["pending_delivery"].pop(branch, None)
        out = led.setdefault("deliveries", {}).setdefault(branch, [])
        out.append({"landings": list(landing_ids), "by": "hand", "withdrawn": True,
                    "at": _now()})
        del out[:-MAX_DELIVERIES]
        return led


def reached_origin(repo: "str | Path", landings: "list[dict]", origin: str) -> "dict[str, bool]":
    """Whether *origin* holds each landing's change, under its own shas or others (a
    review merged as rebased commits): ``{id: bool}``, by the same decision a landing that
    left the branch is closed with (``_decide_left``: patch-ids, then a merge-tree with the
    landing's ``onto`` as merge base). A git failure answers False (core/ship_engine waits
    on it, never sends because of it). Local git only."""
    real = _real(repo)
    try:
        decided = _decide_left(real, list(landings), origin, set())
    except LedgerError:
        return {lg["id"]: False for lg in landings}
    return {k: bool(v) for k, v in decided.items()}


def record_delivery_failure(repo: "str | Path", branch: str, failure: dict) -> dict:
    """A command delivery SHIP stopped (core/ship_engine ``_command_delivery``): kept as
    ``pending_delivery[branch]`` (its origin, tip, step, why, the review it made if the
    deliver command ran, the landings, a fingerprint) until a delivery of the branch is
    accepted (``record_delivery``), another one stops, or its tip is on origin
    (``clear_delivery_failure``). Its own field, not the last pass's
    facts, which any later pass overwrites (a failed fetch, a hold): the engine reads it so
    the commands are not run again on the same origin and tip, and the Needs You item reads
    it too."""
    _check_branch(branch)
    failure = json.loads(json.dumps(failure))
    with _update(repo) as led:
        pending = led.setdefault("pending_delivery", {})
        old = pending.get(branch) or {}
        if {k: v for k, v in old.items() if k != "at"} != failure:
            pending[branch] = {**failure, "at": _now()}
        return led


def clear_delivery_failure(repo: "str | Path", branch: str, tip: str) -> bool:
    """Drop ``pending_delivery[branch]`` when it names *tip*: a stopped delivery whose tip
    reached origin some other way (its review merged by hand, another delivery) has
    nothing left to deliver (core/ship_engine ``_pass_locked``). True when one went."""
    _check_branch(branch)
    with _update(repo) as led:
        pending = led.get("pending_delivery") or {}
        if (pending.get(branch) or {}).get("tip") != tip:
            return False
        pending.pop(branch, None)
        return True


def count(repo: "str | Path", landing_id: str, kind: str, add: int = 1) -> int:
    """Add *add* to the landing's *kind* counter (``COUNT_KINDS``) and return it; 0 reads."""
    if kind not in COUNT_KINDS:
        raise LedgerError(f"counter {str(kind)[:20]!r} is not one of {', '.join(COUNT_KINDS)}")
    if not isinstance(add, int) or add < 0:
        raise LedgerError("count adds a whole number of zero or more")
    with _update(repo) as led:
        counts = _find(led, landing_id).setdefault("counts", {})
        counts[kind] = int(counts.get(kind) or 0) + add
        return counts[kind]


# ── owners of a red ─────────────────────────────────────────────────────────

def landings_in_range(ledger: dict, last_green_sha: Optional[str], red_sha: str) -> "list[dict]":
    """The ledger's landings with a commit in ``(last_green, red]`` on --first-parent,
    oldest first (no green yet: everything up to *red*). Reads the ledger's repo."""
    for s in (red_sha, last_green_sha):
        if s is not None and (not isinstance(s, str) or not _SHA.fullmatch(s)):
            raise LedgerError("a range is given by full commit shas")
    repo = _real(ledger["repo"])
    if not _exists(repo, red_sha):
        raise LedgerError(f"{red_sha[:12]} is not in {repo.name}")
    args = ["rev-list", "--first-parent", red_sha]
    if last_green_sha:
        args.append(f"^{last_green_sha}")
    rng = set(_git(repo, *args, "--")[1].split())
    return [lg for lg in ledger["landings"] if any(s in rng for s in lg.get("shas") or ())]


def steward_for(ledger: dict, red_range_owners: "list[Owner]",
                live_sessions: Iterable[str]) -> Optional[str]:
    """Who takes a red nobody owns (design §5.3), as a session key: the owner of the
    newest owned landing in the range; else the newest owner of a landing in this ledger
    that is live; else None. *live_sessions*: app session ids or session keys."""
    for owner in reversed(list(red_range_owners or ())):
        if owner.get("kind") != "outside" and owner.get("session"):
            return owner["session"]
    from core.app_session_id import session_key
    live = {s if _KEY.fullmatch(s) else session_key(s)
            for s in live_sessions or () if isinstance(s, str) and s}
    # newest first: by time, and in the ledger's own order (oldest first) within one second
    landings = list(ledger.get("landings") or ())
    for _i, lg in sorted(enumerate(landings), key=lambda x: (x[1].get("at") or 0, x[0]), reverse=True):
        who = (lg.get("owner") or {}).get("session")
        if who and who in live:
            return who
    return None


# ── the daemon's pass ───────────────────────────────────────────────────────

#: (orders' signature, the result) of the last ``_hive_orders`` (a push gate asks per command)
_HIVE_ORDERS: "list" = [None, []]


def _hive_orders() -> "list[tuple[Path, str, str]]":
    """(clone, branch, recorded URL) of each work order's writable clone on this Hive whose
    own origin is the URL the order recorded, newest order first, one clone per repository.
    Cached on the orders (their ids and times) and each clone's ``.git/config`` (its origin
    is read once per change of it)."""
    from config import get_swarmws
    from core import hive_workspace
    ws = Path(get_swarmws())
    rows = []
    for wid in hive_workspace._orders():
        order = hive_workspace.load(ws, wid) or {}
        at = order.get("prepared_at")
        for r in order.get("repos") or []:
            # an ``in_place`` clone (core/hive_workspace) is a task's that returns no
            # commits: its agent delivers from there with the repository's own command, not
            # through SHIP, so it is no SHIP checkout here (no grant, no ledger) and never
            # takes the ledger over from another order's clone of the same repository
            if not isinstance(r, dict) or r.get("access") != "write" or r.get("in_place") is True:
                continue
            ref, rel, url = r.get("ref"), r.get("dir"), r.get("url")
            if not isinstance(ref, str) or not ref or not isinstance(rel, str) or not isinstance(url, str):
                continue
            p = hive_workspace.work_path(ws, rel)
            if p is None or not (p / ".git").is_dir():
                continue
            try:
                st = (p / ".git" / "config").stat()
                stamp = (st.st_mtime_ns, st.st_size, st.st_ino)
            except OSError:
                stamp = None
            rows.append((float(at) if isinstance(at, (int, float)) else 0.0, wid,
                         os.path.realpath(str(p)), ref, url, stamp))
    sig = tuple(rows)
    if _HIVE_ORDERS[0] == sig:
        return _HIVE_ORDERS[1]
    out: "list[tuple[Path, str, str]]" = []
    keys: set = set()
    for _at, _wid, real, ref, url, _stamp in sorted(rows, key=lambda x: (x[0], x[1]), reverse=True):
        try:
            _check_branch(ref)
            want = url_key(url)
            if want is None or repo_key(real) != want:
                # the clone's origin is not the repository the order recorded (it was
                # changed in the clone): SHIP does not pass over it
                logger.warning("ship_ledger: the order clone %s has another origin than its "
                               "order recorded; SHIP passes over it no more", Path(real).name)
                continue
        except LedgerError:
            continue
        if want in keys:
            continue
        keys.add(want)
        out.append((Path(real), ref, url))
    _HIVE_ORDERS[0], _HIVE_ORDERS[1] = sig, out
    return out


def hive_bound_repos() -> "list[tuple[Path, str]]":
    """On the person's private SSH machine Hive holding their synced grants (core/host_sync
    ``active``): (clone, branch) of each work order's writable clone (core/hive_workspace),
    the branch being the one its binding delivers to (the order's ``ref``), newest order
    first and one clone per repository (the ledger is keyed by it). A clone counts only
    while its own origin is the URL the work order recorded (``hive_recorded_url``): the
    clone's config is the agent's to change, the order is not. A Brain on a Hive carries no
    checkout of its own (core/brain_sync sends ``bindings.yaml`` without its worktrees):
    the order's clone is where a dispatched task's work lands, so it is the checkout SHIP
    passes over there. [] on any other daemon."""
    if os.environ.get("SWARMAI_MODE") != "hive":
        return []
    from core import host_sync
    if not host_sync.active():
        return []
    return [(p, ref) for p, ref, _url in _hive_orders()]


def hive_recorded_url(repo: "str | Path") -> Optional[str]:
    """The URL the work order recorded for *repo*, a writable order clone on this Hive
    (``hive_bound_repos``), or None (not one, or not on such a Hive)."""
    if os.environ.get("SWARMAI_MODE") != "hive":
        return None
    from core import host_sync
    if not host_sync.active():
        return None
    real = os.path.realpath(str(repo))
    return next((url for p, _ref, url in _hive_orders() if str(p) == real), None)


def bound_repos() -> "list[tuple[Path, str]]":
    """(main checkout, binding branch) of every binding with a worktree whose ``.git`` is a
    directory (a linked worktree or a run's is not one), once per checkout and branch,
    and one checkout per origin (the ledger is keyed by it). On the person's private SSH
    machine Hive holding their synced grants: the work orders' clones
    (``hive_bound_repos``)."""
    if os.environ.get("SWARMAI_MODE") == "hive":
        from core import host_sync
        if host_sync.active():
            return hive_bound_repos()
    from config import get_swarmws
    from core.ddd_bindings import load_bindings
    ws = Path(os.path.realpath(str(get_swarmws())))
    out: "list[tuple[Path, str]]" = []
    owner_of_key: "dict[str, Path]" = {}
    projects = ws / "Projects"
    if not projects.is_dir():
        return out
    for project in sorted(projects.iterdir()):
        f = project / "bindings.yaml"
        if not f.is_file():
            continue
        try:
            doc = load_bindings(f)
        except Exception as e:  # noqa: BLE001 — one bad Brain never stops the others
            logger.debug("ship_ledger: %s unreadable (%s)", f, type(e).__name__)
            continue
        for b in doc.bindings:
            wt = getattr(b, "worktree", None)
            branch = getattr(getattr(b, "delivery_contract", None), "branch", None)
            if not wt or not branch:
                continue
            p = Path(os.path.realpath(os.path.expanduser(wt)))
            if p == ws or not (p / ".git").is_dir() or (p, branch) in out:
                continue
            try:
                key = repo_key(p)
            except LedgerError:
                continue
            if owner_of_key.setdefault(key, p) != p:
                logger.info("ship_ledger: %s is another checkout of %s's origin; its ledger "
                            "is %s's", p.name, owner_of_key[key].name, owner_of_key[key].name)
                continue
            out.append((p, branch))
    return out


def refresh_all() -> "list[dict]":
    """Refresh every bound repo's ledger, watch its pushed shas' CI (``core.ship_ci.watch``,
    which never raises, so floor 5 sees the newest red before anything is pushed), and for a
    repo whose ship grant is ``auto`` (core/ship_policy) then run its SHIP pass
    (core/ship_engine.ship_pass, which refreshes again under the lock it pushes under); one
    repo's failure is logged and the others go on. Blocking: ``refresh_bound`` runs it on
    its own pool."""
    from core import ship_ci, ship_engine
    out = []
    for repo, branch in bound_repos():
        t0 = time.monotonic()
        shipped = None
        try:
            led = refresh(repo, branch)
            ci = ship_ci.watch(repo, branch)
            if ship_engine.granted(repo, branch):
                # the SHIP pass (design §5): it refreshes the ledger itself, under the lock
                shipped = ship_engine.ship_pass(repo, branch)
                led = load(repo)
        except Exception as e:  # noqa: BLE001 — logged; tried again next pass
            logger.warning("ship_ledger: refreshing %s failed (%s)", repo.name, type(e).__name__)
            out.append({"repo": str(repo), "branch": branch, "error": type(e).__name__})
            continue
        ms = int((time.monotonic() - t0) * 1000)
        if ms >= SLOW_MS:
            logger.info("ship_ledger: refreshing %s took %d ms", repo.name, ms)
        row = {"repo": str(repo), "branch": branch, "ms": ms,
               "landings": sum(1 for lg in led["landings"] if lg.get("branch") == branch),
               "ci": ci}
        if shipped is not None:
            row["ship"] = shipped.get("outcome")
        out.append(row)
    return out


async def refresh_bound() -> None:
    """One pass of ``refresh_all`` on the ``ship_ledger`` pool. Never raises (but a
    cancel)."""
    import asyncio
    from core import executors
    try:
        await executors.run_in("ship_ledger", refresh_all)
    except asyncio.CancelledError:
        raise
    except Exception as e:  # noqa: BLE001 — tried again next pass
        logger.warning("ship_ledger: the refresh pass failed (%s)", type(e).__name__)
