"""Exec-time wrappers for an agent's Bash commands: programs first on its PATH that look at a
call when it RUNS, with its arguments expanded (designs
docs/design/2026-12-16-approval-model-redesign.md §3.2,
docs/design/2026-12-29-asked-list-at-exec-time.md).

- ``git``, the code host CLIs the profiles declare (``gh``, …), the publishers
  (``security_hooks._PUBLISHERS``), ``sudo`` and ``doas``: one POSIX ``sh`` body (``_SHIM``)
  with a look per program (``_swarm_look``) at the words of the call. A call that cannot be on
  the approval list, and a git call that cannot discard uncommitted work, execs the real
  program at once, with no Python. Any other is judged by ``core.exec_guard run`` first
  (over-matching only costs that check). ``gh`` is looked at too when it sends a text
  (``core.public_posts``); a body on stdin is kept in a file first (``_KEEP_STDIN``), which
  the check reads and gh reads again.
- ``rm``: refuses when an operand's real path is a protected root (``protected-roots``, written
  here at each spawn: ``/`` and its direct children, home and its direct children, every real
  mount point, the workspace root and its ancestors, SwarmAI's data, saved-copy and shim
  directories), a file of these shims, or a git top-level directory with uncommitted
  changes, unpushed commits, saved or stashed work, or a directory holding one (a repository
  under a temporary directory is scratch and not checked). A whole Brain or store root
  (``store`` lines, and any directory right in ``Projects/``) is on the approval list. A
  missing list refuses every directory delete. Anything else execs the real ``rm``.
- Inside git (a hook, or a command git runs) ``GIT_EXEC_PATH`` or ``GIT_INDEX_FILE`` is set:
  the ``git`` and ``rm`` wrappers exec the real program at once, so ``git checkout -- .`` in a
  pre-commit hook makes no save and costs nothing. A push with only ``GIT_INDEX_FILE`` set is
  still looked at: a script that builds a commit in an index of its own sets it too.

The person's approvals are lines of ``approved-deletes`` (``approvals``, ``add_approval``).

``git`` and ``rm`` stand in ``bin/``; every other program has a directory of its own under it,
which the env file puts on ``PATH`` only when the real program is there: ``command -v docker``
answers in the agent's shell and its scripts as it does without wrappers.

The wrappers find the real program by walking ``PATH`` past their own directory with shell
built-ins only. They help an honest agent and are no boundary: a full path, ``env -i``, a
library instead of a program pass them.

Injection has one entry: ``agent_env(env)``, called at every spawn of a CLI that runs an
agent's Bash (prompt_builder.build_options, session_unit's per-spawn options, the job
executor's ``_build_cli_env``) and by hive_exec. It points ``CLAUDE_ENV_FILE`` at ``env.sh``,
which the CLI runs before each Bash command. A spawn that
already names a ``CLAUDE_ENV_FILE`` (a Hive work order's session,
``hive_workspace.task_session_env``) gets one combined file that sources that file first,
then puts the wrappers first. Both also mark the command as the first to go when the machine
runs out of memory (core/command_memory ``ENV_LINE``). A warm-up spawn, ``--version`` and
``doctor`` run no agent Bash and get nothing. ``nobody_to_ask(env, reserved)`` says in the
environment that nobody can be asked there (a dispatched task, hive_exec, a background job).

Windows: Claude Code's Bash runs in Git Bash, so the same ``sh`` scripts serve; every path
the scripts and the list hold is written in its MSYS form (``/c/Users/...``, ``sh_path``).

Public: ``agent_env``, ``nobody_to_ask``, ``NOBODY_VAR``, ``install``, ``protected_roots``,
``approvals``, ``add_approval``, ``bin_dir``, ``shim_root``, ``sh_path``, ``ENV_FILE_VAR``.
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
#: set where nobody can be asked: ``yes``, then the actions reserved for the person there
#: (``push``, ``open_pr``, ``publish_release``)
NOBODY_VAR = "SWARM_NOBODY_ASKED"
PROTECTED_FILE = "protected-roots"
APPROVED_FILE = "approved-deletes"
#: how long a person's approval holds
APPROVAL_TTL_S = 1800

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

_SHIM = r'''#!/bin/sh
# SwarmAI @NAME@ shim (core/exec_shims.py; rewritten at every session start: do not edit).
# A call that needs no look runs the real program at once; core.exec_guard judges the others.
SWARM_SHIM_DIR=@DIR@
SWARM_BIN=@BIN@
@FIND@
_swarm_find @NAME@
_real=$_found
if [ -z "$_real" ]; then echo "@NAME@: command not found" >&2; exit 127; fi

@LOOK@
if _swarm_look "$@"; then
@KEEP@
  "$SWARM_BIN" py -m core.exec_guard run @NAME@ -- "$@"
  _rc=$?
  if [ $_rc != 0 ]; then
    if [ $_rc != 3 ]; then
      echo "@NAME@: SwarmAI could not check this call first (exit $_rc), so it did not run. Run it again." >&2
    fi
    exit 1
  fi
fi
exec "$_real" "$@"
'''

#: a text given on stdin, for a program whose check reads it: both read the same file, whose
#: name is gone before it is filled, so an interrupted call leaves nothing (the check puts the shared offset back, core/public_posts ``_read``)
_KEEP_STDIN = r'''
  for _a in "$@"; do
    case $_a in
      *[[:space:]]*) ;;
      -|-F-|*=-|*@-|/dev/stdin|*=/dev/stdin)
        _in=$(mktemp "${TMPDIR:-/tmp}/swarm-stdin.XXXXXX") &&
          exec 3<&0 4>"$_in" <"$_in" && rm -f "$_in" && cat <&3 >&4 || {
          echo "@NAME@: SwarmAI could not keep this call's input to check it, so it did not run." >&2
          exit 1; }
        exec 3<&- 4>&-
        break ;;
    esac
  done
'''

#: a program whose listed calls are told by their words: *@LISTED@* and, where they are
#: reserved, *@RESERVED@* are patterns on " $*"
_WORDS_LOOK = r'''
_swarm_look() {
  case " $*" in @LISTED@) return 0 ;; esac
  case " ${SWARM_NOBODY_ASKED:-} " in *" open_pr "*) case " $*" in @RESERVED@) return 0 ;; esac ;; esac
  return 1
}
'''

_GIT_LOOK = r'''
# 0 when the call may discard uncommitted work or change a remote in a listed way
_swarm_look() {
  if [ -n "${GIT_EXEC_PATH:-}" ]; then return 1; fi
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
  # a script may set an index of its own, then push: that push is still looked at
  case $_sub in push|send-pack|subtree) ;; *) [ -z "${GIT_INDEX_FILE:-}" ] || return 1 ;; esac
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
    push|send-pack|subtree)
      case " ${SWARM_NOBODY_ASKED:-} " in *" push "*) return 0 ;; esac
      for _a in "$@"; do
        case $_a in -*f*|-*d*|--mirror|--prune|+*|:*) return 0 ;; esac
      done
      return 1 ;;
    add|am|apply|archive|bisect|blame|branch|bundle|cat-file|check-ignore|cherry|\
    cherry-pick|clone|commit|config|count-objects|credential|describe|diff|diff-files|\
    diff-index|diff-tree|difftool|fetch|for-each-ref|format-patch|fsck|gc|grep|\
    hash-object|help|init|log|ls-files|ls-remote|ls-tree|maintenance|merge|merge-base|\
    mergetool|mv|name-rev|notes|pull|range-diff|rebase|reflog|remote|replace|\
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
      _al=$("$_real" -C "$_dir" config --get "alias.$_sub" 2>/dev/null) || return 1
      [ -n "$_al" ] ;;
  esac
}
'''

_RM_SHIM = r'''#!/bin/sh
# SwarmAI rm shim (core/exec_shims.py; rewritten at every session start: do not edit).
# Refuses deleting a protected root or unsaved git work; everything else runs the real rm.
SWARM_SHIM_DIR=@DIR@
SWARM_SHIM_ROOT=@ROOT@
SWARM_BIN=@BIN@
SWARM_PROTECTED=@PROTECTED@
@FIND@
_swarm_find rm
_rm=$_found
if [ -z "$_rm" ]; then echo "rm: command not found" >&2; exit 127; fi
if [ -n "${GIT_EXEC_PATH:-}${GIT_INDEX_FILE:-}" ]; then exec "$_rm" "$@"; fi
_nolist=0
[ -r "$SWARM_PROTECTED" ] || _nolist=1
# run from inside SwarmAI's own shim directory: nothing here is deleted
case "$(pwd -P 2>/dev/null)/" in "$SWARM_SHIM_ROOT"/*) _inshim=1 ;; *) _inshim=0 ;; esac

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

# a whole Brain or store root is on the approval list: the helper says and records it
_swarm_store() {
  "$SWARM_BIN" py -m core.exec_guard rm-store "$1" || exit 1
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


def _render(template: str, values: dict[str, str], name: str = "", look: str = "") -> str:
    out = template.replace("@LOOK@", look.strip("\n")).replace(
        "@KEEP@", _KEEP_STDIN.strip("\n") if name == "gh" else "").replace("@FIND@", _FIND_REAL.strip("\n"))
    for key, value in values.items():
        out = out.replace(f"@{key}@", _q(value))
    return out.replace("@NAME@", name)


def _word_looks() -> dict[str, str]:
    """``{program: its _swarm_look}`` for every listed program but git, from the code host
    profiles' declared verbs, the publishers and the ``gh`` calls that send a text. A pattern
    is the words that make a call listed, in order, each matched as a prefix: over-matching
    costs one check."""
    from core import public_posts, security_hooks as sh
    listed: dict[str, list[tuple[str, ...]]] = {"sudo": [("",)], "doas": [("",)]}
    for program, verbs in sh._PUBLISHERS.items():
        listed[program] = [(v,) for v in sorted(verbs)]
    for cli in sh._remote_clis():
        rows = listed.setdefault(cli.program, [])
        for verb in cli.verbs:
            words = tuple(w for w in verb.words if w != "*")
            if verb.options:
                rows += [(o,) for o in verb.options]
            elif verb.methods or verb.writes or verb.unread_body or verb.unread_fields:
                rows += [(*words[:1], o) for o in (*cli.method_options, *cli.field_options, *cli.body_options)]
            else:
                rows.append(words)
    listed["gh"] = [*listed.get("gh", []), *(("release", v) for v in ("create", "upload", "edit")),
                    *public_posts.call_words()]
    reserved = {"gh": [("pr", v) for v in ("create", "merge", "ready")]}

    def patterns(rows: list[tuple[str, ...]]) -> str:
        return "|".join(dict.fromkeys("".join("*" + _q(" " + w) for w in row) + "*" for row in rows)) or "''"
    return {program: _WORDS_LOOK.replace("@LISTED@", patterns(rows)).replace(
                "@RESERVED@", patterns(reserved.get(program, [])))
            for program, rows in listed.items()
            if program not in ("git", "rm") and re.fullmatch(r"[\w.+-]+", program)}


def _path_lines(b: str, programs: Iterable[str]) -> str:
    """The env-file lines that put the wrappers' directories first on PATH (and only once):
    *b*, then the one of each of *programs* that is there (one ``command -v`` for all; an
    alias or a function is not the program)."""
    names = " ".join(sorted(programs))
    return (f"_swarm_d={_q(b + ':')}\n_swarm_n='\n'\n"
            f"_swarm_h=\"$_swarm_n$(command -v {names} 2>/dev/null)$_swarm_n\"\n"
            f"for _swarm_p in {names}; do\n"
            "  case \"$_swarm_h\" in *[/\\\\]\"$_swarm_p$_swarm_n\"*)"
            f" _swarm_d=\"$_swarm_d\"{_q(b + '/')}\"$_swarm_p:\" ;; esac\n"
            "done\n"
            "case \"$PATH\" in \"$_swarm_d\"*) ;; *) PATH=\"$_swarm_d$PATH\"; export PATH ;; esac\n"
            "unset _swarm_d _swarm_n _swarm_h _swarm_p\n")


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
    workspace), ``app`` (SwarmAI's data directory, its saved copies, its backups and these shims), and
    ``store`` (``Projects`` and each Brain in it, ``Knowledge``, ``Knowledge/Library``,
    ``Knowledge/Internal``, ``Knowledge/Personal``, ``.context``: §3.1 item 6, the person's). One line per path, the first kind that names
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
              + [os.path.join(ws, "Knowledge", d) for d in ("Library", "Internal", "Personal")]
              + [os.path.join(ws, "Knowledge"),
                 os.path.join(ws, ".context")]):
        add("store", p)
    add("workspace", ws)
    from config import get_app_data_dir
    app = _real(get_app_data_dir())
    from core.preserve import store_dir
    backups = [os.path.join(app, "backups", *x) for x in ((), ("stores",), ("databases",))]
    for p in (app, _real(store_dir()), _real(shim_root()), _real(bin_dir()), *backups):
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
    """Write (only what changed) the wrappers, ``protected-roots`` and ``env.sh``; return
    ``env.sh``. Raises OSError when the directory cannot be written."""
    root = shim_root()
    b = bin_dir()
    values = {"DIR": sh_path(b), "ROOT": sh_path(_real(root)), "BIN": _bin_value(),
              "PROTECTED": sh_path(root / PROTECTED_FILE)}
    looks = _word_looks()
    with _lock:
        _write_if_changed(b / "git", _render(_SHIM, values, "git", _GIT_LOOK), 0o755)
        _write_if_changed(b / "rm", _render(_RM_SHIM, values), 0o755)
        for name, look in looks.items():
            _write_if_changed(b / name / name, _render(
                _SHIM, {**values, "DIR": sh_path(b / name)}, name, look), 0o755)
        _write_if_changed(root / PROTECTED_FILE, _protected_text(protected_roots()))
        env_file = root / "env.sh"
        _write_if_changed(env_file, "# SwarmAI exec shims (core/exec_shims.py)\n"
                          + ENV_LINE + _path_lines(sh_path(b), looks))
    return env_file


def _combined_file(existing: str) -> Path:
    """The env file that runs *existing* (a work order's) first, then puts the shims first."""
    root = shim_root()
    name = "with-" + hashlib.sha256(existing.encode("utf-8")).hexdigest()[:16] + ".sh"
    path = root / "env" / name
    text = ("# SwarmAI exec shims (core/exec_shims.py), after the session's own env file\n"
            f"if [ -f {_q(existing)} ]; then . {_q(existing)}; fi\n"
            f". {_q(sh_path(root / 'env.sh'))}\n")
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


def agent_env(env: "dict | None") -> dict:
    """*env* (a CLI spawn's environment) with ``CLAUDE_ENV_FILE`` naming the shim env file,
    combined with a ``CLAUDE_ENV_FILE`` *env* already names. Idempotent. When the files
    cannot be written the spawn goes ahead without the wrappers (logged)."""
    out = dict(env or {})
    existing = out.get(ENV_FILE_VAR)
    try:
        if not (existing and _ours(existing)):
            base = install()
            out[ENV_FILE_VAR] = str(_combined_file(existing) if existing else base)
    except OSError as exc:
        logger.warning("exec shims not installed (%s): this session's Bash runs without them",
                       exc)
    return out


def nobody_to_ask(env: "dict | None", reserved: Iterable[str] = ()) -> dict:
    """*env* saying that nobody can be asked there: a listed call is refused with no card,
    and so is an action in *reserved*. Raises OSError when *env* has no wrappers (``agent_env``
    could not write them): nobody would see that nothing is checked."""
    if not _ours((env or {}).get(ENV_FILE_VAR) or ""):
        raise OSError("SwarmAI's command wrappers could not be installed, and nobody is there to ask")
    return {**(env or {}), NOBODY_VAR: " ".join(["yes", *sorted(reserved)])}


def _approval_rows() -> list[tuple[int, str, str]]:
    out = []
    try:
        for line in (shim_root() / APPROVED_FILE).read_text(encoding="utf-8").splitlines():
            exp, kind, what = (line.split(" ", 2) + ["", ""])[:3]
            if exp.isdigit() and int(exp) >= time.time() and what:
                out.append((int(exp), kind, what))
    except (OSError, UnicodeDecodeError):
        pass
    return out


def approvals() -> list[tuple[str, str]]:
    """``(kind, what)`` of every approval of the person that still holds: ``run`` and a call
    (core/exec_guard ``_approval``), or ``rm`` and the path of a whole Brain or store root."""
    return [(kind, what) for _exp, kind, what in _approval_rows()]


def add_approval(kind: str, what: str, ttl: float = APPROVAL_TTL_S) -> None:
    """The person approved *what* (one line) for *ttl* seconds. Expired lines are dropped;
    written atomically. A file the agent can write, like the wrappers themselves: a helper
    against mistakes, not a boundary."""
    with _lock:
        rows = [*_approval_rows(), (int(time.time() + ttl), kind, what)]
        _write_if_changed(shim_root() / APPROVED_FILE,
                          "".join(f"{exp} {k} {w}\n" for exp, k, w in rows), 0o600)
