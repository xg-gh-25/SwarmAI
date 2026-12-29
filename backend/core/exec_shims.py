"""Exec-time ``git`` and ``rm`` shims for every agent Bash command (design
docs/design/2026-12-16-approval-model-redesign.md §3.2, the L2 layer).

The approval gate used to read a Bash command's TEXT before it ran and guess what it would
destroy; when it could not tell, it asked the person, who saw the same text. These shims
look at the call when it RUNS, with its arguments expanded and git's own view of the
repository, and decide without asking anyone: allow, save first and allow, or refuse and
say what to do instead.

- ``bin/git``: a POSIX ``sh`` script. A call that cannot discard uncommitted work
  (everything but ``reset --hard``, ``checkout -- <path>`` / ``checkout <path>``,
  ``restore``, ``clean -f``, ``switch -f``, ``stash drop`` / ``clear``,
  ``worktree remove --force``) execs the real git at once, with no backend call. A
  possible discard (or a non-builtin subcommand that is a git alias, or any non-builtin
  subcommand given ``-c`` / ``--git-dir`` / ``--work-tree``) runs ``core.exec_guard``
  first, which judges an alias as what it expands to and refuses a shell alias (``!…``),
  refuses when another live session has uncommitted files in the real repository or the
  save cannot cover what is discarded, and otherwise saves the repository under
  ``refs/swarm-preserved/`` before the real git runs.
- ``bin/rm``: a POSIX ``sh`` script. It refuses when an operand's real path is a
  protected root (``protected-roots``, written here at each spawn: ``/`` and its direct
  children, home and its direct children, every real mount point, the workspace root and
  its ancestors, SwarmAI's data, saved-copy and shim directories), a file of these shims,
  or a git top-level directory with uncommitted changes, unpushed commits, saved or
  stashed work, or a directory holding one (a repository under a temporary directory is
  scratch and not checked); a whole Brain or store root (``store`` lines, and any
  directory right in ``Projects/``) is the person's decision (§3.1 item 6) and passes only
  after the person approved deleting that path in that session (``approve_deletes``,
  written by dangerous_command_gate when they approve the card). A missing list refuses
  every directory delete. Anything else execs the real ``rm``.
- Inside git (a hook, or a command git runs) ``GIT_EXEC_PATH`` or ``GIT_INDEX_FILE`` is
  set; both shims then exec the real program at once, so ``git checkout -- .`` in a
  pre-commit hook makes no save and costs nothing.

The shims find the real program by walking ``PATH`` past their own directory with shell
built-ins only (about 20 ms per call, measured on CLI 2.1.302). They are a helper against
honest mistakes, not a security boundary: ``/usr/bin/git``, ``env -i`` or a subprocess
with its own ``PATH`` bypass them. For those, dangerous_command_gate keeps its text rules
as a fallback (``security_hooks._shim_bypassed``), whose verdict is also allow or refuse, never a prompt.

Injection has one entry: ``agent_env(env)``, called at every spawn of a CLI that runs an
agent's Bash (prompt_builder.build_options, session_unit's per-spawn options, the job
executor's ``_build_cli_env``). It points ``CLAUDE_ENV_FILE`` at ``env.sh``, which the CLI
runs before each Bash command and which puts ``bin/`` first on ``PATH``. A spawn that
already names a ``CLAUDE_ENV_FILE`` (a Hive work order's session,
``hive_workspace.task_session_env``) gets one combined file that sources that file first,
then puts ``bin/`` first. Both also mark the command as the first to go when the machine
runs out of memory (core/command_memory ``ENV_LINE``). The CLI reads the file once per session,
so its text never changes. A warm-up spawn, ``--version`` and ``doctor`` run no agent Bash and get nothing.

Windows: Claude Code's Bash runs in Git Bash, so the same ``sh`` scripts serve; every path
the scripts and the list hold is written in its MSYS form (``/c/Users/...``, ``sh_path``).

Public: ``agent_env``, ``install``, ``covers_session``, ``CONTEXT_KEY``,
``protected_roots``, ``approve_deletes``, ``bin_dir``, ``shim_root``, ``sh_path``,
``ENV_FILE_VAR``.
"""
from __future__ import annotations

import hashlib
import logging
import os
import re
import sys
import threading
import time
from pathlib import Path
from typing import Iterable

from core.command_memory import ENV_LINE

logger = logging.getLogger(__name__)

#: the variable the Claude Code CLI reads a script from, run before each Bash command
ENV_FILE_VAR = "CLAUDE_ENV_FILE"
#: the hook session context key that says this session's Bash runs through the shims
CONTEXT_KEY = "_exec_shims"
PROTECTED_FILE = "protected-roots"
APPROVED_FILE = "approved-deletes"
#: how long a person's approval to delete one Brain or store root holds for the rm shim
APPROVAL_TTL_S = 120

_lock = threading.Lock()


def shim_root() -> Path:
    """``<app data>/exec-shims``."""
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "exec-shims"


def bin_dir() -> Path:
    return shim_root() / "bin"


def sh_path(path: "str | os.PathLike[str]") -> str:
    """*path* as the shell the CLI runs Bash in spells it: as is on macOS / Linux, the MSYS
    form on Windows (``C:\\Users\\a`` → ``/c/Users/a``), which Git Bash's ``PATH`` and
    ``pwd -P`` use."""
    p = os.fspath(path)
    if sys.platform != "win32":
        return p
    p = p.replace("\\", "/")
    m = re.match(r"^([A-Za-z]):(/.*)?$", p)
    if m:
        return "/" + m.group(1).lower() + (m.group(2) or "/")
    return p


def _q(text: str) -> str:
    """Single-quoted for sh."""
    return "'" + text.replace("'", "'\\''") + "'"


# ── the scripts ──────────────────────────────────────────────────────────────────

_FIND_REAL = r'''
set -f
# The real command: the first on PATH that is no SwarmAI shim. Skipped: this shim's directory,
# every shim directory a shim before it in this call chain went through (SWARM_SHIM_SEEN: two
# SwarmAI installs on one PATH would otherwise exec each other), and a link to any of their
# shims from another directory (a test or script that links `which git` into a PATH of its
# own): taking one of those runs a shim again, forever.
_swarm_find() {
  _found=
  _seen=$SWARM_SHIM_DIR${SWARM_SHIM_SEEN:+:$SWARM_SHIM_SEEN}
  _ifs=$IFS
  IFS=:
  for _d in $PATH; do
    [ -n "$_d" ] || continue
    _skip=0
    for _s in $_seen; do
      case $_d in "$_s"|"$_s/") _skip=1; break ;; esac
      if [ "$_d/$1" -ef "$_s/$1" ]; then _skip=1; break; fi
    done
    [ "$_skip" = 1 ] && continue
    if [ -f "$_d/$1" ] && [ -x "$_d/$1" ]; then _found=$_d/$1; break; fi
  done
  IFS=$_ifs
  case ":${SWARM_SHIM_SEEN:-}:" in
    *":$SWARM_SHIM_DIR:"*) ;;
    *) SWARM_SHIM_SEEN=$_seen; export SWARM_SHIM_SEEN ;;
  esac
}
'''

_GIT_SHIM = r'''#!/bin/sh
# SwarmAI git shim (core/exec_shims.py; rewritten at every session start: do not edit).
# A call that cannot discard uncommitted work runs the real git at once; a possible
# discard is checked and saved first by core.exec_guard.
SWARM_SHIM_DIR=@DIR@
SWARM_BIN=@BIN@
@FIND@
_swarm_find git
if [ -z "$_found" ]; then echo "git: command not found" >&2; exit 127; fi
if [ -n "${GIT_EXEC_PATH:-}${GIT_INDEX_FILE:-}" ]; then exec "$_found" "$@"; fi

# 0 when the call may discard uncommitted work (over-matching only costs one check)
_swarm_maybe_discard() {
  _st=global _prev= _dir=. _sub= _sub2= _dd=0 _npos=0 _pos1= _force=0 _create=0 _cfg=0
  _dry=0 _hard=0 _staged=0 _wtree=0 _paths=0 _skipval=0
  for _a in "$@"; do
    if [ "$_st" = global ]; then
      if [ -n "$_prev" ]; then
        if [ "$_prev" = -C ]; then
          case $_a in /*) _dir=$_a ;; *) _dir=$_dir/$_a ;; esac
        fi
        _prev=
        continue
      fi
      case $_a in
        -c|--config-env|--git-dir|--work-tree) _prev=$_a; _cfg=1 ;;
        --config-env=*|--git-dir=*|--work-tree=*) _cfg=1 ;;
        -C|--namespace|--super-prefix) _prev=$_a ;;
        -C*) _d=${_a#-C}; case $_d in /*) _dir=$_d ;; *) _dir=$_dir/$_d ;; esac ;;
        -*) ;;
        *) _sub=$_a; _st=sub ;;
      esac
      continue
    fi
    if [ $_skipval = 1 ]; then _skipval=0; continue; fi
    if [ $_dd = 1 ]; then _paths=1; continue; fi
    case $_a in
      --) _dd=1 ;;
      --hard|--merge) _hard=1 ;;
      --force|--force=*|--discard-changes|--patch|--pathspec-from-file*) _force=1 ;;
      --dry-run) _dry=1 ;;
      --staged) _staged=1 ;;
      --worktree) _wtree=1 ;;
      --detach) _create=1 ;;
      --orphan) _create=1; _skipval=1 ;;
      --*) ;;
      -b|-B) _create=1; _skipval=1 ;;
      -*)
        case $_a in *f*) _force=1 ;; esac
        case $_a in *n*) _dry=1 ;; esac
        case $_a in *S*) _staged=1 ;; esac
        case $_a in *W*) _wtree=1 ;; esac
        if [ "$_sub" = checkout ]; then case $_a in *p*) _force=1 ;; esac; fi ;;
      *)
        _npos=$((_npos + 1))
        if [ $_npos = 1 ]; then _pos1=$_a; _sub2=$_a; fi ;;
    esac
  done
  case $_sub in
    reset) [ $_hard = 1 ] ;;
    restore) [ $_staged = 0 ] || [ $_wtree = 1 ] ;;
    switch) [ $_force = 1 ] ;;
    clean) [ $_force = 1 ] && [ $_dry = 0 ] ;;
    stash) [ "$_sub2" = drop ] || [ "$_sub2" = clear ] ;;
    worktree) [ "$_sub2" = remove ] && [ $_force = 1 ] ;;
    checkout)
      if [ $_force = 1 ] || [ $_paths = 1 ] || [ $_npos -ge 2 ] || [ "$_pos1" = . ]; then return 0; fi
      if [ $_create = 1 ] || [ $_npos = 0 ]; then return 1; fi
      case $_pos1 in /*) [ -e "$_pos1" ] ;; *) [ -e "$_dir/$_pos1" ] ;; esac ;;
    add|am|apply|archive|bisect|blame|branch|bundle|cat-file|check-ignore|cherry|\
    cherry-pick|clone|commit|config|count-objects|credential|describe|diff|diff-files|\
    diff-index|diff-tree|difftool|fetch|for-each-ref|format-patch|fsck|gc|grep|\
    hash-object|help|init|log|ls-files|ls-remote|ls-tree|maintenance|merge|merge-base|\
    mergetool|mv|name-rev|notes|pull|push|range-diff|rebase|reflog|remote|replace|\
    rev-list|rev-parse|revert|rm|shortlog|show|show-ref|sparse-checkout|status|\
    submodule|symbolic-ref|tag|update-index|update-ref|var|verify-commit|version|\
    write-tree|lfs|'') return 1 ;;
    *)
      # not a git command: an alias may hide a discard (`undo = reset --hard`): the
      # helper judges it as what it expands to; a shell alias (`!…`) runs its git calls
      # with git's own directory first on PATH, past this shim: the helper refuses it.
      # Configuration given on the command line (`-c alias.u=…`, `--git-dir`) is read by
      # the helper with the same options.
      [ $_cfg = 1 ] && return 0
      _al=$("$_git" -C "$_dir" config --get "alias.$_sub" 2>/dev/null) || return 1
      [ -n "$_al" ] ;;
  esac
}

_git=$_found
if _swarm_maybe_discard "$@"; then
  SWARM_SHIM_DIR=$SWARM_SHIM_DIR "$SWARM_BIN" py -m core.exec_guard git -- "$@"
  _rc=$?
  if [ $_rc != 0 ]; then
    if [ $_rc != 3 ]; then
      echo "git: SwarmAI could not check this discard first (exit $_rc), so it did not run. Commit or stash the work first, or run it again." >&2
    fi
    exit 1
  fi
fi
exec "$_git" "$@"
'''

_RM_SHIM = r'''#!/bin/sh
# SwarmAI rm shim (core/exec_shims.py; rewritten at every session start: do not edit).
# Refuses deleting a protected root or unsaved git work; everything else runs the real rm.
SWARM_SHIM_DIR=@DIR@
SWARM_SHIM_ROOT=@ROOT@
SWARM_BIN=@BIN@
SWARM_PROTECTED=@PROTECTED@
SWARM_APPROVED=@APPROVED@
@FIND@
_swarm_find rm
_rm=$_found
if [ -z "$_rm" ]; then echo "rm: command not found" >&2; exit 127; fi
if [ -n "${GIT_EXEC_PATH:-}${GIT_INDEX_FILE:-}" ]; then exec "$_rm" "$@"; fi
_nolist=0
[ -r "$SWARM_PROTECTED" ] || _nolist=1
# run from inside SwarmAI's own shim directory: nothing here is deleted
case "$(pwd -P 2>/dev/null)/" in "$SWARM_SHIM_ROOT"/*) _inshim=1 ;; *) _inshim=0 ;; esac

# 0 when the person approved deleting $1 in this session (its card), and it has not expired
_swarm_approved() {
  [ -r "$SWARM_APPROVED" ] || return 1
  _now=$(date +%s)
  while IFS=' ' read -r _exp _sid _p; do
    if [ "$_p" = "$1" ] && [ "$_sid" = "${SWARM_APP_SESSION_ID:--}" ] \
        && [ "$_exp" -ge "$_now" ] 2>/dev/null; then return 0; fi
  done < "$SWARM_APPROVED"
  return 1
}

# 0 when the git top-level $1 may be deleted: clean, nothing unpushed, nothing saved or
# stashed (a linked worktree: only its uncommitted work, its branches live elsewhere)
_swarm_repo_ok() {
  _swarm_find git
  [ -n "$_found" ] || return 0
  _out=$("$_found" -C "$1" status --porcelain --ignore-submodules=none 2>/dev/null) || {
    _why="git could not read its state"; return 1; }
  if [ -n "$_out" ]; then _why="it has uncommitted changes"; return 1; fi
  if [ -d "$1/.git" ]; then
    _out=$("$_found" -C "$1" rev-list -n 1 --branches --not --remotes 2>/dev/null) || {
      _why="git could not read its branches"; return 1; }
    if [ -n "$_out" ]; then _why="it has commits that are on no remote"; return 1; fi
    _out=$("$_found" -C "$1" for-each-ref --count=1 refs/swarm-preserved/ refs/stash 2>/dev/null)
    if [ -n "$_out" ]; then _why="it holds saved or stashed work (refs/swarm-preserved, refs/stash)"; return 1; fi
  fi
  return 0
}

_swarm_refuse() {
  echo "rm: SwarmAI refused to delete $1: $2." >&2
  echo "rm: $3" >&2
  "$SWARM_BIN" py -m core.exec_guard rm-refused "$1" "$2" >/dev/null 2>&1
  exit 1
}

_swarm_store() {
  _swarm_approved "$1" && return 0
  _swarm_refuse "$1" "it is a whole Brain or store root, which only the person may delete" \
    "Run rm with the path written out (rm -rf '$1') so SwarmAI asks the person, or say in your reply what should be deleted."
}

# refuse when a git repository anywhere below $1 holds unsaved work (dependency trees
# such as node_modules and virtualenvs are not searched: no repository lives there)
_swarm_nested() {
  case ${1##*/} in node_modules|.venv|venv|__pycache__|.tox) return 0 ;; esac
  _swarm_find find
  [ -n "$_found" ] || return 0
  _hits=$("$_found" "$1" -mindepth 2 \( -name node_modules -o -name .venv -o -name venv \
    -o -name __pycache__ -o -name .tox \) -prune -o -name .git -prune -print 2>/dev/null)
  [ -n "$_hits" ] || return 0
  while IFS= read -r _h; do
    [ -n "$_h" ] || continue
    _top=${_h%/.git}
    _swarm_repo_ok "$_top" || _swarm_refuse "$1" "it holds the git repository $_top, and $_why" \
      "Commit and push that work first, or delete only what you mean inside it."
  done <<SWARM_EOF
$_hits
SWARM_EOF
  return 0
}

_swarm_check() {
  _op=$1
  if [ $_inshim = 1 ]; then
    _swarm_refuse "$_op" "it is part of SwarmAI's exec-time checks" "Leave SwarmAI's own files alone."
  fi
  case $_op in
    *exec-shims*)
      # SwarmAI's own shim files: deleting one would switch these checks off
      _d=${_op%/*}; [ "$_d" = "$_op" ] && _d=.
      _rd=$(cd -P -- "$_d" 2>/dev/null && pwd -P)
      case "$_rd/" in "$SWARM_SHIM_ROOT"/*)
        _swarm_refuse "$_op" "it is part of SwarmAI's exec-time checks" \
          "Leave SwarmAI's own files alone." ;;
      esac ;;
  esac
  case $_op in */) _slash=1 ;; *) _slash=0 ;; esac
  # a symlink named without a trailing slash: rm removes the link, not what it points to
  if [ -L "$_op" ] && [ $_slash = 0 ]; then return 0; fi
  [ -d "$_op" ] || return 0
  _real=$(cd -P -- "$_op" 2>/dev/null && pwd -P) || return 0
  if [ $_nolist = 1 ]; then
    _swarm_refuse "$_real" "SwarmAI's list of protected directories ($SWARM_PROTECTED) is missing" \
      "It is written again when a session starts; delete files by their own path until then."
  fi
  _parent=${_real%/*}; [ -n "$_parent" ] || _parent=/
  _name=${_real##*/}
  _intemp=0
  while IFS=' ' read -r _kind _path; do
    case $_kind in
      temp)
        case $_real in "$_path"/*) _intemp=1 ;; esac
        continue ;;
      store-parent)
        if [ "$_parent" = "$_path" ]; then
          case $_name in .*) ;; *) _swarm_store "$_real"; return 0 ;; esac
        fi
        continue ;;
    esac
    [ "$_path" = "$_real" ] || continue
    case $_kind in
      store) _swarm_store "$_real"; return 0 ;;
      *) _swarm_refuse "$_real" "it is a protected directory ($_kind)" \
           "Delete what you mean inside it by its own path." ;;
    esac
  done < "$SWARM_PROTECTED"
  # scratch under a temporary directory: deleting it loses nothing that matters
  [ $_intemp = 1 ] && return 0
  if [ -e "$_real/.git" ]; then
    _swarm_repo_ok "$_real" || _swarm_refuse "$_real" "it is a git repository and $_why" \
      "Commit and push the work first, or delete only what you mean inside it."
  fi
  _swarm_nested "$_real"
  return 0
}

_end=0
for _a in "$@"; do
  if [ $_end = 0 ]; then
    case $_a in
      --) _end=1; continue ;;
      -?*) continue ;;
    esac
  fi
  _swarm_check "$_a"
done
exec "$_rm" "$@"
'''


def _render(template: str, values: dict[str, str]) -> str:
    out = template.replace("@FIND@", _FIND_REAL.strip("\n"))
    for key, value in values.items():
        out = out.replace(f"@{key}@", _q(value))
    return out


def _prepend_line(d: str) -> str:
    """The env-file line that puts *d* first on PATH (and only once)."""
    return (f"case \"$PATH\" in {_q(d + ':')}*) ;; *) PATH={_q(d + ':')}\"$PATH\"; "
            "export PATH ;; esac\n")


def _write_if_changed(path: Path, text: str, mode: int = 0o644) -> None:
    try:
        if path.read_text(encoding="utf-8") == text:
            if (path.stat().st_mode & 0o777) != mode:
                os.chmod(path, mode)
            return
    except (OSError, UnicodeDecodeError):
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f".{path.name}.{os.getpid()}.{time.monotonic_ns()}.tmp")
    try:
        tmp.write_text(text, encoding="utf-8", newline="\n")
        os.chmod(tmp, mode)
        os.replace(tmp, path)
    finally:
        try:
            tmp.unlink()
        except OSError:
            pass


# ── the protected list ───────────────────────────────────────────────────────────

def _real(p: "str | os.PathLike[str]") -> str:
    return os.path.realpath(os.fspath(p))


def _subdirs(d: str) -> list[str]:
    try:
        with os.scandir(d) as it:
            return [e.path for e in it if e.is_dir(follow_symlinks=True)]
    except OSError:
        return []


def _ancestors(p: str) -> list[str]:
    out = []
    cur = os.path.dirname(p)
    while cur and cur not in out:
        out.append(cur)
        nxt = os.path.dirname(cur)
        if nxt == cur:
            break
        cur = nxt
    return out


def _mount_points() -> list[str]:
    """Every real mount point a person keeps data on: macOS ``/Volumes/*``, Linux the mounts
    under ``/mnt`` and ``/media`` (and ``/media/<user>/*``), Windows every drive root."""
    if sys.platform == "win32":
        import string
        return [f"{c}:\\" for c in string.ascii_uppercase if os.path.ismount(f"{c}:\\")]
    cands: list[str] = []
    if sys.platform == "darwin":
        cands += _subdirs("/Volumes")
    else:
        for base in ("/mnt", "/media"):
            cands.append(base)
            for d in _subdirs(base):
                cands.append(d)
                cands += _subdirs(d)
    return [c for c in cands if os.path.ismount(c)]


def _temp_roots() -> list[str]:
    """The temporary directories (this process's and the OS's usual ones): a git
    repository under one is scratch, deleted without the repository checks."""
    import tempfile
    cands = [tempfile.gettempdir(), "/tmp", "/private/tmp", "/var/folders",
             "/private/var/folders"]
    return [c for c in cands if os.path.isdir(c)]


def protected_roots(workspace: "str | os.PathLike[str] | None" = None,
                    home: "str | os.PathLike[str] | None" = None) -> list[tuple[str, str]]:
    """``(kind, real path)`` for every directory the rm shim refuses to delete, computed
    for this platform: ``root`` (``/`` or a drive root), ``system`` (``/``'s direct
    children), ``home``, ``home-child``, ``mount``, ``workspace``, ``ancestor`` (of the
    workspace), ``app`` (SwarmAI's data directory, its saved copies and these shims), and
    ``store`` (``Projects`` and each Brain in it, ``Knowledge``, ``Knowledge/Library``,
    ``.context``: §3.1 item 6, the person's). One line per path, the first kind that names
    it. Two more kinds are not refused themselves: ``store-parent`` (``Projects``: any
    directory right in it is a Brain, also one made after this list was written) and
    ``temp`` (a git repository under it is scratch: no repository checks)."""
    from config import get_swarmws
    ws = _real(workspace if workspace is not None else get_swarmws())
    h = _real(home if home is not None else Path.home())
    rows: list[tuple[str, str]] = []
    seen: set[str] = set()

    def add(kind: str, p: str) -> None:
        r = _real(p)
        if r and r not in seen:
            seen.add(r)
            rows.append((kind, r))

    for p in ([os.path.join(ws, "Projects")] + sorted(
            d for d in _subdirs(os.path.join(ws, "Projects"))
            if not os.path.basename(d).startswith("."))
              + [os.path.join(ws, "Knowledge", "Library"), os.path.join(ws, "Knowledge"),
                 os.path.join(ws, ".context")]):
        add("store", p)
    add("workspace", ws)
    from config import get_app_data_dir
    app = _real(get_app_data_dir())
    from core.preserve import store_dir
    for p in (app, _real(store_dir()), _real(shim_root()), _real(bin_dir())):
        add("app", p)
    if sys.platform != "win32":
        add("root", "/")
    add("home", h)
    for a in _ancestors(ws):
        add("ancestor", a)
    if sys.platform != "win32":
        for d in sorted(_subdirs("/")):
            add("system", d)
    for d in sorted(_subdirs(h)):
        add("home-child", d)
    for m in _mount_points():
        add("root" if sys.platform == "win32" else "mount", m)
    rows.append(("store-parent", _real(os.path.join(ws, "Projects"))))
    rows += [("temp", _real(t)) for t in _temp_roots()]
    return rows


def _protected_text(rows: Iterable[tuple[str, str]]) -> str:
    return "".join(f"{kind} {sh_path(p)}\n" for kind, p in rows
                   if "\n" not in p and "\r" not in p)


# ── install and inject ───────────────────────────────────────────────────────────

def _bin_value() -> str:
    from utils.backend_bin import backend_bin
    return sh_path(backend_bin())


def install() -> Path:
    """Write (only what changed) ``bin/git``, ``bin/rm``, ``protected-roots`` and
    ``env.sh``; return ``env.sh``. Raises OSError when the directory cannot be written."""
    root = shim_root()
    b = bin_dir()
    values = {"DIR": sh_path(b), "ROOT": sh_path(_real(root)), "BIN": _bin_value(),
              "PROTECTED": sh_path(root / PROTECTED_FILE),
              "APPROVED": sh_path(root / APPROVED_FILE)}
    with _lock:
        _write_if_changed(b / "git", _render(_GIT_SHIM, values), 0o755)
        _write_if_changed(b / "rm", _render(_RM_SHIM, values), 0o755)
        _write_if_changed(root / PROTECTED_FILE, _protected_text(protected_roots()))
        env_file = root / "env.sh"
        _write_if_changed(env_file, "# SwarmAI exec shims (core/exec_shims.py)\n"
                          + ENV_LINE + _prepend_line(sh_path(b)))
    return env_file


def _combined_file(existing: str) -> Path:
    """The env file that runs *existing* (a work order's) first, then puts the shims first."""
    root = shim_root()
    name = "with-" + hashlib.sha256(existing.encode("utf-8")).hexdigest()[:16] + ".sh"
    path = root / "env" / name
    text = ("# SwarmAI exec shims (core/exec_shims.py), after the session's own env file\n"
            f"if [ -f {_q(existing)} ]; then . {_q(existing)}; fi\n"
            + ENV_LINE + _prepend_line(sh_path(bin_dir())))
    with _lock:
        _write_if_changed(path, text)
    return path


def _ours(path: str) -> bool:
    try:
        root = _real(shim_root())
        return _real(path) == _real(shim_root() / "env.sh") or \
            os.path.dirname(_real(path)) == os.path.join(root, "env")
    except OSError:
        return False


def agent_env(env: "dict | None", session_context: "dict | None" = None) -> dict:
    """*env* (a CLI spawn's environment) with ``CLAUDE_ENV_FILE`` naming the shim env file,
    combined with a ``CLAUDE_ENV_FILE`` *env* already names. Idempotent. When the files
    cannot be written the spawn goes ahead without shims (logged), and the session's gate
    keeps its text fallback. *session_context* (the hook session context) records whether
    this session runs through the shims (``CONTEXT_KEY``)."""
    out = dict(env or {})
    existing = out.get(ENV_FILE_VAR)
    try:
        if existing and _ours(existing):
            covered = True
        else:
            base = install()
            out[ENV_FILE_VAR] = str(_combined_file(existing) if existing else base)
            covered = True
    except OSError as exc:
        logger.warning("exec shims not installed (%s): this session's Bash runs without them",
                       exc)
        covered = False
    if session_context is not None:
        session_context[CONTEXT_KEY] = covered
    return out


def covers_session(session_context: "dict | None") -> bool:
    """This session's Bash commands run through the shims: ``agent_env`` succeeded for it
    and the shims are still there (a deleted ``bin/rm`` or ``env.sh`` would leave its Bash
    with the real programs; one stat each)."""
    if not (session_context or {}).get(CONTEXT_KEY):
        return False
    try:
        b = bin_dir()
        return (b / "rm").is_file() and (b / "git").is_file() and \
            (shim_root() / "env.sh").is_file()
    except OSError:
        return False


def approve_deletes(paths: Iterable[str], session_id: "str | None" = None,
                    ttl: float = APPROVAL_TTL_S) -> None:
    """The person approved deleting these Brain / store roots in session *session_id*: the
    rm shim lets that session's ``rm`` (its ``SWARM_APP_SESSION_ID``) delete each one for
    *ttl* seconds. Expired lines are dropped; written atomically. A file the agent can
    write, like the shims themselves: a helper against mistakes, not a boundary."""
    root = shim_root()
    path = root / APPROVED_FILE
    now = int(time.time())
    keep: list[str] = []
    with _lock:
        try:
            for line in path.read_text(encoding="utf-8").splitlines():
                exp, _, rest = line.partition(" ")
                if exp.isdigit() and int(exp) >= now and " " in rest:
                    keep.append(line)
        except (OSError, UnicodeDecodeError):
            pass
        sid = (session_id or "-").replace(" ", "_").replace("\n", "_") or "-"
        for p in paths:
            r = sh_path(_real(p))
            if r and "\n" not in r:
                keep.append(f"{now + int(ttl)} {sid} {r}")
        _write_if_changed(path, "".join(f"{line}\n" for line in keep))
