"""session_landings — a session's landings, read from the stamp git keeps.

``session_worktree land`` and a pipeline run's landing (core/run_protocol/landing)
merge with ``GIT_REFLOG_ACTION="swarm-land <branch>
session=<key> turn=<id> onto=<commit>"`` (``stamp``: the one place the format is
written; ``<commit>`` is the one the landing's own commits sit on, so ``onto..new`` is
that landing's commits only), so the destination branch's reflog entry for that update is the landing's
one record: git writes it under its own ref lock, and the entry's sha is the branch
head (design docs/design/2026-10-25-turn-result-card.md §3-§4, v9). The branch is
``session/<key>-<name>`` or, for a pipeline run, ``run/<run id>`` (design
2026-10-29-pipeline-retro-fixes F1). Apart from ``stamp`` this module only reads it:

- no turn window, no neighbour logic: an entry means a landing only by its own
  message, matched exactly, with this session's key;
- every shown fact is checked against git now: ``onto`` an ancestor of ``new``
  (else the stamp is dropped and counted ``unverified``), the commits and files of
  ``onto..new``, and whether ``new`` is still on the destination branch;
- what cannot be read is said: ``unknown`` (``timeout``, ``unreadable``), and
  ``truncated`` when there are more landings than the caller's limit.

All git calls share one ``Deadline``: each call's timeout is the time left, and no
call starts once it has run out (a cancelled executor future does not stop git, so
the per-call timeout is what bounds it). Read-only, ``GIT_OPTIONAL_LOCKS=0``.

**Where a landing is read** (``_names``): a landing moves the branch its checkout has
checked out, so git wrote its stamp into that checkout's ``HEAD`` reflog too. That file is
looked at first, without git: only a checkout whose file names the turn (or the session) is
searched, with one ``git log -g --all --grep-reflog`` (no entry cap, any destination
branch). A checkout that keeps no such file (git's reftable format) is the one case where
git has to be asked to know. So ``unknown`` never names a checkout without a landing of the
session, as far as its reflog says.

A commit made with ``GIT_REFLOG_ACTION=commit_action(<session>)`` ("swarm-commit
session=<key>") is written by git as ``swarm-commit session=<key>: <subject>``;
``_COMMIT`` reads it back (the ship ledger's owner of a direct commit, core/ship_ledger).
Nothing sets it for a whole session: git uses ``GIT_REFLOG_ACTION`` for every ref it
moves, so a session-wide value would replace ``checkout: moving from`` (``git checkout
-`` and ``@{-1}`` stop working), ``fetch`` (core/task_repos reads it) and the
``commit`` / ``rebase (pick)`` words commit_coverage reads. A landing command sets its
own value (``stamp``), so its move carries the ``swarm-land`` stamp whatever the shell has.

A Hive return-land (core/hive_return, in the daemon) stamps ``swarm-land hive/<dispatch id>
...`` the same way, with the session and turn of the command that asked for it (``named``).
It is a landing of that session, shown under its run's title. One stamped ``session=none``
(the person's button, and every one made before the command named its session) is the
session's whose land entry in the run's decision record holds that commit
(``swarm_out_record.landed_by``); it names no turn, so only Canvas shows it.
``run_landing`` reads the run or dispatch of a pipeline or Hive landing stamp
(with a session key or ``none``) for the readers that need it when the landed commits
carry no ``Agent-Run`` / ``Hive-Dispatch`` trailer (core/repo_attribution).

Public: ``stamp``, ``named``, ``attribution``, ``commit_action``, ``run_landing``,
``Deadline``, ``read_turn``, ``read_session``, ``landed_path``.
"""
from __future__ import annotations

import logging
import os
import re
import subprocess
import time
from typing import Optional

logger = logging.getLogger(__name__)

MAX_SUBJECTS = 10
#: whose (``named``) return-lands move a branch right now, in this process: a turn that ends
#: (a Stop) while its own still runs has a landing nobody can read yet (core/turn_changes)
UNDER_WAY: "list[tuple[str, str]]" = []

_STAMP = re.compile(
    r"^swarm-land ((?:session|run)/[A-Za-z0-9._/-]+) session=([0-9a-f]{12}) "
    r"turn=([0-9a-f]{32}|none) onto=([0-9a-f]{40}): Fast-forward$")
#: any landing's stamp, one of an agent run (a pipeline run's ``run/<run id>``, a Hive
#: return-land's ``hive/<dispatch id>``) and one with no session key too: the readers here.
#: ``_STAMP`` stays without a Hive's: ship_ledger and commit_coverage read a Hive landing by
#: its dispatch (``run_landing``), not as its session's
_ANY_STAMP = re.compile(
    r"^swarm-land ((?:session|run|hive)/[A-Za-z0-9._/-]+) session=([0-9a-f]{12}|none) "
    r"turn=([0-9a-f]{32}|none) onto=([0-9a-f]{40}): Fast-forward$")
#: a branch move git made under ``commit_action``'s ``GIT_REFLOG_ACTION``; git adds
#: ``: <subject>`` (a commit), ``: Fast-forward`` (a merge) or `` (<step>)`` (a rebase)
_COMMIT = re.compile(r"^swarm-commit session=([0-9a-f]{12})(?=[ :(]|$)")
_DIFF = ("diff", "--no-renames", "--no-ext-diff", "--no-textconv")


def named(session_id: "Optional[str]", turn_id: "Optional[str]") -> "tuple[str, str]":
    """(session key, turn id) as a stamp carries them, each ``none`` when absent or invalid."""
    from core import app_session_id as asi
    return (asi.session_key(session_id) if asi.valid_app_session_id(session_id) else "none",
            turn_id if asi.valid_turn_id(turn_id) else "none")


def attribution() -> "tuple[str, str]":
    """(session key, turn id) of the landing this process makes (``named``).
    ``SWARM_APP_SESSION_ID`` / ``SWARM_TURN_ID`` come from the session's env or from
    run_owner_gate (design 2026-10-25-turn-result-card.md §3.2)."""
    return named(os.environ.get("SWARM_APP_SESSION_ID"), os.environ.get("SWARM_TURN_ID"))


def stamp(branch: str, onto: str, by: "Optional[tuple[str, str]]" = None) -> str:
    """The ``GIT_REFLOG_ACTION`` a landing of *branch* onto the commit *onto* merges
    with: the record ``read_turn`` / ``read_session`` read back (``_ANY_STAMP``). *by*:
    whose it is (``named``); None: this process's own (``attribution``)."""
    key, turn = by or attribution()
    return f"swarm-land {branch} session={key} turn={turn} onto={onto}"


def run_landing(message: str) -> "tuple[str, str, str] | None":
    """(``"run"`` | ``"hive"``, the run or dispatch id, the commit it landed onto) of a
    reflog *message* that is an agent run's landing stamp, else None: ship_ledger and
    commit_coverage read the run or dispatch from it where the landed commits carry no
    Agent-Run / Hive-Dispatch trailer (core/repo_attribution). The id is only shaped here;
    a caller checks it against its own id pattern."""
    m = _ANY_STAMP.match(message or "")
    kind, _, ident = m.group(1).partition("/") if m else ("", "", "")
    return (kind, ident, m.group(4)) if kind in ("run", "hive") and "/" not in ident else None


def commit_action(session_id: str) -> str:
    """The ``GIT_REFLOG_ACTION`` that names session *session_id* in the reflog entry of a
    commit made under it (``_COMMIT`` reads it back). For one git command, never a whole
    session's shell (module doc)."""
    from core.app_session_id import session_key
    return f"swarm-commit session={session_key(session_id)}"


class Deadline:
    def __init__(self, seconds: float) -> None:
        self.end = time.monotonic() + seconds

    def left(self) -> float:
        return self.end - time.monotonic()


class _OutOfTime(Exception):
    pass


def _git(root: str, deadline: Deadline, *args: str, ok=(0,)) -> "tuple[int, str]":
    left = deadline.left()
    if left <= 0:
        raise _OutOfTime()
    env = {**os.environ, "GIT_OPTIONAL_LOCKS": "0", "LC_ALL": "C", "GIT_LITERAL_PATHSPECS": "1"}
    try:
        r = subprocess.run(["git", "-C", root, *args], capture_output=True, timeout=left,  # lifetime: a short local git command; starts no long-lived children
                           env=env, stdin=subprocess.DEVNULL)
    except subprocess.TimeoutExpired as exc:
        raise _OutOfTime() from exc
    if r.returncode not in ok:
        raise RuntimeError(f"git {args[0]} failed ({r.returncode})")
    return r.returncode, r.stdout.decode("utf-8", "replace")


def _landing(root: str, dest: str, deadline: Deadline, branch: str, turn: str, onto: str,
             new: str) -> "Optional[dict]":
    """One stamped entry checked against git, or None when its stamp does not hold."""
    from core.turn_changes import MAX_DIFF_LINES, _parse_name_status, _parse_numstat
    rc, _ = _git(root, deadline, "merge-base", "--is-ancestor", onto, new, ok=(0, 1, 128))
    if rc != 0 or onto == new:     # a real land never stamps an empty range
        return None
    rng = f"{onto}..{new}"
    count = int(_git(root, deadline, "rev-list", "--count", rng)[1].strip() or 0)
    log = _git(root, deadline, "log", f"--max-count={MAX_SUBJECTS}", "--format=%h%x00%s", rng)[1]
    subjects = [dict(zip(("sha", "subject"), line.split("\0", 1)))
                for line in log.splitlines() if "\0" in line]
    trees = _git(root, deadline, "rev-parse", f"{onto}^{{tree}}", f"{new}^{{tree}}")[1].split()
    start, end = trees[0], trees[1]
    numstat = _parse_numstat(_git(root, deadline, *_DIFF, "--numstat", "-z", start, end)[1])
    status = _parse_name_status(_git(root, deadline, *_DIFF, "--name-status", "-z", start, end)[1])
    on = _git(root, deadline, "merge-base", "--is-ancestor", new, f"refs/heads/{dest}",
              ok=(0, 1))[0] == 0
    repo = os.path.basename(root)
    files = []
    from core.review_order import ordered
    for path, (added, deleted) in ((r["path"], (r["added"], r["deleted"])) for r in ordered(
            {"path": p, "added": a, "deleted": d} for p, (a, d) in numstat.items())):
        binary = added is None
        files.append({
            "path": path, "absolutePath": os.path.join(root, path), "repo": repo,
            "status": status.get(path, "modified"), "added": added, "deleted": deleted,
            "binary": binary,
            "diffable": not binary and (added or 0) + (deleted or 0) <= MAX_DIFF_LINES,
            "gitRoot": root, "start": start, "end": end,
        })
    return {"repo": repo, "gitRoot": root, "dest": dest, "branch": branch,
            "turn": turn, "onto": onto, "new": new, "count": count, "subjects": subjects,
            "state": "on" if on else "off", "files": files}


def _names(root: str, needles: "tuple[bytes, ...]") -> bool:
    """Whether checkout *root*'s ``HEAD`` reflog holds one of *needles* (module doc). True
    where git keeps it in no file (reftable) or the file cannot be read: git then says."""
    try:
        with open(os.path.join(root, ".git", "logs", "HEAD"), "rb") as f:
            log = f.read()
        return any(n in log for n in needles)
    except FileNotFoundError:
        return os.path.isdir(os.path.join(root, ".git", "reftable"))
    except OSError:
        return True


def _search(root: str, key: str, turn_id: "Optional[str]", deadline: Deadline,
            floor: float) -> dict:
    """Checkout *root*'s stamps of session *key* (of its turn *turn_id*, when given) made
    since *floor* (unix time), newest first, not yet checked:
    ``{root, cands: [(at, dest, branch, turn, onto, new)], unknown}``.
    One land updates its branch's reflog AND the checkout's ``HEAD`` reflog: only the branch
    hit (``refs/heads/…@{…}``) is kept, so a land is one candidate."""
    out: dict = {"root": root, "cands": [], "unknown": None}
    needles = (f"turn={turn_id} ",) if turn_id else (f"session={key} ", "session=none ")
    if not _names(root, tuple(n.encode() for n in needles)):
        return out
    try:
        raw = _git(root, deadline, "log", "-g", "--all", "--date=unix",
                   "--format=%H%x00%gs%x00%gD", "--fixed-strings",
                   *(f"--grep-reflog={n}" for n in needles))[1]
    except _OutOfTime:
        raw, out["unknown"] = "", "timeout"
    except Exception as exc:  # noqa: BLE001 — a display aid: said, never raised
        logger.warning("session_landings: %s unreadable: %s", root, exc)
        raw, out["unknown"] = "", "unreadable"
    if out["unknown"] and not _names(root, (needles[0].encode(),)):
        out["unknown"] = None       # only landings of nobody there: none is known to be this session's
    for line in raw.splitlines():
        parts = line.split("\0")
        if len(parts) != 3:
            continue
        new, msg, selector = parts
        m = re.match(r"^refs/heads/(.+)@\{(\d+)\}$", selector)
        st = _ANY_STAMP.match(msg)
        if not m or not st or int(m.group(2)) < floor or (turn_id and st.group(3) != turn_id):
            continue
        if st.group(2) == key or (st.group(2) == "none" and _landed_by(st.group(1), new) == key):
            out["cands"].append((int(m.group(2)), m.group(1), st.group(1), st.group(3), st.group(4), new))
    return out


def _landed_by(branch: str, new: str) -> "Optional[str]":
    """The key of the session that landed *new*, a Hive return-land stamped with none."""
    from core.app_session_id import session_key, valid_app_session_id
    if not branch.startswith("hive/"):
        return None
    from core import swarm_out_record
    sid = swarm_out_record.landed_by(branch[len("hive/"):], new)
    return session_key(sid) if valid_app_session_id(sid) else None


def _expand(scans: "list[dict]", deadline: Deadline, limit: "Optional[int]") -> dict:
    """The scans' stamps merged newest first across checkouts, at most *limit*
    expanded (checked against git)."""
    res: dict = {"landed": [], "unverified": 0, "truncated": False, "unknown": []}
    cands = [(c, sc) for sc in scans for c in sc["cands"]]
    cands.sort(key=lambda x: -x[0][0])      # stable: one repo's reflog order is kept
    timed_out: set = set()
    for i, ((_at, dest, branch, turn, onto, new), sc) in enumerate(cands):
        if limit is not None and len(res["landed"]) >= limit:
            res["truncated"] = True
            break
        try:
            land = _landing(sc["root"], dest, deadline, branch, turn, onto, new)
        except _OutOfTime:
            timed_out.update(id(s) for _c, s in cands[i:])
            break
        except Exception as exc:  # noqa: BLE001
            logger.warning("session_landings: %s unreadable: %s", sc["root"], exc)
            sc["unknown"] = sc["unknown"] or "unreadable"
            continue
        if land is None:
            res["unverified"] += 1
        else:
            res["landed"].append(land)
    for sc in scans:
        reason = sc["unknown"] or ("timeout" if id(sc) in timed_out else None)
        if reason:
            res["unknown"].append({"repo": os.path.basename(sc["root"]), "reason": reason})
    _title(res["landed"])
    return res


def _title(landed: "list[dict]") -> None:
    """Give each Hive landing among *landed* the title of its run: what was done, as the
    person knows it from Swarm Out (its commit's subject when the run is not in the log). A
    commit whose subject only repeats that title (``hive: <title>``) keeps its id alone."""
    hive = [x for x in landed if x["branch"].startswith("hive/")]
    if not hive:
        return
    titles: dict = {}
    try:
        from core import swarm_out
        titles = {r["dispatch_id"]: r.get("title") for r in swarm_out._read_log()}
    except (OSError, UnicodeDecodeError) as exc:
        logger.warning("session_landings: the dispatch log is unreadable: %s", exc)
    for x in hive:
        subject = x["subjects"][0]["subject"] if x["subjects"] else ""
        x["title"] = " ".join(str(titles.get(x["branch"][len("hive/"):]) or "").split()) \
            or subject.removeprefix("hive: ")
        for c in x["subjects"]:
            c["subject"] = "" if x["title"].startswith(c["subject"].removeprefix("hive: ")) else c["subject"]


def _read(session_id: str, turn_id: "Optional[str]", deadline: Deadline,
          since_days: "Optional[int]", limit: "Optional[int]") -> dict:
    from core.app_session_id import session_key, valid_app_session_id, valid_turn_id
    if not valid_app_session_id(session_id) or not (turn_id is None or valid_turn_id(turn_id)):
        return {"landed": [], "unverified": 0, "truncated": False, "unknown": []}
    key = session_key(session_id)
    floor = time.time() - since_days * 86400 if since_days else 0
    return _expand([_search(root, key, turn_id, deadline, floor) for root in _bound_checkouts()],
                   deadline, limit)


def read_turn(session_id: str, turn_id: str, *, deadline: Deadline,
              limit: "Optional[int]" = None) -> dict:
    """This turn's landings into any branch of the bound main checkouts, newest first,
    each stamp checked against git (``_landing``): ``{landed, unverified, truncated,
    unknown: [{repo, reason}]}``. Blocking: run it on a dedicated pool."""
    return _read(session_id, turn_id or "", deadline, None, limit)


def read_session(session_id: str, *, deadline: Deadline, since_days: "Optional[int]" = None,
                 limit: "Optional[int]" = None) -> dict:
    """This session's landings, as ``read_turn`` gives a turn's, with ONE *limit* for the
    session and newest first across the checkouts. ``since_days`` / ``limit``: Canvas's
    window (by the reflog's own date, judged on every entry). Blocking: run it on a
    dedicated pool."""
    return _read(session_id, None, deadline, since_days, limit)


#: landed_path's reflog reads: (checkout, name) -> (branch tip, {stamp keys}); bounded
_LANDED_PATHS: "dict[tuple[str, str], tuple[tuple, frozenset]]" = {}
_LANDED_PATHS_MAX = 64
_STAMPS_READ = 2000             # of the newest reflog entries
_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")   # session_worktree.NAME_RE


def landed_path(path: str, session_id: "Optional[str]" = None) -> "Optional[str]":
    """A file path inside a REMOVED session worktree -> the same file in the main
    checkout it was landed into, or None (design 2026-10-25-landings-consumers.md D1).
    Fail closed: the path is ``<root>/<name>/<repo dir>/<rel>`` and not a pipeline
    run's; exactly one bound checkout has that basename (NFC + casefold); its branch's
    reflog holds a stamp of ``session/<key>-<name>`` with this session's key (given a
    session id) or with exactly one key (without); the checkout is under $HOME and
    ``<rel>`` is a file under it. Grants
    no access: the caller's own guard applies to the result. Blocking."""
    import unicodedata
    from pathlib import Path
    from core import run_worktree
    from core.app_session_id import session_key, valid_app_session_id
    from scripts.session_worktree import root as sw_root
    try:
        p = os.path.abspath(str(path))
        if os.path.lexists(p) or run_worktree.run_for_path(p) is not None:
            return None
        parts = Path(os.path.realpath(p)).relative_to(os.path.realpath(str(sw_root()))).parts
    except (ValueError, OSError):
        return None
    if len(parts) < 3 or any(x in (".", "..") for x in parts) or not _NAME.match(parts[0]):
        return None
    name, repo_dir, rest = parts[0], parts[1], parts[2:]
    fold = lambda x: unicodedata.normalize("NFC", x).casefold()  # noqa: E731
    cands = [r for r in _bound_checkouts() if fold(os.path.basename(r)) == fold(repo_dir)]
    if len(cands) != 1:
        return None
    main = cands[0]
    if not main.startswith(os.path.realpath(str(Path.home())) + os.sep):
        return None                      # a checkout outside $HOME is never mapped
    keys = _stamp_keys(main, name)
    if keys is None:
        return None
    if session_id is not None:
        if not valid_app_session_id(session_id) or session_key(session_id) not in keys:
            return None
    elif len(keys) != 1:
        return None
    target = os.path.realpath(os.path.join(main, *rest))
    if not target.startswith(main + os.sep) or not os.path.isfile(target):
        return None
    return target


def _stamp_keys(main: str, name: str) -> "Optional[frozenset]":
    """The session keys whose stamp in *main*'s branch reflog lands
    ``session/<key>-<name>``; None when unreadable. Cached by the branch tip."""
    from core.session_changes import _tips
    # the branch AND its tip: two branches at one commit have different reflogs
    tip = next(((ref, t) for r, ref, t in _tips() if r == main and t), None)
    hit = _LANDED_PATHS.get((main, name))
    if hit and tip and hit[0] == tip:
        return hit[1]
    deadline = Deadline(2.0)
    try:
        rc, ref = _git(main, deadline, "symbolic-ref", "-q", "HEAD", ok=(0, 1))
        if rc != 0 or not ref.strip().startswith("refs/heads/"):
            return None
        raw = _git(main, deadline, "reflog", "show", "--format=%gs", f"-n{_STAMPS_READ}",
                   ref.strip(), "--")[1]
    except _OutOfTime:
        return None
    except Exception as exc:  # noqa: BLE001 — a lookup aid: None, never raised
        logger.warning("session_landings: %s unreadable: %s", main, exc)
        return None
    keys = set()
    for msg in raw.splitlines():
        m = _STAMP.match(msg)
        if m and m.group(1) == f"session/{m.group(2)}-{name}":
            keys.add(m.group(2))
    out = frozenset(keys)
    if tip:
        if len(_LANDED_PATHS) >= _LANDED_PATHS_MAX:
            _LANDED_PATHS.pop(next(iter(_LANDED_PATHS)))
        _LANDED_PATHS[(main, name)] = (tip, out)
    return out


def _bound_checkouts() -> list[str]:
    """The bound repos' main checkouts (a linked worktree or a pipeline run's is
    not one: their ``.git`` is a file)."""
    try:
        from core.needs_human_review import _bound_worktree_roots
        from core.project_registry import get_swarmws
        roots = [os.path.realpath(p) for p, _r in _bound_worktree_roots(str(get_swarmws()))]
    except Exception as exc:  # noqa: BLE001 — no roots: no landings to read
        logger.warning("session_landings: bound repos unavailable: %s", exc)
        return []
    return sorted({r for r in roots if os.path.isdir(os.path.join(r, ".git"))})
