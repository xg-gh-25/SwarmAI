"""ship_engine — SHIP: the daemon pushes landed work on its own, through the decision
funnel's deterministic floors (design docs/design/2026-12-01-ship-loop.md §5, part D).

A repository is shipped only while the person's grant for it is ``auto``
(core/ship_policy; ``off`` by default and on every Hive). Each pass of the ship ledger
(``ship_ledger.refresh_all``, on the ``ship_ledger`` pool) runs ``ship_pass`` for such a
repository, and ``ship now`` runs one at once. A pass holds the ledger's per-repo lock
(``ship_ledger.repo_lock``) from its fetch to its push, so no hold, release or other
ledger write falls between what it decided and what it pushed. The floors, in the order
a pass applies them (no model decides any of them):

- **Floor 2, ancestry.** ``git fetch --no-tags origin refs/heads/<b>:refs/remotes/origin/<b>``
  (no ``+``: a rewritten origin is refused by the fetch itself). When ``origin/<b>`` is
  not an ancestor of the local branch, someone pushed elsewhere: the divergence and the
  owners of the unshipped landings go into the ledger (``ship[<b>].diverged``, which part
  C's wake reads) and nothing is written to the checkout: no rebase, reset, merge or
  checkout. A missing remote branch is recorded too: SHIP never creates one.
- **Floor 4, the prefix.** The landings above ``origin/<b>`` that the local branch
  contains, in first-parent order, up to the first one its owner holds (``ship hold``).
  Outside landings ship with it. A landing younger than ``SETTLE_S`` is not shipped by
  the automatic pass yet, so an owner that holds right after landing is never overtaken
  (``ship now`` ships its caller's own landings at once).
- **The [ship] guard** (the open HIGH of part B). ``[ship]`` is read at ``origin/<b>``,
  which delays a change but does not stop it: a landing could set ``ci = "echo pass"``.
  So a landing whose push rules (``push_rules_digest``: the parsed ``[ship]`` table and
  the content of the paths it guards: the files its scan commands name, and ``[ship]
  guarded``, such as the scans' baselines, and the added lines of the range that match a
  regex of ``[ship] suppressions`` (an inline allowlist that switches a scan off for its
  line, or the line below it), or that sit right under such a line, each with its path)
  differ from origin's, and that the person has not confirmed
  (``ship_policy.confirmed_tables``), is held (``by="ship_change"``) and the prefix stops
  below it until the person's confirm route adds that digest. A landing can thus neither
  loosen ``[ship]``, nor rewrite the scanner or its baselines, nor silence it for a line
  with a suppression the repo declared, without the person.
- **Floor 5, stop the line.** While the newest sha on origin's first-parent line with a
  concluded CI record in the ledger is red, a prefix ships only if one of its landings is
  recorded as a fix of that red (``swarm_out ship fixed``, core/ship_ci, which writes
  ``fix_for``) or reverts a commit in the red
  stretch (git's own ``This reverts commit <sha>`` line). That line is text any commit
  carries, so a revert counts as a fix at most ``ship_ci.MAX_FIX_ROUNDS`` times per reverted
  landing (its ``revert`` counter, counted once per revert landing, which is then recorded
  in ``fix_for``); beyond that it does not lift the line. The landings below and above
  the fix ship with it.
- **Floor 3, exposure scans.** The repo's ``[ship] scans`` (as committed at origin;
  ``{origin}`` is the origin tip, ``{tip}`` the prefix tip and ``{range}``
  ``<origin>..<tip>``, so a scan can read every commit of what is pushed, its messages and
  authors, not only the tip's tree; a table naming any other ``{name}`` was written for a
  newer SHIP: it holds every push with that reason,
  ``unknown_placeholders``) run in a throwaway ``git clone --shared`` detached at the
  prefix tip (the person's checkout gets no write), with ci_reader's allowlisted
  environment, ``HOME`` set to the throwaway directory, ``SWARM_DATA_DIR`` the SwarmAI data
  directory (where the person keeps what must not be in the repository, such as a list of
  internal names a scan reads), ``PYTHONSAFEPATH`` (Python never imports a module from the
  scanned tree) and no shell. **Which program runs**
  (``_scan_program``): a repository whose scans need more than the backend carries
  declares its own environment, ``[ship] scan_path`` (directories of the person's
  checkout, never of the scanned tree, such as ``backend/.venv/bin``): a scan's program is
  looked up there first and those directories go first on the scan's PATH, as the
  repository's CI activates its venv; ``python`` / ``python3`` must then be found there.
  A ``scan_path`` directory a commit put files in (``_committed``: a landing is in the
  person's working tree once it lands) is not used at all, so a landing never brings its
  own scanner, nor anything the scan starts from PATH; the guard below also holds such a
  landing for the person.
  Without ``scan_path``, ``python`` / ``python3`` is the backend's own interpreter (on the
  packaged daemon the frozen program's ``py``, which carries only the backend's own
  modules) and any other program comes from PATH. A program that cannot start is a hold of
  its own (``by="scan"``, why ``program missing: <name> (looked for ...)``, facts
  ``missing``): no landing caused it, so the first push tip is held at once, no clone is
  made, nothing is cached and nothing ships until it can start; ``scanners`` is the same
  check for ``status``. The scan programs are origin's or ones the
  person confirmed (the guard above), and read the tree as data. **A scan's exit code**
  follows the convention of grep and diff: ``0`` passes, ``1`` means the scan found
  something, and any other exit code, a timeout or no tree means the scan could not run
  (``_could_not_run``; a scan that cannot scan, such as one handed something it cannot
  read, exits 2). Either way the range does not pass. A failing scan is a fact
  for the owner, never a push: a binary search finds the first landing whose range fails,
  it is held (``by="scan"``, the exit code and the log file as the why, the log paths as
  ``hold.facts``, with the failing scans that could not run as ``not_run``, which part C's
  wake and the Needs You item read: a hold whose every failing scan could not run asks no
  one to remove a finding) and the passing
  landings below it may ship. Results are kept in the daemon's memory (``_RESULTS``) by
  repository, tip, origin and scans, so a tip is not scanned again every pass; a result is
  reused for ``RESCAN_S`` and never by ``ship now`` (a scan may read what is not in the
  tree: the person's own list, the scan environment); a scan that could not run (no tree,
  a timeout, no program) is not kept and runs again next pass. The ledger records the results
  (``ship_scans``) but is never read back to decide: a session can write that file, and a
  forged passing result must not skip a scan. Known
  limit of ``scan_path``: the environment is the person's checkout's, which a session on
  this machine can also write to (the gate guards against accidents, not a hostile agent). Known
  limits: there is no OS sandbox around a scan, so a repo whose scan executes the tree's
  own code (``make lint``) runs landing code with the daemon's rights, as CI would, unless
  it lists those files in ``guarded``; and a scan that reads only the tip's tree or the
  range's net diff (``{origin}``) does not see a secret added and removed again inside the
  range: a repository checks history with a ``{range}`` scan.
- **The grant** (``granted``: ``ship_policy.grants_push``) is read before the lock and
  again right before the push, inside it: a pass that waited for the lock, fetched and
  scanned for minutes pushes nothing once the person turned the grant off. It covers only
  the checkout and branch it was given for, never a binding moved elsewhere.
- **Floor 1, the push.** ``git push origin <sha>:refs/heads/<b>`` (``push_argv``: no
  ``--force``, ``-f``, ``+``, ``--mirror``, ``--delete``), with the person's own git
  config and hooks (no ``core.hooksPath`` override: the ``pre-push`` hook runs), then
  ``ship_ledger.record_push``.

Floor 6 (counters, the revert at the budget) is part C's; this module reads nothing of
it to decide. Holds the engine raised are checked again every pass (a fixed scan or a
confirmed table releases them); an owner's hold stays until ``ship release``. Every git
call is bounded (a hang guard only). A pass never raises into the refresh loop: its
``LedgerError`` is the loop's to log. What each pass found is ``ship[<branch>]`` in the
ledger (``ship_ledger.record_ship``).

Public: ``ship_pass``, ``granted``, ``ship_now``, ``status``, ``owner_hold``,
``owner_release``, ``mark_fix``, ``confirm_settings``, ``set_grant``, ``set_ci_command``,
``scanners``, ``bound_for``, ``bound_branch``, ``push_argv``, ``fetch_argv``,
``ship_table_digest``, ``push_rules_digest``, ``guarded_paths``, ``SETTLE_S``,
``SCANNERS_TTL_S``, ``RESCAN_S``, ``PLACEHOLDERS``, ``unknown_placeholders``, ``ShipError``.
"""
from __future__ import annotations

import functools
import hashlib
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import threading
import time
import unicodedata
from collections import OrderedDict
from contextlib import contextmanager
from pathlib import Path, PurePosixPath
from typing import Iterator, Optional

from core import caller_identity, ship_ledger, ship_policy
from core.caller_identity import Caller

logger = logging.getLogger(__name__)

#: a landing younger than this is not shipped by the automatic pass (its owner may hold it)
SETTLE_S = 60
FETCH_TIMEOUT_S = 120
PUSH_TIMEOUT_S = 300          # the person's pre-push hook runs inside it
CLONE_TIMEOUT_S = 300
SCAN_TIMEOUT_S = 900
PIPELINE_TOML = ".swarmai/pipeline.toml"
#: the newest first-parent commits of origin looked at for the line's state
LINE_DEPTH = 2000

_SHA = re.compile(r"[0-9a-f]{40}(?:[0-9a-f]{24})?")
_REVERTS = re.compile(r"This reverts commit ([0-9a-f]{40}(?:[0-9a-f]{24})?)")
_DROP_ENV = ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE", "GIT_COMMON_DIR",
             "GIT_OBJECT_DIRECTORY", "GIT_REFLOG_ACTION", "GIT_NAMESPACE")
#: push options that rewrite or delete remote refs: never in a SHIP push
_FORCING = ("--force", "-f", "--force-with-lease", "--force-if-includes", "--mirror",
            "--delete", "-d", "--prune", "--all")


class ShipError(Exception):
    """A request SHIP cannot carry out (not a bound repository, no such landing, a hold
    that is not the caller's to release); the message is safe to show."""


def granted(repo: "str | Path", branch: Optional[str] = None) -> bool:
    """The person's grant for *repo* is ``auto`` (core/ship_policy); with *branch*, it was
    given for this checkout and this branch (``ship_policy.grants_push``), the check a pass
    makes before it fetches and again before it pushes."""
    if branch is None:
        return ship_policy.ship_grant(repo) == "auto"
    return ship_policy.grants_push(repo, branch)


# ── git ─────────────────────────────────────────────────────────────────────

def _env() -> dict:
    """The person's own environment for fetch and push (their git config, credential
    helper and hooks apply), without what would point git elsewhere or inject config."""
    env = {k: v for k, v in os.environ.items()
           if k not in _DROP_ENV and not k.startswith("GIT_CONFIG")}
    env.update(GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    return env


def _run(repo: Path, args: "list[str]", timeout: float, *, cwd: Optional[str] = None,
         stdout=None) -> "tuple[Optional[int], str]":
    """Run ``git -C repo args`` bounded (the whole process group is killed at
    *timeout*); (exit code or None when it timed out or could not start, stderr)."""
    from core import ci_reader
    argv = ["git", "-C", str(repo), *args]
    try:
        p = ci_reader._bounded(argv, timeout=timeout, env=_env(), cwd=cwd, stdout=stdout)
    except subprocess.TimeoutExpired:
        logger.warning("ship_engine: git %s timed out after %ss in %s", args[0], timeout, repo.name)
        return None, "timed out"
    except (OSError, subprocess.SubprocessError) as e:
        return None, type(e).__name__
    return p.returncode, (p.stderr or b"").decode("utf-8", "replace")


def push_argv(sha: str, branch: str) -> "list[str]":
    """The one push SHIP makes: ``push origin <sha>:refs/heads/<branch>``. Never a force,
    a ``+`` refspec, a delete or a mirror: anything that could produce one is refused."""
    if not isinstance(sha, str) or not _SHA.fullmatch(sha):
        raise ShipError("a push names a full commit sha")
    ship_ledger._check_branch(branch)
    argv = ["push", "origin", f"{sha}:refs/heads/{branch}"]
    if any(t.startswith("+") or t in _FORCING or t.startswith("--force") for t in argv):
        raise ShipError("a SHIP push is never forced")
    return argv


def fetch_argv(branch: str) -> "list[str]":
    """The fetch before each pass: origin's branch into its tracking ref, no ``+`` (a
    rewritten origin makes the fetch fail, which the pass records as diverged)."""
    ship_ledger._check_branch(branch)
    return ["fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head",
            "origin", f"refs/heads/{branch}:refs/remotes/origin/{branch}"]


def _local_tip(repo: Path, branch: str) -> Optional[str]:
    rc, out = ship_ledger._git(repo, "rev-parse", "--verify", "--quiet",
                               f"refs/heads/{branch}^{{commit}}", ok=(0, 1, 128))
    tip = out.strip()
    return tip if rc == 0 and _SHA.fullmatch(tip) else None


def _ancestor(repo: Path, a: str, b: str) -> bool:
    return ship_ledger._git(repo, "merge-base", "--is-ancestor", a, b, ok=(0, 1, 128))[0] == 0


# ── the [ship] guard ────────────────────────────────────────────────────────

def ship_table_digest(repo: "str | Path", rev: str) -> str:
    """sha256 of *repo*'s ``[ship]`` table as committed in *rev*: its canonical JSON, the
    word ``absent`` when the file or the table is not there, or the digest of the file's
    bytes when it is not valid TOML. Equal digests mean the same push rules."""
    import tomllib

    from core import repo_pipeline_config as rpc
    real = Path(os.path.realpath(str(repo)))
    rc, _ = ship_ledger._git(real, "cat-file", "-e", f"{rev}:{PIPELINE_TOML}", ok=(0, 1, 128))
    if rc != 0:
        canon = "absent"
    else:
        p = rpc._git(str(real), "show", f"{rev}:{PIPELINE_TOML}")
        if p.returncode != 0:            # it is there: a failed read is never "absent"
            raise ship_ledger.LedgerError(f"git show of {PIPELINE_TOML} failed in {real.name}")
        raw = p.stdout
        try:
            table = tomllib.loads(raw.decode("utf-8")).get("ship")
            canon = "absent" if table is None else json.dumps(
                table, sort_keys=True, default=str, ensure_ascii=False)
        except (UnicodeError, tomllib.TOMLDecodeError):
            canon = "invalid:" + hashlib.sha256(raw).hexdigest()
    return hashlib.sha256(canon.encode("utf-8")).hexdigest()


def guarded_paths(repo: "str | Path", origin: str, settings) -> "tuple[str, ...]":
    """The paths whose content is part of the push rules: ``[ship] guarded``, the
    ``[ship] scan_path`` directories (the repository's scan environment is untracked: a
    landing that commits a program there waits for the person; until a later landing
    removes it, ``_scan_dirs`` does not use that directory, so the program never runs) and
    every word of a scan command that names a file or directory in origin's tree (the
    scan's own program: a landing must not rewrite the scanner that checks it)."""
    real = Path(os.path.realpath(str(repo)))
    words = []
    for command in settings.scans:
        try:
            words += [w for w in shlex.split(command) if not w.startswith("-") and "{" not in w]
        except ValueError:
            continue
    named = []
    for w in dict.fromkeys(words):
        rel = w[2:] if w.startswith("./") else w
        if not rel or rel.startswith("/") or ".." in rel.split("/"):
            continue
        rc, _ = ship_ledger._git(real, "cat-file", "-e", f"{origin}:{rel}", ok=(0, 1, 128))
        if rc == 0:
            named.append(rel)
    return tuple(dict.fromkeys([*settings.guarded, *settings.scan_path, *named]))


@functools.lru_cache(maxsize=512)
def _added_marked(repo: str, origin: str, rev: str, markers: "tuple[str, ...]") -> str:
    """The suppressions ``origin..rev`` adds, one per line, sorted ("" when none): every
    added line a regex of *markers* matches, and every added line right under a line one
    matches (``pragma: allowlist nextline``), each as ``<path> TAB <line above> TAB <line>``,
    duplicates kept, and for each such file every suppressed line it holds at *rev* (each
    matching line and each line right under one, with the line above it, duplicates kept),
    so a confirmation covers that file's suppressions as they then are: a copy of a
    confirmed line, or a swap of one suppression for another, changes the digest. Commits
    never change, so the answer is cached. Known limit: a suppression on the first line of
    a statement several lines long (bandit's ``nosec``) covers lines this does not see."""
    if not markers or origin == rev:
        return ""
    pats = [re.compile(m) for m in markers]
    out = ship_ledger._git(Path(repo), "diff", "--no-ext-diff", "--no-textconv", "--no-color",
                           "-U1", origin, rev, "--")[1]
    found: "list[str]" = []
    path, prev, header = "", None, False
    for line in out.splitlines():
        if line.startswith("diff --git "):
            header, path, prev = True, "", None
            continue
        if header:
            if line.startswith("+++ "):
                path = line[4:][2:] if line[4:].startswith("b/") else line[4:]
            elif line.startswith("@@"):
                header, prev = False, None
            continue
        if line.startswith("@@"):
            prev = None
            continue
        tag, text = line[:1], line[1:]
        if tag == "+":
            if any(p.search(text) for p in pats) or (
                    prev is not None and any(p.search(prev) for p in pats)):
                found.append(f"{path}\t{(prev or '').strip()}\t{text.strip()}")
            prev = text
        elif tag == " ":
            prev = text
    for path in sorted({e.split("\t", 1)[0] for e in found}):
        rc, body = ship_ledger._git(Path(repo), "show", f"{rev}:{path}", ok=(0, 128))
        above = None
        for ln in body.splitlines() if rc == 0 else []:
            if any(p.search(ln) for p in pats) or (
                    above is not None and any(p.search(above) for p in pats)):
                found.append(f"{path}\t@\t{(above or '').strip()}\t{ln.strip()}")
            above = ln
    return "\n".join(sorted(found))


@functools.lru_cache(maxsize=512)
def _rules_digest(repo: str, rev: str, guarded: "tuple[str, ...]", origin: Optional[str],
                  markers: "tuple[str, ...]", env_dirs: "tuple[str, ...]" = ()) -> str:
    real = Path(repo)
    parts = [ship_table_digest(real, rev)]
    if guarded:
        parts.append(ship_ledger._git(real, "ls-tree", "-r", "--full-tree", rev, "--",
                                      *guarded)[1])
    if markers and origin:
        parts.append(_added_marked(repo, origin, rev, markers))
    if env_dirs:
        sha = _commit_of(real, rev)
        entries = sorted(e for d in env_dirs for e in _env_entries(repo, sha, d)) if sha else None
        if entries is None or entries:          # nothing tracked there: the digest as before
            parts.append("\n".join(entries) if entries else "unreadable")
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def push_rules_digest(repo: "str | Path", rev: str, guarded: "tuple[str, ...]",
                      origin: Optional[str] = None, markers: "tuple[str, ...]" = (),
                      env_dirs: "tuple[str, ...]" = ()) -> str:
    """sha256 of the push rules at *rev*: the ``[ship]`` table (``ship_table_digest``),
    the content of the *guarded* paths (their blob ids at *rev*), with *origin* the
    added lines of ``origin..rev`` that hold one of *markers* (``[ship] suppressions``),
    and what *rev* tracks in the ``[ship] scan_path`` directories *env_dirs* under any
    spelling (``_env_entries``: a case-insensitive file system writes ``ENV/bin/x`` into
    ``env/bin``; when *rev* tracks nothing there, nothing is added, so the digest is the
    one it was before ``scan_path`` was guarded). Equal digests mean the same rules, the same scanner and no new
    suppression. A pure function of commits: cached."""
    return _rules_digest(os.path.realpath(str(repo)), rev, tuple(guarded), origin,
                         tuple(markers), tuple(env_dirs))


def _range_touches(repo: Path, origin: str, tip: str, paths: "list[str]") -> bool:
    rc, out = ship_ledger._git(repo, "log", "--full-history", "--format=%H",
                               f"{origin}..{tip}", "--", *paths, ok=(0, 128))
    return rc != 0 or bool(out.strip())       # cannot tell: look at every landing


# ── the line (floor 5) ──────────────────────────────────────────────────────

def _line(repo: Path, led: dict, origin: str) -> "Optional[tuple[str, Optional[str]]]":
    """(red sha, last green sha or None) while origin's line is red: the newest sha on
    its first-parent line with a concluded CI record (shipped or red) is red. None when
    it is green or nothing concluded yet."""
    ci = led.get("ci") or {}
    if not ci:
        return None
    out = ship_ledger._git(repo, "rev-list", "--first-parent", f"--max-count={LINE_DEPTH}", origin)[1]
    red = None
    for sha in out.split():
        state = (ci.get(sha) or {}).get("state")
        if red is None:
            if state == "shipped":
                return None
            if state == "red":
                red = sha
        elif state == "shipped":
            return red, sha
    return (red, None) if red else None


def _stretch(repo: Path, red: str, green: Optional[str]) -> "set[str]":
    """The commits in ``(green, red]``: what the red may be caused by."""
    args = ["rev-list", red] + ([f"^{green}"] if green else [])
    return set(ship_ledger._git(repo, *args, "--")[1].split())


def _is_fix(repo: Path, lg: dict, stretch: "set[str]", red: Optional[str] = None,
            led: Optional[dict] = None) -> bool:
    """Whether *lg* is a fix of the red on *red*: recorded as one (``fix_for``), or its
    message reverts a commit of the *stretch*. That route is text any commit carries, so
    it is bounded like a fix round: it counts once on each landing of the ledger *led*
    whose commits it reverts (their ``revert`` counter, at most ``ship_ci.MAX_FIX_ROUNDS``)
    and is then recorded in ``fix_for``. Beyond the limit, or when no landing holds the
    reverted commit, it is not a fix. Called under the pass's lock."""
    if any(s in stretch for s in lg.get("fix_for") or ()):
        return True
    rc, out = ship_ledger._git(repo, "log", "--format=%B", f"{lg['onto']}..{lg['new']}", "--",
                               ok=(0, 128))
    reverted = {m for m in _REVERTS.findall(out) if m in stretch} if rc == 0 else set()
    if not reverted or red is None or led is None:
        return False
    from core.ship_ci import MAX_FIX_ROUNDS
    targets = [x for x in led.get("landings") or ()
               if x.get("id") != lg.get("id") and reverted & set(x.get("shas") or ())]
    if not targets or any(int((x.get("counts") or {}).get("revert") or 0) >= MAX_FIX_ROUNDS
                          for x in targets):
        return False
    for x in targets:
        x.setdefault("counts", {})["revert"] = ship_ledger.count(repo, x["id"], "revert", 1)
    ship_ledger.mark_fix(repo, lg["id"], red)
    lg.setdefault("fix_for", []).append(red)
    return True


# ── floor 3: the scans ──────────────────────────────────────────────────────

@contextmanager
def _scan_tree(repo: Path, sha: str) -> Iterator[Optional[Path]]:
    """A throwaway clone of *repo* sharing its objects, detached at *sha*, with no hooks;
    None when it cannot be made. Removed afterwards. Nothing is written to *repo*."""
    base = Path(tempfile.mkdtemp(prefix="swarm-ship-scan-"))
    tree = base / "tree"
    nohooks = base / "no-hooks"
    nohooks.mkdir()
    try:
        rc, _ = _run(base, ["-c", f"core.hooksPath={nohooks}", "clone", "--quiet", "--shared",
                            "--no-checkout", "--", str(repo), str(tree)], CLONE_TIMEOUT_S)
        if rc == 0:
            rc, _ = _run(tree, ["-c", f"core.hooksPath={nohooks}", "checkout", "--quiet",
                                "--detach", sha], CLONE_TIMEOUT_S)
        yield tree if rc == 0 else None
    finally:
        shutil.rmtree(base, ignore_errors=True)


_PYTHON_WORDS = ("python", "python3")


#: code points HFS+ ignores in a name (git's ``is_hfs_dotgit`` list): ``e\u200cnv`` is ``env``
_HFS_IGNORED = dict.fromkeys([0x200C, 0x200D, 0x200E, 0x200F, *range(0x202A, 0x202F),
                              *range(0x206A, 0x2070), 0xFEFF])
#: a Windows 8.3 short name (``VENV~1`` for ``.venv``): it may alias any long name there
_SHORT_NAME = re.compile(r"[^/~]{1,8}~[0-9]+(?:\.[^/]{0,3})?")


def _fold(path: str) -> str:
    """A path as a case- and normalization-insensitive file system sees it (macOS,
    Windows): ``ENV/bin``, ``e\u200cnv/bin`` (HFS+ ignores the joiner), the Kelvin-sign
    spelling of a ``k`` and ``b\u0131n`` (NTFS compares by simple uppercase, and a dotless
    i uppercases to ``I``) name the same directory there as their plain spelling. Upper
    case first, then casefold, so it matches at least what either rule matches (more is
    fail closed)."""
    nfc = unicodedata.normalize("NFC", path.translate(_HFS_IGNORED))
    return unicodedata.normalize("NFC", nfc.upper().casefold())


def _aliases(folded: "list[str]", want: "list[str]") -> bool:
    """Whether the folded components *folded* name the directory *want* (or a leading part
    of it, component for component): equal, or an 8.3 short name in that place (fail closed:
    a short name could be any long name)."""
    return all(q == p or _SHORT_NAME.fullmatch(q) for q, p in zip(folded, want))


def _commit_of(repo: Path, rev: str) -> Optional[str]:
    rc, out = ship_ledger._git(Path(repo), "rev-parse", "--verify", "--quiet", f"{rev}^{{commit}}",
                               ok=(0, 1, 128))
    sha = out.strip()
    return sha if rc == 0 and _SHA.fullmatch(sha) else None


@functools.lru_cache(maxsize=64)
def _tree_entries(repo: str, sha: str) -> "tuple[tuple[str, str, str], ...]":
    """(folded path, mode, path) of every entry of commit *sha*'s tree, trees included.
    Commits never change: cached."""
    out = ship_ledger._git(Path(repo), "ls-tree", "-r", "-t", "-z", "--full-tree", sha)[1]
    rows = []
    for entry in out.split("\0"):
        meta, _, path = entry.partition("\t")
        if path:
            rows.append((_fold(path), meta.split(" ", 1)[0], path))
    return tuple(rows)


def _env_entries(repo: str, sha: str, d: str) -> "list[str]":
    """What commit *sha* tracks at or under the ``scan_path`` directory *d*, or as a parent
    of it that is not a directory (a file or a link), compared by meaning, not spelling
    (``_fold``): ``<mode> <path>`` each."""
    want = _fold(PurePosixPath(d).as_posix()).split("/")
    out = []
    for folded, mode, path in _tree_entries(repo, sha):
        q = folded.split("/")
        if not _aliases(q[:len(want)], want):
            continue
        # at or under d; or a parent of d that is not a directory (a file or a link)
        if len(q) >= len(want) or mode != "040000":
            out.append(f"{mode} {path}")
    return out


def _env_changed(repo: Path, origin: str, tips: "list[str]", env_dirs: "tuple[str, ...]") -> bool:
    """Whether any of the commits *tips* tracks something in the ``scan_path`` directories
    *env_dirs* (``_env_entries``: by meaning, not spelling) that *origin* does not: the
    guard's trigger for them, on the same rule as the run-time check (``_committed``), not
    on git's ASCII-only pathspec matching."""
    if not env_dirs:
        return False
    real = os.path.realpath(str(repo))

    def sig(rev: str) -> "Optional[tuple[str, ...]]":
        sha = _commit_of(Path(real), rev)
        return None if sha is None else tuple(sorted(e for d in env_dirs for e in _env_entries(real, sha, d)))
    base = sig(origin)
    return any(sig(t) != base or base is None for t in tips)


def _committed(repo: Path, d: str) -> bool:
    """Whether a commit put something at or under the ``scan_path`` directory *d* in the
    checkout's HEAD, or made one of its parents a file or a link, under any spelling a
    case-insensitive file system aliases to it (``ENV/bin`` for ``env/bin``). A landing is
    in the person's working tree once it lands, so such a directory would run the
    landing's own program as the scanner (and, first on PATH, as anything the scan
    starts). Cannot tell (git fails): committed (fail closed)."""
    try:
        sha = _commit_of(Path(repo), "HEAD")
        return sha is None or bool(_env_entries(os.path.realpath(str(repo)), sha, d))
    except ship_ledger.LedgerError:
        return True


def _scan_dirs(repo: Optional[Path], scan_path: "tuple[str, ...]") -> "list[str]":
    """The ``[ship] scan_path`` directories in the person's checkout *repo* (never in the
    scanned tree) that hold the person's own environment: a directory a commit put files
    in (``_committed``) is left out, so a landing can never bring its own scanner."""
    if repo is None:
        return []
    return [str(Path(repo) / d) for d in scan_path if not _committed(Path(repo), d)]


def _executable(path: str) -> bool:
    return os.path.isfile(path) and os.access(path, os.X_OK)


def _scan_program(repo: Optional[Path], word: str, scan_path: "tuple[str, ...]",
                  path: Optional[str], tree: Optional[Path] = None) -> "Optional[list[str]]":
    """The argv prefix a scan whose program is *word* starts with, or None when the program
    cannot start on this machine (program missing).

    - With ``scan_path``: *word* is looked up in those directories of the person's checkout
      first, the repository's own environment (as its CI puts its venv first on PATH);
      ``python`` / ``python3`` must be found there (no fallback: the repository said its
      scans run in its environment, and the backend's own interpreter does not carry what
      they import); any other program may also come from *path*.
    - Without it: ``python`` / ``python3`` is the backend's own interpreter
      (``utils.backend_bin.python_argv``: the frozen program's ``py`` when packaged), any
      other program is looked up on *path* (the scan's PATH).
    - A word with a slash is a path: an absolute one is checked as it is, a relative one is
      the scanned tree's own file, checked in *tree* (kept as it is when there is no tree
      yet: the status check)."""
    from utils.backend_bin import python_argv
    if "/" in word or os.sep in word:
        if os.path.isabs(word):
            return [word] if _executable(word) else None
        if tree is None:
            return [word]
        return [word] if _executable(str(tree / word)) else None
    if scan_path:
        # declared: its directories (those still the person's) first; python only there
        dirs = _scan_dirs(repo, scan_path)
        found = shutil.which(word, path=os.pathsep.join(dirs)) if dirs else None
        if found:
            return [found]
        if word in _PYTHON_WORDS:
            return None
    elif word in _PYTHON_WORDS:
        argv = list(python_argv())
        return argv if argv and _executable(argv[0]) else None
    return [word] if shutil.which(word, path=path) else None


def _where(word: str, scan_path: "tuple[str, ...]", repo: Optional[Path] = None) -> str:
    """Where *word* was looked for, for the hold's why and its facts (repo config only)."""
    if "/" in word or os.sep in word:
        return "as the path the scan names, in the landing's tree"
    if scan_path:
        dirs = ", ".join(scan_path)
        left = [d for d in scan_path if repo is not None and _committed(Path(repo), d)]
        note = (f"; not used: {', '.join(left)} holds files a commit added, so it is not the "
                "person's environment" if left else "")
        return (f"in the repository's scan_path ({dirs}{note})" if word in _PYTHON_WORDS
                else f"in the repository's scan_path ({dirs}{note}), then on PATH")
    return "as the backend's own interpreter" if word in _PYTHON_WORDS else "on PATH"


def _program_word(command: str) -> Optional[str]:
    try:
        argv = shlex.split(command)
    except ValueError:
        return None
    return argv[0] if argv else None


def _missing_programs(repo: Path, scans: "tuple[str, ...]", scan_path: "tuple[str, ...]",
                      tree: Optional[Path] = None) -> "list[str]":
    """The program words of *scans* that cannot start here, in order, once each."""
    path = _scan_env(Path(tempfile.gettempdir()), repo=repo, scan_path=scan_path).get("PATH")
    out: "list[str]" = []
    for command in scans:
        word = _program_word(command)
        if word and word not in out and _scan_program(repo, word, scan_path, path, tree) is None:
            out.append(word)
    return out


#: the placeholders a ``[ship]`` scan may use, each filled by ``_scan_argv``
PLACEHOLDERS = ("{origin}", "{tip}", "{range}")
_PLACEHOLDER = re.compile(r"\{[a-z][a-z_]*\}")


def unknown_placeholders(scans) -> "list[str]":
    """The ``{name}`` words of *scans* this SHIP does not fill, in order, once each. A table
    written for a newer SHIP: run as written, such a scan gets the literal word, which fails
    every range (or, for a scan that ignores the word, passes it unread), and a fix to the
    table cannot ship past it, since SHIP checks every push with the table on origin."""
    out: "list[str]" = []
    for command in scans or ():
        for word in _PLACEHOLDER.findall(str(command)):
            if word not in PLACEHOLDERS and word not in out:
                out.append(word)
    return out


def _older_why(unknown: "list[str]") -> str:
    return (f"the [ship] scans use {', '.join(unknown)}, which this SHIP does not fill: it is "
            "older than the rules on origin. Nothing was scanned and nothing ships until the "
            "backend is rebuilt and restarted to a version that fills "
            + ("it" if len(unknown) == 1 else "them") + f" (this one fills {', '.join(PLACEHOLDERS)}).")


def _scan_argv(command: str, origin: str, *, tip: Optional[str] = None,
               repo: Optional[Path] = None, scan_path: "tuple[str, ...]" = ()) -> "list[str]":
    """The argv of the scan *command* (``{origin}`` replaced, and with *tip* ``{tip}`` and
    ``{range}``, which is ``<origin>..<tip>``), its program resolved as
    ``_scan_program`` does: the repository's ``scan_path`` first, ``python`` the backend's
    own interpreter when there is none. A program that cannot be found is left as written
    (the caller checked ``_missing_programs`` first)."""
    fill = {"{origin}": origin}
    if tip is not None:
        fill.update({"{tip}": tip, "{range}": f"{origin}..{tip}"})

    def filled(word: str) -> str:
        for k, v in fill.items():
            word = word.replace(k, v)
        return word
    argv = [filled(t) for t in shlex.split(command)]
    if not argv:
        return argv
    if scan_path and repo is not None and "/" not in argv[0] and os.sep not in argv[0]:
        dirs = _scan_dirs(repo, scan_path)
        found = shutil.which(argv[0], path=os.pathsep.join(dirs)) if dirs else None
        if found:
            return [found, *argv[1:]]
        if argv[0] in _PYTHON_WORDS:
            return argv
    if argv[0] in _PYTHON_WORDS:
        from utils.backend_bin import python_argv
        argv = [*python_argv(), *argv[1:]]
    return argv


def _scan_env(base: Path, *, repo: Optional[Path] = None,
              scan_path: "tuple[str, ...]" = ()) -> dict:
    """ci_reader's allowlisted environment (no token or key of the daemon), with HOME the
    throwaway directory, ``SWARM_DATA_DIR`` the SwarmAI data directory (a scan reads the
    person's own settings there, never from the repository), Python told never to import
    from the scanned tree, and the repository's ``scan_path`` directories first on PATH
    (what the scan itself starts finds the repository's environment, as in its CI)."""
    from config import get_app_data_dir
    from core import ci_reader
    env = ci_reader._command_env()
    env.update(HOME=str(base), PYTHONSAFEPATH="1", PYTHONNOUSERSITE="1",
               PYTHONDONTWRITEBYTECODE="1", SWARM_DATA_DIR=str(get_app_data_dir()))
    dirs = _scan_dirs(repo, scan_path)
    if dirs:
        env["PATH"] = os.pathsep.join(dirs + ([env["PATH"]] if env.get("PATH") else []))
    return env


#: how long a status read's scanners check is kept (``scanners``)
SCANNERS_TTL_S = 30.0
#: (repo, branch) -> (monotonic time, the check's answer)
_SCANNERS: "dict[tuple[str, str], tuple[float, dict]]" = {}


def scanners(repo: Path, branch: str) -> dict:
    """``{"ok": bool, "missing": [names]}``: whether the programs the repository's scans
    (``[ship] scans`` at ``origin/<branch>``) name can start on this daemon. Cheap (one
    ``git show``, a PATH lookup per program, no process started) and cached for
    ``SCANNERS_TTL_S`` per repository. Settings that cannot be read name no scan."""
    from core.repo_pipeline_config import ship_settings
    key = (str(repo), branch)
    hit = _SCANNERS.get(key)
    now = time.monotonic()
    if hit and now - hit[0] < SCANNERS_TTL_S:
        return dict(hit[1], missing=list(hit[1]["missing"]))
    settings, _problems = ship_settings(repo, f"origin/{branch}")
    missing = _missing_programs(repo, settings.scans, settings.scan_path)
    out = {"ok": not missing, "missing": missing}
    _SCANNERS[key] = (now, out)
    return dict(out, missing=list(missing))


def _scan_key(tip: str, origin: str, scans: "tuple[str, ...]") -> str:
    return hashlib.sha256(json.dumps([tip, origin, list(scans)]).encode()).hexdigest()[:32]


#: how long a scan result is reused before the scans run again. A scan may read what is
#: not in the tree (the person's own list under SWARM_DATA_DIR, the scan_path environment),
#: so a result is not forever: a term the person adds, or a fixed environment, is seen
#: within this time, and at once by ``ship now``, which never reuses a result.
RESCAN_S = 600.0
#: the scan results this process computed: (repo key, scan key) -> (monotonic time, result).
#: Only this process writes it: no file a session can write decides what a scan said.
_RESULTS: "OrderedDict[tuple[str, str], tuple[float, dict]]" = OrderedDict()
_RESULTS_MAX = 500
_RESULTS_LOCK = threading.Lock()


def _known(repo_key: str, key: str, explicit: bool) -> Optional[dict]:
    """A result this process computed for *key* in the last ``RESCAN_S``; never for an
    *explicit* ``ship now``."""
    if explicit:
        return None
    with _RESULTS_LOCK:
        hit = _RESULTS.get((repo_key, key))
    if hit is None or time.monotonic() - hit[0] >= RESCAN_S:
        return None
    return hit[1]


def _remember(repo_key: str, key: str, r: dict) -> None:
    with _RESULTS_LOCK:
        _RESULTS[(repo_key, key)] = (time.monotonic(), r)
        _RESULTS.move_to_end((repo_key, key))
        while len(_RESULTS) > _RESULTS_MAX:
            _RESULTS.popitem(last=False)


def _run_scans(repo: Path, tip: str, origin: str, scans: "tuple[str, ...]", key: str,
               scan_path: "tuple[str, ...]" = ()) -> dict:
    """Run every scan on the range ``origin..tip``; ``{ok, exits: [{scan, exit, log,
    missing}], at}`` (``missing``: the program word when it cannot start, and then the scan
    is not started). Each scan's output goes to a file (CI-like text: data, never read
    back here)."""
    from core import ci_reader
    logs = ship_ledger.state_dir() / "scans"
    logs.mkdir(parents=True, exist_ok=True)
    prefix = ship_ledger.repo_key(repo)
    exits = []
    with _scan_tree(repo, tip) as tree:
        if tree is None:
            exits.append({"scan": "prepare the tree", "exit": None, "log": None})
        for i, command in enumerate(scans if tree is not None else ()):
            env = _scan_env(tree.parent, repo=repo, scan_path=scan_path)
            word = _program_word(command)
            if word is None or _scan_program(repo, word, scan_path, env.get("PATH"), tree) is None:
                exits.append({"scan": command, "exit": None, "log": None, "missing": word or command})
                continue
            log = logs / f"{prefix}-{key}-{i}.log"
            rc: Optional[int]
            try:
                with open(log, "wb") as fh:
                    p = ci_reader._bounded(_scan_argv(command, origin, tip=tip, repo=repo,
                                                      scan_path=scan_path),
                                           timeout=SCAN_TIMEOUT_S, env=env, cwd=str(tree), stdout=fh)
                    fh.write(p.stderr or b"")
                rc = p.returncode
            except subprocess.TimeoutExpired:
                rc = None
            except (OSError, ValueError, subprocess.SubprocessError) as e:
                logger.warning("ship_engine: scan %d could not run (%s)", i, type(e).__name__)
                rc = None
            exits.append({"scan": command, "exit": rc, "log": str(log)})
    return {"ok": all(e["exit"] == 0 for e in exits), "exits": exits, "at": int(time.time())}


def _looked(missing: "list[str]", scan_path: "tuple[str, ...]", repo: Optional[Path]) -> "list[str]":
    """Each missing program with where it was looked for (the hold's why and its facts, so
    the wake names the same place; repo config and Host facts only)."""
    return [f"{w} (looked for {_where(w, scan_path, repo)})" for w in missing]


def _missing_why(missing: "list[str]", scan_path: "tuple[str, ...]",
                 repo: Optional[Path] = None) -> str:
    """The hold's why for scans whose program cannot start: it starts ``program missing:``
    and names each program and where it was looked for (repo config, never scan text)."""
    named = "; ".join(_looked(missing, scan_path, repo))
    return (f"program missing: {named}. The exposure scans cannot start on this machine, so "
            "nothing is pushed: set up the repository's scan environment the way the "
            "repository says (its [ship] scan_path names where its programs are); this hold "
            "goes on the first pass whose scans pass.")


def _could_not_run(e: dict) -> bool:
    """A failing scan that could not run, by the ``[ship] scans`` exit convention (module
    doc, Floor 3): any exit but 0 (passes) and 1 (found something), a timeout or no tree
    (``exit`` None). A program that cannot start is its own case (``missing``)."""
    return not e.get("missing") and e["exit"] not in (0, 1)


def _scan_why(r: dict, origin: str, tip: str, scan_path: "tuple[str, ...]" = (),
              repo: Optional[Path] = None) -> str:
    bad = [e for e in r["exits"] if e["exit"] != 0]
    missing = list(dict.fromkeys(e["missing"] for e in bad if e.get("missing")))
    if missing:
        return _missing_why(missing, scan_path, repo)
    parts = [f"`{e['scan']}` " + (("could not run (no tree or a timeout)" if e["exit"] is None
                                   else f"could not run (exited {e['exit']})")
                                  if _could_not_run(e) else f"exited {e['exit']}")
             + (f" (output: {e['log']})" if e.get("log") else "") for e in bad]
    if all(_could_not_run(e) for e in bad):
        return (f"an exposure scan could not run on {origin[:12]}..{tip[:12]}: " + "; ".join(parts)
                + ". The scan did not run, so nothing in the range is to remove; its output says "
                "why. It runs again on a later pass; this hold goes when the scan passes.")
    return (f"exposure scan failed on {origin[:12]}..{tip[:12]}: " + "; ".join(parts)
            + ". The scan's output says what it found and how it is cleared (a scan that reads "
            "every commit of the range is not cleared by a later landing); this hold goes "
            "when the scan passes.")


def _scan_facts(r: dict, origin: str, tip: str, scan_path: "tuple[str, ...]" = (),
                repo: Optional[Path] = None) -> dict:
    """What a scan hold rests on, as data (``ship_ledger.hold`` facts): the range, the
    programs that are missing (``looked``: each with where it was looked for), and the
    saved output files of the scans that failed (``logs``: every failing scan that exited),
    and the failing scans that could not run (``not_run``: ``{scan, log}``, *log* its saved
    output file or None; ``_could_not_run``). A hold written before ``not_run`` existed has
    none, and its readers take it as a finding."""
    bad = [e for e in r["exits"] if e["exit"] != 0]
    missing = list(dict.fromkeys(e["missing"] for e in bad if e.get("missing")))
    return {"origin": origin, "tip": tip, "missing": missing,
            "looked": _looked(missing, scan_path, repo),
            "logs": [e["log"] for e in bad if e.get("log") and e["exit"] is not None],
            "not_run": [{"scan": e["scan"], "log": e.get("log")} for e in bad if _could_not_run(e)]}


def scan_found(facts: dict) -> "list[str]":
    """The saved output files of a scan hold's failing scans that found something: its
    ``logs`` but those of the scans that could not run (``not_run``). A hold whose
    ``not_run`` is not empty while this is empty is one whose every failing scan could not
    run; an older hold has no ``not_run``, and all its logs are findings, as before."""
    nr = {x.get("log") for x in facts.get("not_run") or () if isinstance(x, dict)}
    return [p for p in facts.get("logs") or () if isinstance(p, str) and p not in nr]


# ── the pass ────────────────────────────────────────────────────────────────

def _owner_key(lg: dict) -> Optional[str]:
    return (lg.get("owner") or {}).get("session")


def _held_by(lg: dict) -> Optional[str]:
    if lg.get("state") != "held":
        return None
    return (lg.get("hold") or {}).get("by") or "owner"


def _above(repo: Path, led: dict, branch: str, origin: str, local: str) -> "list[dict]":
    """The ledger's landings of *branch* that the local branch contains and origin does
    not, oldest first (reflog order is first-parent order for a branch that only moves
    forward; a landing a reset left behind is not contained and drops out)."""
    mine = [lg for lg in led.get("landings") or () if lg.get("branch") == branch]
    news = [lg["new"] for lg in mine]
    on_local = ship_ledger._contained(repo, news, local)
    on_origin = ship_ledger._contained(repo, news, origin)
    out, seen = [], set()
    for lg in mine:
        if lg["new"] in on_local and lg["new"] not in on_origin and lg["new"] not in seen:
            seen.add(lg["new"])
            out.append(lg)
    return out


def _base(repo: Path, branch: str, now: float) -> dict:
    return {"at": int(now), "repo": str(repo), "branch": branch, "origin": None, "local": None,
            "outcome": None, "pushed": None, "attempted": None, "why": None, "stopped_at": None,
            "diverged": None, "missing": None}


def _prune_logs(led: dict) -> None:
    """Remove this repository's scan logs that no cached result names any more (the
    cache keeps the newest ``MAX_SCAN_RESULTS``) and that no pass still writes."""
    logs = ship_ledger.state_dir() / "scans"
    if not logs.is_dir() or not led.get("key"):
        return
    keep = {e.get("log") for r in (led.get("ship_scans") or {}).values() if isinstance(r, dict)
            for e in r.get("exits") or () if isinstance(e, dict)}
    for f in logs.glob(f"{led['key']}-*.log"):
        if str(f) not in keep and time.time() - f.stat().st_mtime > SCAN_TIMEOUT_S * 2:
            try:
                f.unlink()
            except OSError:
                pass


def _done(repo: Path, branch: str, facts: dict, scans: Optional[dict] = None) -> dict:
    try:
        led = ship_ledger.record_ship(repo, branch, facts, scans)
        if scans:
            _prune_logs(led)
    except ship_ledger.LedgerError as e:
        logger.warning("ship_engine: recording the pass on %s failed (%s)", repo.name, e)
    level = logging.INFO if facts["outcome"] in ("pushed", "diverged", "push_failed",
                                                   "scan_failed") else logging.DEBUG
    logger.log(level, "ship_engine: %s %s: %s%s", repo.name, branch, facts["outcome"],
               f" {facts['pushed'][:12]}" if facts.get("pushed") else "")
    return facts


def ship_pass(repo: "str | Path", branch: str, *, caller_session: Optional[str] = None,
              now: Optional[float] = None, explicit: bool = False) -> dict:
    """One SHIP pass over *repo*'s *branch* (the module doc's floors, in order). Returns
    ``{outcome, pushed, why, origin, local, stopped_at, diverged, ...}``; outcome is
    ``off`` (no grant: no fetch, nothing else), ``no_branch``, ``fetch_failed``,
    ``no_remote_branch``, ``diverged``, ``up_to_date``, ``settings_invalid``, ``nothing``,
    ``held``, ``settling``, ``ship_change``, ``red``, ``scan_failed``, ``push_failed`` or
    ``pushed``. *caller_session*: the session key ``ship now`` runs for (its own landings
    skip the settle window; ``"*"``: the person's, every landing does); *explicit*: ``ship now`` (a push that failed is tried again;
    the automatic pass does not repeat a push that failed on the same origin and tip).
    Raises LedgerError when the ledger or git cannot be read."""
    real = Path(os.path.realpath(str(repo)))
    ship_ledger._check_branch(branch)
    now = time.time() if now is None else now
    if not granted(real, branch):
        facts = _base(real, branch, now)
        facts.update(outcome="off", why=_OFF_WHY)
        return facts
    with ship_ledger.repo_lock(real):
        return _pass_locked(real, branch, caller_session, now, explicit)


_OFF_WHY = ("pushes are not automatic here: the person's ship grant for this repository's "
            "checkout and branch is off")


def _tips(repo: Path, origin: str, local: str) -> "set[str]":
    """The commits a push of the branch may end at: descendants of *origin* that *local*
    contains (``--ancestry-path``). A landing made before a merge that integrated a
    diverged origin is not one; the merge landing above it carries it."""
    return set(ship_ledger._git(repo, "rev-list", "--ancestry-path", f"{origin}..{local}", "--")[1].split())


def _trim(prefix: "list[dict]", tips: "set[str]") -> "list[dict]":
    """*prefix* up to its last landing whose new is a push tip (nothing when none is)."""
    last = max((i for i, lg in enumerate(prefix) if lg["new"] in tips), default=-1)
    return prefix[:last + 1]


def _pass_locked(real: Path, branch: str, caller_session: Optional[str], now: float,
                 explicit: bool = False) -> dict:
    facts = _base(real, branch, now)
    local = _local_tip(real, branch)
    if local is None:
        facts.update(outcome="no_branch", why=f"there is no local branch {branch}")
        return _done(real, branch, facts)
    facts["local"] = local
    # floor 2: what origin holds now (bounded); the checkout itself is never written
    rc, err = _run(real, fetch_argv(branch), FETCH_TIMEOUT_S)
    ship_ledger.refresh(real, branch)
    if rc != 0:
        if "couldn't find remote ref" in err:
            facts.update(outcome="no_remote_branch",
                         why=f"origin has no branch {branch}; SHIP never creates one")
        elif "rejected" in err or "non-fast-forward" in err:
            facts.update(outcome="diverged", why=f"origin/{branch} was rewritten: the fetch "
                         "was refused as not a fast-forward",
                         diverged=_diverged(real, branch, None, local))
        else:
            facts.update(outcome="fetch_failed", why=f"git fetch origin {branch} "
                         + ("timed out" if rc is None else f"exited {rc}"))
        return _done(real, branch, facts)
    origin = ship_ledger._remote_tip(real, branch)
    if origin is None:
        facts.update(outcome="no_remote_branch", why=f"origin has no branch {branch}")
        return _done(real, branch, facts)
    facts["origin"] = origin
    if origin == local:
        facts.update(outcome="up_to_date")
        return _done(real, branch, facts)
    if not _ancestor(real, origin, local):
        facts.update(outcome="diverged", why=f"origin/{branch} ({origin[:12]}) is not an "
                     f"ancestor of {branch} ({local[:12]}): its owners integrate it with a merge "
                     "landing; nothing was pushed or changed here",
                     diverged=_diverged(real, branch, origin, local))
        return _done(real, branch, facts)
    from core.repo_pipeline_config import ship_settings
    settings, problems = ship_settings(real, origin)
    if problems:
        facts.update(outcome="settings_invalid", why=problems[0][:500])
        return _done(real, branch, facts)
    led = ship_ledger.load(real)
    cands = _above(real, led, branch, origin, local)
    if not cands:
        facts.update(outcome="nothing", why=f"no landing above origin/{branch}")
        return _done(real, branch, facts)
    # floor 4: the prefix, up to an owner's hold (or a landing still settling)
    prefix: "list[dict]" = []
    stop: "dict[str, str]" = {}          # why the prefix ends where it does: kind, landing, why

    def stopped(kind: str, lg: dict, why: str) -> None:
        stop.update(kind=kind, landing=lg["id"], why=why)

    for lg in cands:
        if _held_by(lg) == "owner":
            stopped("held", lg, f"landing {lg['id']} is held by its owner")
            break
        if (now - float(lg.get("at") or 0) < SETTLE_S and caller_session != "*"
                and not (caller_session and _owner_key(lg) == caller_session)):
            stopped("settling", lg, f"landing {lg['id']} landed less than {SETTLE_S}s ago")
            break
        prefix.append(lg)
    tips = _tips(real, origin, local)
    prefix = _trim(prefix, tips)
    # the [ship] guard: a landing that changes the push rules waits for the person (each
    # tip the push may end at: its rules are the ones origin would hold)
    guarded = guarded_paths(real, origin, settings)
    marks = settings.suppressions
    env_dirs = settings.scan_path
    if prefix and (_range_touches(real, origin, prefix[-1]["new"], [PIPELINE_TOML, *guarded])
                   or _added_marked(str(real), origin, prefix[-1]["new"], marks)
                   or _env_changed(real, origin, [lg["new"] for lg in prefix if lg["new"] in tips],
                                   env_dirs)):
        base = push_rules_digest(real, origin, guarded, origin, marks, env_dirs)
        confirmed = ship_policy.confirmed_tables(real)
        for i, lg in enumerate(prefix):
            if lg["new"] not in tips:
                continue
            digest = push_rules_digest(real, lg["new"], guarded, origin, marks, env_dirs)
            if digest != base and digest not in confirmed:
                ship_ledger.hold(real, lg["id"], (
                    f"this landing changes the push rules: [ship] in {PIPELINE_TOML}, a "
                    "file it guards (" + (", ".join(guarded) or "none") + ") or a line "
                    "switching a scan off (" + (", ".join(marks) or "none") + "), which every "
                    "later push is checked under; it ships once the person confirms the new "
                    "rules"), by="ship_change")
                stopped("ship_change", lg, f"landing {lg['id']} changes [ship] and waits for "
                        "the person's confirmation")
                prefix = _trim(prefix[:i], tips)
                break
    _release(real, prefix, "ship_change")
    new_scans: dict = {}

    def finish(outcome: Optional[str] = None) -> dict:
        facts.update(outcome=outcome or stop.get("kind") or "nothing",
                     stopped_at=stop.get("landing"))
        if stop.get("why"):
            facts["why"] = "; ".join(x for x in (facts.get("why"), stop["why"]) if x)
        return _done(real, branch, facts, new_scans)

    if not prefix:
        return finish()
    # floor 5: while the line is red, only a prefix carrying its fix ships
    line = _line(real, led, origin)
    stretch = _stretch(real, *line) if line else set()

    def carries_fix(lgs: "list[dict]") -> bool:
        return any(_is_fix(real, lg, stretch, line[0], led) for lg in lgs)

    if line and not carries_fix(prefix):
        facts["why"] = (f"the line is red on {line[0][:12]}: only a fix or a revert of it "
                        "ships (`swarm_out ship fixed --red <sha> --landing <id> --why <w>` records one)")
        return finish("red")
    # floor 3: the exposure scans on the range
    if settings.scans:
        prefix, failed, new_scans, held = _scan(real, led, prefix, origin, settings.scans, tips,
                                                settings.scan_path, explicit)
        missing = held.get("missing") or []
        if held.get("unknown"):
            facts["unknown"] = held["unknown"]
            stopped("scan_failed", failed, f"landing {failed['id']} waits: this SHIP is older "
                    "than its [ship] rules (" + ", ".join(held["unknown"]) + ")")
        elif missing:
            facts["missing"] = missing
            stopped("scan_failed", failed, f"landing {failed['id']} waits: a scan program is "
                    "missing here (" + ", ".join(missing) + ")")
        elif failed is not None and held.get("not_run") and not scan_found(held):
            stopped("scan_failed", failed, f"landing {failed['id']} waits: an exposure scan "
                    "could not run")
        elif failed is not None:
            stopped("scan_failed", failed, f"landing {failed['id']} fails an exposure scan")
        if not prefix:
            return finish()
        if line and not carries_fix(prefix):
            facts["why"] = f"the line is red on {line[0][:12]} and its fix is above the scan failure"
            return finish("red")
    # floor 1: the push, never forced, with the person's own config and hooks
    sha = prefix[-1]["new"]
    facts["attempted"] = sha
    last = (led.get("ship") or {}).get(branch) or {}
    if (not explicit and last.get("outcome") == "push_failed" and last.get("origin") == origin
            and last.get("attempted") == sha):
        facts["why"] = (f"the push of {sha[:12]} onto {origin[:12]} failed before and nothing "
                        "changed since; not tried again until the branch or origin moves, or "
                        "`ship now` asks")
        return finish("push_failed")
    # the grant again, right before the push: the person may have turned it off while this
    # pass waited for the lock, fetched or scanned
    if not granted(real, branch):
        facts.update(attempted=None, why=_OFF_WHY)
        return finish("off")
    rc, _err = _run(real, push_argv(sha, branch), PUSH_TIMEOUT_S)
    if rc != 0:
        facts["why"] = "git push " + ("timed out" if rc is None else
                                      f"exited {rc} (a pre-push hook refused it, or origin moved)")
        return finish("push_failed")
    ship_ledger.record_push(real, sha, int(now), branch)
    facts["pushed"] = sha
    return finish("pushed")


def _release(repo: Path, landings: "list[dict]", by: str) -> None:
    """Release the engine's *by* holds on *landings*: their condition no longer holds."""
    for lg in landings:
        if _held_by(lg) == by:
            ship_ledger.release_hold(repo, lg["id"])


def _scan(repo: Path, led: dict, prefix: "list[dict]", origin: str,
          scans: "tuple[str, ...]", tips: "set[str]", scan_path: "tuple[str, ...]" = (),
          explicit: bool = False) -> "tuple[list[dict], Optional[dict], dict, dict]":
    """(the part of *prefix* whose range passes every scan, the landing held for a
    failure or None, the new scan results, the hold's facts or {} when nothing is held:
    ``_scan_facts``, whose ``missing`` are the scan programs missing here). A program
    that cannot start is no landing's doing: the first push tip is held for it at once
    (``program missing``), no clone is made and nothing ships. Otherwise a binary search
    over the push tips for the first landing whose range fails; ranges ending at the tips
    below it passed. Earlier results come from this process only (``_known``), never from
    the ledger's ``ship_scans``, which a session can write."""
    at = [i for i, lg in enumerate(prefix) if lg["new"] in tips]
    unknown = unknown_placeholders(scans)
    if unknown:
        first = prefix[at[0]]
        held = {"origin": origin, "tip": first["new"], "unknown": unknown, "missing": [],
                "looked": [], "logs": [], "not_run": []}
        ship_ledger.hold(repo, first["id"], _older_why(unknown), by="scan", facts=held)
        return [], first, {}, held
    missing = _missing_programs(repo, scans, scan_path)
    if missing:
        first = prefix[at[0]]
        held = {"origin": origin, "tip": first["new"], "missing": missing,
                "looked": _looked(missing, scan_path, repo), "logs": [], "not_run": []}
        ship_ledger.hold(repo, first["id"], _missing_why(missing, scan_path, repo), by="scan",
                         facts=held)
        return [], first, {}, held
    new: dict = {}
    rkey = ship_ledger.repo_key(repo)

    def result(k: int) -> dict:
        tip = prefix[at[k]]["new"]
        key = _scan_key(tip, origin, scans)
        r = new.get(key) or _known(rkey, key, explicit)
        if r is None:
            r = _run_scans(repo, tip, origin, scans, key, scan_path)
            if all(e.get("exit") is not None for e in r["exits"]):
                new[key] = r              # a scan with no exit (no tree, a timeout) is not kept
                _remember(rkey, key, r)
        return r

    last = len(at) - 1
    if result(last)["ok"]:
        _release(repo, prefix, "scan")
        return prefix, None, new, {}
    lo, hi = -1, last
    while hi - lo > 1:
        mid = (lo + hi) // 2
        if result(mid)["ok"]:
            lo = mid
        else:
            hi = mid
    failed = prefix[at[hi]]
    r = result(hi)
    facts = _scan_facts(r, origin, failed["new"], scan_path, repo)
    ship_ledger.hold(repo, failed["id"], _scan_why(r, origin, failed["new"], scan_path, repo), by="scan",
                     facts=facts)
    passed = prefix[:at[lo] + 1] if lo >= 0 else []
    _release(repo, passed, "scan")
    return passed, failed, new, facts


def _diverged(repo: Path, branch: str, origin: Optional[str], local: str) -> dict:
    """The divergence and the owners of the landings it keeps on this machine."""
    led = ship_ledger.load(repo)
    mine = [lg for lg in led.get("landings") or () if lg.get("branch") == branch
            and not lg.get("on_remote")]
    on_local = ship_ledger._contained(repo, [lg["new"] for lg in mine], local)
    return {"origin": origin, "local": local,
            "landings": [{"id": lg["id"], "owner": lg.get("owner")} for lg in mine
                         if lg["new"] in on_local]}


# ── requests (routers/ship.py) ──────────────────────────────────────────────

def bound_for(repo_hint: "str | Path") -> "tuple[Path, str]":
    """(the bound main checkout, its branch) of the repository *repo_hint* is a checkout
    or worktree of (the same origin, ``ship_ledger.repo_key``). ShipError when it is not
    bound to a Brain."""
    try:
        key = ship_ledger.repo_key(repo_hint)
    except ship_ledger.LedgerError as e:
        raise ShipError(str(e)) from None
    for path, branch in ship_ledger.bound_repos():
        try:
            if ship_ledger.repo_key(path) == key:
                return path, branch
        except ship_ledger.LedgerError:
            continue
    raise ShipError(f"{Path(str(repo_hint)).name} is not a repository bound to a Brain")


def bound_branch(repo_hint: "str | Path") -> Optional[str]:
    """The binding branch of *repo_hint*'s repository, or None when it is not bound."""
    try:
        return bound_for(repo_hint)[1]
    except ShipError:
        return None


def _caller_key(caller: Caller) -> Optional[str]:
    return ship_ledger._key_of(caller.id) if caller.kind == "agent" else None


def _person_or_agent(caller: Caller, what: str) -> None:
    """A person, or an owner-session agent; never a job, the system, none or a non-owner
    channel session."""
    if caller_identity.speaks_for_person(caller):
        return
    if caller.kind == "agent" and not caller.restricted and _caller_key(caller):
        return
    raise caller_identity.CallerRefused(f"{what} is for the person or an agent session "
                                        f"(asked by: {caller.kind})")


def _landing(repo: Path, landing_id: str) -> dict:
    for lg in ship_ledger.load(repo).get("landings") or ():
        if lg.get("id") == landing_id:
            return lg
    raise ShipError(f"no landing {str(landing_id)[:40]!r} in this repository's ledger")


def ship_now(caller: Caller, repo_hint: "str | Path") -> dict:
    """One SHIP pass at once (``ship now``; a session's routed ``git push``). Blocking:
    the route runs it on the ``ship_ledger`` pool."""
    _person_or_agent(caller, "ship now")
    real, branch = bound_for(repo_hint)
    who = "*" if caller_identity.speaks_for_person(caller) else _caller_key(caller)
    return ship_pass(real, branch, caller_session=who, explicit=True)


def owner_hold(caller: Caller, repo_hint: "str | Path", landing_id: str, why: str) -> dict:
    """The owner is not sure: hold its landing (and what is above it) with its question.
    The landing's owner session or the person; anyone's agent for an outside landing
    (its steward). Refused for a landing already on origin."""
    _person_or_agent(caller, "holding a landing")
    if not isinstance(why, str) or not why.strip():
        raise ShipError("a hold says why (--why): the question the person is asked")
    real, _branch = bound_for(repo_hint)
    lg = _landing(real, landing_id)
    me = _caller_key(caller)
    owner = _owner_key(lg)
    if me is not None and owner is not None and owner != me:
        raise caller_identity.CallerRefused("only the landing's owner session (or the person) "
                                            "holds it")
    if lg.get("on_remote"):
        raise ShipError(f"landing {landing_id} is already on origin; revert it instead")
    led = ship_ledger.hold(real, landing_id, why.strip(), by="owner", session=me)
    return next(x for x in led["landings"] if x["id"] == landing_id)


def owner_release(caller: Caller, repo_hint: "str | Path", landing_id: str) -> dict:
    """The owner is sure now: release its own hold. An engine's hold is not released this
    way: a scan hold goes when the scan passes, a ``[ship]`` change when the person
    confirms it."""
    _person_or_agent(caller, "releasing a hold")
    real, _branch = bound_for(repo_hint)
    lg = _landing(real, landing_id)
    by = _held_by(lg)
    if by is None:
        raise ShipError(f"landing {landing_id} is not held")
    if by == "scan":
        raise ShipError("a scan hold is released by SHIP when the scan passes: remove the "
                        "finding in a new landing")
    if by == "ship_change":
        raise ShipError("a [ship] change ships only when the person confirms it")
    me = _caller_key(caller)
    if not caller_identity.speaks_for_person(caller):
        holder = (lg.get("hold") or {}).get("session") or _owner_key(lg)
        if holder != me:
            raise caller_identity.CallerRefused("only the session that holds it (or the "
                                                "person) releases a hold")
    led = ship_ledger.release_hold(real, landing_id)
    return next(x for x in led["landings"] if x["id"] == landing_id)


def mark_fix(caller: Caller, repo_hint: "str | Path", landing_id: str, red_sha: str) -> dict:
    """Record the caller's landing as the fix of the red on *red_sha* (floor 5)."""
    _person_or_agent(caller, "recording a fix")
    real, _branch = bound_for(repo_hint)
    lg = _landing(real, landing_id)
    me = _caller_key(caller)
    if not caller_identity.speaks_for_person(caller) and _owner_key(lg) != me:
        raise caller_identity.CallerRefused("only the landing's owner session (or the person) "
                                            "records it as a fix; an outside landing's is the "
                                            "person's")
    led = ship_ledger.mark_fix(real, landing_id, red_sha)
    return next(x for x in led["landings"] if x["id"] == landing_id)


def confirm_settings(caller: Caller, repo_hint: "str | Path", landing_id: str) -> dict:
    """The person confirms the ``[ship]`` table a held landing brings: recorded in the
    policy file (``ship_policy.confirm_ship_table``) and the hold released."""
    caller_identity.require_person(caller, "confirming a repository's push rules")
    real, branch = bound_for(repo_hint)
    lg = _landing(real, landing_id)
    from core.repo_pipeline_config import ship_settings
    origin = ship_ledger._remote_tip(real, branch)
    if origin is None:
        raise ShipError(f"origin/{branch} is not known here yet")
    settings, problems = ship_settings(real, origin)
    if problems:
        raise ShipError(problems[0][:300])
    digest = push_rules_digest(real, lg["new"], guarded_paths(real, origin, settings),
                               origin, settings.suppressions, settings.scan_path)
    ship_policy.confirm_ship_table(caller, real, digest, landing_id)
    if _held_by(lg) == "ship_change":
        ship_ledger.release_hold(real, landing_id)
    return {"landing": landing_id, "digest": digest}


def set_grant(caller: Caller, repo_hint: "str | Path", ship: str) -> dict:
    """The person's grant for the bound repository *repo_hint* (``auto`` | ``off``)."""
    caller_identity.require_person(caller, "granting automatic pushes")
    real, branch = bound_for(repo_hint)
    entry = ship_policy.set_grant(caller, real, ship, branch)
    return {"repo": str(real), "branch": branch, "ship": entry["ship"]}


def set_ci_command(caller: Caller, repo_hint: "str | Path", command: Optional[str]) -> dict:
    """The person sets (or, with None, clears) the bound repository's CI reader command
    (``ship_policy.set_ci_command``): core/ship_ci reads each pushed sha with it."""
    caller_identity.require_person(caller, "setting a repository's CI reader command")
    real, branch = bound_for(repo_hint)
    entry = ship_policy.set_ci_command(caller, real, command)
    return {"repo": str(real), "branch": branch, "ci_command": entry.get("ci_command")}


def status(repo_hint: "str | Path") -> dict:
    """The grant, the person's CI reader command, whether the scan programs can start here
    (``scanners``, cached), the last pass's facts and the landings above origin that the
    local branch still holds (read only)."""
    real, branch = bound_for(repo_hint)
    led = ship_ledger.load(real)
    # only the branch's own work waits to ship: a landing whose commits left the branch
    # (history rewritten by a reset or rebase) stays in the ledger, as the reflog does,
    # but is not shown as waiting (floor 4 never ships it either)
    tip = _local_tip(real, branch)
    mine = [lg for lg in led.get("landings") or ()
            if lg.get("branch") == branch and not lg.get("on_remote")]
    held = ship_ledger._contained(real, [lg.get("new") or "" for lg in mine], tip) if tip else set()
    rows = [{"id": lg["id"], "owner": lg.get("owner"), "state": lg.get("state"),
             "hold": lg.get("hold"), "at": lg.get("at"), "new": lg.get("new"),
             "commits": len(lg.get("shas") or ()), "fix_for": lg.get("fix_for") or [],
             "counts": lg.get("counts") or {}}
            for lg in mine if lg.get("new") in held]
    ship = "auto" if granted(real, branch) else "off"   # what a pass would act on
    return {"repo": str(real), "branch": branch, "ship": ship,
            "ci_command": ship_policy.ci_command(real), "scanners": scanners(real, branch),
            "last_pass": (led.get("ship") or {}).get(branch), "unshipped": rows}
