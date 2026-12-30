"""ship_engine — SHIP: the daemon pushes landed work on its own, through the decision
funnel's deterministic floors (design docs/design/2026-12-01-ship-loop.md §5, part D).

A repository is shipped only while the person's grant for it is ``auto``
(core/ship_policy; ``off`` by default, and on every Hive but the person's private SSH
machine Hive, which reads the grants synced read-only from the Host and passes over its
work orders' clones, core/ship_ledger ``hive_bound_repos``). Each pass of the ship ledger
(``ship_ledger.refresh_all``, on the ``ship_ledger`` pool) runs ``ship_pass`` for such a
repository, and ``ship now`` runs one at once. A pass holds the ledger's per-repo lock
(``ship_ledger.repo_lock``) from its first ledger refresh to its push, so no hold,
release or other ledger write falls between what it decided and what it pushed. The
floors, in the order a pass applies them (no model decides any of them):

- **Where SHIP fetches from and pushes to** (core/ship_git, core/ship_policy ``ship_url``):
  every fetch and push runs in SwarmAI's own git dir over the checkout's object store,
  with SwarmAI's own git config (the person's credential helpers and SSH command carried
  from their global config, read at daemon start; never the repository's config or hooks),
  to the URL SHIP decided on and handed to git as the remote itself: on the Hive the work
  order's recorded URL, on the desktop the origin read when the person granted. A
  checkout whose origin is no longer exactly that URL, or a URL SHIP does not use (a token
  in it), ships nothing (``settings_invalid``, why). So nothing that writes
  ``<repo>/.git/config`` or its hooks (``core.sshCommand``, ``http.proxy``, ``pushurl``,
  ``insteadOf``, ``receivepack``, ``core.hooksPath``, a ``pre-push`` hook) sends a push
  elsewhere or runs inside it.
- **Floor 2, ancestry.** ``git fetch --no-tags <url> refs/heads/<b>:refs/remotes/origin/<b>``
  (``fetch_argv``; no ``+``: a rewritten origin is refused by the fetch itself; what it
  fetched is then set as the checkout's ``refs/remotes/origin/<b>``), only when a newer origin
  could change what the pass decides or sends (``_seen_quiet``, after the ledger is
  refreshed): a landing of the branch is above the ``origin/<b>`` already on disk (floor
  4's rule, ``_above``; for a delivery by command, one not delivered yet), CI waits for a
  newer origin tip (``ship_ci.waits_for_origin``: an open red, or a pushed landing no
  waiting sha decides), the last pass found origin rewritten or without the branch,
  ``origin/<b>`` is missing, or git cannot answer. Otherwise nothing is fetched (no
  network) and every check below runs on ``origin/<b>`` as last fetched, its ``why``
  saying so: the pass ends as a fetch that found origin unmoved would (``up_to_date``,
  ``diverged``, ``settings_invalid``, ``nothing``). Origin gaining commits only takes
  landings off that list, so the skip never misses a push or a delivery. Accepted on
  purpose: a quiet repository does not see origin move again elsewhere, or be rewound,
  until the first pass with a landing above it fetches; a divergence found then names
  that landing's owners, while one found earlier named none and asked to integrate
  nothing. After a fetch, an origin tip the CI watch has not taken yet
  (``ship_ci.takes``) is read by ``ship_ci.watch`` before floor 5 decides.
  When ``origin/<b>`` is
  not an ancestor of the local branch, someone pushed elsewhere: the divergence and the
  owners of the unshipped landings go into the ledger (``ship[<b>].diverged``, which part
  C's wake reads) and nothing is written to the checkout: no rebase, reset, merge or
  checkout. A missing remote branch is recorded too: SHIP never creates one.
- **Floor 4, the prefix.** The landings above ``origin/<b>`` that the local branch
  contains, in first-parent order, up to the first one its owner holds (``ship hold``).
  Outside landings ship with it. A landing younger than ``SETTLE_S`` is not shipped by
  the automatic pass yet, so an owner that holds right after landing is never overtaken
  (``ship now`` ships its caller's own landings at once).
- **[ship] is origin's, and so are the scans' rules.** ``[ship]`` is read at
  ``origin/<b>``: which scans a range is checked with, which CI workflows decide, the scan
  environment and the scans' rule paths are the ones origin already holds, and a landing's
  change to them takes effect only once that landing is pushed. The files those scans run
  and read as rules are origin's too (``_rule_paths``, ``_origin_rules``): in the scan tree,
  every file of origin's tree a scan command names (its script, a wrapper, a config or hook
  it is handed: ``check.py`` of ``python check.py src``), never a directory it names
  (``src``, the code the scan reads, which stays the range's; a scan's own code kept as a
  directory is listed in ``rules``; a scan names what it checks as a directory or ``.``,
  never as one file, which would be origin's)
  and every ``[ship] rules`` path (its baselines, a scanner's config) is set to origin's
  version, or removed when origin has none (a rule git cannot set, or one origin lacks that
  the tree still reaches through a link the range added, leaves no tree: nothing passes),
  so a landing that rewrites its scan
  script or adds its finding to a baseline is scanned under origin's and held. A file a
  repository leaves out of ``rules`` stays the range's own, such as the allowlist a scan of
  the range's commits reads: the one way a false positive in an unpushed commit can pass
  (a later commit cannot take it out of history, and a list from origin could never name
  it). A ``[ship] ci``
  command is never run (core/ship_policy: the CI reader command is the
  person's setting). No change to the push rules waits for the person: SHIP's pushes are
  autonomous, and the grant is the one thing in the push path that is the person's. (A
  floor that held such a landing, ``by="ship_change"``, until the person confirmed it was
  removed; a hold an older daemon wrote that way is released by ``ship_ledger.refresh``,
  which every pass runs before it decides anything.)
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
  own scan environment, nor anything the scan starts from PATH.
  Without ``scan_path``, ``python`` / ``python3`` is the backend's own interpreter (on the
  packaged daemon the frozen program's ``py``, which carries only the backend's own
  modules) and any other program comes from PATH. A program that cannot start is a hold of
  its own (``by="scan"``, why ``program missing: <name> (looked for ...)``, facts
  ``missing``): no landing caused it, so the first push tip is held at once, no clone is
  made, nothing is cached and nothing ships until it can start; ``scanners`` is the same
  check for ``status``. The scan commands are origin's and read the tree as data; a
  program a command names that is a file of the tree (``python check.py``) is origin's
  copy of it, or, for a script origin does not have yet, the tip's (the first push that
  brings a scan's script is scanned with it); a program given as a repo path
  (``./tools/scan.sh``) is origin's or absent, and absent it cannot start (program
  missing). **A scan's exit code**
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
  limits: there is no OS sandbox around a scan, so a scan that executes the tree's own
  code (``make lint``, or a module a scan script imports that is neither a file a command
  names nor listed in ``rules``) runs the range's version of it with the daemon's rights,
  as CI would. A rule's change, and a scan script's, takes effect once it is pushed: two
  pushes (the first changing a rule, which scans clean alone; the second using it) still
  loosen a scan, and an inline suppression a scan itself honours on the tree (bandit's
  ``nosec``, detect-secrets' own pragma on a tree scan) is the range's own, unless the scan
  itself ignores it on the lines the range adds. What
  stands against those is the review the landing went through before it landed, CI's scan
  after the push, and GitHub's server-side push protection, the independent check for
  provider secrets where the remote has it enabled. And a scan that reads only the tip's
  tree or the range's net diff (``{origin}``) does not see a secret added and removed again
  inside the range: a repository checks history with a ``{range}`` scan.
- **Floor 3a, the harness identity** (``_harness``, design 2026-12-15-brain-publication
  D3), before floor 3. For a repository a Brain binds whose ``bindings.yaml`` says
  ``attribution: none`` (``repo_changes.hidden_brains``), whatever the repository's own ``[ship] scans`` say: every
  commit the range delivers (a push, or a review by command) is read for the product's own
  identifiers (``exposure_rules.harness_identity``: the co-author line, the PR footer, the
  commit e-mail, the ``Hive-Dispatch:`` / ``Agent-Run:`` trailer keys, the product name, the
  data-dir marker, the workspace name) and the hiding Brains' own names, in its author and
  committer fields, its message, the lines it adds (a merge: only the lines it adds over
  every parent), the paths of the files it adds, renames or copies, and the bytes of the
  binary files it adds or changes. The first landing whose commits carry one is held as a failing scan is
  (``by="scan"``, so the wake, Needs You and ``ship status`` read it as one), its facts the
  range, a log listing every finding as ``<commit> <where>: harness-identity`` (``logs``),
  ``rule`` ``harness-identity`` and ``findings`` ``[{commit, where, rule}]``
  (``where``: ``path:line``, ``message line N``, ``author``, ``committer``, ``<path> (its
  path)`` or ``<path> (binary content)``; the matched
  text is never kept); the landings below it go on. A later landing does not clear it, as
  the commits carry it: they are rewritten before they leave. The hold goes on the first
  pass whose range is clean, or once no Brain binding the repository says
  ``attribution: none``. While a Brain's bindings.yaml cannot be loaded and may say
  ``attribution: none`` (``repo_changes.harness_state``), or ``Projects/`` cannot be listed,
  which repositories it binds is unknown: every
  repository's first push tip is held as a scan that could not run, and no harness hold is
  released, until the bindings read again. Nothing changes for any other repository. What a commit carries is read once per process
  (a commit never changes).
- **The grant** (``granted``: ``ship_policy.grants_push``) is read before the lock and
  again right before the push, inside it: a pass that waited for the lock, fetched and
  scanned for minutes pushes nothing once the person turned the grant off. It covers only
  the checkout and branch it was given for, never a binding moved elsewhere.
- **Floor 1, the push.** ``git push <url> <sha>:refs/heads/<b>`` (``push_argv``: no
  ``--force``, ``-f``, ``+``, ``--mirror``, ``--delete``) to the URL decided above, then
  ``ship_ledger.record_push``. No hook runs: a repository's ``pre-push`` hook (or the
  person's ``core.hooksPath``) is left out on purpose, as code that would run inside
  SHIP's push outside every session gate; the repository's CI still checks what was
  pushed, and the scans and the line above ran before it.
- **Delivery by command** (``_deliver``), in place of floor 1 for a repository the person
  set to ``delivery: command``, or whose origin matches a code host profile of the person's
  internal toolkit that declares a ``delivery`` and that the person set no delivery for
  (core/ship_policy ``delivery``, core/code_host_profiles; a code host that takes a code
  review, not a push). Such a toolkit repository's grant defaults to ``auto``
  (``ship_policy.ship_grant``; the person's ``off`` wins), so ``ship_ledger.refresh_all``
  passes over it with no setting at all. Every floor above still applies but ancestry: the landed
  work is rebased onto origin instead of waiting for a merge landing. Landings already
  delivered (``delivered`` in the ledger) are never delivered again. The grant and the
  delivery setting are read again right before anything is sent (a repository switched
  to command delivery during a pass is never pushed by it: ``delivery_changed``). In
  order, and any step that fails sends nothing further, records ``delivery_failed`` with
  the step and why (``ship[<b>].delivery``, and ``pending_delivery[<b>]``, which no later
  pass overwrites; a pass that finds its tip on origin, delivered some other way, drops
  it) and raises one Needs You item for the landings' owners
  (core/attention_authority ``_collect_ship_deliveries``); the automatic pass does not
  run the commands again on the same origin and tip, whatever passes ran in between;
  ``ship now`` does. The commands run git in the checkout, which reads its own config: that
  config is held to core/ship_git ``checkout_refusal`` (no key naming a program, a
  destination or a transport; origin the decided URL) at the start (step ``settings``),
  right before and right after each command (steps ``deliver``, ``readback``: a config
  changed while a command ran, or written and put back, ``config_stamp``, makes what it
  did untrusted), and their git gets pins for what the checkout could still add while it
  runs that would run a program on a transport, reach the person's credentials, sign or
  trust a CA (``command_env``, which names what it does not pin); a person's config that
  cannot be read in the checkout runs nothing:
  (a) **behind** / **rebase**: the prefix tip is rebased onto ``origin/<b>`` in a
  throwaway detached worktree (no hooks, ``rebase.updateRefs`` off; the person's branch
  and working tree are never written; a tip origin already is an ancestor of is not
  rewritten). A conflict is ``behind``; a rebase that could not run at all (a timeout,
  git's own error, logged) is ``rebase``. Origin is fetched again and must still be an
  ancestor of the rebased tip (else ``behind``); (b) **description**: the range's commit
  messages, oldest first, are written to a file, which must exist and hold text;
  (c) **deliver**: ``deliver_command <file> <origin>..<tip>`` runs in the person's
  checkout with the person's environment and prints the review's reference (one word) as
  its last line. Its environment carries ``SWARM_DELIVERY_REVIEWERS`` (``_reviewers``):
  the comma-separated reviewers of the repository's binding (``delivery_contract.reviewers``,
  else its Brain's ``default_reviewers``); with none it is unset. It creates the branch's review, or updates the open one it made before:
  which review that is, is the command's own knowledge, never handed to it from a file
  (nothing SHIP read from its ledger, which a session can write, reaches a command); (d) **readback**: ``readback_command
  <ref> <origin>..<tip>`` prints one JSON object ``{state, description, commits}``,
  accepted only when ``state`` is ``published`` (never a draft), ``description`` is the
  text written (whitespace aside; a path in its place is named as one) and ``commits``
  holds every delivered commit; (e) ``ship_ledger.record_delivery``, with
  ``rebased_past_build``: whether the origin delivered on is not in the landed work's own
  history, so the rebase put the work on commits its last checks never built (design
  docs/design/2026-12-15-build-workspace-reclaim-and-land-on-latest.md §2.4; recorded only,
  nothing is held for it: the code host's own build on the review catches what breaks). The commands' output
  is read at most ``MAX_COMMAND_OUTPUT`` bytes and is parsed, never recorded; their stderr is
  streamed to a file and only its sanitized end reaches the why of a command that failed
  (``_run_command``): what the
  ledger keeps of a readback is a state word (``_state_word``). A stored delivery SHIP
  cannot use (``invalid``) delivers nothing by any method: no fetch, no push, no command.

- **A set** (core/ship_sets; design docs/design/2026-12-21-ship-delivery-sets.md): a
  repository whose toolkit profile takes several repositories in one review
  (``delivery.multi_repo``) is delivered through core/ship_sets ``deliver`` at the point
  where (a)-(e) would start: the other repositories of its binding's ``delivery_group``
  that one owner's landings link to it run their own floors in a decide-only pass
  (``_pass_locked(..., plan=True)``, which returns what would be sent and sends nothing),
  and the set is sent in one ``<deliver> --set <manifest>`` / ``<readback> --set <ref>
  <manifest>`` call, or not at all (``waiting``, or ``delivery_failed`` on every member).
  Steps (a), (b) and the checks around the commands run per member, as above.
- **Delivered by hand** (``owner_delivered``, ``ship delivered``): the landings' owner
  session (or the person) records that it delivered them itself, in a review it names;
  they are ``delivered`` (``by: hand``) and never sent again. A range runs from origin to
  its tip, so an undelivered landing above a hand-delivered one whose change origin does
  not hold yet (ship_ledger ``reached_origin``) waits (``waiting``, ``_hand_stop``), and a
  hand-delivered landing is never a range's tip; the landings below go on. A wait longer
  than ``HAND_WAIT_S`` (once nothing below is left to send) is recorded as a stopped
  delivery at the step ``by_hand`` (one Needs You item for the owners), still sending
  nothing; ``ship delivered --undo`` withdraws a mistaken mark.
- **Closed by hand** (``owner_close``, ``ship close``): a landing whose commits left the
  branch and whose change reached origin in an edited form (a re-land after a scan hold)
  is closed as ``shipped``, once the named origin commits are checked to change every file
  it changed; only the record changes, nothing is sent.

Floor 6 (counters, the revert at the budget) is part C's; this module reads nothing of
it to decide. Holds the engine raised are checked again every pass (a passing scan
releases a scan hold); an owner's hold stays until ``ship release``. Every git
call is bounded (a hang guard only). A pass never raises into the refresh loop: its
``LedgerError`` is the loop's to log. What each pass found is ``ship[<branch>]`` in the
ledger (``ship_ledger.record_ship``).

Public: ``ship_pass``, ``granted``, ``queue_now``, ``ship_now``, ``status``,
``pass_state``, ``owner_hold``, ``owner_release``, ``set_grant``,
``set_ci_command``, ``set_delivery``, ``owner_delivered``, ``owner_close``, ``MAX_CLOSE_COMMITS``, ``MAX_HAND_LANDINGS``, ``HAND_WAIT_S``, ``scanners``, ``scan_found``, ``bound_for``, ``bound_branch``, ``push_argv``, ``fetch_argv``,
``SETTLE_S``, ``SCANNERS_TTL_S``, ``RESCAN_S``, ``PLACEHOLDERS``, ``unknown_placeholders``,
``MAX_HARNESS_FINDINGS``, ``ShipError``.
"""
from __future__ import annotations

import functools
import hashlib
import json
import logging
import os
import sys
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

from core import caller_identity, ship_git, ship_ledger, ship_policy
from core.caller_identity import Caller

logger = logging.getLogger(__name__)

#: a landing younger than this is not shipped by the automatic pass (its owner may hold it)
SETTLE_S = 60
FETCH_TIMEOUT_S = 120
PUSH_TIMEOUT_S = 300
CLONE_TIMEOUT_S = 300
SCAN_TIMEOUT_S = 900
REBASE_TIMEOUT_S = 300
DELIVER_TIMEOUT_S = 600       # the person's deliver command creates or updates a review
READBACK_TIMEOUT_S = 120
#: the most of a deliver or readback command's output read as its answer
MAX_COMMAND_OUTPUT = 1_000_000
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


def granted(repo: "str | Path", branch: str) -> bool:
    """The person's grant for *repo* is ``auto`` (core/ship_policy) and was given for this
    checkout and this branch (``ship_policy.grants_push``), the check a pass
    makes before it fetches and again before it pushes."""
    return ship_policy.grants_push(repo, branch)


# ── git ─────────────────────────────────────────────────────────────────────

def _env() -> dict:
    """The person's own environment for the local git SHIP runs in the checkout (a scan
    tree's clone, a delivery's rebase worktree), without what would point git elsewhere or
    inject config, in the C locale so SHIP can parse git's output. Never for a fetch or a
    push: those run with SwarmAI's own git (core/ship_git). The person's deliver and readback
    commands get ``_command_env`` instead."""
    env = {k: v for k, v in os.environ.items()
           if k not in _DROP_ENV and not k.startswith("GIT_CONFIG")}
    env.update(GIT_TERMINAL_PROMPT="0", LC_ALL="C")
    return env


#: a locale whose character set is UTF-8 on each platform: macOS has no C.UTF-8
_UTF8_LOCALE = "en_US.UTF-8" if sys.platform == "darwin" else "C.UTF-8"
_LOCALE_VARS = ("LC_ALL", "LC_CTYPE", "LANG")


def _command_env() -> dict:
    """``_env`` for the person's deliver and readback commands, with a UTF-8 locale instead of
    C: the person's own when it is one, else ``_UTF8_LOCALE``. Those commands read commit
    messages and descriptions in the locale's character set, so under C a non-ASCII one (a
    Chinese commit subject) stopped a review tool before it sent anything. SHIP reads their
    output as UTF-8 either way."""
    env = _env()
    for name in _LOCALE_VARS:
        env.pop(name, None)
        if name in os.environ:
            env[name] = os.environ[name]
    current = env.get("LC_ALL") or env.get("LC_CTYPE") or env.get("LANG") or ""
    if not current.replace("-", "").lower().endswith("utf8"):
        env["LC_ALL"] = env["LANG"] = _UTF8_LOCALE
    return env


def _run(repo: Path, args: "list[str]", timeout: float, *, stdout=None) -> "tuple[Optional[int], str]":
    """Run ``git -C repo args`` bounded (the whole process group is killed at
    *timeout*); (exit code or None when it timed out or could not start, stderr)."""
    from core import ci_reader
    argv = ["git", "-C", str(repo), *args]
    try:
        p = ci_reader._bounded(argv, timeout=timeout, env=_env(), stdout=stdout)
    except subprocess.TimeoutExpired:
        logger.warning("ship_engine: git %s timed out after %ss in %s", args[0], timeout, repo.name)
        return None, "timed out"
    except (OSError, subprocess.SubprocessError) as e:
        return None, type(e).__name__
    return p.returncode, (p.stderr or b"").decode("utf-8", "replace")


def _url_word(url: str, allow_local: bool = False) -> str:
    """*url* as the remote word of a fetch or push: one SHIP uses (core/ship_git
    ``usable_url``: never an option, a transport helper, a URL with a token, or a local
    repository unless *allow_local*: the one the person recorded at grant time)."""
    got = ship_git.usable_url(url, allow_local=allow_local)
    if got is None or got.startswith("-"):
        raise ShipError("a SHIP fetch or push names a URL SHIP uses")
    return got


def push_argv(sha: str, branch: str, url: str, allow_local: bool = False) -> "list[str]":
    """The one push SHIP makes: ``push <url> <sha>:refs/heads/<branch>``, *url* the one SHIP
    decided on (core/ship_policy ``ship_url``), never a remote name. Never a force, a ``+``
    refspec, a delete or a mirror: anything that could produce one is refused."""
    if not isinstance(sha, str) or not _SHA.fullmatch(sha):
        raise ShipError("a push names a full commit sha")
    ship_ledger._check_branch(branch)
    argv = ["push", _url_word(url, allow_local), f"{sha}:refs/heads/{branch}"]
    if any(t.startswith("+") or t in _FORCING or t.startswith("--force") for t in argv):
        raise ShipError("a SHIP push is never forced")
    return argv


def fetch_argv(branch: str, url: str, allow_local: bool = False) -> "list[str]":
    """Floor 2's fetch, when ``_seen_quiet`` finds a newer origin could matter: the
    branch at *url* (the one SHIP decided on) into its tracking ref, no ``+`` (a rewritten
    origin makes the fetch fail, which the pass records as diverged)."""
    ship_ledger._check_branch(branch)
    return ["fetch", "--no-tags", "--no-recurse-submodules", "--no-write-fetch-head",
            _url_word(url, allow_local), f"refs/heads/{branch}:refs/remotes/origin/{branch}"]


def _targets(real: Path, url: str) -> "tuple[Optional[dict], Optional[str]]":
    """({fetch, push, local}, None) for the decided *url*: the URL a fetch and a push are
    handed (the person's own url rewrites for the checkout *real* applied, core/ship_git
    ``rewritten``) and
    whether a local repository may be reached (only the one the person recorded at grant
    time, core/ship_policy ``ship_url``, never one a rewrite leads to); or (None, why) when a
    rewrite leads to a URL SHIP does not use."""
    local = ship_git.is_local(url)
    out: dict = {"local": local}
    for name, push in (("fetch", False), ("push", True)):
        target = ship_git.rewritten(url, push, real)
        got = ship_git.usable_url(target, allow_local=local and ship_git.same_url(target, url))
        if got is None:
            return None, (f"the person's git url rule rewrites {_clean(url, 200)} to "
                          f"{_clean(target, 200)}, a URL SHIP does not fetch from or push to "
                          "(a local repository, a token in it, or a transport SHIP does not use)")
        out[name] = got
    return out, None


def _local_tip(repo: Path, branch: str) -> Optional[str]:
    rc, out = ship_ledger._git(repo, "rev-parse", "--verify", "--quiet",
                               f"refs/heads/{branch}^{{commit}}", ok=(0, 1, 128))
    tip = out.strip()
    return tip if rc == 0 and _SHA.fullmatch(tip) else None


def _ancestor(repo: Path, a: str, b: str) -> bool:
    return ship_ledger._git(repo, "merge-base", "--is-ancestor", a, b, ok=(0, 1, 128))[0] == 0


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
def _scan_tree(repo: Path, sha: str, *, origin: Optional[str] = None,
               rules: "tuple[str, ...]" = ()) -> Iterator[Optional[Path]]:
    """A throwaway clone of *repo* sharing its objects, detached at *sha*, with no hooks,
    and every path of *rules* (``_rule_paths``) set to its version at *origin*
    (``_origin_rules``); None when it cannot be made. Removed afterwards. Nothing is written
    to *repo*."""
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
        ok = rc == 0 and (not rules or (origin is not None
                                        and _origin_rules(tree, origin, rules, nohooks)))
        yield tree if ok else None
    finally:
        shutil.rmtree(base, ignore_errors=True)


def _named_words(command: str, depth: int = 0) -> "list[str]":
    """Every word of the scan *command* that may name a path of the repository, in order:
    each word, the value of a ``--name=value`` or ``NAME=value`` word, and the words of a
    word that is itself a command line (``sh -c 'python check.py'``), without a leading
    ``./``; never one holding a placeholder (``{origin}..HEAD``). Which of them is a rule is
    decided by origin's tree (``_rule_paths``), not by guessing which word is the script."""
    try:
        argv = shlex.split(command)
    except ValueError:
        return []
    out = []
    for w in argv:
        if depth < 2 and any(ch.isspace() for ch in w):
            out += _named_words(w, depth + 1)
            continue
        if "=" in w and not w.startswith(("./", "/")):
            w = w.partition("=")[2]
        w = w[2:] if w.startswith("./") else w
        if w and "{" not in w and not w.startswith("-"):
            out.append(w)
    return out


def _repo_rel(word: str) -> Optional[str]:
    """*word*, a relative path in any spelling (``./x``, ``a\\b`` as Windows writes it), as
    the repo-relative path git names it by; None when it is absolute (``/x``, ``C:\\x``)
    or no plain path inside the repository (``..``, ``.git``)."""
    from core.repo_pipeline_config import _valid_link
    w = word.replace("\\", "/")
    w = w[2:] if w.startswith("./") else w
    if not w or w.startswith("/") or re.match(r"[A-Za-z]:", w) or not _valid_link(w.rstrip("/")):
        return None
    return PurePosixPath(w).as_posix()


def _relative_program(word: str) -> Optional[str]:
    """The repo path a relative scan program *word* runs from the scan tree, or None when it
    may not run: no plain path inside the repository (``_repo_rel``), or, where ``\\`` is no
    separator (POSIX), a word holding one, since the file that would run (a name with a
    backslash in it) is not the file checked and pinned (``tools/scan.sh``)."""
    if os.sep == "/" and "\\" in word:
        return None
    return _repo_rel(word)


def _program_path(command: str) -> Optional[str]:
    """The program of the scan *command* when it is a repo-relative path (``./tools/scan.sh``,
    ``backend/.venv/bin/python``, ``backend\\.venv\\Scripts\\python.exe``):
    ``_scan_program`` runs it from the scan tree, so it is a rule whether origin has it or not
    (origin's copy, or absent and the scan cannot start). A relative program that is no
    repo path never runs (``_scan_program``)."""
    word = _program_word(command)
    if not word or ("/" not in word and "\\" not in word) or "{" in word:
        return None
    return _repo_rel(word)


def _rule_paths(repo: Path, origin: str, settings) -> "tuple[str, ...]":
    """The paths whose content is a scan's rules, which the scan tree takes from *origin*
    (``_origin_rules``), so a landing cannot loosen the scan that checks it: every word of a
    ``[ship] scans`` command (``_named_words``) that names a file of origin's tree (its
    script, a wrapper, a config or hook it is handed, behind any option or wrapper), then
    every ``[ship] rules`` path (*settings* is origin's ``[ship]``), whether origin has it or
    not, and a program given as a repo path (``_program_path``) whether origin has it or not.
    A directory a command names (``bandit -r src``) is what the scan reads, the code it
    checks, so it stays the range's own; a scan whose own code is a directory (a package)
    lists it in ``rules``, and a scan names what it checks as a directory or ``.``, never as
    one file (that file would be origin's, and the range's change to it unread: a scan that
    must read one file reads it from its own script). Repo-relative, once each, in order."""
    from core.repo_pipeline_config import _valid_link
    named = []
    for command in settings.scans:
        prog = _program_path(command)
        if prog:
            named.append(prog)
        for w in _named_words(command):
            if not _valid_link(w.rstrip("/")):
                continue
            rel = PurePosixPath(w).as_posix()
            rc, kind = ship_ledger._git(Path(repo), "cat-file", "-t", f"{origin}:{rel}", ok=(0, 1, 128))
            if rc == 0 and kind.strip() == "blob":
                named.append(rel)
    return tuple(dict.fromkeys([*named, *settings.rules]))


def _origin_rules(tree: Path, origin: str, rules: "tuple[str, ...]", nohooks: Path) -> bool:
    """Set each path of *rules* in the scan *tree* to its version at *origin*: removed from
    the tree and its index (``git rm``), then checked out from *origin* when origin has it
    (git puts a real directory where the range left a link, and never writes through one);
    a rule origin does not have stays absent (the scan runs without it, the strict case).
    Only the throwaway clone is written. False (no tree: the scans cannot run, nothing
    passes) when git fails, or an absent rule is still reachable (through a link the range
    added, or under another spelling a case-insensitive file system aliases to it)."""
    cfg = ["-c", f"core.hooksPath={nohooks}", "--literal-pathspecs"]
    for rel in rules:
        rc, _ = _run(tree, [*cfg, "rm", "-r", "-q", "-f", "--ignore-unmatch", "--", rel],
                     CLONE_TIMEOUT_S)
        if rc != 0:
            return False
        rc, _ = _run(tree, ["cat-file", "-e", f"{origin}:{rel}"], CLONE_TIMEOUT_S)
        if rc == 0:
            rc, _ = _run(tree, [*cfg, "checkout", "--quiet", origin, "--", rel], CLONE_TIMEOUT_S)
            if rc != 0:
                return False
        elif rc != 128 or os.path.lexists(tree / rel):
            return False
    return True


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
    in (``_committed``) is left out, so a landing cannot put its own program on the scan's
    PATH. A scan whose program is a file of the repository runs origin's copy of it
    (``_rule_paths``)."""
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
      yet: the status check), where it is origin's copy or absent (``_program_path``); a
      relative one that is no repo path (``../x``) never runs (``_relative_program``)."""
    from utils.backend_bin import python_argv
    if "/" in word or os.sep in word:
        if os.path.isabs(word):
            return [word] if _executable(word) else None
        rel = _relative_program(word)
        if rel is None:
            return None
        if tree is None:
            return [word]
        return [word] if _executable(str(tree / rel)) else None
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
        if not os.path.isabs(word) and _relative_program(word) is None:
            return ("not run: a relative scan program must be a plain path inside the repository "
                    "(no .., no .git" + (", no \\" if os.sep == "/" else "") + ")")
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


def _missing_programs(repo: Path, scans: "tuple[str, ...]", scan_path: "tuple[str, ...]") -> "list[str]":
    """The program words of *scans* that cannot start here, in order, once each."""
    path = _scan_env(Path(tempfile.gettempdir()), repo=repo, scan_path=scan_path).get("PATH")
    out: "list[str]" = []
    for command in scans:
        word = _program_word(command)
        if word and word not in out and _scan_program(repo, word, scan_path, path) is None:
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
    person's own settings there, never from the repository), ``SWARM_INTERNAL_TOOLKIT_DIR``
    the person's internal toolkit (``core.internal_toolkit``: its terms), Python told never to import
    from the scanned tree, and the repository's ``scan_path`` directories first on PATH
    (what the scan itself starts finds the repository's environment, as in its CI)."""
    from config import get_app_data_dir
    from core import ci_reader
    from core.internal_toolkit import toolkit_dir
    env = ci_reader._command_env()
    env.update(HOME=str(base), PYTHONSAFEPATH="1", PYTHONNOUSERSITE="1",
               PYTHONDONTWRITEBYTECODE="1", SWARM_DATA_DIR=str(get_app_data_dir()),
               SWARM_INTERNAL_TOOLKIT_DIR=str(toolkit_dir()))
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
               scan_path: "tuple[str, ...]" = (), rules: "tuple[str, ...]" = ()) -> dict:
    """Run every scan on the range ``origin..tip``, in a tree at *tip* whose *rules* are
    origin's (``_scan_tree``); ``{ok, exits: [{scan, exit, log, missing}], at}``
    (``missing``: the program word when it cannot start, and then the scan is not
    started). Each scan's output goes to a file (CI-like text: data, never read back
    here)."""
    from core import ci_reader
    logs = ship_ledger.state_dir() / "scans"
    logs.mkdir(parents=True, exist_ok=True)
    prefix = ship_ledger.repo_key(repo)
    exits = []
    with _scan_tree(repo, tip, origin=origin, rules=rules) as tree:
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


def landing_finding(repo: "str | Path", branch: str, base: str, tip: str) -> Optional[str]:
    """Why the commits ``base..tip`` may not land on *branch* yet: what the repository's
    range scans (the ``[ship] scans`` that take ``{origin}`` or ``{range}``; a scan of the
    whole tree is slow and waits for the push) found in them, or None. A finding then stops
    its author while the commit can still be rewritten; at the push it holds every landing
    above it too (32 of 1469 landings here, 44 others waiting behind them).

    It catches mistakes and decides nothing: the scan before the push is unchanged, so only a
    finding (exit 1) speaks, and a scan that cannot run says nothing. Only where SHIP pushes
    *branch*. Blocking: git and the scans' processes."""
    from core import ship_policy
    from core.repo_pipeline_config import ship_settings
    repo, branch = Path(repo), branch.removeprefix("refs/heads/")
    try:
        if not ship_policy.grants_push(repo, branch):
            return None
        settings, _problems = ship_settings(repo, base)
        scans = tuple(s for s in settings.scans if "{origin}" in s or "{range}" in s)
        if not scans or unknown_placeholders(scans):
            return None
        r = _run_scans(repo, tip, base, scans, "landing-" + _scan_key(tip, base, scans),
                       settings.scan_path, _rule_paths(repo, base, settings))
        said = [_clean(line, 300) for e in r["exits"] if e["exit"] == 1
                for line in Path(e["log"]).read_text(encoding="utf-8", errors="replace").splitlines()]
    except Exception:  # noqa: BLE001 — the scan before the push decides; this one never stops a landing by failing
        logger.warning("ship_engine: the landing on %s was not scanned", repo.name, exc_info=True)
        return None
    return "\n".join(["the exposure scans found something in what this lands; nothing was merged. Rewrite "
                      "the commit with neutral text, or put a false positive's fingerprint, with its "
                      "reason, in the repository's allowlist in this same landing.", *said[:40]]) if said else None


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


def _seen_quiet(repo: Path, branch: str, local: str, led: dict,
                by_command: bool = False) -> Optional[str]:
    """``refs/remotes/origin/<branch>`` as last fetched, when a fetch could change nothing a
    pass decides or sends: no landing of *branch* is above it there (``_above`` on that
    ref; origin gaining commits only takes landings off that list, so there is nothing to
    push or deliver), or, delivering by command (*by_command*), every landing above it is
    delivered (a review puts no commit on origin, and a delivered landing is never
    delivered again); CI does not wait for a newer origin tip
    (``ship_ci.waits_for_origin``: an open red, or a pushed landing whose run no waiting sha
    decides); and the last pass did not find origin rewritten or without the branch (a
    failed fetch is the only way to see it still is). None otherwise, when there is no
    such ref, or when git cannot answer: the pass then fetches. A stale ref only makes more
    landings look above it, so this never skips a fetch a push or delivery needs. What a
    quiet repository does not see is origin moving again elsewhere (or rewound): the first
    pass with an undelivered landing above it fetches and finds that. Local refs and files
    only."""
    seen = ship_ledger._remote_tip(repo, branch)
    if seen is None:
        return None
    last = (led.get("ship") or {}).get(branch) or {}
    if last.get("outcome") == "no_remote_branch" or (
            last.get("outcome") == "diverged" and not (last.get("diverged") or {}).get("origin")):
        return None
    try:
        above = _above(repo, led, branch, seen, local)
    except ship_ledger.LedgerError:
        return None
    if above and not (by_command and all(lg.get("delivered") for lg in above)):
        return None
    from core import ship_ci
    if ship_ci.waits_for_origin(repo, branch, led):
        return None
    return seen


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
    # the key the repository had before its origin was read (ship_ledger ``earlier_key``)
    keys = {led["key"], *([led["key_before"]] if isinstance(led.get("key_before"), str) else [])}
    for f in (f for k in keys if k for f in logs.glob(f"{k}-*.log")):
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
                                                   "scan_failed", "delivered",
                                                   "delivery_failed") else logging.DEBUG
    said = ""
    if facts["outcome"] == "delivery_failed" and facts.get("why"):
        # why a delivery stopped (a failed command's stderr tail among it), redacted again
        # for the log: other steps' reasons name the checkout's config
        from core.credential_patterns import redact_credentials
        said = (" (" + redact_credentials(_clean(facts["why"], ship_ledger.MAX_WHY_CHARS),
                                          command_output=True) + ")")
    logger.log(level, "ship_engine: %s %s: %s%s%s", repo.name, branch, facts["outcome"],
               f" {facts['pushed'][:12]}" if facts.get("pushed") else "", said)
    return facts


def ship_pass(repo: "str | Path", branch: str, *, caller_session: Optional[str] = None,
              now: Optional[float] = None, explicit: bool = False,
              queued: "Optional[tuple[str, str]]" = None) -> dict:
    """One SHIP pass over *repo*'s *branch* (the module doc's floors, in order). Returns
    ``{outcome, pushed, why, origin, local, stopped_at, diverged, ...}``; outcome is
    ``off`` (no grant: no fetch, nothing else), ``no_branch``, ``fetch_failed``,
    ``no_remote_branch``, ``diverged``, ``up_to_date``, ``settings_invalid``, ``nothing``
    (the last four also with no fetch, on ``origin/<branch>`` as last fetched: floor 2),
    ``held``, ``settling``, ``red``, ``scan_failed``, ``push_failed`` or ``pushed``; for a
    repository the person set to deliver by command (core/ship_policy ``delivery``) also
    ``waiting`` (a set, or a landing above one delivered by hand, waits), ``delivered`` or
    ``delivery_failed`` (``delivery``: the review, or the step that
    stopped and why), never ``diverged`` or a push; ``delivery_changed`` when the person
    changed the delivery setting while the pass ran (nothing sent). *caller_session*: the session key ``ship now`` runs for (its own landings
    skip the settle window; ``"*"``: the person's, every landing does); *explicit*: ``ship now`` (a push that failed is tried again;
    the automatic pass does not repeat a push that failed on the same origin and tip);
    *queued*: the ``queue_now`` key of the request this pass carries out (it leaves the
    queue as the pass starts). Raises LedgerError when the ledger or git cannot be read."""
    real = Path(os.path.realpath(str(repo)))
    outer, error, state = False, None, None
    try:
        with _PASSES_GUARD:
            if queued is not None:
                _unqueue_locked(queued)
            state = _PASSES.setdefault((str(real), branch), dict(_NO_PASS))
            outer = state["running_since"] is None   # not a pass inside a pass (re-entrant lock)
            if outer:
                state["running_since"] = time.time()
        ship_ledger._check_branch(branch)
        now = time.time() if now is None else now
        if not granted(real, branch):
            facts = _base(real, branch, now)
            facts.update(outcome="off", why=_OFF_WHY)
            return facts
        with ship_ledger.repo_lock(real):
            return _pass_locked(real, branch, caller_session, now, explicit)
    except BaseException as e:
        error = type(e).__name__
        raise
    finally:
        if outer:
            with _PASSES_GUARD:
                state.update(running_since=None, last_ended=time.time(), last_error=error,
                             last_explicit=explicit)


#: The passes of each (repo, branch) in this daemon: how many ``ship now`` requests wait
#: for the one ship thread (``queued``), when the running pass started, when the last one
#: ended, whether that one was a ``ship now`` (``last_explicit``; else the refresh loop's)
#: and the type of the exception it raised (None when it returned). In memory only (a
#: restarted daemon shows none). ``ship status`` shows it as ``pass``, so a ``ship now``
#: whose CLI stopped waiting (core/ship_cli) can tell whether its pass still waits, runs
#: or has ended, also when it ended as the last one did (``record_ship`` then rewrites
#: nothing) or raised (``_done`` records nothing then).
_NO_PASS = {"queued": 0, "running_since": None, "last_ended": None, "last_error": None,
            "last_explicit": None}
_PASSES: "dict[tuple[str, str], dict]" = {}
_PASSES_GUARD = threading.Lock()


def _unqueue_locked(key: "tuple[str, str]") -> None:
    state = _PASSES.get(key)
    if state is not None and state["queued"] > 0:
        state["queued"] -= 1


def queue_now(caller: Caller, repo_hint: "str | Path") -> "tuple[str, str]":
    """Count a ``ship now`` request as waiting for the ship thread (the route calls it
    before queueing ``ship_now``) and return its key, which ``ship_now`` takes back off.
    Refused as ``ship_now`` is (the caller, an unbound repository): nothing is counted."""
    _person_or_agent(caller, "ship now")
    real, branch = bound_for(repo_hint)
    key = (os.path.realpath(str(real)), branch)
    with _PASSES_GUARD:
        _PASSES.setdefault(key, dict(_NO_PASS))["queued"] += 1
    return key


_OFF_WHY = ("pushes are not automatic here: the person's ship grant for this repository's "
            "checkout and branch is off")


def _tips(repo: Path, origin: str, local: str, any_path: bool = False) -> "set[str]":
    """The commits a push of the branch may end at: descendants of *origin* that *local*
    contains (``--ancestry-path``). A landing made before a merge that integrated a
    diverged origin is not one; the merge landing above it carries it. *any_path* (a
    command delivery, which rebases onto origin): every commit *local* has and origin
    has not, also while origin moved elsewhere."""
    args = ["rev-list"] + ([] if any_path else ["--ancestry-path"]) + [f"{origin}..{local}", "--"]
    return set(ship_ledger._git(repo, *args)[1].split())


def _trim(prefix: "list[dict]", tips: "set[str]") -> "list[dict]":
    """*prefix* up to its last landing whose new is a push tip (nothing when none is)."""
    last = max((i for i, lg in enumerate(prefix) if lg["new"] in tips), default=-1)
    return prefix[:last + 1]


def _by_hand(lg: dict) -> bool:
    """Whether the landing was recorded delivered by its owner session or the person
    (``ship delivered``, ship_ledger ``record_hand_delivery``), not by SHIP."""
    return (lg.get("delivered") or {}).get("by") == "hand"


#: how long a landing waits for a review delivered by hand below it to merge before the
#: wait is raised as a stopped delivery (step ``by_hand``: one Needs You item for its owners)
HAND_WAIT_S = 24 * 3600


def _hand_stop(real: Path, prefix: "list[dict]", origin: str
               ) -> "tuple[list[dict], Optional[dict], Optional[str], Optional[dict]]":
    """*prefix* without what would carry a landing delivered by hand into SHIP's range
    again: (the prefix, the landing it stops at or None, why, the hand-delivered landing it
    waits on or None). A range runs from origin to
    its tip, so an undelivered landing above a hand-delivered one whose change origin does
    not hold yet (ship_ledger ``reached_origin``) would put the hand review's commits in
    SHIP's review: the prefix ends below that landing, which waits until origin holds the
    change (the hand review merged) or it is recorded delivered too. A hand-delivered
    landing at the top of the prefix is never a tip: the range ends at the last landing
    below it SHIP sends."""
    undecided: "list[dict]" = []
    waiting: "list[dict]" = []
    out = prefix
    stop_lg, why, hand = None, None, None
    for i, lg in enumerate(prefix):
        if _by_hand(lg):
            undecided.append(lg)
            continue
        if lg.get("delivered"):
            continue
        if undecided:
            # decided once each, when an undelivered landing above it would carry it
            reached = ship_ledger.reached_origin(real, undecided, origin)
            waiting += [h for h in undecided if not reached.get(h["id"])]
            undecided = []
        if waiting:
            h = hand = waiting[-1]
            review = _ref((h.get("delivered") or {}).get("review"))
            stop_lg, out = lg, prefix[:i]
            why = (f"landing {lg['id']} waits: landing {h['id']} below it was delivered by hand"
                   + (f" (review {review})" if review else "") + " and origin does not hold "
                   "its change yet; it goes once that review merged, or when it is recorded "
                   "delivered too (`ship delivered`)")
            break
    while out and _by_hand(out[-1]):
        out = out[:-1]
    # what is left below may be only landings delivered before: nothing to send then
    return out, stop_lg, why, hand


def _pass_locked(real: Path, branch: str, caller_session: Optional[str], now: float,
                 explicit: bool = False, plan: bool = False) -> dict:
    facts = _base(real, branch, now)
    deliv = ship_policy.delivery(real)
    by_command = deliv["method"] == "command"
    if deliv["method"] == "invalid":
        # a setting SHIP cannot use delivers nothing, by any method (never a push instead)
        whose = ("the internal toolkit's delivery" if deliv.get("source") == "toolkit"
                 else "the person's delivery setting")
        why = f"{whose} for this repository cannot be used: {deliv['why']}"
        facts.update(outcome="delivery_failed", why=why,
                     delivery=_failure("settings", why, facts, [], None))
        return _done(real, branch, facts)
    local = _local_tip(real, branch)
    if local is None:
        facts.update(outcome="no_branch", why=f"there is no local branch {branch}")
        return _done(real, branch, facts)
    facts["local"] = local
    # where every fetch and push of this pass goes: decided once, never the checkout's
    # remote as its config would resolve it (core/ship_git)
    url, url_why = ship_policy.ship_url(real)
    target, target_why = _targets(real, url) if url is not None else (None, url_why)
    if url is None or target is None:
        facts.update(outcome="settings_invalid", why=target_why)
        return _done(real, branch, facts)
    # floor 2 starts with a network fetch, which takes seconds to minutes on some code
    # hosts. It runs only when the refs on disk show something a newer origin could
    # change (_seen_quiet); the ledger is refreshed first, so a new landing is in it.
    # Without it every check below runs on origin/<branch> as last fetched
    seen = _seen_quiet(real, branch, local, ship_ledger.refresh(real, branch), by_command)
    if seen is None:
        # what origin holds now (bounded); only the checkout's tracking ref is written
        rc, err = ship_git.fetch(real, branch, fetch_argv(branch, target["fetch"], target["local"]),
                                 FETCH_TIMEOUT_S, allow_file=target["local"])
        ship_ledger.refresh(real, branch)
        if rc != 0:
            if "couldn't find remote ref" in err:
                facts.update(outcome="no_remote_branch",
                             why=f"origin has no branch {branch}; SHIP never creates one")
            elif "rejected" in err or "non-fast-forward" in err:
                facts.update(outcome="diverged", why=f"origin/{branch} was rewritten: the "
                             "fetch was refused as not a fast-forward",
                             diverged=_diverged(real, branch, None, local))
            else:
                facts.update(outcome="fetch_failed", why=f"git fetch {_clean(url, 200)} {branch} "
                             + ("timed out" if rc is None else f"exited {rc}"))
            return _done(real, branch, facts)
        origin = ship_ledger._remote_tip(real, branch)
        if origin is None:
            facts.update(outcome="no_remote_branch", why=f"origin has no branch {branch}")
            return _done(real, branch, facts)
        unfetched = None
    else:
        origin = seen
        unfetched = (f"origin was not fetched: nothing above origin/{branch} as last "
                     f"fetched ({origin[:12]}) waits to be sent")

    def told(why: Optional[str]) -> Optional[str]:
        return "; ".join(x for x in (why, unfetched) if x) or None

    facts["origin"] = origin
    stopped = (ship_ledger.load(real).get("pending_delivery") or {}).get(branch)
    if isinstance(stopped, dict) and isinstance(stopped.get("tip"), str) and stopped["tip"] \
            and _ancestor(real, stopped["tip"], origin):
        # the stopped delivery's tip reached origin another way: nothing is left to deliver
        ship_ledger.clear_delivery_failure(real, branch, stopped["tip"])
    from core import ship_ci
    if unfetched is None and ship_ci.takes(real, origin):
        # CI of the origin just fetched is read now (core/ship_ci), before floor 5 decides:
        # a repository with nothing above origin is not fetched, so the refresh loop's own
        # watch may never have seen this tip (pushed elsewhere while nothing here waited,
        # or brought in by the person's own git right before a `ship now`). It runs under
        # the ledger lock, as the fetch and the scans do (its CI reads and failed-log
        # downloads are bounded; a hold or release waits for them as for a scan)
        ship_ci.watch(real, branch)
    if origin == local:
        facts.update(outcome="up_to_date", why=told(None))
        return _done(real, branch, facts)
    if not by_command and not _ancestor(real, origin, local):
        # (a command delivery rebases the landed work onto origin instead: _deliver)
        facts.update(outcome="diverged", why=told(
                     f"origin/{branch} ({origin[:12]}) is not an "
                     f"ancestor of {branch} ({local[:12]}): its owners integrate it with a merge "
                     "landing; nothing was pushed or changed here"),
                     diverged=_diverged(real, branch, origin, local))
        return _done(real, branch, facts)
    from core.repo_pipeline_config import ship_settings
    settings, problems = ship_settings(real, origin)
    if problems:
        facts.update(outcome="settings_invalid", why=told(problems[0][:500]))
        return _done(real, branch, facts)
    led = ship_ledger.load(real)
    cands = _above(real, led, branch, origin, local)
    if not cands:
        facts.update(outcome="nothing", why=told(f"no landing above origin/{branch}"))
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
    tips = _tips(real, origin, local, any_path=by_command)
    prefix = _trim(prefix, tips)
    if by_command:
        before = prefix
        prefix, hand_lg, hand_why, hand = _hand_stop(real, prefix, origin)
        if hand_lg is not None:
            since = float(((hand or {}).get("delivered") or {}).get("at") or now)
            if now - since >= HAND_WAIT_S and all(lg.get("delivered") for lg in prefix):
                # waited too long for that review: a stopped delivery its owners see (they
                # withdraw a mistaken mark with `ship delivered --undo`); nothing is sent
                why = (f"{hand_why}. It has waited {HAND_WAIT_S // 3600}h: if that review was "
                       f"abandoned, withdraw the mark (`ship delivered --undo --landing "
                       f"{hand['id']}`) and SHIP delivers both")
                facts["attempted"] = hand_lg["new"]
                failure = _failure("by_hand", why, facts, [hand, hand_lg], None)
                ship_ledger.record_delivery_failure(real, branch, failure)
                facts.update(why=failure["why"], delivery=failure, stopped_at=hand_lg["id"])
                return _done(real, branch, {**facts, "outcome": "delivery_failed"}, None)
            stopped("waiting", hand_lg, hand_why or "")
        elif before and not prefix:
            facts["why"] = (f"every landing above origin/{branch} up to {before[-1]['id']} was "
                            "delivered (the newest by hand)")
    new_scans: dict = {}
    if by_command and prefix and all(lg.get("delivered") for lg in prefix):
        # a review puts no local commit on origin: delivered landings stay above it
        review = (prefix[-1].get("delivered") or {}).get("review")
        facts["why"] = (f"every landing above origin/{branch} up to {prefix[-1]['id']} was "
                        f"delivered (review {_clean(review, 200)})")
        prefix = []

    def finish(outcome: Optional[str] = None) -> dict:
        facts.update(outcome=outcome or stop.get("kind") or "nothing",
                     stopped_at=stop.get("landing"))
        if stop.get("why"):
            facts["why"] = "; ".join(x for x in (facts.get("why"), stop["why"]) if x)
        facts["why"] = told(facts.get("why"))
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
    # floor 3a: the harness identity, in a repository a hidden Brain binds
    prefix, hfailed, hwhy = _harness(real, prefix, origin, tips)
    if hfailed is not None:
        stopped("scan_failed", hfailed, hwhy or "")
    if not prefix:
        return finish()
    if hfailed is not None and line and not carries_fix(prefix):
        facts["why"] = (f"the line is red on {line[0][:12]} and its fix is above the harness "
                        "identity hold")
        return finish("red")
    # floor 3: the exposure scans on the range
    if settings.scans:
        prefix, failed, new_scans, held = _scan(real, prefix, origin, settings.scans, tips,
                                                settings.scan_path, explicit,
                                                _rule_paths(real, origin, settings))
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
    # floor 1: the push, never forced, to the URL decided above with SwarmAI's own git
    sha = prefix[-1]["new"]
    facts["attempted"] = sha
    last = (led.get("ship") or {}).get(branch) or {}
    if by_command and plan:
        # a member of a set (core/ship_sets): its floors decided, nothing sent here
        return {"plan": True, "real": real, "branch": branch, "facts": facts,
                "finish": finish, "prefix": prefix, "cands": cands, "origin": origin,
                "sha": sha, "deliv": deliv, "url": url, "stop": dict(stop)}
    if by_command and deliv.get("multi_repo"):
        from core import ship_sets
        return ship_sets.deliver({"plan": True, "real": real, "branch": branch,
                                  "facts": facts, "finish": finish, "prefix": prefix,
                                  "cands": cands, "origin": origin, "sha": sha,
                                  "deliv": deliv, "url": url, "stop": dict(stop)},
                                 caller_session=caller_session, now=now, explicit=explicit)
    if by_command:
        return _command_delivery(real, branch, facts, finish, prefix, origin, sha, deliv,
                                 explicit, url)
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
    # and the delivery setting: a repository set to deliver by command meanwhile is never
    # pushed
    if ship_policy.delivery(real)["method"] != "push":
        facts.update(attempted=None, why=_CHANGED_WHY)
        return finish("delivery_changed")
    # and where it goes: the person may have granted again for another origin meanwhile
    if ship_policy.ship_url(real) != (url, None):
        facts.update(attempted=None, why=_URL_CHANGED_WHY)
        return finish("settings_invalid")
    # Git LFS: its upload ran in the pre-push hook SHIP no longer runs, so it runs here, to
    # the same URL with the same isolation; without git-lfs nothing is sent (pointer files
    # only would land, recorded as pushed); a checkout where that cannot be told sends nothing
    lfs = ship_git.uses_lfs(real, sha)
    if lfs is None:
        facts.update(attempted=None, why=_LFS_UNKNOWN_WHY)
        return finish("settings_invalid")
    if lfs:
        if ship_git.git_lfs() is None:
            facts.update(attempted=None, why=_NO_LFS_WHY)
            return finish("settings_invalid")
        rc, _err = ship_git.lfs_upload(real, target["push"], branch, sha, origin, PUSH_TIMEOUT_S,
                                       allow_file=target["local"])
        if rc != 0:
            facts["why"] = f"the Git LFS upload to {_clean(url, 200)} " + (
                "timed out" if rc is None else f"exited {rc}") + "; nothing was sent"
            return finish("push_failed")
    rc, _err = ship_git.run(real, push_argv(sha, branch, target["push"], target["local"]),
                            PUSH_TIMEOUT_S, allow_file=target["local"])
    if rc != 0:
        facts["why"] = f"git push to {_clean(url, 200)} " + (
            "timed out" if rc is None else f"exited {rc} (origin moved, or it refused the push)")
        return finish("push_failed")
    ship_git.pushed(real, branch, sha)
    ship_ledger.record_push(real, sha, int(now), branch)
    facts["pushed"] = sha
    return finish("pushed")


# ── delivery by command (the module doc's "Delivery by command") ───────────────

#: a review reference as a deliver command prints it (its last line): one word
_REVIEW_REF = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/#@+=~-]{0,199}")
#: a one-line text that names a file instead of being one: absolute, home or relative
_PATHLIKE = re.compile(r"(?:~|\.{1,2})?[/\\]\S*|[A-Za-z]:[/\\]\S*")
def _clean(value: object, limit: int = 120) -> str:
    """*value* as text safe to record and show: printable characters only, capped."""
    return "".join(ch for ch in str(value if value is not None else "") if ch.isprintable())[:limit]


#: a review state as SHIP records it: one lower-case word; anything else is "unrecognised"
_STATE_WORD = re.compile(r"[a-z][a-z_-]{0,19}")
#: what the person changing the delivery setting during a pass leaves sent: nothing
_CHANGED_WHY = ("the person changed this repository's delivery setting during the pass: "
                "nothing was sent; the next pass delivers by the new one")
_NO_LFS_WHY = ("this repository keeps content in Git LFS (filter=lfs in its .gitattributes, or "
               "git lfs in its pre-push hook) and git-lfs is not installed for the daemon: SHIP "
               "would send pointer files only, so nothing was sent; install git-lfs")
#: what a checkout config changed while a command ran asks of the person: its git read it
_ROTATE = ("what it did is not trusted: the entry may have pointed its git at a proxy or at a "
           "program that ran as the daemon, so treat the credentials it could reach (the code "
           "host's, this machine's) as exposed and rotate them")
_NO_PERSON_CONFIG = ("the person's own git config could not be read in the checkout, so the "
                     "command's git could not be given their credential helpers and ssh: it "
                     "was not run")
_LFS_UNKNOWN_WHY = ("whether this repository keeps content in Git LFS could not be told (git "
                    "could not search the commit's .gitattributes, or the checkout's git dir "
                    "could not be read): nothing was sent, as without the LFS upload only "
                    "pointer files would land")
_URL_CHANGED_WHY = ("the URL SHIP fetches from and pushes to changed during the pass (a new "
                    "grant, or the checkout's origin): nothing was sent; the next pass "
                    "decides again")


def _state_word(state: object) -> str:
    """A readback's ``state`` as SHIP records and shows it: the word itself when it is one
    lower-case word (``_STATE_WORD``), else ``unrecognised`` (a readback's free text never
    reaches the ledger, a Needs You item or a session)."""
    return state if isinstance(state, str) and _STATE_WORD.fullmatch(state) else "unrecognised"


def _ref(value: object) -> Optional[str]:
    """*value* as a review reference SHIP may hand the person's commands, or None: one word
    of ``_REVIEW_REF``. A reference read back from the ledger is checked again here."""
    return value if isinstance(value, str) and _REVIEW_REF.fullmatch(value) else None


def _failure(step: str, why: str, facts: dict, landings: "list[dict]", review: Optional[str],
             deliver_ran: bool = False) -> dict:
    """A delivery that stopped at *step*, as ``ship[<b>].delivery`` and
    ``pending_delivery[<b>]`` record it: what the Needs You item shows
    (core/attention_authority), the origin and tip it was tried on, and a fingerprint, one
    per repository, branch, origin, tip and step, so one failure is one item."""
    raw = "|".join(str(x) for x in (facts.get("repo"), facts.get("branch"), facts.get("origin"),
                                    facts.get("attempted"), step))
    return {"step": step, "why": _clean(why, ship_ledger.MAX_WHY_CHARS),
            "review": _ref(review), "deliver_ran": bool(deliver_ran),
            "origin": facts.get("origin"), "tip": facts.get("attempted"),
            "landings": [{"id": lg["id"], "owner": lg.get("owner")} for lg in landings],
            "fingerprint": hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]}


def _command_delivery(real: Path, branch: str, facts: dict, finish, prefix: "list[dict]",
                      origin: str, sha: str, deliv: dict, explicit: bool, url: str) -> dict:
    """Floor 1 of a command-delivery repository: deliver *prefix* (up to *sha*) as a code
    review (``_deliver``) and record it, or record why not."""
    pending_lgs = [lg for lg in prefix if not lg.get("delivered")]
    led = ship_ledger.load(real)
    stopped = (led.get("pending_delivery") or {}).get(branch)
    if (not explicit and isinstance(stopped, dict) and stopped.get("origin") == origin
            and stopped.get("tip") == sha):
        # the same failure on the same origin and tip (whatever passes ran in between): the
        # commands are not run again on their own (no retry loop), and its record stays
        failure = {k: v for k, v in stopped.items() if k != "at"}
        facts.update(why=failure.get("why"), delivery=failure)
        return finish("delivery_failed")
    # the grant and the delivery setting again, right before anything is sent
    if not granted(real, branch):
        facts.update(attempted=None, why=_OFF_WHY)
        return finish("off")
    if ship_policy.delivery(real) != deliv:
        facts.update(attempted=None, why=_CHANGED_WHY)
        return finish("delivery_changed")
    if ship_policy.ship_url(real) != (url, None):
        facts.update(attempted=None, why=_URL_CHANGED_WHY)
        return finish("settings_invalid")
    r = _deliver(real, branch, origin, sha, deliv, url)
    if r["ok"]:
        ship_ledger.record_delivery(real, branch, [lg["id"] for lg in pending_lgs], {
            "review": r["review"], "origin": r["origin"], "tip": r["tip"], "local": sha,
            "commits": r["commits"], "rebased_past_build": bool(r["rebased_past_build"])})
        facts["delivery"] = {"review": r["review"], "range": f"{r['origin']}..{r['tip']}",
                             "tip": r["tip"], "commits": len(r["commits"]),
                             "landings": [lg["id"] for lg in pending_lgs],
                             "rebased_past_build": bool(r["rebased_past_build"])}
        return finish("delivered")
    failure = _failure(r["step"], r["why"], facts, pending_lgs, r.get("review"),
                       r.get("deliver_ran", False))
    ship_ledger.record_delivery_failure(real, branch, failure)
    facts.update(why=failure["why"], delivery=failure)
    return finish("delivery_failed")


def _unmerged(wt: Path) -> bool:
    """Whether the worktree *wt* holds unmerged paths: a rebase that stopped on a conflict."""
    rc, out = ship_ledger._git(wt, "diff", "--name-only", "--diff-filter=U", ok=(0, 128))
    return rc == 0 and bool(out.strip())


def _rebased(real: Path, branch: str, origin: str, sha: str, base: Path,
             wt: Path) -> "tuple[Optional[str], str, Optional[str]]":
    """(*sha* rebased onto *origin*, "", None) or (None, step, why): ``behind`` when the
    landed commits conflict with origin, ``rebase`` when the rebase could not run at all
    (a timeout, no worktree, git's own error: logged, never guessed to be a conflict). A
    tip *origin* is already an ancestor of is not rewritten. Otherwise the rebase runs in a
    throwaway detached worktree *wt* (it shares the object store, so the rebased commits
    exist for the deliver command run in the checkout), with no hooks and
    ``rebase.updateRefs`` off: no branch and no working tree of the person's is written. A
    rebase that stops is aborted."""
    if _ancestor(real, origin, sha):
        return sha, "", None
    nohooks = base / "no-hooks"
    nohooks.mkdir(exist_ok=True)
    cfg = ["-c", f"core.hooksPath={nohooks}", "-c", "rebase.updateRefs=false",
           "-c", "rebase.autoStash=false"]
    rc, err = _run(real, [*cfg, "worktree", "add", "--quiet", "--detach", str(wt), sha],
                   CLONE_TIMEOUT_S)
    if rc != 0:
        _log_git("worktree add", rc, err, real)
        return None, "rebase", "a throwaway worktree to rebase the landed work in could not be made"
    rc, err = _run(wt, [*cfg, "rebase", "--quiet", origin], REBASE_TIMEOUT_S)
    if rc != 0:
        conflict = rc is not None and _unmerged(wt)
        _run(wt, [*cfg, "rebase", "--abort"], REBASE_TIMEOUT_S)
        if conflict:
            return None, "behind", (
                f"the landed commits conflict with origin/{branch} ({origin[:12]}): still "
                "behind origin; integrate origin with a merge landing, then the next pass "
                "delivers it as it is")
        _log_git("rebase", rc, err, real)
        return None, "rebase", (f"the rebase onto origin/{branch} could not run ("
                                + ("timed out" if rc is None else f"git exited {rc}")
                                + "); the daemon log has git's message")
    rc, out = ship_ledger._git(wt, "rev-parse", "--verify", "HEAD^{commit}", ok=(0, 128))
    tip = out.strip()
    if rc != 0 or not _SHA.fullmatch(tip):
        return None, "rebase", "the rebased tip could not be read"
    return tip, "", None


def _log_git(what: str, rc: Optional[int], err: str, real: Path) -> None:
    first = (err or "").strip().splitlines()[:1]
    logger.warning("ship_engine: git %s for a delivery of %s %s: %s", what, real.name,
                   "timed out" if rc is None else f"exited {rc}",
                   _clean(first[0] if first else "", 300))


def _drop_worktree(real: Path, wt: Path) -> None:
    """Remove the throwaway worktree *wt* (only that one: never a prune of the person's)."""
    if wt.exists():
        _run(real, ["worktree", "remove", "--force", str(wt)], CLONE_TIMEOUT_S)


def _description(real: Path, rng: str) -> str:
    """The commit messages of *rng*, oldest first, each whole, a blank line between."""
    rc, out = ship_ledger._git(real, "log", "--reverse", "--format=%B%x00", rng, "--", ok=(0, 128))
    if rc != 0:
        return ""
    return "\n\n".join(m.strip() for m in out.split("\x00") if m.strip()) + "\n"


def _write_description(path: Path, text: str) -> None:
    """Write the description file (a seam: the step after it checks what is on disk)."""
    path.write_text(text, encoding="utf-8")


def _description_problem(path: Path) -> Optional[str]:
    """Why the description file cannot be delivered, or None: it must exist and hold text."""
    try:
        if not path.is_file():
            return "the description file was not written"
        if not path.read_text(encoding="utf-8").strip():
            return "the description file is empty: the landed commits have no message"
    except (OSError, UnicodeDecodeError) as e:
        return f"the description file cannot be read ({type(e).__name__})"
    return None


#: how much of the end of a command's stderr is read back (streamed to a file, never held
#: whole), and how much of that, as one line, reaches its ``why``
STDERR_TAIL_BYTES = 4096
STDERR_WHY_CHARS = 300
#: read before the tail and redacted with it, then dropped with the line the read starts
#: inside: a credential whose name the read cuts off lies there, never in what is kept
_STDERR_MARGIN = 1024
#: terminal escape sequences (colours, cursor moves, titles): dropped whole, not left as
#: their printable remainder; an unterminated title ends at its line, an unfinished
#: sequence at the end of the output goes with its parameters
_ESCAPE_SEQ = re.compile(r"\x1b(?:\[[0-?]*[ -/]*[@-~]?|\][^\x07\x1b\n]*(?:\x07|\x1b\\)?|[@-_])")
#: a private key's body line (64 base64 characters, not all hex: a sha256 stays), shown
#: when neither its header nor its footer is in the read (a key longer than the read)
_PEM_BODY_LINE = re.compile(r"(?m)^(?=[0-9a-fA-F]*[g-zG-Z+/])[A-Za-z0-9+/]{64}\r?$")
#: after a cut inside one unbroken line: the ``key=value;`` pairs at its start, whose key
#: (a cookie header, say) lay before the read
_CUT_PAIRS = re.compile(r"(?:[^\s=;]+=[^\s;]*;?[ \t]*)+")
#: a line break with more of the output after it (a final newline is none)
_INNER_BREAK = re.compile(r"[\r\n](?=\s*\S)")


def _stderr_tail(path: Path) -> str:
    """The end of the stderr a command streamed to *path*, as one line safe to record, log
    and show, or "" when it wrote none. At most ``STDERR_TAIL_BYTES`` plus
    ``_STDERR_MARGIN`` are read from the file's end; escape sequences and other control
    characters are dropped and credentials redacted over the whole read
    (core/credential_patterns ``redact_credentials``, ``command_output=True``; and a private
    key only partly in the read: its footer with no header, a header with no footer, its
    body lines); only then, when the read starts inside the file, the line it starts inside
    is dropped (in one unbroken line, a final newline aside, everything up to a space past
    the margin and the ``key=value;`` pairs right after it), so no credential whose name was
    cut off is kept. Then its last non-empty lines, joined with
    " | ", up to ``STDERR_WHY_CHARS`` characters (the end kept); a double quote becomes a
    single one, so the tail cannot close the quotes the why puts around it."""
    from core.credential_patterns import _PEM_FOOT, _PEM_HEAD, _REDACTED, redact_credentials
    want = STDERR_TAIL_BYTES + _STDERR_MARGIN
    try:
        with open(path, "rb") as fh:
            size = fh.seek(0, os.SEEK_END)
            fh.seek(max(0, size - want))
            raw = fh.read(want)
    except OSError:
        return ""
    text = _ESCAPE_SEQ.sub("", raw.decode("utf-8", "replace"))
    # a control character becomes a space, so it cannot join two words into one that no
    # credential name matches (an escape sequence is dropped whole: a name it splits stays one)
    text = "".join(ch if ch.isprintable() or ch in "\t\r\n" else " " for ch in text)
    text = redact_credentials(text, command_output=True)
    foot = _PEM_FOOT.search(text)
    if foot and not _PEM_HEAD.search(text, 0, foot.start()):
        text = _REDACTED + text[foot.end():]          # its header was before the read
    head = _PEM_HEAD.search(text)
    if head:
        text = text[:head.start()] + _REDACTED        # no footer: cut while printing
    text = _PEM_BODY_LINE.sub(_REDACTED, text)
    if size > want:
        cut = _INNER_BREAK.search(text)
        if cut:
            text = text[cut.end():]
        else:                                   # one unbroken line (a final newline aside)
            cut = re.compile(r"\s").search(text, _STDERR_MARGIN)
            text = text[cut.end():] if cut else ""
            pairs = _CUT_PAIRS.match(text)
            text = text[pairs.end():] if pairs else text
    lines = [ln for ln in (" ".join(x.split()) for x in text.splitlines()) if ln]
    kept: "list[str]" = []
    for line in reversed(lines):
        room = STDERR_WHY_CHARS - sum(len(x) + 3 for x in kept)
        if len(line) <= room:
            kept.insert(0, line)
            continue
        if not kept:
            kept.insert(0, "\u2026" + line[-(STDERR_WHY_CHARS - 1):])
        break
    return " | ".join(kept).replace('"', "'")


def _with_stderr(why: str, err_path: Path) -> str:
    """*why*, followed by the end of the command's stderr when it wrote any."""
    tail = _stderr_tail(err_path)
    return f'{why}; its stderr ended: "{tail}"' if tail else why


def _run_command(argv: "list[str]", cwd: Path, timeout: float, env: dict,
                 out_path: Path) -> "tuple[bytes, Optional[str]]":
    """Run the person's *argv* bounded (its process group is killed at *timeout*), with no
    shell, its stdout streamed to *out_path* and read back at most
    ``MAX_COMMAND_OUTPUT`` bytes, its stderr streamed to *out_path* with the suffix
    ``.err``; (stdout, None) when it exited 0, else (stdout, why). Its stdout is data: it is
    parsed, never shown or recorded as it is. Of its stderr only the end is read, and only
    when it exited non-zero or timed out: the why then ends with that tail as one line,
    sanitized (``_stderr_tail``), so a failure the daemon alone sees can be diagnosed."""
    from core import ci_reader
    err_path = out_path.with_suffix(".err")
    try:
        with open(out_path, "wb") as fh, open(err_path, "wb") as eh:
            # both streams go to files, so neither can fill the daemon's memory
            p = ci_reader._bounded(argv, timeout=timeout, env=env, cwd=str(cwd), stdout=fh,
                                   stderr=eh)
        with open(out_path, "rb") as fh:
            out = fh.read(MAX_COMMAND_OUTPUT + 1)
    except subprocess.TimeoutExpired:
        return b"", _with_stderr(f"timed out after {int(timeout)}s", err_path)
    except (OSError, subprocess.SubprocessError) as e:
        return b"", f"could not start ({type(e).__name__})"
    if len(out) > MAX_COMMAND_OUTPUT:
        return b"", f"printed more than {MAX_COMMAND_OUTPUT} bytes"
    if p.returncode != 0:
        return out, _with_stderr(f"exited {p.returncode}", err_path)
    return out, None


def _looks_like_path(text: str, desc: Path) -> bool:
    """Whether a review's description *text* names a file instead of being the text: the
    description file itself, or one line shaped like a path."""
    s = text.strip()
    if "\n" in s:
        return False
    if s in (str(desc), desc.name) or s.endswith(("/" + desc.name, "\\" + desc.name)):
        return True
    return bool(_PATHLIKE.fullmatch(s)) or (os.path.isabs(s) and os.path.exists(s))


def _answer(out: bytes) -> Optional[dict]:
    """A readback command's answer: the one JSON object it printed, else None."""
    try:
        data = json.loads(out.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _missing(got: list, commits: "list[str]") -> "list[str]":
    """The shas of *commits* a readback's *got* does not name (a full sha, or an
    abbreviation of at least 7 hex digits)."""
    have = [c.strip().lower() for c in got if isinstance(c, str) and len(c.strip()) >= 7]
    return [c for c in commits if not any(c.startswith(h) for h in have)]


def _readback_problem(out: bytes, written: str, desc: Path, commits: "list[str]") -> Optional[str]:
    """Why the readback does not show the delivered review as SHIP accepts it, or None:
    one JSON object whose ``state`` is ``published``, whose ``description`` is *written*
    (whitespace aside; a file path in its place is named as one) and whose ``commits`` hold
    every one of *commits* (a full sha or an abbreviation of at least 7 hex digits)."""
    data = _answer(out)
    if data is None:
        return "the readback did not print one JSON object"
    if data.get("state") != "published":
        return ("the review is not published: the readback says its state is "
                + (_state_word(data.get("state")) if data.get("state") is not None else "missing"))
    text = data.get("description")
    if not isinstance(text, str) or not text.strip():
        return "the review has no description"
    if " ".join(text.split()) != " ".join(written.split()):
        if _looks_like_path(text, desc):
            return "the review's description is a file path, not the text"
        return "the review's description is not the text SHIP wrote"
    got = data.get("commits")
    if not isinstance(got, list):
        return "the readback names no commits"
    missing = _missing(got, commits)
    if missing:
        return (f"the review does not contain {len(missing)} of the {len(commits)} delivered "
                f"commits (first missing: {missing[0][:12]})")
    return None


#: the deliver command's environment variable naming the review's reviewers
REVIEWERS_ENV = "SWARM_DELIVERY_REVIEWERS"


def _reviewers(real: Path) -> "list[str]":
    """The reviewers of the binding whose worktree is *real* (the first Brain, by name, that
    binds it): its ``delivery_contract.reviewers``, else its Brain's ``default_reviewers``;
    [] when there are none or no binding names *real*. A Brain whose bindings.yaml cannot
    be read is passed over. The binding is a file agents edit, so this decides only whom the
    review asks: by design (core/ship_policy, "A toolkit default"), what is sent is a code
    review that still waits on a person's approval on the code host, and an owner session
    that could edit the binding can already run the deliver command itself."""
    from config import get_swarmws
    from core.ddd_bindings import load_bindings
    projects = Path(os.path.realpath(str(get_swarmws()))) / "Projects"
    if not projects.is_dir():
        return []
    for project in sorted(projects.iterdir()):
        f = project / "bindings.yaml"
        if not f.is_file():
            continue
        try:
            doc = load_bindings(f)
        except Exception as e:  # noqa: BLE001 — one bad Brain never stops the others
            logger.debug("ship_engine: %s unreadable (%s)", f, type(e).__name__)
            continue
        for b in doc.bindings:
            if not b.worktree or Path(os.path.realpath(os.path.expanduser(b.worktree))) != real:
                continue
            if b.delivery_contract.reviewers is not None:
                return list(b.delivery_contract.reviewers)
            return list(doc.default_reviewers or [])
    return []


def _unverified_toolkit(deliv: dict, program: str) -> Optional[str]:
    """Why the toolkit's *program* (a delivery command's first word) may not run now, or
    None. Checked for a toolkit's delivery on the person's private SSH machine Hive only,
    where the toolkit is the copy the Host installed (core/toolkit_sync): the copy is
    still the one this daemon installed and the program's bytes, read right before it
    starts, hash as installed (``verified_program``). Elsewhere the toolkit is the
    person's own directory, run as they keep it."""
    if deliv.get("source") != "toolkit" or not ship_policy._synced_here():
        return None
    from core import toolkit_sync
    if toolkit_sync.intact() and toolkit_sync.verified_program(program):
        return None
    return ("the toolkit on this Hive is not the copy the Host installed: its program was "
            "not run")


def _checkout_refusal(real: Path, url: str) -> Optional[str]:
    """Why the person's delivery commands may not run in the checkout *real* now (its own
    git config, core/ship_git ``checkout_refusal``), as the step's text; None when they may."""
    why = ship_git.checkout_refusal(real, url)
    return (f"{why}, which the git the delivery commands run there would read; remove it "
            "from the checkout's config (.git/config): nothing was sent") if why else None


#: a checkout whose config files cannot be stamped before a command (core/ship_git
#: ``config_stamp``) runs no command
_NO_STAMP = ("the checkout's git dirs could not be named, so a change to its config while "
             "the command ran could not be seen: it was not run")


def _rewritten_while(real: Path, stamp: tuple) -> Optional[str]:
    """Why the checkout's config was written while a command ran (its ``config_stamp``
    differs from *stamp*, even with the same bytes back), or None."""
    if ship_git.config_stamp(real) == stamp:
        return None
    return "a config file of the checkout was written while it ran, even if its content is back"


def _deliver(real: Path, branch: str, origin: str, sha: str, deliv: dict, url: str) -> dict:
    """Deliver ``origin..sha`` by the person's commands (module doc, steps a-d), fetching
    again from *url* (the one the pass decided on) after the rebase:
    ``{"ok": True, review, origin, tip, commits, rebased_past_build}`` or ``{"ok": False, step, why, review,
    deliver_ran}``. A step that fails runs nothing after it. The commands get the
    description file, the range and the review reference the deliver command printed in
    this same pass: nothing read from the ledger. Nothing of the person's branch
    or working tree is written; the throwaway worktree, the description file and the
    commands' output are removed before it returns."""
    base = Path(tempfile.mkdtemp(prefix="swarm-ship-deliver-"))
    wt = base / "rebase"

    def fail(step: str, why: str, review: Optional[str] = None, ran: bool = False) -> dict:
        return {"ok": False, "step": step, "why": why, "review": review, "deliver_ran": ran}

    try:
        # the person's commands run git in the checkout, which reads the checkout's own
        # config: one holding anything but what clone, worktree, LFS and a hook manager
        # write (a credential helper, fsmonitor, a rewrite, pushurl, ...) or an origin other
        # than *url* delivers nothing, named (core/ship_git ``checkout_refusal``, checked
        # again right before and right after each command); their git gets command-level
        # pins for what the checkout could add while it runs (``command_env``)
        refusal = _checkout_refusal(real, url)
        if refusal:
            return fail("settings", refusal)
        target, target_why = _targets(real, url)
        if target is None:
            return fail("settings", target_why or "the URL SHIP fetches from cannot be used")
        # (a) onto the latest origin, and still not behind it afterwards
        tip, step, why = _rebased(real, branch, origin, sha, base, wt)
        if tip is None:
            return fail(step, why or "the landed work could not be rebased")
        rc, _ = ship_git.fetch(real, branch, fetch_argv(branch, target["fetch"], target["local"]),
                               FETCH_TIMEOUT_S, allow_file=target["local"])
        now_origin = ship_ledger._remote_tip(real, branch) if rc == 0 else None
        if now_origin is None:
            return fail("behind", f"origin/{branch} could not be fetched again after the rebase, "
                                  "so the rebased work is not known to be up to date with it")
        if not _ancestor(real, now_origin, tip):
            return fail("behind", f"origin/{branch} moved to {now_origin[:12]} while the landed "
                                  f"work was rebased onto {origin[:12]}; the rebased tip "
                                  f"{tip[:12]} does not contain it: still behind")
        rng = f"{now_origin}..{tip}"
        rc, out = ship_ledger._git(real, "rev-list", "--reverse", rng, "--", ok=(0, 128))
        commits = out.split() if rc == 0 else []
        if not commits:
            return fail("behind", f"after the rebase nothing is left to deliver: origin/{branch} "
                                  "already holds these changes")
        # (b) the description, from the commits' messages, as a file that holds text
        desc = base / "description.md"
        _write_description(desc, _description(real, rng))
        problem = _description_problem(desc)
        if problem:
            return fail("description", problem)
        written = desc.read_text(encoding="utf-8")
        try:
            deliver = [*shlex.split(deliv["deliver_command"]), str(desc), rng]
            readback = shlex.split(deliv["readback_command"])
        except ValueError:
            return fail("deliver", "the delivery commands are not command lines")
        # a toolkit's program on the Hive runs only as the copy the Host installed, read
        # again right before it starts (core/toolkit_sync ``verified_program``)
        unverified = _unverified_toolkit(deliv, deliver[0])
        if unverified:
            return fail("deliver", unverified)
        # (c) deliver: the person's command, with the file and the range as its last words
        env = _command_env()
        env.pop(REVIEWERS_ENV, None)
        reviewers = _reviewers(real)
        if reviewers:
            env[REVIEWERS_ENV] = ",".join(reviewers)
        refusal = _checkout_refusal(real, url)
        if refusal:
            return fail("deliver", refusal)
        cmd_env = ship_git.command_env(env, real, target["local"], branch)
        if cmd_env is None:
            return fail("deliver", _NO_PERSON_CONFIG)
        stamp = ship_git.config_stamp(real)
        if stamp is None:
            return fail("deliver", _NO_STAMP)
        out_b, why = _run_command(deliver, real, DELIVER_TIMEOUT_S, cmd_env, base / "deliver.out")
        # and after it: a config the checkout got while the command ran (what its git read),
        # or one written and put back, makes what it sent untrusted, whatever it printed
        refusal = _checkout_refusal(real, url) or _rewritten_while(real, stamp)
        if refusal:
            return fail("deliver", f"the checkout's git config changed while the deliver "
                                   f"command ran; {_ROTATE} ({_clean(refusal, 300)})", ran=True)
        if why:
            return fail("deliver", f"the deliver command {why}", ran=True)
        lines = [ln.strip() for ln in out_b.decode("utf-8", "replace").splitlines() if ln.strip()]
        ref = _ref(lines[-1] if lines else "")
        if ref is None:
            return fail("deliver", "the deliver command did not print the review's reference "
                                   "(one word) as its last line", ran=True)
        # (d) read it back: published, its description the text, every delivered commit
        unverified = _unverified_toolkit(deliv, readback[0])
        if unverified:
            return fail("readback", unverified, ref, True)
        rb_env = _command_env()
        rb_env.pop(REVIEWERS_ENV, None)
        refusal = _checkout_refusal(real, url)
        if refusal:
            return fail("readback", refusal, ref, True)
        cmd_env = ship_git.command_env(rb_env, real, target["local"], branch)
        if cmd_env is None:
            return fail("readback", _NO_PERSON_CONFIG, ref, True)
        stamp = ship_git.config_stamp(real)
        if stamp is None:
            return fail("readback", _NO_STAMP, ref, True)
        out_b, why = _run_command([*readback, ref, rng], real, READBACK_TIMEOUT_S, cmd_env,
                                  base / "readback.out")
        refusal = _checkout_refusal(real, url) or _rewritten_while(real, stamp)
        if refusal:
            return fail("readback", f"the checkout's git config changed while the readback "
                                    f"command ran; {_ROTATE} ({_clean(refusal, 300)})", ref, True)
        if why:
            return fail("readback", f"the readback command {why}", ref, True)
        problem = _readback_problem(out_b, written, desc, commits)
        if problem:
            return fail("readback", problem, ref, True)
        # the landed work was checked on its own history; origin outside it is code no
        # check here built with the work (recorded, never held: §2.4)
        past = not _ancestor(real, now_origin, sha)
        return {"ok": True, "review": ref, "origin": now_origin, "tip": tip, "commits": commits,
                "rebased_past_build": past}
    finally:
        _drop_worktree(real, wt)
        shutil.rmtree(base, ignore_errors=True)


def _release(repo: Path, landings: "list[dict]") -> None:
    """Release the engine's scan holds on *landings*: their condition no longer holds."""
    for lg in landings:
        if _held_by(lg) == "scan":
            ship_ledger.release_hold(repo, lg["id"])


def _scan(repo: Path, prefix: "list[dict]", origin: str,
          scans: "tuple[str, ...]", tips: "set[str]", scan_path: "tuple[str, ...]" = (),
          explicit: bool = False, rules: "tuple[str, ...]" = ()
          ) -> "tuple[list[dict], Optional[dict], dict, dict]":
    """(the part of *prefix* whose range passes every scan, the landing held for a
    failure or None, the new scan results, the hold's facts or {} when nothing is held:
    ``_scan_facts``, whose ``missing`` are the scan programs missing here). A program
    that cannot start is no landing's doing: the first push tip is held for it at once
    (``program missing``), no clone is made and nothing ships. Otherwise a binary search
    over the push tips for the first landing whose range fails; ranges ending at the tips
    below it passed. Each range is scanned with origin's copy of the *rules* paths
    (``_rule_paths``). Earlier results come from this process only (``_known``), never from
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
            r = _run_scans(repo, tip, origin, scans, key, scan_path, rules)
            if all(e.get("exit") is not None for e in r["exits"]):
                new[key] = r              # a scan with no exit (no tree, a timeout) is not kept
                _remember(rkey, key, r)
        return r

    last = len(at) - 1
    if result(last)["ok"]:
        _release(repo, prefix)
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
    _release(repo, passed)
    return passed, failed, new, facts


# ── floor 3a: the harness identity (module doc) ──────────────────────────────

#: the most findings a harness hold's facts and why name (its log lists every one)
MAX_HARNESS_FINDINGS = 50
#: findings per commit already read in this process: a commit never changes
_HARNESS_SEEN: "OrderedDict[tuple[str, str, tuple[str, ...]], list[dict]]" = OrderedDict()
_HARNESS_SEEN_MAX = 5000
_HARNESS_LOCK = threading.Lock()
_HUNK = re.compile(r"^(@{2,}) .*?\+(\d+)(?:,\d+)? \1")


def _hidden_brains(repo: Path) -> "tuple[list[str], list[str]]":
    """(the Brains binding *repo*, its checkout or the main checkout it is a worktree of,
    or its ``origin`` remote (``repo_changes.hidden_clones``; one remote is one repository),
    whose ``bindings.yaml`` says ``attribution: none``; the Brains whose bindings cannot be
    read and may say it, so whether they bind *repo* is unknown),
    ``repo_changes.harness_state``."""
    from core.repo_changes import harness_state, hidden_clones, origin_key
    rows, unresolved = harness_state()
    got = rows.get(str(repo)) or []
    if not got and rows:
        from core.repo_guidance import _main_checkout
        got = rows.get(_main_checkout(str(repo)) or "") or []
    if not got:
        key = origin_key(str(repo))
        got = hidden_clones().get(key, []) if key else []
    return list(got), list(unresolved)


def _diff_path(line: str) -> Optional[str]:
    """The new path of a ``+++ `` line (None for ``/dev/null``)."""
    name = _unquote(line[4:])
    if name == "/dev/null":
        return None
    return name[2:] if name.startswith("b/") else name


def _unquote(name: str) -> str:
    """A path as git prints it in a diff header: C-quoted when it holds a quote, a
    backslash or a control character (``core.quotepath`` is off, so other bytes are raw)."""
    name = name.rstrip("\n")
    if len(name) > 1 and name.startswith('"') and name.endswith('"'):
        try:
            raw = name[1:-1].encode("latin-1", "backslashreplace").decode("unicode_escape")
            return raw.encode("latin-1", "replace").decode("utf-8", "replace")
        except (UnicodeError, ValueError):
            return name[1:-1]
    return name


def _header_path(line: str) -> Optional[str]:
    """The file a ``diff --git a/<p> b/<p>`` or ``diff --cc <p>`` header names (for a
    ``--git`` header only when both sides are the same path, as for a file added, removed
    or changed in place; a rename names its target in ``rename to``)."""
    if line.startswith("diff --cc ") or line.startswith("diff --combined "):
        return _unquote(line.split(" ", 2)[2])
    rest = line[len("diff --git "):] if line.startswith("diff --git ") else ""
    if rest.startswith('"'):
        parts = rest.split('" "', 1)
        if len(parts) == 2:
            a, b = _unquote(parts[0] + '"'), _unquote('"' + parts[1])
            return b[2:] if a[2:] == b[2:] and b.startswith("b/") else None
        return None
    if len(rest) % 2 == 1:
        half = (len(rest) - 1) // 2
        a, b = rest[:half], rest[half + 1:]
        if a.startswith("a/") and b.startswith("b/") and a[2:] == b[2:]:
            return b[2:]
    return None


#: bytes of a binary file read at a time, and kept from the previous read so a literal
#: across the boundary is still found
_BLOB_CHUNK = 1 << 20
_BLOB_OVERLAP = 512


def _blob_carries(repo: Path, sha: str, path: str, names: "tuple[str, ...]") -> bool:
    """Whether the file *path* as commit *sha* has it carries the harness identity in its
    bytes (a binary file: its text read as UTF-8, undecodable bytes replaced), read in
    chunks from a bounded ``git cat-file``. Raises LedgerError when git cannot give it."""
    from core.exposure_rules import harness_identity
    with tempfile.TemporaryDirectory(prefix="swarm-ship-blob-") as tmp:
        out = Path(tmp) / "blob"
        with open(out, "wb") as fh:
            rc, err = _run(repo, ["cat-file", "blob", f"{sha}:{path}"], CLONE_TIMEOUT_S, stdout=fh)
        if rc != 0:
            raise ship_ledger.LedgerError(f"git cat-file of a binary file failed in {repo.name} "
                                          f"({'timed out' if rc is None else rc})")
        tail = ""
        with open(out, "rb") as fh:
            while True:
                chunk = fh.read(_BLOB_CHUNK)
                if not chunk:
                    return False
                text = tail + chunk.decode("utf-8", "replace")
                if any(harness_identity(part, names) for part in text.splitlines() or [text]):
                    return True
                tail = text[-_BLOB_OVERLAP:]


def _commit_findings(repo: Path, sha: str, names: "tuple[str, ...]") -> "list[dict]":
    """Where commit *sha* carries the harness identity (``exposure_rules.harness_identity``
    with *names*): its author and committer fields, each line of its message, each line it
    adds (``path:line``; a merge's own lines only, git's combined diff: a line one parent
    already had is another commit's), the path of each file it adds, renames or copies
    (``<path> (its path)``) and the bytes of each binary file it adds or changes
    (``<path> (binary content)``). ``[{commit, where, rule}]``, the matched text never
    kept. Raises LedgerError when git cannot read it."""
    from core.exposure_rules import HARNESS_RULE, harness_identity
    key = (str(repo), sha, names)
    with _HARNESS_LOCK:
        if key in _HARNESS_SEEN:
            _HARNESS_SEEN.move_to_end(key)
            return list(_HARNESS_SEEN[key])
    out: "list[dict]" = []

    def hit(where: str) -> None:
        out.append({"commit": sha, "where": where, "rule": HARNESS_RULE})

    _rc, head = ship_ledger._git(repo, "show", "-s", "--no-show-signature",
                                 "--format=%an <%ae>%x00%cn <%ce>%x00%B", sha)
    author, committer, message = (head.split("\x00", 2) + ["", ""])[:3]
    if harness_identity(author, names):
        hit("author")
    if harness_identity(committer, names):
        hit("committer")
    for n, text in enumerate(message.splitlines(), 1):
        if harness_identity(text, names):
            hit(f"message line {n}")
    _rc, diff = ship_ledger._git(repo, "diff-tree", "-p", "--root", "--cc", "--unified=0",
                                 "--no-commit-id", "--no-color", "--no-ext-diff",
                                 "--no-textconv", "-M", sha)
    path: Optional[str] = None                 # the file the hunks below change
    cur: dict = {}                             # the header of the file being read
    cols, new, in_hunk = 1, 0, False

    def end_header() -> None:
        # a file the commit adds, renames or copies carries the identity in its own path
        named = cur.get("to") or (cur.get("path") if cur.get("new") else None)
        if named and not cur.get("named") and harness_identity(named, names):
            hit(f"{_clean(named, 300)} (its path)")
        cur["named"] = True
        if cur.get("binary") and cur.get("path") and not cur.get("gone"):
            if _blob_carries(repo, sha, cur["path"], names):
                hit(f"{_clean(cur['path'], 300)} (binary content)")
            cur["binary"] = False

    for line in diff.split("\n"):
        if line.startswith("diff "):
            if cur:
                end_header()
            cur = {"path": _header_path(line)}
            path, cols, new, in_hunk = None, 1, 0, False      # the next file's header
            continue
        m = _HUNK.match(line)
        if m:
            end_header()
            cols, new, in_hunk = len(m.group(1)) - 1, int(m.group(2)), True
            continue
        if not in_hunk:
            if line.startswith("+++ "):
                path = _diff_path(line)
                cur["path"] = path or cur.get("path")
                cur["gone"] = path is None
            elif line.startswith(("new file mode", "--- /dev/null")):
                cur["new"] = True
            elif line.startswith(("rename to ", "copy to ")):
                cur["to"] = _unquote(line.split(" to ", 1)[1])
                cur["path"] = cur["to"]
            elif line.startswith("deleted file mode"):
                cur["gone"] = True
            elif line.startswith("Binary files ") and line.endswith(" differ"):
                cur["binary"] = True
                after = line[len("Binary files "):-len(" differ")].rsplit(" and ", 1)
                if len(after) == 2 and after[1] != "/dev/null":
                    cur["path"] = _diff_path("+++ " + after[1])
                elif len(after) == 2:
                    cur["gone"] = True
            continue                       # ---, index, mode and similarity lines
        mark = line[:cols]
        if len(mark) < cols or set(mark) - {"+", "-", " "}:
            continue                       # "\ No newline at end of file"
        if "-" in mark:
            continue                       # a removed line: the new file does not have it
        if path is not None and set(mark) == {"+"} and harness_identity(line[cols:], names):
            hit(f"{_clean(path, 300)}:{new}")
        new += 1
    if cur:
        end_header()
    with _HARNESS_LOCK:
        _HARNESS_SEEN[key] = list(out)
        while len(_HARNESS_SEEN) > _HARNESS_SEEN_MAX:
            _HARNESS_SEEN.popitem(last=False)
    return out


def _is_harness_hold(lg: dict) -> bool:
    hold = lg.get("hold") or {}
    facts = hold.get("facts") if isinstance(hold.get("facts"), dict) else {}
    from core.exposure_rules import HARNESS_RULE
    return lg.get("state") == "held" and hold.get("by") == "scan" and facts.get("rule") == HARNESS_RULE


def _release_harness(repo: Path, landings: "list[dict]") -> None:
    """Release the harness holds on *landings*: their range is clean, or no Brain binding
    the repository says ``attribution: none`` any more. A scan's own hold is the scan's."""
    for lg in landings:
        if _is_harness_hold(lg):
            ship_ledger.release_hold(repo, lg["id"])


def _harness_why(origin: str, tip: str, brains: "list[str]", findings: "list[dict]",
                 log: str) -> str:
    named = "; ".join(f"commit {f['commit'][:12]} {f['where']}" for f in findings[:3])
    more = f" and {len(findings) - 3} more" if len(findings) > 3 else ""
    kinds = []
    for f in findings:
        w = f["where"]
        kind = ("their binary files' content" if w.endswith(" (binary content)")
                else "the paths of files they add or rename" if w.endswith(" (its path)")
                else "their messages" if w.startswith("message line ")
                else "their author or committer fields" if w in ("author", "committer")
                else "the lines they add")
        if kind not in kinds:
            kinds.append(kind)
    places = kinds[0] if len(kinds) == 1 else ", ".join(kinds[:-1]) + " and " + kinds[-1]
    return (f"the SwarmAI harness identity is in {origin[:12]}..{tip[:12]}, and this "
            f"repository's Brain says attribution: none (Brain {', '.join(_clean(b, 60) for b in brains)}): "
            f"{named}{more} (rule harness-identity; every finding is listed in {log}). A later "
            f"landing does not clear it: the commits carry it, in {places}. Rewrite them "
            "without it before they leave (amend or rebase the local branch, then land again); "
            "this hold goes when the range is clean.")


def _harness(repo: Path, prefix: "list[dict]", origin: str, tips: "set[str]"
             ) -> "tuple[list[dict], Optional[dict], Optional[str]]":
    from core.exposure_rules import HARNESS_RULE
    """Floor 3a: for a repository a Brain binds whose ``bindings.yaml`` says
    ``attribution: none`` (``_hidden_brains``), whatever its own ``[ship] scans`` say, every commit each push tip
    of *prefix* adds above origin (and above the tip below it) is read for the harness
    identity and the Brains' own names (``_commit_findings``). The first landing whose
    commits carry it is held as a failing exposure scan holds (``by="scan"``, facts with the
    range, its log of findings as ``logs``, ``rule`` ``harness-identity`` and ``findings``
    ``[{commit, where, rule}]``), and the part below it goes on. While a Brain's bindings
    cannot be read and may say ``attribution: none`` (``repo_changes.harness_state``), whether this repository is
    one of its is unknown: the first push tip is held as a scan that could not run
    (``not_run``, ``unresolved``), and no harness hold is released. Any other repository: *prefix* unchanged,
    and a harness hold left from before is released. Returns (the part of *prefix* that may
    go on, the landing held or None, why the prefix stops there or None)."""
    brains, unresolved = _hidden_brains(repo)
    at = [i for i, lg in enumerate(prefix) if lg["new"] in tips]
    if unresolved and not at:
        return prefix, None, None          # nothing could go anyway; no hold is released
    if unresolved:
        # a Brain whose bindings cannot be read may hide SwarmAI in this repository: nothing
        # goes, and no harness hold is released, until they can be read again
        first = prefix[at[0]]
        bad = ", ".join(_clean(b, 60) for b in unresolved)
        why = (f"the harness check could not run on {origin[:12]}..{first['new'][:12]}: "
               + ("the workspace's Projects/ cannot be read" if unresolved == ["*"] else
                  f"the bindings.yaml of Brain {bad} cannot be loaded and may say attribution: none")
               + ", so whether this repository hides SwarmAI is unknown. Nothing is delivered "
               "until it can be read again (the daemon log names the error); this hold goes on "
               "the first pass that can tell.")
        facts = {"origin": origin, "tip": first["new"], "missing": [], "looked": [], "logs": [],
                 "not_run": [{"scan": "harness identity", "log": None}],
                 "rule": HARNESS_RULE, "brains": list(unresolved), "unresolved": True,
                 "count": 0, "findings": []}
        ship_ledger.hold(repo, first["id"], why, by="scan", facts=facts)
        return [], first, (f"landing {first['id']} waits: the harness check could not run "
                           f"(the bindings of Brain {bad} cannot be read)")
    if not brains:
        _release_harness(repo, prefix)
        return prefix, None, None
    names = tuple(sorted(set(brains)))
    below, passed = origin, -1
    for k in at:
        lg = prefix[k]
        _rc, listed = ship_ledger._git(repo, "rev-list", "--reverse", lg["new"], "--not",
                                       origin, below, "--")
        findings = [f for sha in listed.split() for f in _commit_findings(repo, sha, names)]
        if findings:
            logs = ship_ledger.state_dir() / "scans"
            logs.mkdir(parents=True, exist_ok=True)
            log = logs / f"{ship_ledger.repo_key(repo)}-harness-{lg['new'][:16]}.log"
            log.write_text("".join(f"{f['commit']} {f['where']}: {f['rule']}\n" for f in findings),
                           encoding="utf-8")
            facts = {"origin": origin, "tip": lg["new"], "missing": [], "looked": [],
                     "logs": [str(log)], "not_run": [], "rule": findings[0]["rule"],
                     "brains": list(names), "count": len(findings),
                     "findings": findings[:MAX_HARNESS_FINDINGS]}
            ship_ledger.hold(repo, lg["id"], _harness_why(origin, lg["new"], list(names),
                                                          findings, str(log)),
                             by="scan", facts=facts)
            ok = prefix[:passed + 1] if passed >= 0 else []
            _release_harness(repo, ok)
            return ok, lg, (f"landing {lg['id']} carries the SwarmAI harness identity, which a "
                            "Brain binding this repository hides")
        below, passed = lg["new"], k
    _release_harness(repo, prefix)
    return prefix, None, None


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


def ship_now(caller: Caller, repo_hint: "str | Path",
             queued: "Optional[tuple[str, str]]" = None) -> dict:
    """One SHIP pass at once (``ship now``; a session's routed ``git push``). Blocking:
    the route runs it on the ``ship_ledger`` pool, after ``queue_now`` counted it
    (*queued*: its key, taken off the queue here whatever happens)."""
    try:
        _person_or_agent(caller, "ship now")
        real, branch = bound_for(repo_hint)
    except BaseException:
        if queued is not None:
            with _PASSES_GUARD:
                _unqueue_locked(queued)
        raise
    who = "*" if caller_identity.speaks_for_person(caller) else _caller_key(caller)
    return ship_pass(real, branch, caller_session=who, explicit=True, queued=queued)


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
    """The owner is sure now: release its own hold. A scan hold is not released this way:
    it goes when the scan passes."""
    _person_or_agent(caller, "releasing a hold")
    real, _branch = bound_for(repo_hint)
    lg = _landing(real, landing_id)
    by = _held_by(lg)
    if by is None:
        raise ShipError(f"landing {landing_id} is not held")
    if by == "scan" and _is_harness_hold(lg):
        raise ShipError("a harness hold is released by SHIP once the range is clean: a later "
                        "landing does not clear it, as the commits carry it. Rewrite them "
                        "without the SwarmAI identity or the Brain's name (amend or rebase, "
                        "then land again)")
    if by == "scan":
        raise ShipError("a scan hold is released by SHIP when the scan passes: remove the "
                        "finding in a new landing")
    me = _caller_key(caller)
    if not caller_identity.speaks_for_person(caller):
        holder = (lg.get("hold") or {}).get("session") or _owner_key(lg)
        if holder != me:
            raise caller_identity.CallerRefused("only the session that holds it (or the "
                                                "person) releases a hold")
    led = ship_ledger.release_hold(real, landing_id)
    return next(x for x in led["landings"] if x["id"] == landing_id)


#: the landings one ``ship delivered`` may name
MAX_HAND_LANDINGS = 50


def owner_delivered(caller: Caller, repo_hint: "str | Path", landing_ids: "list[str]",
                    review: Optional[str] = None, undo: bool = False) -> dict:
    """The landings' owner session (or the person) delivered them itself, in *review*: SHIP
    marks them delivered by hand (ship_ledger ``record_hand_delivery``) and never delivers
    them again; an undelivered landing above one waits until origin holds its change
    (``_hand_stop``). Only in a repository delivered by command (a push repository has no
    review to record), only for landings on the branch, not on origin and not delivered
    yet, each the caller's own (an outside landing's is the person's). *review* is one word
    of a review reference, or None; it is shown, never handed to a command. Nothing is
    written when any landing is refused. *undo*: withdraw the hand-delivery marks instead
    (a mistaken record, an abandoned review), by the landing's owner session, the session
    that recorded it, or the person; SHIP delivers them again (ship_ledger
    ``clear_hand_delivery``). Returns ``{repo, branch, landings: [...]}``."""
    _person_or_agent(caller, "recording a hand delivery")
    ids = list(dict.fromkeys(str(x) for x in (landing_ids or ())))
    if not ids:
        raise ShipError("name the landings the review carries (--landing <id>, `ship status` "
                        "lists them)")
    if len(ids) > MAX_HAND_LANDINGS:
        raise ShipError(f"at most {MAX_HAND_LANDINGS} landings at a time")
    if undo:
        return _withdraw_hand(caller, repo_hint, ids)
    ref = None
    if review is not None and str(review).strip():
        ref = _ref(str(review).strip())
        if ref is None:
            raise ShipError("the review reference is one word (letters, digits and ._:/#@+=~-)")
    real, branch = bound_for(repo_hint)
    if ship_policy.delivery(real).get("method") != "command":
        raise ShipError("this repository's landings are pushed, not delivered as a review: "
                        "there is no hand delivery to record")
    me = _caller_key(caller)
    person = caller_identity.speaks_for_person(caller)
    rows = [_landing(real, landing_id) for landing_id in ids]
    on = {lg["id"] for lg in ship_ledger.on_branch(real, branch, rows)}
    for lg in rows:
        if not person and _owner_key(lg) != me:
            raise caller_identity.CallerRefused("only the landing's owner session (or the "
                                                "person) records its delivery; an outside "
                                                "landing's is the person's")
        if lg.get("branch") != branch or lg["id"] not in on:
            raise ShipError(f"landing {lg['id']} is not on {branch}")
        if lg.get("on_remote") or lg.get("state") == "shipped":
            raise ShipError(f"landing {lg['id']} is already on origin")
        if lg.get("delivered"):
            raise ShipError(f"landing {lg['id']} is already delivered (review "
                            f"{_ref((lg.get('delivered') or {}).get('review')) or 'unnamed'})")
    led = ship_ledger.record_hand_delivery(real, branch, ids, ref, None if person else me)
    by_id = {x["id"]: x for x in led["landings"]}
    return {"repo": str(real), "branch": branch, "landings": [by_id[i] for i in ids]}


#: at most this many origin commits name where one landing's change went (``owner_close``)
MAX_CLOSE_COMMITS = 10


def _files_of(real: Path, rng: "list[str]") -> "set[str]":
    rc, out = ship_ledger._git(real, "diff", "--name-only", "--no-renames", *rng, ok=(0,))
    return {line for line in out.splitlines() if line}


def owner_close(caller: Caller, repo_hint: "str | Path", landing_id: str,
                commits: "list[str]") -> dict:
    """Close a landing whose commits left the branch, whose change reached origin as
    *commits* in a form SHIP's own check cannot match (ship_ledger ``_reconcile_left`` compares
    patch-ids and trees; a re-land that edited the content, the usual answer to an exposure
    scan's hold, matches neither, so the landing stays ``left_branch``, "its work may be
    lost", for good). It changes only the record: such a landing is never pushed, so closing
    it decides nothing SHIP sends; what it removes is a warning, so it is checked, not
    trusted: each of *commits* (1 to ``MAX_CLOSE_COMMITS``) is on origin's branch and was
    committed no earlier than a day before the landing, and together they change every file
    the landing changed (``onto..new``). The person or any agent session may close one
    (the landing's owner session is usually long gone); an owner's hold is closed only by
    that owner or the person. Nothing is written when a check fails. Returns ``{repo,
    branch, landing}``."""
    _person_or_agent(caller, "closing a landing that left the branch")
    shas = list(dict.fromkeys(str(c).strip() for c in (commits or ()) if str(c).strip()))
    if not shas:
        raise ShipError("name the origin commit its change reached origin as (--as <sha>)")
    if len(shas) > MAX_CLOSE_COMMITS:
        raise ShipError(f"at most {MAX_CLOSE_COMMITS} commits")
    real, branch = bound_for(repo_hint)
    lg = _landing(real, str(landing_id))
    if lg.get("branch") != branch:
        raise ShipError(f"landing {lg['id']} is not of {branch}")
    if lg.get("on_remote") or lg.get("state") == "shipped":
        raise ShipError(f"landing {lg['id']} is already on origin")
    if ship_ledger.on_branch(real, branch, [lg]):
        raise ShipError(f"landing {lg['id']} is still on {branch}: SHIP sends it, there is "
                        "nothing to close")
    me = _caller_key(caller)
    person = caller_identity.speaks_for_person(caller)
    if (lg.get("state") == "held" and ((lg.get("hold") or {}).get("by") or "owner") == "owner"
            and not person and _owner_key(lg) != me):
        raise caller_identity.CallerRefused("an owner's hold is closed only by that owner "
                                            "session or the person")
    onto, new = str(lg.get("onto") or ""), str(lg.get("new") or "")
    gone = ship_ledger._missing(real, [onto, new])
    if not (ship_ledger._SHA.fullmatch(onto) and ship_ledger._SHA.fullmatch(new)) or gone:
        raise ShipError(f"landing {lg['id']}'s commits are not in this repository: what it "
                        "changed cannot be checked")
    rc, tip = ship_ledger._git(real, "rev-parse", "--verify", "--quiet",
                               f"refs/remotes/origin/{branch}^{{commit}}", ok=(0, 1, 128))
    tip = tip.strip()
    if rc != 0 or not ship_ledger._SHA.fullmatch(tip):
        raise ShipError(f"origin/{branch} cannot be read here (fetch it first)")
    full = []
    for sha in shas:
        rc, out = ship_ledger._git(real, "rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}",
                                   ok=(0, 1, 128))
        out = out.strip()
        if rc != 0 or not ship_ledger._SHA.fullmatch(out):
            raise ShipError(f"{sha[:40]!r} is no commit of this repository")
        full.append(out)
    on_origin = ship_ledger._contained(real, full, tip)
    if missing := [s[:12] for s in full if s not in on_origin]:
        raise ShipError(f"not on origin/{branch}: {', '.join(missing)}")
    floor = int(lg.get("at") or 0) - ship_ledger.LEFT_MARGIN_S
    for sha in full:
        rc, when = ship_ledger._git(real, "log", "-1", "--format=%ct", sha, ok=(0,))
        if int(when.strip() or 0) < floor:
            raise ShipError(f"{sha[:12]} was committed before the landing: it cannot be "
                            "where its change went")
    wanted = _files_of(real, [onto, new])
    have: "set[str]" = set()
    for sha in full:
        # what it changed against its first parent (a root commit: everything it holds)
        rc, out = ship_ledger._git(real, "diff-tree", "-r", "--root", "--no-commit-id", "--name-only",
                                   "--no-renames", "-m", "--first-parent", sha, ok=(0,))
        have |= {line for line in out.splitlines() if line}
    if missing := sorted(wanted - have):
        raise ShipError(f"{', '.join(s[:12] for s in full)} do not change "
                        f"{', '.join(missing[:5])}{' ...' if len(missing) > 5 else ''}, which "
                        f"landing {lg['id']} changed")
    led = ship_ledger.record_close(real, branch, lg["id"], full, None if person else me)
    by_id = {x["id"]: x for x in led["landings"]}
    return {"repo": str(real), "branch": branch, "landing": by_id[lg["id"]]}


def _withdraw_hand(caller: Caller, repo_hint: "str | Path", ids: "list[str]") -> dict:
    real, branch = bound_for(repo_hint)
    me = _caller_key(caller)
    person = caller_identity.speaks_for_person(caller)
    rows = [_landing(real, landing_id) for landing_id in ids]
    for lg in rows:
        mark = lg.get("delivered") or {}
        if not person and me not in (_owner_key(lg), mark.get("session")):
            raise caller_identity.CallerRefused("only the landing's owner session, the session "
                                                "that recorded it, or the person withdraws a "
                                                "hand delivery")
        if mark.get("by") != "hand":
            raise ShipError(f"landing {lg['id']} is not recorded delivered by hand")
    led = ship_ledger.clear_hand_delivery(real, branch, ids)
    by_id = {x["id"]: x for x in led["landings"]}
    return {"repo": str(real), "branch": branch, "landings": [by_id[i] for i in ids]}


def set_grant(caller: Caller, repo_hint: "str | Path", ship: str,
              url: Optional[str] = None) -> dict:
    """The person's grant for the bound repository *repo_hint* (``auto`` | ``off``); *url*
    the URL their view showed (``ship_policy.grant_url``), required for ``auto``: one
    without it, or for an origin that is another now, is refused (``ship_policy.set_grant``
    *expect*, ``PolicyError``)."""
    caller_identity.require_person(caller, "granting automatic pushes")
    real, branch = bound_for(repo_hint)
    # an auto grant naming no URL, or another than origin's, is refused there
    entry = ship_policy.set_grant(caller, real, ship, branch, expect=url)
    # the URL the grant recorded (None: origin is not one SHIP uses), so the person sees
    # where SHIP fetches from and pushes to
    return {"repo": str(real), "branch": branch, "ship": entry["ship"], "url": entry.get("url")}


def set_ci_command(caller: Caller, repo_hint: "str | Path", command: Optional[str]) -> dict:
    """The person sets (or, with None, clears) the bound repository's CI reader command
    (``ship_policy.set_ci_command``): core/ship_ci reads each pushed sha with it."""
    caller_identity.require_person(caller, "setting a repository's CI reader command")
    real, branch = bound_for(repo_hint)
    entry = ship_policy.set_ci_command(caller, real, command)
    return {"repo": str(real), "branch": branch, "ci_command": entry.get("ci_command")}


def set_delivery(caller: Caller, repo_hint: "str | Path", method: str,
                 deliver_command: Optional[str] = None,
                 readback_command: Optional[str] = None) -> dict:
    """The person sets how the bound repository *repo_hint*'s landings are delivered
    (``ship_policy.set_delivery``): ``push``, or ``command`` with the deliver and readback
    commands (module doc, "Delivery by command"), or ``default`` to clear the person's
    setting (the internal toolkit's delivery applies again where a profile declares one)."""
    caller_identity.require_person(caller, "setting how a repository's landings are delivered")
    real, branch = bound_for(repo_hint)
    ship_policy.set_delivery(caller, real, method, deliver_command, readback_command)
    return {"repo": str(real), "branch": branch, "delivery": ship_policy.delivery(real)}


def status(repo_hint: "str | Path") -> dict:
    """The grant (``ship``) and where it comes from (``grant_source``:
    ``ship_policy.grant_source``), the person's CI reader command, how landings are delivered
    (``delivery``: ``ship_policy.delivery``; ``source: toolkit`` when a toolkit profile gives it), whether the scan programs can start here
    (``scanners``, cached), the person's own ``core.hooksPath``, which SHIP's push never
    runs (``persons_hooks_not_run``: its path, None without one, ``unknown`` while their git
    config could not be read; core/ship_git ``persons_hooks``), the last pass's facts, the passes in this daemon (``pass``:
    ``queued``, ``running_since``, ``last_ended``, ``last_error``, ``last_explicit``; see
    ``_PASSES``) and the landings above origin not shipped yet (``unshipped``:
    ``ship_ledger.unshipped``, each with ``left_branch``) (read only)."""
    real, branch = bound_for(repo_hint)
    led = ship_ledger.load(real)
    # what is still unshipped above origin, by the one predicate every reader uses: the
    # branch's own work, and a landing whose commits left the branch (history rewritten by
    # a reset or rebase) with its change not on origin, shown as ``left_branch`` (its work
    # may be lost), never as waiting: floor 4 never ships it
    mine = [lg for lg in ship_ledger.unshipped(real, branch, led.get("landings") or ())
            if not lg.get("on_remote")]
    rows = [{"id": lg["id"], "owner": lg.get("owner"), "state": lg.get("state"),
             "hold": lg.get("hold"), "at": lg.get("at"), "new": lg.get("new"),
             "commits": len(lg.get("shas") or ()), "fix_for": lg.get("fix_for") or [],
             "counts": lg.get("counts") or {}, "delivered": lg.get("delivered"),
             "left_branch": lg["left_branch"]}
            for lg in mine]
    ship = "auto" if granted(real, branch) else "off"   # what a pass would act on
    return {"repo": str(real), "branch": branch, "ship": ship,
            "grant_source": ship_policy.grant_source(real),
            "ci_command": ship_policy.ci_command(real), "delivery": ship_policy.delivery(real),
            # whether the person's own delivery setting hides a toolkit delivery that
            # clearing it (``method: default``) brings back: RepoShip's one write of it
            "delivery_source": ship_policy.delivery_source(real),
            "delivery_toolkit": _toolkit_command(real),
            "scanners": scanners(real, branch),
            # the person's global git hooks, which SHIP's own git never runs (core/ship_git)
            "persons_hooks_not_run": ship_git.persons_hooks(),
            # where SHIP fetches from and pushes to, as the person's grant recorded it
            "url": ship_policy.grant_url(real),
            "last_pass": (led.get("ship") or {}).get(branch), "pass": pass_state(real, branch),
            "unshipped": rows}


def _toolkit_command(repo: Path) -> bool:
    """Whether a toolkit code host profile delivers *repo* by command (``ship_policy
    .toolkit_delivery``)."""
    td = ship_policy.toolkit_delivery(repo)
    return bool(td and td.get("method") == "command")


def pass_state(repo: "str | Path", branch: str) -> dict:
    """A copy of the ``_PASSES`` entry of *repo*'s *branch* (all None before any pass)."""
    with _PASSES_GUARD:
        return dict(_PASSES.get((os.path.realpath(str(repo)), branch)) or _NO_PASS)
