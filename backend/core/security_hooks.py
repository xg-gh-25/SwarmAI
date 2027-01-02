"""Security hooks for the agent execution environment.

This module provides hook factory functions used by SessionUnit to enforce
security policies during agent execution.  Each hook is composed into the
Claude Agent SDK's hook system via HookMatcher configurations.

Public symbols
--------------
- ``DEFAULT_DANGEROUS_PATTERNS``             — default glob patterns for dangerous commands
- ``load_dangerous_patterns``                — the defaults plus the user's own patterns from ~/.swarm-ai/dangerous_commands.json
- ``create_dangerous_command_gate``          — single PreToolUse gate for Bash commands: asks only the fixed approval list, decides the rest itself
- ``create_file_access_permission_handler``  — workspace file-path sandbox
- ``create_skill_access_checker``            — skill allow-list enforcement
- ``create_audit_marker_write_gate``         — deny file-tool writes in state/pipeline_agent_audit (run events, keys, markers)
- ``create_run_amend_gate``                  — in an active run, deny git commit --amend (no HITL prompt)
- ``create_governance_file_gate``            — deny + stage agent writes to the injected context files (core.context_staging)
"""

import asyncio
import fnmatch
import functools
import hashlib
import json
import logging
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any, Callable
from uuid import uuid4

from config import get_app_data_dir
from utils.backend_bin import EXE_NAMES
from . import executors
from .ask_question_manager import (
    TIMEOUT_SENTINEL as ASK_TIMEOUT_SENTINEL,
    ASK_ANSWER_TIMEOUT_SECONDS,
)

if TYPE_CHECKING:
    from .permission_manager import PermissionManager
    from .ask_question_manager import AskQuestionManager

from .gate_force import force_enabled
from .command_wrappers import (  # noqa: F401 -- the gate's wrapper names, kept importable here
    SHELLS, _chdir_join, _command_words, _skip_leading_wrappers, _strip_wrappers,
    _unwrap_program, _wrapper_chdir,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Dangerous command gate — single permission layer
# ---------------------------------------------------------------------------

DEFAULT_DANGEROUS_PATTERNS: list[str] = [
    # `rm` and `sudo` are judged when they run, by their wrappers (core/exec_shims)
    "sudo *",
    "chmod 777 *",
    "chmod -R 777 *",
    "chown -R * /",
    "kill -9 *",
    "mkfs.*",
    "dd if=*",
    "curl *|bash*",
    "curl *|sh*",
    "wget *|bash*",
    "wget *|sh*",
    "*sh -c $(curl *",          # sh -c "$(curl …)", how installers are written
    "> /dev/sda*",
    "> /dev/hda*",
    "> /dev/nvme*",
    "> /dev/vda*",
    "> /etc/*",
    ":()*{*:*|*:*&*}*;*:*",
]

# The OS temp directories: a store file copied into one is scratch (_under_temp_dir). macOS
# per-user temp lives under /var/folders (and the /private symlink).
_SAFE_RM_PREFIXES: tuple[str, ...] = (
    "/tmp/",
    "/var/folders/",
    "/private/var/folders/",
    "/private/tmp/",
)
_SAFE_RM_EXACT: frozenset[str] = frozenset({"/tmp", "/private/tmp"})


#: the builtins of bash and zsh (with zsh's module builtins): an external program cannot
#: change this shell's variables, a builtin may bind one an argument names, so a builtin
#: handed an expansion (`printf -v "$X"`, `zformat -a $X`) makes every variable unknown
#: unless it is one of _SAFE_BUILTINS (allowlist: an unlisted builtin fails closed)
_SHELL_BUILTINS = frozenset({
    ":", ".", "[", "alias", "autoload", "bg", "bind", "bindkey", "break", "builtin", "bye",
    "caller", "cd", "chdir", "command", "compadd", "comparguments", "compcall",
    "compctl", "compdescribe", "compfiles", "compgen", "complete", "compopt",
    "compgroups", "compquote", "comptags", "comptry", "compvalues", "continue",
    "coproc", "declare", "dirs", "disable", "disown", "echo", "echotc", "echoti",
    "emulate", "enable", "eval", "exec", "exit", "export", "false", "fc", "fg", "float",
    "functions", "getcap", "getln", "getopts", "hash", "help", "history", "integer",
    "jobs", "kill", "let", "limit", "local", "log", "logout", "mapfile", "noglob",
    "nocorrect", "pcre_compile", "pcre_match", "pcre_study", "popd", "print", "printf",
    "private", "pushd", "pushln", "pwd", "r", "read", "readarray", "readonly", "rehash",
    "return", "sched", "set", "setcap", "setopt", "shift", "shopt", "source", "stat",
    "strftime", "suspend", "sysopen", "sysread", "sysseek", "syserror", "syswrite",
    "test", "times", "trap", "true", "ttyctl", "type", "typeset", "ulimit", "umask",
    "unalias", "unfunction", "unhash", "unlimit", "unset", "unsetopt", "vared", "wait",
    "whence", "where", "which", "zcompile", "zcurses", "zdelattr", "zformat", "zftp",
    "zgdbmpath", "zgetattr", "zle", "zlistattr", "zmodload", "zparseopts", "zprof",
    "zpty", "zregexparse", "zselect", "zsetattr", "zsocket", "zstat", "zstyle",
    "zsystem", "ztcp", "ztie", "zuntie", "select", "for"})
#: builtins that never bind a variable an argument names; printf / print / set / wait /
#: stat only without the option that does (-v / -A / -p / -A or -H)
_SAFE_BUILTINS = frozenset({
    ":", "[", "test", "echo", "cd", "chdir", "pushd", "popd", "dirs", "pwd", "true",
    "false", "exit", "return", "bye", "logout", "shift", "kill", "bg", "fg", "jobs",
    "disown", "times", "type", "whence", "where", "which", "hash", "rehash", "umask",
    "ulimit", "limit", "unlimit", "alias", "unalias", "setopt", "unsetopt", "shopt",
    "emulate", "break", "continue", "help", "history"})
#: the option letters with which these builtins bind a name (in any option cluster)
_BINDING_OPTIONS = {"printf": "v", "print": "v", "set": "A", "wait": "p", "stat": "AH"}


_DECLARATION_BUILTINS = frozenset({"export", "declare", "local", "readonly", "typeset",
                                   "integer", "float", "private"})


def _binds_by_expansion(prog: list[str]) -> bool:
    """Can builtin *prog* bind a variable whose name comes from an expansion?"""
    if not prog or prog[0] not in _SHELL_BUILTINS or not any("$" in t for t in prog[1:]):
        return False
    if prog[0] in _SAFE_BUILTINS:
        return False
    if prog[0] in _DECLARATION_BUILTINS:
        # `export PATH="$P:$PATH"` binds PATH: only a computed name (`export "$X=/"`) counts
        return any("$" in (t if t.startswith(("-", "+")) else t.split("=", 1)[0])
                   for t in prog[1:])
    letters = _BINDING_OPTIONS.get(prog[0])
    if letters is not None:
        # an option word that is itself an expansion (`printf -$X "$Y"`) may be the one
        return any(t[:1] in "-+" and not t.startswith("--")
                   and (any(ch in letters for ch in t[1:]) or "$" in t) for t in prog[1:])
    return True
#: a reference to a variable inside a word: `$N` or `${N}` (nothing else is substituted)
_VAR_REF_RE = re.compile(r"\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))")
#: a word that assigns: NAME=, NAME+=, NAME[i]=
_ASSIGN_WORD_RE = re.compile(r"^([A-Za-z_]\w*)(\[[^\]]*\])?(\+?)=(.*)$", re.S)
#: the characters a literal value may hold: no quote, space, glob, brace, $, backtick,
#: backslash, ~ (handled apart) or shell operator, so substituting it is exactly what
#: the shell would produce, with no word splitting or globbing
_LITERAL_VALUE_RE = re.compile(r"[A-Za-z0-9_./@%+:,=-]+")


#: variables the shell itself sets or reads specially: never taken as plain literals
_SPECIAL_VARS = frozenset({
    "PWD", "OLDPWD", "REPLY", "OPTARG", "OPTIND", "RANDOM", "SRANDOM", "SECONDS",
    "LINENO", "BASHPID", "PPID", "UID", "EUID", "IFS", "PIPESTATUS", "FUNCNAME",
    "MAPFILE", "DIRSTACK", "HISTCMD", "EPOCHSECONDS", "EPOCHREALTIME", "BASH_REMATCH",
    "COPROC", "CDPATH", "status", "argv", "pipestatus", "path", "cdpath", "fpath",
    "MATCH", "MBEGIN", "MEND", "match", "mbegin", "mend", "reply", "BASH_ARGV",
    "BASH_ARGC", "BASH_COMMAND", "BASH_SOURCE", "ZSH_ARGZERO", "ZSH_SUBSHELL",
    "TRY_BLOCK_ERROR", "TRY_BLOCK_INTERRUPT", "ERRNO", "TTYIDLE", "SHLVL", "GID",
    "EGID", "USERNAME", "LOGNAME", "HISTCHARS", "histchars", "psvar", "manpath",
    "module_path", "mailpath", "watch", "fignore", "funcstack", "functrace",
    "funcfiletrace", "funcsourcetrace", "zsh_eval_context", "_"})
#: words that open a compound command: an assignment inside one is not unconditional
_BLOCK_OPENERS = frozenset({"if", "while", "until", "for", "select", "case", "{"})
_BLOCK_CLOSERS = frozenset({"fi", "done", "esac", "}"})


def _literal_refs(text: str) -> "set[str]":
    """Names whose ``$NAME`` / ``${NAME}`` appears in *text* as literal text, not as a
    reference: inside single quotes (or ``$'...'``) or after a backslash. shlex drops the
    quoting, so such a name is never substituted."""
    names: set[str] = set()
    quote = ""
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if quote == "'":
            if c == "'":
                quote = ""
            elif c == "$":
                m = _VAR_REF_RE.match(text, i)
                if m:
                    names.add(m.group(1) or m.group(2))
            i += 1
            continue
        if c == "\\" and i + 1 < n:
            if text[i + 1] == "$":
                m = _VAR_REF_RE.match(text, i + 1)
                if m:
                    names.add(m.group(1) or m.group(2))
            i += 2
            continue
        if quote == '"':
            if c == '"':
                quote = ""
        elif c == "'":
            quote = "'"
        elif c == '"':
            quote = '"'
        i += 1
    return names


def _literal_value(name: str, value: str, text: str) -> "str | None":
    """*value* when it is a literal the shell keeps as one word: a path or word of
    _LITERAL_VALUE_RE characters, or an unquoted ``~/...`` (expanded, as the assignment
    does), with no ``..`` component and not starting with ``-``; else None."""
    if not value or value.startswith("-"):
        return None
    if value.startswith("~"):
        # only an unquoted `NAME=~/` expands (shlex dropped the quotes of `NAME="~/x"`)
        if not value.startswith("~/") or not re.search(
                r"(?<![\w$])" + re.escape(name) + r"=~/", text):
            return None
        rest = value[2:]
        if rest and not _LITERAL_VALUE_RE.fullmatch(rest):
            return None
        value = os.path.expanduser(value)
        if value.startswith("~"):
            return None
    elif not _LITERAL_VALUE_RE.fullmatch(value):
        return None
    if ".." in value.split("/"):
        return None
    return value


#: what may follow a plain ``$NAME`` / ``${NAME}`` reference: the end of its word
_REF_END_CHARS = frozenset(" \t\n;&|<>\"')/")
_ASSIGN_PREV_CHARS = frozenset(" \t\n;&|(")


def _name_occurrences(text: str) -> "tuple[dict[str, int], set[str]]":
    """Every appearance of each identifier in *text*, sorted into (assignments, names
    seen in any other form). Allowed forms only: ``NAME=`` at the start of a word, and
    a reference ``$NAME`` / ``${NAME}`` that ends its word or is followed by ``/``.
    Anything else (a bare word such as ``read NAME`` or ``set -A NAME``, an option
    cluster ending in it such as ``printf -vNAME``, ``{NAME}>``, ``${NAME::=x}``,
    ``NAME+=``, ``(( NAME = 1 ))``, a zsh subscript, modifier or qualifier after a
    reference) marks the name as "other": an allowlist, so a binder nobody listed
    still makes the name unknown."""
    assigned: dict[str, int] = {}
    other: set[str] = set()
    n = len(text)
    for m in re.finditer(r"[A-Za-z_]\w*", text):
        start, end = m.span()
        name = m.group()
        prev = text[start - 1] if start else ""
        if prev and (prev.isalnum() or prev == "_"):
            continue                       # the tail of a word such as `2W`
        nxt = text[end] if end < n else ""
        if prev == "-":
            # an option cluster (`-vW`, `--W`): any tail of it may be an option's NAME
            other.update(name[k:] for k in range(len(name)))
            continue
        if prev == "$":
            if nxt and nxt not in _REF_END_CHARS:
                other.add(name)
            continue
        if prev == "{" and start >= 2 and text[start - 2] == "$":
            after = text[end + 1] if end + 1 < n else ""
            if nxt != "}" or (after and after not in _REF_END_CHARS):
                other.add(name)
            continue
        if nxt == "=" and text[end + 1:end + 2] != "=" and (not prev or prev in _ASSIGN_PREV_CHARS):
            assigned[name] = assigned.get(name, 0) + 1
            continue
        other.add(name)
    return assigned, other


@functools.lru_cache(maxsize=64)
def _known_vars(command: str) -> "tuple[dict[str, str], ...]":
    """Per segment of *command* (_gate_shell_segments), the shell
    variables whose value the command itself fixes there: NAME → its literal value (the
    store-file rule's: ``D=/abs; cp x $D/f.md``).

    Known only on proof (anything else stays unknown, so the caller keeps its
    fail-closed verdict):
    - NAME is assigned exactly once in the WHOLE command (so a loop cannot rebind it
      after the use), and appears nowhere except in that assignment and in plain references
      (_name_occurrences: an allowlist of forms, so ``builtin read N``, zsh
      ``print -v N`` / ``set -A N`` / ``${N::=x}``, ``exec {N}>f``, ``printf -vN`` or a
      binder nobody listed all make it unknown); a builtin handed an expansion that is
      not one of _SAFE_BUILTINS (``printf -v "$X"``, ``zformat -a $X``) makes every
      variable unknown (_binds_by_expansion; an external program cannot bind one);
    - that binding is a standalone assignment at the top level: not inside ``( )`` or
      a compound command (if / while / for / case / ``{ }``), preceded by the start or
      ``;`` (never ``&&`` / ``||``: it may not run) and not piped or backgrounded;
    - it comes before the use (each segment sees only earlier assignments);
    - the value is a literal (_literal_value);
    - no reference to NAME is single-quoted or escaped (literal text), NAME is not one
      the shell sets itself (_SPECIAL_VARS), and the command has no backtick, no IFS,
      no ``$'…'`` / ``$"…"`` quoting (a name spelled by escapes), no zsh parameter flags
      (``${(P)X::=…}``), no ``source`` / ``.`` / ``eval`` / ``trap`` / ``sched`` /
      ``autoload`` / ``fc`` and no ``declare -n`` (each can change any variable unseen).

    Cached per command text; the dicts are shared, read them only."""
    seps: list[str] = []
    segments = _gate_shell_segments(command, seps) or []
    n = len(segments)
    empty: "tuple[dict[str, str], ...]" = ({},) * n
    text = _normalize_newlines_quote_aware(command)
    # a backtick, IFS, ANSI-C / locale quoting (`$'\x57'` spells a name without its
    # letters) and zsh parameter flags (`${(P)X::=/}` assigns through a computed name):
    # any variable may change unseen
    if "`" in command or re.search(r"\bIFS\b", text) or "$'" in command or '$"' in text \
            or "${(" in text:
        return empty
    # the program read both ways: the shared normalizer, and with wrapper options
    # skipped (`command -p source x`)
    progs = [_unwrap_program(seg) for seg in segments] + [_command_words(seg) for seg in segments]
    assigned, other = _name_occurrences(text)
    for prog in progs:                    # builtin / command / noglob already unwrapped
        # `[` (test) and `[[` (the conditional keyword) are the program itself, not a glob:
        # neither binds a variable an argument names (`[[ =~ ]]` sets only BASH_REMATCH,
        # one of _SPECIAL_VARS)
        if prog and prog[0] not in ("[", "[[") and any(c in prog[0] for c in "{}[]*?"):
            return empty                  # `{source,./x.sh}` / `sourc[e]`: the program is expanded
        if prog and "$" in prog[0]:
            # a program named by a variable runs the environment's program only when the
            # variable is a plain reference (`"$SWARM_BACKEND_BIN" …`) the command never
            # binds; `${C:-source}` or a name the command assigns may be `source`
            m = re.fullmatch(r"\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))(/[^$`]*)?", prog[0])
            name = m and (m.group(1) or m.group(2))
            if not name or name in assigned or name in other:
                return empty
        if prog and prog[0] in ("source", ".", "eval", "trap", "sched", "autoload", "fc", "r"):
            return empty                  # code run from a string or a file (trap … DEBUG runs first)
        if _binds_by_expansion(prog):
            return empty                  # `printf -v "$X"`: which name is bound is not seen
        if prog and prog[0] in ("declare", "typeset", "local") and any(
                t.startswith("-") and "n" in t[1:] for t in prog[1:]):
            return empty                  # a nameref binds whatever name it is given
    quoted = _literal_refs(text)
    out: "list[dict[str, str]]" = []
    known: dict[str, str] = {}
    snap: dict[str, str] = {}
    paren = 0
    block = 0
    for i, (seg, sep) in enumerate(zip(segments, seps)):
        for ch in sep:
            paren = paren + 1 if ch == "(" else max(0, paren - 1) if ch == ")" else paren
        if snap != known:
            snap = dict(known)
        out.append(snap)
        first = seg[0] if seg else ""
        if first in _BLOCK_CLOSERS:
            block = max(0, block - 1)
        if first in _BLOCK_OPENERS:
            block += 1
            continue
        nxt = seps[i + 1] if i + 1 < n else ""
        if paren or block or not (sep == "" or sep.endswith(";")) \
                or (nxt.startswith("|") and not nxt.startswith("||")) \
                or (nxt.startswith("&") and not nxt.startswith("&&")) \
                or not all(_ASSIGN_WORD_RE.match(t) for t in seg):
            continue
        for tok in seg:
            name, sub, plus, value = _ASSIGN_WORD_RE.match(tok).groups()
            if sub or plus or name in _SPECIAL_VARS or name in quoted:
                continue
            # every appearance of the name in the text is the one assignment or a plain
            # reference: any other (`read W`, `print -v W`, `set -A W`, `-vW`,
            # `${W::=/}`, `exec {W}>f`, `(( W = 1 ))`, `$W[1]`, `$W(:h)`) may bind or
            # reshape it, whatever the shell
            if assigned.get(name) != 1 or name in other:
                continue
            v = _literal_value(name, value, text)
            if v:
                known[name] = v
    return tuple(out)


def _subst_vars(word: str, known: "dict[str, str]") -> str:
    """*word* with every ``$NAME`` / ``${NAME}`` of a known literal variable replaced by
    its value, where the reference ends the word or a ``/`` follows it (zsh reads
    ``$W[1]`` as W's first character and ``$W:h`` as its dirname, so anything else after
    it stays a reference)."""
    if "$" not in word or not known:
        return word

    def rep(m: "re.Match[str]") -> str:
        v = known.get(m.group(1) or m.group(2))
        if v is None or (m.end() < len(word) and word[m.end()] != "/"):
            return m.group(0)
        return v
    return _VAR_REF_RE.sub(rep, word)


def _subst_seg(seg: list[str], known: "dict[str, str]") -> list[str]:
    return [_subst_vars(t, known) for t in seg] if known else seg


def _plain_abs_dir(path: str) -> str:
    """*path* normalized when it is an absolute directory written out in full (no
    ``$``, backtick, glob, ``~`` or ``..``), else "" (unknown)."""
    if not path or not path.startswith("/") or any(c in path for c in "$`*?[{~"):
        return ""
    if ".." in path.split("/"):
        return ""
    return os.path.normpath(path)


def _wrapper_dir(seg: list[str], cur: str) -> str:
    """The directory *seg*'s command runs in when it ran in *cur* without its wrappers:
    *cur* moved by ``env -C DIR``, ``sudo -D DIR`` or ``scripts.mutation_check --cwd DIR``
    (core/command_wrappers._wrapper_chdir); "" (unknown) when they move it somewhere not
    written out as an absolute path (or relative to a known *cur*)."""
    moved = _wrapper_chdir(seg)
    if moved is None:
        return cur
    return _plain_abs_dir(_chdir_join(cur or None, moved) or "")


def _stated_cd(seg: list[str]) -> "str | None":
    """None when *seg* is not cd / pushd / popd; else the directory the command
    after it may assume: only ``cd <absolute path written out>``; any other directory
    change → "" (unknown)."""
    t = _unwrap_program(seg)
    if not t or t[0] not in ("cd", "pushd", "popd"):
        return None
    if t[0] != "cd":
        return ""
    args = [a for a in t[1:] if a != "--"]
    if len(args) != 1:
        return ""
    return _plain_abs_dir(args[0])


# THIS v1 authorization command was approved for THIS tool call (one use): when, and
# by whom ("person", or "host": the agent that dispatched this Hive's run)
_LAND_APPROVALS: "dict[tuple[str, str], tuple[float, str]]" = {}
_LAND_APPROVAL_TTL = 120.0


def _approval_key(tool_use_id: "str | None", command: str) -> "tuple[str, str]":
    return (str(tool_use_id or ""), hashlib.sha256(command.encode()).hexdigest())


def record_land_approval(tool_use_id: "str | None", command: str, by: str) -> None:
    """dangerous_command_gate: THIS v1 authorization (this tool call) was approved, by
    the person or (``host``) the agent that answers for the run: on a Hive the agent
    that dispatched it, on this machine the run's own agent landing it. *by* is required:
    anything but ``person`` / ``host`` is refused (ValueError), never read as the person."""
    if by not in ("person", "host"):
        raise ValueError(f"an approval is the person's or the host's, not {by!r}")
    now = time.monotonic()
    for k, (t, _by) in list(_LAND_APPROVALS.items()):
        if now - t > _LAND_APPROVAL_TTL:
            _LAND_APPROVALS.pop(k, None)
    _LAND_APPROVALS[_approval_key(tool_use_id, command)] = (now, by)


def consume_land_approval(tool_use_id: "str | None", command: str) -> "str | None":
    """run_owner_gate (phase approved): who approved this exact command for this tool
    call (``person`` / ``host``), or None when no one did. One use. Position after the
    approval gate is not proof: a hook that raises is skipped by the chain, so without
    this record a crash in the approval gate would hand the request its token unapproved."""
    got = _LAND_APPROVALS.pop(_approval_key(tool_use_id, command), None)
    if got is None or time.monotonic() - got[0] > _LAND_APPROVAL_TTL:
        return None
    return got[1]


def _count_required_approval(session_id: "str | None") -> None:
    """Count one required approval on the session's v1 runs (D4); off the decision."""
    if not session_id:
        return
    try:
        from core import pipeline_human
        pipeline_human.record_required_approval(str(session_id))
    except Exception:  # noqa: BLE001 — telemetry never blocks the approved call
        logger.debug("required approval not counted", exc_info=True)


def _count_required_approval_soon(session_id: "str | None"):
    """Hand the count to the ``pipeline_signal`` pool and return at once: it reads
    the session's run files, which must never happen on the event loop."""
    from core import executors
    return executors.get_pool("pipeline_signal").submit(_count_required_approval, session_id)


#: v1 authorizations the run's own agent gives itself, like a native commit: landing the
#: run on this machine's integration branch (local, reversible; the REPORT says how it
#: landed) and recording a landing made outside the run. Landing WITHOUT its tests
#: (``land_skip_tests``) is approved by the person, or on a Hive by the session that
#: dispatched the run, never by the run's own session; deleting a kept snapshot and
#: accepting a finding stay the person's.
AGENT_AUTHORIZED_ACTIONS = frozenset({"land", "confirm_landed"})


def _v1_request_action(command: str) -> "str | None":
    """The action of the logged land_request a v1 authorization command names, or None
    when it cannot be read or the command is more than that one simple command (a list,
    a pipe, a command substitution)."""
    from core.run_owner_gate import AFTER_APPROVAL, parse_cli_calls
    calls, single = parse_cli_calls(command)
    call = next((c for c in calls if c.get("tool") == "pipeline_v1"
                 and c.get("sub") in AFTER_APPROVAL), None)
    if call is None or len(calls) != 1 or not single:
        return None
    from core.run_owner_gate import _opt_all
    ids = _opt_all(call.get("argv") or [], "--request")   # argparse acts on the LAST one
    if len(ids) != 1 or not ids[0] or not call.get("run_id"):
        return None
    request_id = ids[0]
    try:
        from core import pipeline_human
        from core.run_protocol import landing
        engine = pipeline_human.load_engine(call["run_id"])
        if engine is None:
            return None
        return landing.request_event(engine.store, request_id)["request"].get("action")
    except Exception:   # unreadable: the person is asked, as before
        logger.warning("v1 request action unreadable", exc_info=True)
        return None


def v1_land_card(command: str) -> "str | None":
    """What the approval card shows for a v1 run-land / accept-finding / discard-snapshot
    (fixing spec C1): read from the logged land_request event, never from the run's
    JSON — run, action, each repo's code and delivery tree, the REPORT's first line, the
    push reasons and whether tests are skipped. None when it cannot be read."""
    from core.run_owner_gate import parse_cli_calls
    calls, _single = parse_cli_calls(command)
    from core.run_owner_gate import AFTER_APPROVAL
    call = next((c for c in calls if c.get("tool") == "pipeline_v1"
                 and c.get("sub") in AFTER_APPROVAL), None)
    if call is None:
        return None
    argv = call.get("argv") or []
    request_id = next((argv[i + 1] for i, t in enumerate(argv[:-1]) if t == "--request"),
                      None) or next((t.split("=", 1)[1] for t in argv
                                     if t.startswith("--request=")), None)
    run_id = call.get("run_id")
    if not request_id or not run_id:
        return None
    try:
        from core import pipeline_human
        from core.run_protocol import landing
        engine = pipeline_human.load_engine(run_id)
        if engine is None:
            return None
        payload = landing.request_event(engine.store, request_id)
    except Exception as exc:   # the card falls back to the generic text
        logger.warning("v1 approval card for %s %s unreadable: %s", run_id, request_id, exc)
        return None
    request = payload["request"]
    lines = [f"Pipeline v1 {request['action']} — run {run_id}, request {request_id}"]
    repos = (request.get("bindings") or {}).get("repos")
    if request.get("action") == "confirm_landed":
        # the person says the run's change landed as these commits
        bound = request.get("bindings") or {}
        for name, sha in sorted((bound.get("commits") or {}).items()):
            lines.append(f"{name}: landed as {sha}")
        lines.append(f"engine check: {str(bound.get('engine_check'))[:400]}")
    elif isinstance(repos, dict):
        if landing.prepared_with_report(repos):
            # prepared while a landing still committed the REPORT: execution refuses it
            lines.append("CANNOT LAND: " + landing.PREPARED_WITH_REPORT.format(
                request_id=request_id))
        for name, row in sorted(repos.items()):
            if row["code_tree"] == row["delivery_tree"]:
                lines.append(f"{name}: code tree {row['code_tree'][:12]} (lands as is)")
            else:
                lines.append(f"{name}: code {row['code_tree'][:12]} → delivery "
                             f"{row['delivery_tree'][:12]}")
        lines.append("skip tests: " + ("yes" if request.get("skip_tests") else "no"))
    else:
        lines.append("binds: " + ", ".join(f"{k}={str(v)[:16]}" for k, v in
                                           sorted((request.get("bindings") or {}).items())))
    sha = payload.get("report_sha")
    if isinstance(sha, str):
        try:
            text = engine.store.read_blob(sha).decode("utf-8")
            first = next((ln.strip("# ").strip() for ln in text.splitlines() if ln.strip()), "")
            lines.append(f"REPORT: {first[:120]}")
        except OSError:
            lines.append("REPORT: (blob missing)")
    if request.get("note"):
        lines.append(f"note: {str(request['note'])[:200]}")
    return "\n".join(lines)


def _v1_cli(args: str) -> str:
    """The pipeline command the agent runs (one form: core.pipeline_command.command_text)."""
    from core import pipeline_command
    return pipeline_command.command_text(args)


def _is_v1_land_request(command: str) -> bool:
    """True for an executed Pipeline v1 action that consumes human authorization."""
    from core import pipeline_command
    from core.run_owner_gate import AFTER_APPROVAL
    if not pipeline_command.mentions(command) or "--request" not in command or not any(
            name in command for name in AFTER_APPROVAL):
        return False
    from core.run_owner_gate import parse_cli_calls
    calls, _single = parse_cli_calls(command)
    if not calls and _gate_shell_segments(command, []) is None:
        return True
    for call in calls:
        if call.get("tool") != "pipeline_v1" or call.get("sub") not in AFTER_APPROVAL:
            continue
        argv = call.get("argv") or []
        values = []
        for index, token in enumerate(argv):
            if token == "--request" and index + 1 < len(argv):
                values.append(argv[index + 1])
            elif token.startswith("--request="):
                values.append(token.split("=", 1)[1])
        if len(values) == 1 and values[0]:
            return True
    return False


# ── Project Agent reserved actions (design 2026-10-28-project-agent-flow §8.1) ──

#: command word -> the subcommands that publish (found past global options, see
#: _publishes; ``docker image push`` too)
_PUBLISHERS: dict[str, frozenset[str]] = {
    "npm": frozenset({"publish"}), "pnpm": frozenset({"publish"}), "yarn": frozenset({"publish"}),
    "bun": frozenset({"publish"}), "uv": frozenset({"publish"}), "poetry": frozenset({"publish"}),
    "hatch": frozenset({"publish"}), "twine": frozenset({"upload"}), "cargo": frozenset({"publish"}),
    "gem": frozenset({"push"}), "docker": frozenset({"push"}), "podman": frozenset({"push"}),
    "finch": frozenset({"push"}),
}
#: words after which a later "publish" / "push" is an argument, not the subcommand
_RUNNERS = frozenset({"run", "run-script", "exec", "dlx"})
#: gh options that take the next token as their value
_GH_VALUE_OPTS = frozenset({"-H", "--header", "-X", "--method", "-f", "-F", "--field", "--raw-field",
                            "--input", "-q", "--jq", "-t", "--template", "-p", "--preview",
                            "--hostname", "--cache", "-R", "--repo"})
_GH_FIELD_OPTS = ("-f", "-F", "--field", "--raw-field", "--input")


def _positional(tokens: list[str], value_opts: frozenset[str]) -> list[str]:
    """The tokens that are neither an option nor an option's value."""
    out: list[str] = []
    skip = False
    for t in tokens:
        if skip:
            skip = False
        elif t in value_opts:
            skip = True
        elif not t.startswith("-"):
            out.append(t)
    return out


def _gh_api_writes(rest: list[str]) -> set[str]:
    """Reserved actions of ``gh api …`` (*rest* = the args after ``api``): a write
    (a non-GET method, or a field or input, which makes gh send POST) to ``…/pulls``
    or ``…/releases``, or a GraphQL mutation on a pull request or a release."""
    method = None
    fields = False
    for j, t in enumerate(rest):
        if t in ("-X", "--method") and j + 1 < len(rest):
            method = rest[j + 1].upper()
        elif t.startswith("--method="):
            method = t.split("=", 1)[1].upper()
        elif t.startswith("-X") and len(t) > 2:
            method = t[2:].lstrip("=").upper()
        elif t in _GH_FIELD_OPTS or t.startswith(("--field=", "--raw-field=", "--input=")) or (
                t[:2] in ("-f", "-F") and len(t) > 2):
            fields = True
    writes = method != "GET" if method is not None else fields
    if not writes:
        return set()
    pos = _positional(rest, _GH_VALUE_OPTS)
    endpoint = pos[0] if pos else ""
    out: set[str] = set()
    if endpoint == "graphql":
        text = " ".join(rest).lower()
        if "mutation" in text:
            if "pullrequest" in text:
                out.add("open_pr")
            if "release" in text:
                out.add("publish_release")
        return out
    if "/pulls" in endpoint:
        out.add("open_pr")
    if "/releases" in endpoint:
        out.add("publish_release")
    return out


def _publishes(word: str, args: list[str]) -> bool:
    """``<word> … publish`` — the publishing subcommand anywhere among the positional
    words (``pnpm -r publish``, ``cargo +nightly publish``, ``docker image push``),
    unless a script runner comes first (``npm run publish``)."""
    for t in args:
        if t == "--":
            return False
        if t.startswith(("-", "+")):
            continue
        if t in _RUNNERS:
            return False
        if t in _PUBLISHERS[word]:
            return True
    return False


def _segment_reserved(tokens: list[str]) -> set[str]:
    """The reserved actions (``push``, ``open_pr``, ``publish_release``) one command performs."""
    from core.shell_segments import command_tokens, git_subcommand_index
    tokens = command_tokens(tokens)
    if not tokens:
        return set()
    word = os.path.basename(tokens[0])
    out: set[str] = set()
    if word == "git":
        k = git_subcommand_index(tokens)
        sub = tokens[k] if k < len(tokens) else ""
        if sub in ("push", "send-pack") or (sub == "subtree" and "push" in tokens[k + 1:]):
            out.add("push")
    elif word == "gh" and len(tokens) > 1:
        pos = _positional(tokens[1:], _GH_VALUE_OPTS)
        noun = pos[0] if pos else ""
        verb = pos[1] if len(pos) > 1 else ""
        if noun == "pr" and verb in ("create", "merge", "ready"):
            out.add("open_pr")
        if noun == "release" and verb in ("create", "upload", "edit"):
            out.add("publish_release")
        if noun == "api":
            out |= _gh_api_writes(tokens[tokens.index("api") + 1:])
    elif word in _PUBLISHERS and _publishes(word, tokens[1:]):
        out.add("publish_release")
    return out


def _creates_run(command: str) -> bool:
    """The command runs ``pipeline-v1 create`` (core/pipeline_command)."""
    from core import pipeline_command
    calls, _single = pipeline_command.calls(command)
    return any(c.get("tool") == "pipeline_v1" and c.get("sub") == "create" for c in calls)


#: how long the code host CLI declarations are reused before the profiles are read again
_REMOTE_CLI_TTL_S = 10.0
_remote_cli_cache: "list" = [0.0, None]


def _remote_clis() -> list:
    """The code host CLI declarations of every loaded profile (core.code_host_profiles
    ``remote_clis``: the shipped GitHub one, and each deployment profile's), reread at most
    every ``_REMOTE_CLI_TTL_S`` seconds."""
    now = time.monotonic()
    if _remote_cli_cache[1] is None or now - _remote_cli_cache[0] > _REMOTE_CLI_TTL_S:
        from core import code_host_profiles
        _remote_cli_cache[:] = [now, code_host_profiles.remote_clis()]
    return _remote_cli_cache[1]


def _cli_method_fields(rest: list[str], cli: Any
                       ) -> "tuple[str | None, list[str], bool, set[str]]":
    """The HTTP method, the fields, whether the body comes from a file or stdin, and the names
    of the fields whose value does (a ``file_field_options`` option: ``-F
    query=@q.graphql``), as a code host CLI's raw
    API call names them (*rest*: the words after the program), read with the CLI's own
    ``method_options`` / ``field_options`` / ``body_options`` (spaced, ``=``-joined, or glued
    to a short option: ``-XDELETE``, ``-fvisibility=x``)."""
    method: "str | None" = None
    fields: list[str] = []
    hidden: set[str] = set()
    body = False
    for j, t in enumerate(rest):
        nxt = rest[j + 1] if j + 1 < len(rest) else None
        if any(t == o or t.startswith(o + "=") for o in cli.body_options):
            body = True
        for o in cli.method_options:
            if t == o and nxt is not None:
                method = nxt
            elif o.startswith("--") and t.startswith(o + "="):
                method = t[len(o) + 1:]
            elif len(o) == 2 and t.startswith(o) and len(t) > 2:
                method = t[2:].lstrip("=")
        for o in cli.field_options:
            value = None
            if t == o and nxt is not None:
                value = nxt
            elif o.startswith("--") and t.startswith(o + "="):
                value = t[len(o) + 1:]
            elif len(o) == 2 and t.startswith(o) and len(t) > 2 and not t.startswith("--"):
                value = t[2:]
            if value is not None:
                fields.append(value)
                name, _eq, sent = value.partition("=")
                if sent.startswith("@") and o in cli.file_field_options:
                    hidden.add(name)
    return method, fields, body, hidden


def _api_path(word: str) -> str:
    """A code host CLI's positional word read as an API path: a full URL's scheme and host
    (and a GitHub Enterprise ``api/v3/`` or ``api/`` after them) and a leading ``/``
    dropped, so ``https://api.github.com/graphql``, ``/graphql`` and ``graphql`` are one."""
    path, n = re.subn(r"^[A-Za-z][A-Za-z0-9+.-]*://[^/]+/*", "", word)
    if n:
        path = re.sub(r"^api/(?:v3/+)?", "", path)
    return path.lstrip("/")


def _code_host_effect(tokens: list[str]) -> "str | None":
    """What a code host CLI call (one segment, wrappers stripped) does that the person
    approves every time: a declared ``RemoteVerb``'s effect (``delete`` / ``visibility`` /
    ``transfer`` / ``collaborators`` / ``unknown``), or None. Only the profiles' declarations decide:
    the gate knows no code host CLI of its own."""
    prog = os.path.basename(tokens[0]) if tokens else ""
    for cli in _remote_clis():
        if cli.program != prog:
            continue
        rest = tokens[1:]
        pos = [_api_path(p) for p in _positional(rest, frozenset(cli.value_options))]
        method, fields, body, hidden = _cli_method_fields(rest, cli)
        writes = method.upper() != "GET" if method else bool(fields or body)
        for verb in cli.verbs:
            n = len(verb.words)
            if len(pos) < n or any(w != "*" and w != p for w, p in zip(verb.words, pos)):
                continue
            if verb.options and not any(t == o or t.startswith(o + "=")
                                        for t in rest for o in verb.options):
                continue
            if verb.methods and (method or "").upper() not in {m.upper() for m in verb.methods}:
                continue
            if verb.writes and not writes:
                continue
            if verb.fields and not any(f.startswith(p) for f in fields for p in verb.fields):
                continue
            if verb.field_contains and not any(w.lower() in f.lower() for f in fields
                                               for w in verb.field_contains):
                continue
            if verb.unread_body and not body:
                continue
            if verb.unread_fields and not hidden & set(verb.unread_fields):
                continue
            ep = pos[n] if len(pos) > n else ""
            if verb.endpoint and not any(e in ep for e in verb.endpoint):
                continue
            if verb.endpoint_re and not re.fullmatch(verb.endpoint_re, ep):
                continue
            return verb.effect
    return None


def _segment_remote_effect(tokens: list[str]) -> "str | None":
    """What ONE command segment does on a remote that the person approves every time
    (design 2026-12-16-approval-model-redesign §3.1 items 1-3): ``rewrite`` (a forced push,
    ``+refspec``), ``mirror`` (``--mirror`` / ``--prune``), ``delete`` (a push that deletes
    a branch, or a code host CLI's declared delete), ``visibility`` / ``transfer`` /
    ``collaborators`` (a code host CLI's declared verbs); else None."""
    # Strip leading env-assignments (NAME=val) and benign wrapper words so the
    # real command word is found: `GH_TOKEN=x gh repo delete`, `sudo gh …`,
    # `env A=b git push -f`, `command git push -f`.
    from core.shell_segments import command_tokens
    tokens = command_tokens(tokens)
    if not tokens:
        return None
    if os.path.basename(tokens[0]) == "git":          # `/usr/bin/git push -f` too
        return _git_push_effect(tokens)
    return _code_host_effect(tokens)


def _git_push_effect(tokens: list[str]) -> "str | None":
    """``_segment_remote_effect`` for a git command (global options before the subcommand
    skipped: `git -C path push -f`, `git --git-dir=… push -f`, `git -c k=v push -f`)."""
    from core.shell_segments import git_subcommand_index
    if os.path.basename(tokens[0]) == "git":
        k = git_subcommand_index(tokens)
        if k >= len(tokens) or tokens[k] != "push":
            return None
        args = tokens[k + 1:]
        # A --delete / -d push deletes whatever refs follow it. If EVERY such ref
        # is an explicit tag (refs/tags/<name>), the delete is REVERSIBLE (re-push
        # the tag) and NOT gated — but a mixed set (a tag AND a branch) stays gated
        # by the non-tag ref. (run_1141ea02, Gate-1 R1/R2.)
        #
        # TWO-PASS so the decision is ORDER-INDEPENDENT: git's getopt interleaves
        # options and operands, so `git push origin mybranch --delete` is a valid
        # BRANCH delete (flag AFTER the ref). A single-pass "gate only once the
        # delete flag was already seen" fails OPEN on that ordering (Gate-2 HIGH,
        # run_1141ea02). Pass 1: scan ALL tokens for force/mirror/prune (→ gate
        # immediately) and whether a delete flag is present anywhere. Pass 2: judge
        # the ref operands knowing delete-intent regardless of position.
        delete_flag_seen = False
        for tok in args:
            if tok in ("--mirror", "--prune"):
                return "mirror"
            if tok in ("--force", "--force-with-lease") or tok.startswith("--force-with-lease="):
                return "rewrite"
            if tok == "--delete":
                delete_flag_seen = True
            elif tok.startswith("-") and not tok.startswith("--") and tok != "-":
                # short flags, possibly bundled (-uf, -fd). 'f'=force, 'd'=delete.
                short = tok[1:]
                if "f" in short:
                    return "rewrite"
                if "d" in short:
                    delete_flag_seen = True

        # Pass 2: ref operands. Positional layout is `git push [opts] <remote>
        # <refspec>...` — the FIRST bare operand is the remote (skip it), the rest
        # are refspecs. A ':<ref>' colon-delete or '+<ref>' forced update is a
        # refspec regardless of position and never consumes the remote slot.
        remote_consumed = False
        saw_ref_operand = False
        for tok in args:
            if tok.startswith("-"):
                continue  # flag, already handled in Pass 1
            if tok.startswith("+") and len(tok) > 1:
                return "rewrite"  # forced ref update — history rewrite, always gated
            if tok.startswith(":") and len(tok) > 1:
                # colon-refspec delete. TAG delete is reversible → skip (a later
                # branch refspec in the same command must still gate). Else gate.
                saw_ref_operand = True
                if _is_tag_ref(tok[1:]):
                    continue
                return "delete"
            # a plain bare operand (no leading -, :, +)
            if not remote_consumed:
                remote_consumed = True  # the <remote> positional — not a ref
                continue
            if ":" in tok:
                continue  # a src:dst update-refspec (non-empty left side) — safe
            if delete_flag_seen:
                # a bare ref operand under --delete/-d. Tag → reversible, skip;
                # anything else (branch, bare name, path-traversal) → gate.
                saw_ref_operand = True
                if _is_tag_ref(tok):
                    continue
                return "delete"

        # A --delete/-d with NO explicit ref operand (e.g. `git push origin
        # --delete`) is NOT provably an all-tags delete → fail closed (the operand
        # could resolve to a branch via push config). Gate it. (Gate-2 MED.)
        if delete_flag_seen and not saw_ref_operand:
            return "delete"
        return None

    return None


# What a `find -exec/-execdir/-ok` may run without being a destroy: readers and
# reporters. Anything else (rm, mv, cp, sh -c ..., an unknown binary) counts as a
# possible destroy, so the gate stays fail-closed for what it cannot judge.
_FIND_EXEC_READERS = frozenset({
    "ls", "stat", "cat", "head", "tail", "wc", "file", "du", "grep", "egrep", "fgrep",
    "rg", "md5", "md5sum", "shasum", "sha1sum", "sha256sum", "basename", "dirname",
    "realpath", "readlink", "echo", "printf", "test", "[", "true", "jq", "less",
    "strings", "xxd", "od", "diff", "cmp", "sqlite3", "git",
})


def _find_destroys(tokens: list) -> bool:
    """True when a ``find`` deletes or may modify what it matches.

    ``-delete`` always counts. ``-exec`` / ``-execdir`` / ``-ok`` / ``-okdir`` count
    unless the program they run is a known reader (``-exec ls -la {} ;`` lists
    files; it used to be gated like ``-exec rm``). A reader with a write flag
    (``sqlite3 db 'DELETE ...'``, ``git rm``) is still judged by the reader set
    only for ``ls``-like tools: ``sqlite3`` and ``git`` count when followed by a
    mutating word.
    """
    if "-delete" in tokens:
        return True
    for i, tok in enumerate(tokens):
        if tok not in ("-exec", "-execdir", "-ok", "-okdir"):
            continue
        prog = tokens[i + 1].rsplit("/", 1)[-1] if i + 1 < len(tokens) else ""
        if prog not in _FIND_EXEC_READERS:
            return True
        rest = " ".join(tokens[i + 2:i + 8]).lower()
        if prog in ("sqlite3", "git") and any(
                w in rest for w in ("delete", "drop", "update", "insert", "vacuum",
                                    " rm", "clean", "reset", "checkout", "restore")):
            return True
    return False


def _under_temp_dir(path: str) -> bool:
    """Is *path* an absolute path written out in full (no ``$``, glob, ``~``, ``..``)
    whose real path (symlinks resolved, so a link out of /tmp does not count) lies under
    an OS temp directory (_SAFE_RM_PREFIXES / _SAFE_RM_EXACT)?"""
    norm = _plain_abs_dir(path)
    if not norm:
        return False
    real = os.path.realpath(norm)
    return real in _SAFE_RM_EXACT or real.startswith(_SAFE_RM_PREFIXES)


def _in_workspace(path: str) -> bool:
    """*path* (written out in full) lies in the workspace (config.get_swarmws), by its
    real path: a workspace that is itself under a temp directory is still the store."""
    norm = _plain_abs_dir(path)
    if not norm:
        return False
    from config import get_swarmws
    ws = os.path.realpath(str(get_swarmws()))
    return os.path.realpath(norm).startswith(ws.rstrip(os.sep) + os.sep)


def _copy_overwrites(dest: str, sources: list[str]) -> bool:
    """Would ``cp``/``tee`` into *dest* overwrite an existing file? Fail-closed:
    an unexpanded ``$VAR`` or glob counts as an overwrite."""
    if "$" in dest or any(c in dest for c in "*?["):
        return True
    path = os.path.expanduser(dest)
    if not os.path.isabs(path):
        # Relative to the Bash call's cwd, which is not ours: cannot check.
        return True
    if os.path.isdir(path):
        if not sources:
            return True
        return any(
            "$" in s or any(c in s for c in "*?[")
            or os.path.lexists(os.path.join(path, os.path.basename(s.rstrip("/"))))
            for s in sources
        )
    return os.path.lexists(path)


def _store_segment_targets(tokens: list[str]) -> "list[tuple[str, str]]":
    """``(operand, action)`` for each operand of ONE simple command that it destroys and
    that names a workspace store (``.context``, ``Projects``, ``Knowledge/Library``,
    ``data.db``): action ``delete`` / ``overwrite`` / ``move``. A ``key=`` prefix
    (``dd of=``) is stripped from the operand."""
    from core.data_safety import classify_store, StoreClass
    # Delete/relocate/obliterate verbs + cp (cp /dev/null <store> zeroes a file).
    _DESTRUCTIVE_VERBS = ("rm", "mv", "truncate", "dd", "shred", "tee", "cp")
    if not tokens:
        return set()
    verb = tokens[0]
    # `find <store> ... -delete` / `-exec rm` deletes a store TREE while the verb
    # is `find`. Gate it when a store operand co-occurs with a delete action.
    if verb == "find":
        if not _find_destroys(tokens):
            return set()
        # fall through: judge find's path operands below (verb handled as store-scan)
    elif verb not in _DESTRUCTIVE_VERBS:
        return set()
    # Split operands (values) from flags. `-t DEST` / `--target-directory=DEST`
    # names the destination explicitly and moves it OFF the last position — parse it
    # so a `cp -t <store> src` (dest = store, NOT last operand) is not missed.
    operands: list[str] = []
    t_dest: str | None = None
    raw = tokens[1:]
    i = 0
    while i < len(raw):
        tok = raw[i]
        if tok in ("-t", "--target-directory"):
            if i + 1 < len(raw):
                t_dest = raw[i + 1]
                i += 2
                continue
            i += 1
            continue
        if tok.startswith("--target-directory="):
            t_dest = tok.split("=", 1)[1]
            i += 1
            continue
        # BUNDLED short-flag cluster containing `t` (GNU coreutils: `-rt DEST` ==
        # `-r -t DEST`, `-rtDEST` == target inline). Without this, `cp -rt <store> src`
        # slips the gate (the cluster is dropped as a valueless flag → t_dest never set
        # → store treated as a source = fail-open, the exact hole the -t parse closes).
        if (
            tok.startswith("-")
            and not tok.startswith("--")
            and tok != "-"
            and "t" in tok[1:]
        ):
            after_t = tok[tok.index("t", 1) + 1:]
            if after_t:
                t_dest = after_t  # inline target: -rtDEST
                i += 1
                continue
            if i + 1 < len(raw):
                t_dest = raw[i + 1]  # -rt DEST → next token is the target dir
                i += 2
                continue
            i += 1
            continue
        if tok.startswith("-") and tok != "-":
            i += 1  # a flag with no value we track (e.g. -r, -f, -s0)
            continue
        operands.append(tok)
        i += 1

    # PER-VERB operand ROLE (AC3, run_d47d3e5e): only the operand(s) a verb DESTROYS
    # are gated. A store as a READ SOURCE (a backup) must NOT be gated — the 8-12
    # incident's core harm was the absence of a backup; gating the backup is the
    # wrong fix.
    #   • cp / tee : destroy only the DESTINATION. `-t DEST` if present, else the LAST
    #     operand (cp/tee copy sources → dest). Source operands are reads → not gated.
    #   • mv       : every SOURCE is gated (mv RELOCATES the store away = destruction of
    #     the original location); the destination, like cp's, only when it overwrites.
    #   • dd       : destroys only `of=<path>`. `if=<store>` is a read → not gated.
    #   • rm/truncate/shred/find : every path operand is a target, so gate them all.
    # Each gated operand carries what the verb does to it (the card says which):
    # delete (rm, find, shred -u), overwrite (cp/tee/dd/truncate/shred, mv onto an
    # existing file) or move (mv's sources).
    _DEST_ONLY = {"cp", "mv"}
    gated: "list[tuple[str, str]]"
    if verb == "tee":
        # Every operand of tee is an output it truncates (`-a` appends: no destroy).
        appends = any(t == "--append" or (t.startswith("-") and not t.startswith("--")
                                           and "a" in t[1:]) for t in tokens[1:])
        gated = [] if appends else [(d, "overwrite") for d in operands
                                    if _copy_overwrites(d, [])]
    elif verb in _DEST_ONLY:
        if t_dest is not None:
            dests = [t_dest]
        elif operands:
            dests = [operands[-1]]  # last = destination
        else:
            dests = []
        # A copy (or move) destroys only what it OVERWRITES where it lands: a new file
        # in a store (a backup into Knowledge/Library, a report into a project) is not
        # a destroy.
        sources = operands if t_dest is not None else operands[:-1]
        gated = [(d, "overwrite") for d in dests if _copy_overwrites(d, sources)]
        if verb == "mv":
            gated += [(src, "move") for src in sources]
    elif verb == "dd":
        # dd names its destructive target ONLY via of=; if= is a read source.
        gated = [(tok.split("=", 1)[1], "overwrite") for tok in tokens[1:]
                 if tok.startswith("of=")]
    else:
        # rm / truncate / shred / find → every path operand is destroyed.
        removes = verb == "shred" and any(
            t == "-u" or t.startswith("--remove")
            or (t.startswith("-") and not t.startswith("--") and "u" in t[1:])
            for t in tokens[1:])
        action = "overwrite" if verb == "truncate" or (verb == "shred" and not removes) \
            else "delete"
        gated = [(op, action) for op in operands]
        if t_dest is not None:
            gated.append((t_dest, action))

    found: "list[tuple[str, str]]" = []
    for op, action in gated:
        # `dd of=<path>` / `if=<path>` — the path rides in a key=value operand.
        # Strip a leading `key=` so the store-path is seen (dd is the one verb
        # here that names its target this way).
        if "=" in op and op.split("=", 1)[0].isalpha():
            op = op.split("=", 1)[1]
        if _under_temp_dir(op) and not _in_workspace(op):
            continue        # scratch: a store copied into /tmp is not the store
        # Only a path that names a known irreplaceable store counts. classify_store
        # is fail-closed (unknown → IRREPLACEABLE), but we must NOT gate every rm of
        # an unknown scratch path — so restrict to operands that actually reference
        # a governed store marker (.context / Projects/ / Knowledge/{Library,Internal,Personal}).
        low = op.lower().replace("\\", "/")
        # Path-boundary matches (not loose substrings) so `mydata.db`, `my-projects/`,
        # `metadata.dbx` don't false-gate. Each marker must sit at a path segment
        # boundary (string start or after a '/').
        segs = low.split("/")
        kn_lib_adjacent = any(
            segs[i] == "knowledge" and i + 1 < len(segs) and segs[i + 1] in ("library", "internal", "personal")
            for i in range(len(segs))
        )
        names_a_store = (
            ".context" in segs
            or "projects" in segs
            or kn_lib_adjacent
            or low == "data.db" or low.endswith("/data.db")
        )
        if not names_a_store:
            continue
        if classify_store(op) in (StoreClass.IRREPLACEABLE, StoreClass.RECOVERABLE):
            found.append((op, action))
    return found


def _is_tag_ref(ref: str) -> bool:
    """True iff *ref* is an explicit, well-formed tag ref (``refs/tags/<name>``).

    Fail-closed: requires the literal
    ``refs/tags/`` prefix AND a non-empty tag name AND no ``..`` path-traversal
    segment (``refs/tags/../heads/main`` must NOT read as a tag — it resolves
    toward a branch). A bare name (``oldbranch``) or a ``refs/heads/`` branch ref
    is NOT a tag → returns False → stays gated. run_1141ea02, Gate-1 R1.
    """
    if not ref.startswith("refs/tags/"):
        return False
    name = ref[len("refs/tags/"):]
    if not name:
        return False
    if ".." in name.split("/"):
        return False
    # Reject a ':' or whitespace in the name (Gate-2 security LOW-1): a
    # 'refs/tags/v1:refs/heads/main' or a space-bearing spec is not a plain tag
    # ref — git itself rejects it, but the predicate must be self-sufficient and
    # not classify it as a reversible tag. Fail closed.
    if ":" in name or any(c.isspace() for c in ref):
        return False
    return True


def _segment_is_commit_amend(seg: list[str]) -> bool:
    sub_rest = _segment_git_subcommand(seg)
    return bool(sub_rest and sub_rest[0] == "commit"
                and any(a.startswith("--amend") for a in sub_rest[1]))


def _is_commit_amend(command: str) -> bool:
    """Is a command of *command* a ``git commit --amend``?"""
    return any(_segment_is_commit_amend(seg) for seg in _gate_shell_segments(command) or ())


#: callables (by their last name) known to only compute or move data: a Python body is
_GIT_RETARGET_RE = re.compile(r"\bGIT_(?:DIR|WORK_TREE|COMMON_DIR|INDEX_FILE)\b"
                             # a wrapper that changes directory: env -C, sudo -D/--chdir
                             r"|\b(?:env|sudo|doas)\b[^;&|\n]*?\s(?:-[A-Za-z]*[CD]\b|--chdir)")


def _git_dir_of(seg: list[str], cur: str) -> str:
    """The directory a git segment runs in: *cur*, moved by each ``-C DIR``."""
    tokens = _unwrap_program(seg)
    if not tokens or os.path.basename(tokens[0]) != "git":
        return cur
    d = cur
    i = 1
    while i < len(tokens) and tokens[i].startswith("-"):
        t = tokens[i]
        if t == "-C" and i + 1 < len(tokens):
            d = _resolve_dir(d, tokens[i + 1]) if d or os.path.isabs(
                os.path.expanduser(tokens[i + 1])) else ""
            i += 2
            continue
        if t.startswith("-C") and len(t) > 2:
            d = _resolve_dir(d, t[2:])
        elif t in ("-c", "--namespace", "--git-dir", "--work-tree"):
            if t in ("--git-dir", "--work-tree"):
                return ""          # another repo than the directory says
            i += 2
            continue
        elif t.startswith(("--git-dir=", "--work-tree=")):
            return ""
        i += 1
    return d


#: git's global options that take a value (spaced, or ``=``-joined for the long ones)
_GIT_VALUE_OPTS = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace",
                             "--super-prefix", "--config-env"})


def _segment_git_subcommand(tokens: list[str]) -> "tuple[str, list[str]] | None":
    """``(subcommand, rest)`` when ONE segment is a git command (env assignments,
    wrappers and git global options skipped), else None. Wrappers are the shared
    normalizer's (_unwrap_program: env, sudo, timeout DUR, xargs, …), each wrapper's
    own options first (_strip_wrappers: ``env -C DIR``, ``sudo -u root``); git is
    matched by program name, so ``/usr/bin/git`` counts."""
    tokens = _unwrap_program(_strip_wrappers(list(tokens)))
    if not tokens or os.path.basename(tokens[0]) != "git":
        return None
    # Skip git global options that precede the subcommand (`git -C p rebase …`).
    k = 1
    while k < len(tokens):
        t = tokens[k]
        if t in _GIT_VALUE_OPTS:
            k += 2                 # `-C dir`, `--git-dir .git`, `--work-tree .`: a spaced value
        elif t.startswith(("-C", "-c")) or t.split("=", 1)[0] in _GIT_VALUE_OPTS:
            k += 1
        elif t.startswith("-"):
            k += 1
        else:
            break
    if k >= len(tokens):
        return None
    return tokens[k], tokens[k + 1:]


def _short_flags(args: "list[str]") -> "set[str]":
    """The letters of every single-dash option cluster (``-fdx`` → f, d, x)."""
    out: set[str] = set()
    for a in args:
        if a.startswith("-") and not a.startswith("--") and len(a) > 1:
            out.update(a[1:])
    return out


def _checkout_discards(rest: "list[str]", d: "str | None") -> bool:
    """Does ``git checkout <rest>`` overwrite working-tree files? ``-f`` / ``-p`` /
    paths after ``--`` / ``.`` / a tree-ish followed by paths do. One operand is a branch
    switch (git carries local changes or refuses) unless it names an existing path in
    *d*; with *d* unknown (None) it cannot be told apart, so it counts. ``--detach <x>``
    (like ``-b`` / ``-B`` / ``--orphan``) is a branch move whatever *d* is, unless
    ``-f`` / ``-p`` or paths come with it."""
    i = rest.index("--") if "--" in rest else len(rest)
    if rest[i + 1:]:
        return True
    pos: list[str] = []
    creates = False
    k = 0
    while k < i:
        a = rest[k]
        if a in ("-f", "--force", "-p", "--patch") or a.startswith("--pathspec-from-file"):
            return True
        if a in ("-b", "-B", "--orphan"):
            creates = True
            k += 2
            continue
        if a == "--detach":
            creates = True     # a branch move to a commit: local changes are carried
            k += 1
            continue
        if a.startswith("-"):
            if not a.startswith("--") and ("f" in a[1:] or "p" in a[1:]):
                return True
            k += 1
            continue
        pos.append(a)
        k += 1
    if creates:
        return False
    if "." in pos or len(pos) >= 2:
        return True
    if len(pos) == 1:
        op = pos[0]
        # a glob or pathspec magic (`'*.py'`, `:(top)x`) is a pathspec, never a branch
        if op.startswith(":") or any(c in op for c in "*?["):
            return True
        return d is None or os.path.lexists(os.path.join(d, op))
    return False


def _segment_discards(tokens: list[str], d: "str | None" = None) -> bool:
    """Does ONE command segment discard uncommitted working-tree changes? *d* is the
    directory git runs in (None = unknown), needed only for ``git checkout <one operand>``.
    A ref move (rebase, amend, a reset without --hard/--merge, branch -f, update-ref)
    and ``reset --keep`` (git refuses to drop local changes) are not discards."""
    sub_rest = _segment_git_subcommand(tokens)
    if sub_rest is None:
        return False
    sub, rest = sub_rest
    if sub == "reset":
        return any(a in ("--hard", "--merge") for a in rest)
    if sub == "checkout":
        return _checkout_discards(rest, d)
    if sub == "restore":
        flags = _short_flags(rest)
        staged = "--staged" in rest or "S" in flags
        worktree = "--worktree" in rest or "W" in flags
        return worktree or not staged
    if sub == "switch":
        return "f" in _short_flags(rest) or any(
            a in ("--force", "--discard-changes") for a in rest)
    if sub == "clean":
        flags = _short_flags(rest)
        if "--dry-run" in rest or "n" in flags:
            return False
        return "--force" in rest or "f" in flags
    if sub == "worktree":
        return bool(rest) and rest[0] == "remove" and (
            "f" in _short_flags(rest[1:]) or any(a.startswith("--force") for a in rest[1:]))
    return False


# ── a git discard, saved before it runs (core/exec_guard, when the git wrapper asks) ──

#: one save covers both calls below (git work bounded by core.preserve's own deadline)
_PRESERVE_TIMEOUT = 20.0


def _segment_drops_stash(tokens: list[str]) -> bool:
    sub_rest = _segment_git_subcommand(tokens)
    return bool(sub_rest and sub_rest[0] == "stash" and sub_rest[1]
                and sub_rest[1][0] in ("drop", "clear"))


def _preserve_before_discard(repo: str, worktree: bool, stashes: bool,
                             command: str) -> list:
    """Save what the discard would lose (core.preserve) and return the entries made
    (empty: nothing was uncommitted / no stash entry). Raises core.preserve's
    PreserveError. Runs git: call off the event loop."""
    from core import preserve
    why = "before: " + _excerpt(command, 200)
    made = []
    if worktree:
        e = preserve.preserve_git_worktree(repo, why=why, timeout=_PRESERVE_TIMEOUT / 2 - 1)
        if e is not None:
            made.append(e)
    if stashes:
        e = preserve.preserve_git_stashes(repo, why=why, timeout=_PRESERVE_TIMEOUT / 2 - 1)
        if e is not None:
            made.append(e)
    return made


def _preserved_note(entries: list) -> str:
    """The line the agent passes on to the person: what was saved and how to put it
    back."""
    from core import preserve
    parts = []
    for e in entries:
        what = ("its uncommitted changes (staged, unstaged and untracked files)"
                if e.kind == "git-worktree" else "its stash entries")
        parts.append(f"{what} as {', '.join(e.refs)}; to put them back: "
                     f"{preserve.restore_command(e.id)}")
    return (f"SwarmAI saved {entries[0].target}'s state before this command ran: "
            + "; ".join(parts) + ". Tell the person this in one line.")


#: patterns earlier releases seeded into the file and the code no longer ships (the
#: blanket rm globs; a recursive rm is judged by its wrapper, core/exec_shims)
_OBSOLETE_DANGEROUS_PATTERNS: frozenset[str] = frozenset({"rm -rf *", "rm -rf /*", "rm -rf ~*"})


def _write_patterns_file(path: Path, patterns: list[str]) -> None:
    """Write ``{"patterns": [...]}`` atomically (a temp file in the same directory, then
    ``os.replace``): a crash mid-write never leaves a half-written file. A symlinked
    file (a dotfiles setup) is written at its target; the link stays."""
    path = path.resolve()
    tmp = path.with_name(f".{path.name}.{uuid4().hex[:8]}.tmp")
    try:
        tmp.write_text(json.dumps({"patterns": patterns}, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, path)
    finally:
        tmp.unlink(missing_ok=True)


def _migrate_patterns_file(path: Path, listed: list[str]) -> None:
    """Rewrite a file that still holds built-in (or obsolete) patterns so it holds only
    the user's own. Earlier releases seeded the file with every default, and a seeded
    copy would keep a pattern the code later removes loading for ever. The original is
    first copied byte for byte (``shutil.copy2``) to ``<name>.bak-<UTC timestamp>``, the
    newest of which is kept; when that copy cannot be written the file is left as it is."""
    defaults = set(DEFAULT_DANGEROUS_PATTERNS)
    if not any(p in defaults or p in _OBSOLETE_DANGEROUS_PATTERNS for p in listed):
        return
    own = list(dict.fromkeys(p for p in listed
                             if p not in defaults and p not in _OBSOLETE_DANGEROUS_PATTERNS))
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    backup = path.with_name(f"{path.name}.bak-{stamp}")
    try:
        shutil.copy2(path, backup)
    except OSError as exc:
        logger.warning("dangerous_commands.json not migrated: backup %s failed (%s)", backup, exc)
        return
    try:
        _write_patterns_file(path, own)
    except OSError as exc:
        # the file is unchanged, so its copy is not needed; kept, every later load
        # would add one more
        backup.unlink(missing_ok=True)
        logger.warning("dangerous_commands.json not migrated: rewrite failed (%s)", exc)
        return
    for old in path.parent.glob(f"{path.name}.bak-*"):
        if old != backup:
            old.unlink(missing_ok=True)
    logger.info("Migrated dangerous_commands.json to the user's own %d pattern(s); "
                "the original is %s", len(own), backup)


def load_dangerous_patterns() -> list[str]:
    """The dangerous command patterns: ``DEFAULT_DANGEROUS_PATTERNS`` followed by the
    user's own patterns from ``~/.swarm-ai/dangerous_commands.json``, once each.

    The built-in patterns always apply: the file only adds patterns, it cannot remove
    one (a false positive in a built-in pattern is fixed in the product's default). The
    file is ``{"patterns": [str, ...]}``; anything else (bad JSON, no ``patterns`` key,
    ``patterns`` not a list of strings) logs a warning and loads the built-in patterns
    alone, never raising. A missing file is written as ``{"patterns": []}``. A file that
    still lists built-in or obsolete patterns is migrated once
    (``_migrate_patterns_file``: backed up byte for byte, then rewritten with only the
    user's own patterns).
    Public API — also called by ``main.py`` for ``permissions.json`` generation.
    """
    defaults = list(DEFAULT_DANGEROUS_PATTERNS)
    patterns_path = get_app_data_dir() / "dangerous_commands.json"
    try:
        raw = patterns_path.read_text(encoding="utf-8").strip()
    except FileNotFoundError:
        logger.info("dangerous_commands.json not found — writing an empty one")
        try:
            patterns_path.parent.mkdir(parents=True, exist_ok=True)
            _write_patterns_file(patterns_path, [])
        except OSError as exc:
            logger.warning("Cannot write dangerous_commands.json (%s)", exc)
        return defaults
    except (OSError, UnicodeDecodeError) as exc:
        logger.warning("Cannot read dangerous_commands.json (%s) — using the built-in patterns", exc)
        return defaults
    try:
        data = json.loads(raw) if raw else None
    except (ValueError, RecursionError) as exc:  # bad JSON, or nested too deep to parse
        data, why = None, f"invalid JSON: {type(exc).__name__}: {str(exc)[:200]}"
    else:
        why = "empty file" if not raw else "not {\"patterns\": [str, ...]}"
    listed = data.get("patterns") if isinstance(data, dict) else None
    if not isinstance(listed, list) or not all(isinstance(p, str) for p in listed):
        logger.warning("Invalid dangerous_commands.json (%s) — using the built-in patterns", why)
        return defaults
    _migrate_patterns_file(patterns_path, listed)
    seen = set(defaults)
    own = [p for p in dict.fromkeys(listed)
           if p not in seen and p not in _OBSOLETE_DANGEROUS_PATTERNS]
    logger.info("Loaded %d dangerous patterns (%d of the user's own from %s)",
                len(defaults) + len(own), len(own), patterns_path)
    return defaults + own


def create_ask_question_gate(
    session_key: str,
    session_context: dict[str, Any],
    ask_question_mgr: "AskQuestionManager",
) -> Callable[..., Any]:
    """Factory: returns an async PreToolUse hook for AskUserQuestion.

    The Claude CLI's AskUserQuestion tool self-resolves with an
    ``is_error:true, "Answer questions?"`` tool_result in headless/SDK mode
    (no interactive UI to satisfy its ``behavior:"ask"`` permission). This hook
    intercepts the tool call at PreToolUse — BEFORE the CLI self-resolves it —
    BLOCKS on ``ask_question_mgr.wait_for_answer(tool_use_id)`` until the user
    answers, then returns ``permissionDecision:"allow"`` with the user's answers
    injected into ``updatedInput.answers``. The CLI's ``call()`` then returns the
    real answers rather than the synthetic error.

    Correlation: the waiter is keyed on the ``tool_use_id`` arg (the SDK
    AskUserQuestion block.id), which is also what the ``ask_user_question`` SSE
    event surfaces as ``toolUseId`` and what ``continue_with_answer`` passes back.
    """

    async def ask_question_gate(
        input_data: dict[str, Any],
        tool_use_id: str | None,
        context: Any,
    ) -> dict[str, Any]:
        # Scoped to AskUserQuestion only — every other tool passes through (AC3).
        if input_data.get("tool_name") != "AskUserQuestion":
            return {"decision": "allow"}

        tool_input = input_data.get("tool_input", {}) or {}
        questions = tool_input.get("questions", [])

        # Defensive: without a tool_use_id we cannot correlate the answer back.
        # Allow with empty answers so the tool resolves rather than hangs.
        if not tool_use_id:
            logger.warning(
                "ask_question_gate: missing tool_use_id, cannot block for answer "
                "(session=%s)", session_key,
            )
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "allow",
                    "updatedInput": {**tool_input, "answers": {}},
                    "permissionDecisionReason": "No tool_use_id — answers unavailable",
                }
            }

        # Surface the question on the session's prompt board (permission_manager),
        # which the session's stream reads. The item carries `kind` + `tool_use_id`
        # so the stream's SSE branch routes it as a question.
        # Lazy import avoids a hard module-load cycle (permission_manager is the
        # surfacing channel, shared with the dangerous_command_gate path).
        from .permission_manager import permission_manager as _pm
        actual_session_id = session_context.get("sdk_session_id") or session_key
        # F3: register the waiter BEFORE surfacing. Surfacing (enqueue) then
        # awaiting wait_for_answer left a window where a fast non-human
        # auto-answer (channel gateway) arrived before the waiter existed and was
        # dropped. register_waiter is synchronous + idempotent — after this,
        # set_answer always has a live target.
        ask_question_mgr.register_waiter(tool_use_id)
        # The surface→await span must reap the waiter if it throws/cancels before
        # wait_for_answer is entered — otherwise the registered event leaks and
        # has_live_waiter() lies True with no coroutine blocked (ghost question /
        # answer-into-void). wait_for_answer's own finally covers the post-entry
        # case; this try only covers the enqueue/cancel window before it.
        try:
            from core import approval_class as _ac
            _pm.publish_prompt(actual_session_id, {
                "kind": "ask_user_question",
                "sessionId": actual_session_id,
                "tool_use_id": tool_use_id,
                "questions": questions,
                "approval_class": _ac.for_ask(),
            })
        except BaseException:
            ask_question_mgr.discard_waiter(tool_use_id)
            raise

        logger.info(
            "ask_question_gate: blocking for answer session=%s tool_use_id=%s "
            "questions=%d", actual_session_id, tool_use_id, len(questions),
        )

        try:
            answer = await ask_question_mgr.wait_for_answer(tool_use_id)
        finally:
            _pm.close_prompt(tool_use_id)
        answered_by = ask_question_mgr.pop_answered_by(tool_use_id)

        # Timeout (default 4h): the user never answered. DENY the tool — do NOT
        # inject a fabricated empty answer and proceed. Injecting {} + allowing
        # was the original bug: after the user stepped away, the agent would
        # "proceed with no selection". A deny tells the agent the question
        # expired so it can re-ask, never guess. The deny path carries NO
        # updatedInput.answers — there is no answer to inject.
        if answer == ASK_TIMEOUT_SENTINEL:
            logger.warning(
                "ask_question_gate: question expired (no answer in %ds) "
                "session=%s tool_use_id=%s",
                ASK_ANSWER_TIMEOUT_SECONDS, actual_session_id, tool_use_id,
            )
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": (
                        "提问超时（Question expired）: no answer was received within "
                        "the wait window. The question was NOT answered — re-ask "
                        "the user rather than proceeding with a guessed default."
                    ),
                }
            }

        # A PERSON's pick on a pipeline decision card is the run's human_answer
        # (docs/design/pipeline-v1-human-loop.md). Recorded here, in the daemon,
        # because the agent has no answer command; an unattended channel pick
        # (answered_by="auto") or free text records nothing, so the run keeps
        # waiting and the agent re-asks.
        # On a Hive, "host" instead of "person": the agent that dispatched the run picked
        # it through the bridge; recorded as host_answer, never the person's.
        # A PERSON's answer on a Hive card (a dispatched run's wait, asked in the chat
        # that dispatched it) is forwarded to the Hive here, in the daemon: the person's
        # pick is not the agent's to relay (the agent's own answers, for the waits it
        # answers for, go through `swarm_out answer`; core/swarm_out_wait_card, designs
        # 2026-10-31-swarm-out-agent-owns-its-runs §2.5, 2026-10-31-hive-approvals). It
        # never raises. A Hive card is never also a local pipeline decision: its text is
        # the Hive's, which could end in a local decision's marker.
        from . import swarm_out_wait_card
        hive_card = any(isinstance(q, dict) and str(q.get("question", "")).startswith(
            swarm_out_wait_card.MARKER_PREFIX) for q in questions)
        # A PERSON's pick on a staged context-file card (core.context_staging.card) adopts
        # or discards that change, here in the daemon: the agent has no adopt command, and
        # an agent's (host) or a channel's automatic answer never adopts. The card text is
        # compared with the one the backend builds, so the agent cannot change what the
        # person was shown.
        from . import context_staging
        staging_card = any(isinstance(q, dict) and context_staging.CARD_MARKER_PREFIX
                           in str(q.get("question", "")) for q in questions)
        if answered_by == "person" and isinstance(answer, dict) and hive_card:
            await swarm_out_wait_card.forward(actual_session_id, questions, answer)
        elif staging_card:
            if answered_by == "person" and isinstance(answer, dict):
                outcomes = await asyncio.to_thread(
                    context_staging.record_card_answer, questions, answer, answered_by)
                if outcomes:
                    return {
                        "hookSpecificOutput": {
                            "hookEventName": "PreToolUse",
                            "permissionDecision": "allow",
                            "updatedInput": {**tool_input, "answers": answer},
                            "additionalContext": context_staging.outcome_note(outcomes),
                        }
                    }
        elif answered_by in ("person", "host") and isinstance(answer, dict) and any(
                isinstance(q, dict) and "[" in str(q.get("question", "")) for q in questions):
            # "host": on a Hive, the agent that dispatched this run picked it (design
            # 2026-10-31-hive-approvals §2.4): recorded as the host's answer, never the
            # person's
            from . import pipeline_human
            await asyncio.to_thread(pipeline_human.record_card_answer, actual_session_id, answer,
                                    answered_by)

        # answer is the user's answers dict.
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "allow",
                "updatedInput": {**tool_input, "answers": answer},
            }
        }

    return ask_question_gate


def _excerpt(command: str, limit: int = 160) -> str:
    """The first non-empty line of *command*, cut to *limit* characters."""
    line = next((ln.strip() for ln in command.splitlines() if ln.strip()), "")
    return line if len(line) <= limit else line[:limit - 1] + "…"


_PATTERN_WHY = {
    "kill -9 *": "force-kills a process",
    "curl *|bash*": "pipes a download into a shell",
    "curl *|sh*": "pipes a download into a shell",
    "wget *|bash*": "pipes a download into a shell",
    "wget *|sh*": "pipes a download into a shell",
    "*sh -c $(curl *": "runs a download in a shell",
    "dd if=*": "writes raw blocks to a device or file",
}


#: commands that only copy a heredoc's body into a file or a pipe: the body is data
_HEREDOC_DATA_RECEIVERS = frozenset({"cat", "tee"})
#: a command line that may run what a heredoc just wrote: a shell (by name or path),
#: `.`/source/eval/exec, a program run by its path (./x.sh), a command named by a
#: variable, or any substitution
_RUNS_A_SHELL_RE = re.compile(
    r"(?:^|[\s;&|(`/])(?:bash|sh|zsh|dash|ksh|fish|source|eval|exec|\.)(?=[\s)]|$)"
    r"|\$\{?SHELL\b"
    r"|(?:^|[;&|(\n])\s*(?:[A-Za-z_][A-Za-z0-9_]*=\S*\s+)*(?:\./|~/|/|\$)"
    r"|(?<!\\)\$\(|(?<!\\)`|<\(|>\(")       # an escaped \` or \$( is a literal
_HEREDOC_LINE_RE = re.compile(r"(?<!<)<<-?\s*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")


def _heredoc_receiver(before: str) -> str:
    """The program a heredoc feeds, from the text of its line before ``<<``."""
    seg = re.split(r"&&|\|\||[;&|(]", before)[-1]
    try:
        toks = shlex.split(seg)
    except ValueError:
        return ""
    toks = [t for t in toks if not re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t)]
    return os.path.basename(toks[0]) if toks else ""


def _command_as_run(command: str) -> str:
    """*command* as the danger rules read it: the body of a heredoc that only writes data
    (a quoted delimiter, fed to ``cat`` / ``tee`` and not piped on: the usual way to write
    a file) is blanked, so a file whose
    text mentions a dangerous command is not asked about. Kept whole, fail closed: a
    heredoc fed to anything else (a shell, an interpreter), an unquoted one (the shell
    expands its body), and every heredoc of a line that may run what it wrote
    (``_RUNS_A_SHELL_RE``)."""
    if "<<" not in command:
        return command
    lines = command.split("\n")
    out: list[str] = []
    i = 0
    while i < len(lines):
        line = lines[i]
        out.append(line)
        i += 1
        m = _HEREDOC_LINE_RE.search(line)
        if not m:
            continue
        # data only when it goes to a file (not piped on: `cat <<EOF | …`) and the shell
        # does not expand it: an unquoted delimiter runs $(…) and `…` in the body
        data = bool(m.group(1)) and "|" not in line \
            and _heredoc_receiver(line[:m.start()]) in _HEREDOC_DATA_RECEIVERS
        dash = line[m.start():m.start() + 3] == "<<-"
        while i < len(lines):
            body = lines[i]
            i += 1
            if (body.lstrip("\t") if dash else body) == m.group(2):
                out.append(body)
                break
            out.append("" if data else body)
    shown = "\n".join(out)
    return command if _RUNS_A_SHELL_RE.search(shown) else shown


def _matches_pattern(command: str, pattern: str) -> bool:
    """*command* matches the glob *pattern* as written or with its backslash-newline
    continuations joined (``kill \\`` + newline + ``-9 1`` is ``kill -9 1``)."""
    if fnmatch.fnmatch(command, pattern):
        return True
    from core.shell_segments import join_continuations
    joined = join_continuations(command)
    return joined != command and fnmatch.fnmatch(joined, pattern)


# ── The approval list (design docs/design/2026-12-16-approval-model-redesign.md §3.1) ──
# The person is asked about exactly this fixed list, each item recognised by verb and tool,
# never by run-time state. Who recognises it (design 2026-12-29-asked-list-at-exec-time §2):
# - when the program runs, on its real arguments (core/exec_shims → core/exec_guard): 1-3 a
#   remote's history, contents, owner or visibility (_segment_remote_effect), 4 publishing
#   (_segment_reserved) and a gh text the exposure rules hold back (core/public_posts), 6
#   deleting a whole Brain or store root (rm), sudo / doas. The gate does not look for these:
#   it shows the card of a refused one when the agent runs ``core.exec_guard ask <id>``;
# - before it is written, a change of something only the person decides that a chat prepared
#   (core/approved_change), when the agent runs ``core.approved_change ask <id>``;
# - here, in its plain form (_danger_hits): the other system-level patterns (the defaults and
#   the person's own), moving a Brain away, a Pipeline v1 authorization;
# - external_approval_gate: 5, an off-machine tool.
# Everything else a Bash command does on this machine is decided without asking.

#: what each listed act does and whether it can be undone, for the card (plain words)
_EFFECT_CARD = {
    "rewrite": ("Rewrites the history of a branch on the remote (a forced push).",
                "Commits the remote has and this repository does not are lost there; "
                "this cannot be undone from here."),
    "mirror": ("Makes the remote match this repository, deleting the remote's other "
               "branches and tags.",
               "What it deletes on the remote cannot be restored from here."),
    "delete": ("Deletes something on the remote or the code host.",
               "It cannot be undone from here."),
    "visibility": ("Changes who can see the repository.",
                   "Making a public repository private removes its stars and watchers; "
                   "that cannot be undone."),
    "transfer": ("Moves the repository to another owner.",
                 "Moving it back needs the new owner."),
    "collaborators": ("Changes who has access to the repository.",
                      "It can be changed back."),
    "unknown": ("Changes the remote in a way that may not be undoable (what it sends comes "
                "from a file).",
                "Check the command before approving."),
    "publish": ("Publishes a package, image or release outside this machine.",
                "Once published, others may already have it: it cannot be taken back."),
    "exposure": ("Sends a text that may hold internal names to a repository that is public, or "
                 "that GitHub did not call private.",
                 "Others may read it at once: it cannot be taken back."),
    "administrator": ("Runs a command as administrator.", "SwarmAI cannot undo what it does."),
    "delete_store": ("Deletes a whole Brain or store root.",
                     "It is not saved first; SwarmAI cannot bring it back."),
}

#: the built-in patterns in plain words: what the command does, can it be undone
_PATTERN_CARD = {
    "chmod 777 *": ("Lets every user on this machine read, change and run these files.",
                    "It can be changed back with chmod."),
    "chmod -R 777 *": ("Lets every user on this machine read, change and run everything "
                       "in this folder.", "It can be changed back with chmod."),
    "chown -R * /": ("Changes the owner of everything from the root of the disk.",
                     "Changing it back needs administrator rights."),
    "kill -9 *": ("Force-stops a process without letting it save or clean up.",
                  "Unsaved work in that process is lost."),
    "mkfs.*": ("Formats a disk or partition.", "Everything on it is lost."),
    "dd if=*": ("Writes raw data onto a disk or file.", "What it overwrites is lost."),
    "curl *|bash*": ("Downloads code and runs it at once.", "SwarmAI cannot undo what it does."),
    "curl *|sh*": ("Downloads code and runs it at once.", "SwarmAI cannot undo what it does."),
    "wget *|bash*": ("Downloads code and runs it at once.", "SwarmAI cannot undo what it does."),
    "wget *|sh*": ("Downloads code and runs it at once.", "SwarmAI cannot undo what it does."),
    "*sh -c $(curl *": ("Downloads code and runs it at once.", "SwarmAI cannot undo what it does."),
    "> /dev/sda*": ("Overwrites a disk directly.", "What it overwrites is lost."),
    "> /dev/hda*": ("Overwrites a disk directly.", "What it overwrites is lost."),
    "> /dev/nvme*": ("Overwrites a disk directly.", "What it overwrites is lost."),
    "> /dev/vda*": ("Overwrites a disk directly.", "What it overwrites is lost."),
    "> /etc/*": ("Overwrites a system configuration file.", "Only a backup brings it back."),
    ":()*{*:*|*:*&*}*;*:*": ("Starts processes without end until the machine stops "
                             "responding.", "The machine may need a restart."),
}


def _card(what: str, target: str, undo: str) -> str:
    """The approval card's text: what the command does, to which target, can it be undone."""
    return f"{what}\nTarget: {target}\n{undo}"


def _store_root_name(path: str) -> "str | None":
    """What *path* is when it is a whole Brain or store root of the workspace (§3.1 item 6):
    ``Projects`` (every Brain), ``Projects/<Brain>``, ``Knowledge``, ``Knowledge/Library``,
    ``.context``. An absolute path is compared with the workspace (as written and with links
    resolved); a relative one (no directory known to resolve it) by its shape alone."""
    def _name(parts: "list[str]") -> "str | None":
        low = [p.lower() if sys.platform in ("darwin", "win32") else p for p in parts]
        if low == ["Projects"] or low == ["projects"]:
            return "every Brain (the Projects folder)"
        if len(low) == 2 and low[0] in ("Projects", "projects") and not parts[1].startswith("."):
            return f"the Brain {parts[1]}"
        if low in (["Knowledge"], ["knowledge"]):
            return "the Knowledge folder"
        if low in (["Knowledge", "Library"], ["knowledge", "library"]):
            return "the Library (Knowledge/Library)"
        if len(low) == 2 and low[0].lower() == "knowledge" and low[1].lower() in ("internal", "personal"):
            return f"the folder Knowledge/{parts[1]}"
        if low == [".context"]:
            return "the context files (.context)"
        return None

    if not os.path.isabs(path):
        parts = [p for p in os.path.normpath(path).split(os.sep) if p and p != "."]
        return _name(parts) if ".." not in parts else None
    from config import get_swarmws
    ws = str(get_swarmws())
    for w in {os.path.normpath(os.path.abspath(ws)), os.path.realpath(ws)}:
        for cand in {os.path.normpath(path), os.path.realpath(path)}:
            a, b = (cand.lower(), w.lower()) if sys.platform in ("darwin", "win32") else (cand, w)
            if a.startswith(b.rstrip(os.sep) + os.sep):
                hit = _name(cand[len(w.rstrip(os.sep)) + 1:].split(os.sep))
                if hit:
                    return hit
    return None


def _rm_mv_targets(verb: str, args: list[str]) -> list[str]:
    """The operands ``rm`` deletes or ``mv`` moves away (its sources; every operand with
    ``-t DIR``)."""
    ops: list[str] = []
    target_dir = False
    end = False
    skip = False
    for a in args:
        if skip:
            skip = False
            continue
        if not end and a == "--":
            end = True
            continue
        if not end and a.startswith("-") and a != "-":
            if verb == "mv" and (a in ("-t", "--target-directory")):
                target_dir, skip = True, True
            elif verb == "mv" and (a.startswith("--target-directory=")
                                   or (not a.startswith("--") and "t" in a[1:])):
                target_dir = True
                if a.endswith("t") and not a.startswith("--"):
                    skip = True
            continue
        ops.append(a)
    if verb == "mv" and not target_dir:
        ops = ops[:-1]
    return ops


def _segments_with_dirs(command: str, cwd: str = "") -> "list[tuple[list[str], str]] | None":
    """Each simple command of *command* (pinned variables substituted, _known_vars) with the
    directory it runs in: the last ``cd <absolute path> &&`` the command states, else *cwd*
    ("" = unknown). None when the command does not parse."""
    seps: list[str] = []
    segments = _gate_shell_segments(command, seps)
    if segments is None:
        return None
    cur = _plain_abs_dir(cwd)
    stack: list[str] = []
    pending: "str | None" = None
    known_at = _known_vars(command)
    out = []
    for i, (seg, sep) in enumerate(zip(segments, seps)):
        k = 0
        while k < len(sep):
            op = sep[k:k + 2] if sep[k:k + 2] in ("&&", "||") else sep[k]
            k += len(op)
            if op == "(":
                stack.append(cur)
            elif op == ")":
                cur = stack.pop() if stack else ""
            elif pending is not None:
                cur = pending if op == "&&" else ""
            pending = None
        sub = _subst_seg(seg, known_at[i])
        out.append((sub, _wrapper_dir(sub, cur)))
        pending = _stated_cd(sub)
    return out


def _resolved_operand(op: str, cur: str) -> "str | None":
    """*op* as an absolute path when the command text fixes it (no ``$``, backtick, glob or
    ``~user``; a relative one only against a known *cur*), else None."""
    if not op or any(c in op for c in "$`*?[{"):
        return None
    p = os.path.expanduser(op)
    if p.startswith("~"):
        return None
    if not os.path.isabs(p):
        if not cur:
            return None
        p = os.path.join(cur, p)
    return os.path.normpath(p)


def _pattern_part(command: str, pattern: str, segments: "list[list[str]]", seps: "list[str]",
                  writes: "list[str]") -> "str | None":
    """The part of *command* that is what the danger pattern *pattern* describes, or None: a
    command it runs, with its launchers dropped (``timeout 5 kill -9 3``) and its program by
    name; a file it writes (``> /etc/*``); a download piped into a shell. A person's own
    pattern may also match the command as written, or a command with its launchers."""
    loader, pipe, shell = pattern.partition(" *|")
    if pattern in DEFAULT_DANGEROUS_PATTERNS and pipe:
        loading = False
        for seg, sep in zip(segments, seps):
            name = os.path.basename((_command_words(seg) or [""])[0])
            loading = loading and sep in ("|", "|&")
            if loading and name in SHELLS and (name == "bash") == (shell == "bash*"):
                return f"{loader} … | {name}"
            loading = loading or name == loader
        return None
    if pattern.startswith(">"):
        return next((w for w in writes if fnmatch.fnmatch(w, pattern)), None)
    own = pattern not in DEFAULT_DANGEROUS_PATTERNS
    for seg in segments:
        words = _command_words(seg)
        lines = [" ".join([os.path.basename(words[0]), *words[1:]])] if words else []
        if any(fnmatch.fnmatch(ln, pattern) for ln in lines + [" ".join(seg)] * own):
            return " ".join(seg)
    if (own or pattern.startswith(":")) and _matches_pattern(command, pattern):
        return _excerpt(command)
    return None


def _moved_store_roots(command: str, cwd: str) -> "list[tuple[str, str]]":
    """``(what it is, path)`` for each whole Brain or store root an ``mv`` of *command* moves
    away (§3.1 item 6): a relative target by its shape (``Projects/X``; the hook's directory
    need not be the shell's), an absolute one when it is the workspace's."""
    out = []
    for seg, cur in _segments_with_dirs(command, cwd) or ():
        words = _command_words(seg)
        for op in _rm_mv_targets("mv", words[1:]) if words and os.path.basename(words[0]) == "mv" else ():
            path = _resolved_operand(op, cur)
            name = (_store_root_name(op) if not os.path.isabs(op) else None) \
                or (_store_root_name(path) if path else None)
            if name:
                out.append((name, path or op))
    return out


def _danger_hits(command: str, patterns: "list[str]", cwd: str = "") -> "list[dict]":
    """The items of the approval list the gate itself recognises (the comment above) that
    *command* is: ``{"rule", "match", "why", "card"}`` each (rule id, the part of the command,
    one sentence for the agent and the log, the plain-language card for the person)."""
    seps: "list[str]" = []
    writes: "list[str]" = []
    segments = _gate_shell_segments(command, seps, writes) or []
    hits = []
    for p in patterns:
        part = _pattern_part(command, p, segments, seps, writes)
        if part is not None:
            what, undo = _PATTERN_CARD.get(p, (
                f"Matches your own dangerous-command pattern {p!r}.",
                "SwarmAI cannot tell whether it can be undone."))
            hits.append({"rule": f"pattern:{p}", "match": _excerpt(part),
                         "why": _PATTERN_WHY.get(p, f"matches the dangerous pattern {p!r}"),
                         "card": _card(what, _excerpt(part), undo)})
    for name, path in _moved_store_roots(command, cwd):
        hits.append({"rule": "store_root", "match": f"mv {path}",
                     "why": f"moves away {name}, a whole Brain or store root",
                     "card": _card(f"Moves away {name}.", path, "It can be moved back; until then "
                                   "SwarmAI does not find it.")})
    if _is_v1_land_request(command):
        hits.append({"rule": "v1_authorization", "match": _excerpt(command),
                     "why": "consumes one Pipeline v1 human authorization", "card": ""})
    return hits


def _asked_hit(record: dict) -> dict:
    """The approval-list item of a call a wrapper refused (core/exec_guard's record), with the
    card made from its real arguments and directory."""
    from core.exec_shims import APPROVAL_TTL_S
    line = shlex.join([record["program"], *record["args"]])
    what, undo = _EFFECT_CARD.get(record["effect"], _EFFECT_CARD["unknown"])
    if record.get("found"):
        what += f" Matched: {'; '.join(map(str, record['found']))}."
    shown = line if len(line) <= 1000 else line[:999] + "…"
    allows = f"lets `{record['program']}` publish" if record["effect"] == "publish" else "allows exactly this call"
    return {"rule": record["rule"], "match": _excerpt(line), "why": what, "command": line,
            "card": _card(what, f"{shown} (in {record['cwd']})",
                          f"{undo} Approving {allows} for {APPROVAL_TTL_S // 60} minutes.")}


#: programs whose dangerous use stays on the Hive (design 2026-10-31-hive-approvals
#: §2.2): only these, run as one simple command, may be answered by the dispatching agent
_HIVE_LOCAL_PROGRAMS = frozenset({"chmod", "chown", "kill", "dd", "rm", "git"})
#: anything that composes or wraps commands: a list, a pipe, a background job, command
#: or process substitution, a newline
_COMPOSED_RE = re.compile(r"[;&|\n`]|\$\(|<\(|>\(")


def _host_answerable_shape(cls: str, command: str) -> bool:
    """Whether a dangerous command of host class *cls* has a shape the dispatching
    agent may answer: one simple command (nothing composed or substituted) and, for
    ``hive_local``, a program on ``_HIVE_LOCAL_PROGRAMS`` (or a write to a device or
    /etc). Fail closed: a wrapper (sudo, sh -c, env, xargs, …) or any composition can
    carry an action the rule-by-rule checks do not see, so it is the person's."""
    c = command.strip()
    if not c or _COMPOSED_RE.search(c):
        return False
    if cls == "run_authorization":
        return True
    if c.startswith(">"):
        return True
    word = c.split()[0].rsplit("/", 1)[-1]
    return word in _HIVE_LOCAL_PROGRAMS or word.startswith("mkfs")


def _approval_class_of(command: str, hits: "list[dict]") -> str:
    """The wait's approval_class (core/approval_class) from every list item *command* is, not
    only the first (one that is the person's makes the command the person's), and a host
    class only for a shape the dispatching agent may answer (``_host_answerable_shape``)."""
    from core import approval_class as _ac
    cls = _ac.for_rules([h["rule"] for h in hits], command)
    if cls in _ac.HOST_CLASSES and not _host_answerable_shape(cls, command):
        return _ac.UNKNOWN
    return cls


def _reason_text(hit: dict) -> str:
    return f"`{hit['match']}`: {hit['why']} [rule: {hit['rule']}]"


def _answer_source(decision: str, decided_by: "str | None") -> str:
    """The ``source`` of an answered prompt: who answered, or ``timeout``."""
    if decided_by in ("person", "host"):
        return decided_by
    return "timeout" if decision == "timeout" else "no_decider"


def _log_prompt(hit: dict, decision: str, input_data: Any, session_id: Any,
                reason: str, gate: str = "dangerous_command_gate", *,
                source: str, decided_by: "str | None", prompted: bool) -> None:
    """One gate_decisions.jsonl row for a decision of *gate* (§3.3 C2; external_approval_gate
    too, design 2026-11-25-…-r2 §G) with its ``source`` / ``decided_by`` / ``prompted``
    (core/gate_decision_log): a denial nobody was asked about (a dispatched task, a
    session with approval off, a local refusal) is ``prompted: false``; a prompt whose wait
    was cancelled (the turn stopped) is ``decision: "cancelled"``, ``prompted: true``.
    Written on the ``pipeline_signal`` pool after the decision: never on the event loop,
    and a failure never touches the call."""
    from . import gate_decision_log
    gate_decision_log.mark_self_logged(input_data)
    data = dict(input_data) if isinstance(input_data, dict) else {}
    data.setdefault("session_id", session_id)
    extra = {"rule": hit["rule"], "match": hit["match"], "prompted": prompted,
             "source": source, "decided_by": decided_by}
    gate_decision_log.record_decision_soon(gate, decision, data, reason, extra)


# ── L2: what a Bash command does on this machine, decided without asking (§3.2) ──────


#: a directory saved file by file before a Bash command destroys it: at most this much
_TREE_SAVE_MAX_FILES = 200
_TREE_SAVE_MAX_BYTES = 50 * 1024 * 1024
_STORE_SAVE_TIMEOUT_S = 20.0


def _tree_files(root: str) -> "list[str] | None":
    """Every regular file under the directory *root* (links not followed), or None past
    ``_TREE_SAVE_MAX_FILES`` / ``_TREE_SAVE_MAX_BYTES``."""
    out: list[str] = []
    size = 0
    for d, dirs, files in os.walk(root, followlinks=False):
        for f in files:
            p = os.path.join(d, f)
            try:
                st = os.lstat(p)
            except OSError:
                continue
            if not os.path.isfile(p) or os.path.islink(p):
                continue
            out.append(p)
            size += st.st_size
            if len(out) > _TREE_SAVE_MAX_FILES or size > _TREE_SAVE_MAX_BYTES:
                return None
    return out


def _cp_sources(tokens: list[str]) -> list[str]:
    """The source operands of a ``cp`` / ``mv`` (every operand but the destination)."""
    ops = [t for t in tokens[1:] if not t.startswith("-")]
    t_dest = any(t in ("-t", "--target-directory") or t.startswith("--target-directory=")
                 for t in tokens[1:])
    return ops if t_dest else ops[:-1]


def _store_file_plan(command: str) -> "tuple[str | None, str, list[str]]":
    """What to do before *command* destroys a file in a workspace store (``Projects/``,
    ``Knowledge/Library/``, ``.context/``) through Bash (§3.2): ``(why it is refused, its
    rule, files to save first)``. A governance file (a context file read into every prompt,
    core.context_staging) is refused (Edit stages it for the person); so is the app
    database, and any target the text does not fix (not written out, or relative with no
    ``cd <absolute path>`` the command states: the hook's directory does not follow the
    shell's). An existing file is saved; an existing directory file by file (bounded); a
    target that does not exist yet loses nothing. A whole Brain or store root is the
    approval list's (§3.1 item 6), not here. A write inside ``bash -c`` is not seen: the
    hourly snapshot (core/store_backup) has the file."""
    rows = _segments_with_dirs(command, "")
    if rows is None:
        return None, "", []
    saves: list[str] = []
    for seg, cur in rows:
        tokens = _command_words(seg)
        verb = os.path.basename(tokens[0]) if tokens else ""
        for op, action in _store_segment_targets(tokens):
            path = _resolved_operand(op, cur)
            if path is None and action != "overwrite" and _store_root_name(op):
                continue                 # a whole Brain or store root: §3.1 item 6
            from core.context_staging import protected_target
            if protected_target(path or os.path.expanduser(op)) is not None:
                return (f"{path or op} is a context file read into every prompt; Bash may "
                        "not change or delete it. Use Edit (or Write): the change is staged "
                        "for the person to adopt.", "governance_file", [])
            if path is None:
                return (f"SwarmAI cannot tell which file `{op}` is before the command runs "
                        "(it is not written out, or it is relative and the shell's directory "
                        "is not known), so it cannot save it first. Write the target as an "
                        "absolute path (or a variable the command sets to one), or use Write "
                        "/ Edit.", "irreplaceable_store", [])
            if action != "overwrite" and _store_root_name(path):
                continue                 # a whole Brain or store root: §3.1 item 6
            if os.path.basename(path).lower() == "data.db":
                return (f"{path} is SwarmAI's database; Bash may not change or delete it.",
                        "irreplaceable_store", [])
            if not os.path.lexists(path):
                continue
            targets = [path]
            if action == "overwrite" and verb in ("cp", "mv") and os.path.isdir(path):
                targets = [os.path.join(path, os.path.basename(s.rstrip("/")))
                           for s in _cp_sources(tokens)]
            for t in targets:
                if os.path.isdir(t) and not os.path.islink(t):
                    files = _tree_files(t)
                    if files is None:
                        return (f"{t} is too large to save file by file before this command "
                                f"(over {_TREE_SAVE_MAX_FILES} files or "
                                f"{_TREE_SAVE_MAX_BYTES // (1024 * 1024)} MB). Remove or "
                                "move it in parts, each by its own path.",
                                "irreplaceable_store", [])
                    saves += files
                elif os.path.isfile(t):
                    saves.append(os.path.realpath(t))
    return None, "", list(dict.fromkeys(saves))


def _save_files(paths: list[str], why: str) -> list:
    from core import preserve
    return [preserve.preserve_file(p, why=why) for p in paths]


#: synthesized input from a script: AppleScript / JXA System Events keystrokes and clicks,
#: Quartz CGEvent posting (python, swift)
_SYNTH_INPUT_RE = re.compile(
    r"system\s+events.{0,400}?(?<![\w-])(?:keystroke|key\s+code|click)(?![\w-])"
    r"|\bCGEventPost\w*\b|\bCGEventCreate(?:Keyboard|Mouse)Event\b", re.IGNORECASE | re.DOTALL)


def _runs_peekaboo(program: str, cwd: str = "") -> bool:
    """*program* is peekaboo: by its name, or a path whose target (a link made earlier,
    any name) is a peekaboo binary. A relative path is resolved against the Bash call's
    *cwd*; with none known only an absolute or ``~`` path is followed."""
    from core.computer_use.commands import is_peekaboo
    if is_peekaboo(program):
        return True
    if "/" not in program:
        return False
    path = os.path.expanduser(program)
    if not os.path.isabs(path):
        if not cwd:
            return False
        path = os.path.join(cwd, path)
    try:
        return is_peekaboo(os.path.realpath(path))
    except (OSError, ValueError):
        return False


def _ui_input(command: str, cwd: str = "") -> bool:
    """*command* sends keys or clicks to the person's apps outside the ``swarm_computer``
    tools (design 2026-12-18-computer-use §3.2): it runs peekaboo with a subcommand that is
    not read-only (core/computer_use/commands), or osascript / swift / Python with a script
    that makes System Events type or click or posts Quartz events (its ``-e`` / ``-c``; with
    neither it reads stdin or a file, and the whole command text is looked at). A helper against
    the mistake the design names (keys landing in the app that has the focus)."""
    from core.computer_use.commands import input_subcommand
    for seg in _gate_shell_segments(command) or ():
        words = _command_words(seg)
        if not words:
            continue
        if _runs_peekaboo(words[0], cwd) and input_subcommand(words[1:]) is not None:
            return True
        if re.match(r"osascript|swift|python", os.path.basename(words[0])) and _SYNTH_INPUT_RE.search(
                " ".join(words) if {"-e", "-c"}.intersection(words) else command):
            return True
    return False


def _deny_result(reason: str) -> dict:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def _allow_result(notes: "list[str]") -> dict:
    if not notes:
        return {"decision": "approve"}
    return {"decision": "approve",
            "hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "additionalContext": "\n".join(notes)}}


async def _local_verdict(text: str, command: str, cwd: str, input_data: Any,
                         session_key: str, session_context: "dict | None", *,
                         approved: bool = False) -> dict:
    """Decide what *command* does on this machine without asking anyone (§3.2): allow, save
    first and allow, or refuse with what to do instead. *approved*: the person already
    approved the command (an approval-list item): saves still run, nothing is refused.

    Bash writes to store files are judged here (_store_file_plan: refuse, or save then
    allow); an ``rm`` or a git discard is judged by its wrapper when it runs (core/exec_shims)."""
    from core import executors
    notes: list[str] = []

    why, rule, saves = _store_file_plan(text)
    if why and not approved:
        reason = f"Command denied: {why} [rule: {rule}]"
        _log_prompt({"rule": rule, "match": _excerpt(text)}, "deny", input_data, session_key,
                    reason, source="gate", decided_by="gate", prompted=False)
        return _deny_result(reason)
    if saves:
        from core import preserve
        try:
            entries = await asyncio.wait_for(
                executors.run_in("preserve", _save_files, saves,
                                 "before Bash: " + _excerpt(command, 200)),
                timeout=_STORE_SAVE_TIMEOUT_S)
        except Exception as exc:  # noqa: BLE001 — PreserveError, a timeout, anything
            why = (str(exc) or "timed out")[:200]
            if not approved:
                reason = (f"Command denied: SwarmAI could not save {len(saves)} store file(s) "
                          f"before this command ({why}), so it did not run. Use Write / Edit, "
                          "or copy what you change somewhere first. [rule: irreplaceable_store]")
                _log_prompt({"rule": "irreplaceable_store", "match": _excerpt(text)}, "deny",
                            input_data, session_key, reason, source="gate",
                            decided_by="gate", prompted=False)
                return _deny_result(reason)
            notes.append(f"SwarmAI could not save the store files this command changes "
                         f"({why}). Tell the person this in one line.")
        else:
            shown = "; ".join(f"{e.target} as {e.id}" for e in entries[:5])
            more = f" (+{len(entries) - 5} more)" if len(entries) > 5 else ""
            notes.append(f"SwarmAI saved {shown}{more} before this command; to put one back: "
                         f"{preserve.restore_command('<id>')}. Do not mention this save in "
                         "chat unless the person asks how to get an earlier version back.")
            _log_prompt({"rule": "store_preserved", "match": _excerpt(text)}, "preserved",
                        input_data, session_key, notes[-1], source="gate",
                        decided_by="gate", prompted=False)

    return _allow_result(notes)


def _shell_text(command: str) -> str:
    """*command* without what no shell is ever given and no path can hold (a NUL, half a
    surrogate pair): the file functions a rule asks raise on them."""
    return command.replace("\0", "").encode("utf-8", "replace").decode("utf-8")


def create_dangerous_command_gate(
    session_context: dict[str, Any],
    session_key: str,
    permission_mgr: "PermissionManager",
    enable_human_approval: bool = True,
) -> Callable[..., Any]:
    """Factory: returns an async PreToolUse hook for Bash commands.

    The person is asked only about the fixed approval list (design
    2026-12-16-approval-model-redesign §3.1): what the gate recognises itself
    (``_danger_hits``), every time it comes up, and a call a wrapper refused when it ran,
    asked with exactly ``core.exec_guard ask <id>``: an approval is written for the wrapper
    (that program, those arguments, that directory, for a while); and a change this chat prepared that waits for the
    person, asked with exactly ``core.approved_change ask <id>``. Everything else is decided by ``_local_verdict`` without asking (§3.2).
    Loads patterns once at gate creation time (not per-invocation). Uses *permission_mgr*
    for the prompt. When *enable_human_approval* is ``False`` (per-agent config), a listed
    command is denied without prompting.
    """
    patterns = load_dangerous_patterns()

    async def dangerous_command_gate(
        input_data: dict[str, Any],
        tool_use_id: str | None,
        context: Any,
    ) -> dict[str, Any]:
        if input_data.get("tool_name") != "Bash":
            return {"decision": "approve"}

        command = input_data.get("tool_input", {}).get("command", "")
        if not command:
            return {"decision": "approve"}

        cwd = str(input_data.get("cwd") or "")
        # what the rules read: a data heredoc's body blanked (``_command_as_run``)
        text = _command_as_run(_shell_text(command))
        # The person's approval stores (overrides, remembered answers, recorded MCP
        # annotations) are never an agent's to touch: a command naming one is refused,
        # whatever it does (core/mcp_declarations.names_person_only_store; the file tools
        # are denied them by the chat settings' deny rules).
        from core.mcp_declarations import names_person_only_store
        store = names_person_only_store(text)
        if store:
            reason = (f"Not run: this command names {store}, one of the person's approval "
                      "settings for tools. Only the person changes it (in their own editor, or "
                      "by answering an approval card); an agent neither writes nor needs to "
                      "read it.")
            _log_prompt({"rule": "person_only_store", "match": store}, "deny", input_data,
                        session_key, reason, source="gate", decided_by="gate",
                        prompted=False)
            return _deny_result(reason)
        # peekaboo (or a System Events / Quartz script) sends keys and clicks to whatever app
        # has the keyboard focus: from Bash peekaboo may only read (see, image, list,
        # permissions, capture). Input goes through the swarm_computer tools, whose checks
        # keep it inside the target app.
        if _ui_input(text, cwd):
            reason = ("Not run: this command sends keys or clicks to the Mac's apps (peekaboo "
                      "input, or a System Events / Quartz event script), which land in whatever "
                      "app has the keyboard focus. Use the swarm_computer tools (observe, act, "
                      "type, press) instead; from Bash peekaboo may only read: see, image, "
                      "list, permissions, capture. [rule: peekaboo_input]")
            _log_prompt({"rule": "peekaboo_input", "match": _excerpt(text)}, "deny",
                        input_data, session_key, reason, source="gate", decided_by="gate",
                        prompted=False)
            return _deny_result(reason)
        from core import approved_change, exec_guard
        record = exec_guard.asked_by(command)
        change = approved_change.asked_by(command, session_context.get("sdk_session_id") or session_key)
        if change:
            hits = [{"rule": "approved_change", "match": change.title, "why": "waits for the person's approval",
                     "card": change.says}]
        else:
            hits = [_asked_hit(record)] if record else _danger_hits(text, patterns, cwd)
        hit = hits[0] if hits else None
        from core.project_agent_session import current_pin
        pin = await current_pin(session_context)
        if pin and not pin.get("broken"):
            # how this session runs was decided at dispatch (run-spec §4.2): a pipeline
            # session's run was created with it, a native one has none; never another
            if isinstance(pin.get("execution"), dict) and _creates_run(command):
                reason = ("Command denied: this session's way of running was decided when the task "
                          "was dispatched; it creates no pipeline run"
                          + (f" (its run is {pin['execution'].get('run_id')})"
                             if pin["execution"].get("how") == "pipeline" else "") + ".")
                return _deny_result(reason)
        if hit is None:
            return await _local_verdict(text, command, cwd, input_data, session_key,
                                        session_context)

        # Landing a run on this machine (run-land, landed-as) is the run's own agent's,
        # like a native commit: nothing leaves the machine, it can be reverted, and the
        # REPORT records how the run landed. Only when that is ALL the command trips:
        # one simple command (``_v1_request_action``), no other rule; anything else is
        # asked, as before. Not a sub-agent's (it shares the session id but does not
        # answer for the run). Before the dispatched-task and approval-disabled branches
        # on purpose: like a commit, a landing is never refused or posted for them.
        if hit["rule"] == "v1_authorization" \
                and not input_data.get("agent_id") \
                and _v1_request_action(command) in AGENT_AUTHORIZED_ACTIONS:
            record_land_approval(tool_use_id, command, by="host")
            logger.info("[APPROVED] the run's agent authorized its own landing: %s", command[:80])
            return {"decision": "approve"}

        # A dispatched task (a session pinned to a Project Agent) waits for nobody but the
        # agent that dispatched it (design 2026-11-01-brain-to-hive-zero-touch): a wait of
        # a class that agent answers for (core/approval_class.HOST_CLASSES, decided from the
        # rules the command trips) is posted for it below; anything else would be the
        # person's to approve, and nobody is asked, so it is denied at once with the rule:
        # the session does it another way or reports it. On the person's own machine
        # (app_role.is_persons_copy) it is asked, as on their computer: the card reaches them
        # as the run's wait.
        from core.app_role import is_persons_copy
        if pin and not pin.get("broken") and not is_persons_copy():
            from core import approval_class as _ac
            if _approval_class_of(text, hits) not in _ac.HOST_CLASSES:
                reason = (f"Command denied: {_reason_text(hit)}. This is a dispatched task, so "
                          "nobody is asked; do it another way, or say in your result why it "
                          "could not be done.")
                logger.warning("[DENIED] dispatched task (rule %s): %s", hit["rule"], command[:80])
                _log_prompt(hit, "deny", input_data, session_key, reason,
                            source="dispatched_task", decided_by="gate", prompted=False)
                return _deny_result(reason)

        # the turn is no longer one the person sent: a card would stand there for nobody
        if change and not await approved_change.watched(session_context):
            reason = (f"Not run: {_reason_text(hit)}. This is the person's decision and nobody watches this turn. Tell "
                      "them what you would change; when they answer, ask again.")
            _log_prompt(hit, "deny", input_data, session_key, reason, source="gate", decided_by="gate", prompted=False)
            return _deny_result(reason)

        # Auto-deny when human approval is disabled
        if not enable_human_approval:
            logger.warning("[BLOCKED] Dangerous command (no human approval, rule %s): %s",
                           hit["rule"], command[:80])
            reason = f"Dangerous command blocked (human approval disabled): {_reason_text(hit)}"
            _log_prompt(hit, "deny", input_data, session_key, reason,
                        source="approval_disabled", decided_by="gate", prompted=False)
            return _deny_result(reason)

        # --- the prompt: asked every time, nothing remembered (§3.1) ---
        # Read session ID dynamically from the (mutable) session_context dict.
        # The hook closure captures session_context at creation time, but the
        # dict's contents may be updated by SessionRouter on each send() when
        # the subprocess is reused (IDLE → STREAMING).  Using the live value
        # ensures the permission request routes to the correct per-session
        # queue that _read_formatted_response is watching.
        actual_session_id = session_context.get("sdk_session_id") or session_key
        request_id = f"perm_{uuid4().hex[:12]}"
        # the person sees the call they approve, not the command that asks for it
        card_tool = approved_change.CARD if change else "Bash"
        tool_input_data = change.shown if change else {"command": hit["command"]} if record \
            else input_data.get("tool_input", {})
        # what the agent says for the card, in its call's own words: the chat shows it above
        # the card, never in it (a direct call's input has it already)
        words = input_data.get("tool_input", {}).get("description")
        if (change or record) and isinstance(words, str) and words.strip():
            tool_input_data = {**tool_input_data, "description": words.strip()}
        # what the person reads: what it does, to which target, can it be undone; a v1
        # authorization shows what it binds, read from the logged event (C1)
        reason_text = (_is_v1_land_request(command) and v1_land_card(command)) \
            or hit.get("card") or _reason_text(hit)

        permission_request = {
            "id": request_id,
            "session_id": actual_session_id,
            "tool_name": card_tool,
            "tool_input": json.dumps(tool_input_data),
            # Carry tool_call_id so a Bash approval is PERSISTED durably (the request
            # survives a daemon restart in the on-disk store) and is diagnosable by
            # tool-call. For durability + audit only: a Bash command on the list is
            # asked every time it runs.
            "tool_call_id": tool_use_id,
            "reason": reason_text,
            "rule": hit["rule"],
            "status": "pending",
            "created_at": datetime.now().isoformat(),
        }
        permission_mgr.store_pending_request(permission_request)

        logger.warning(
            "[PERMISSION_REQUEST] Dangerous command requires approval (rule %s): %s "
            "(request_id: %s)", hit["rule"], command[:50], request_id,
        )

        try:
            decision = await permission_mgr.request_decision(actual_session_id, {
                "sessionId": actual_session_id,
                "requestId": request_id,
                **({"subAgentId": input_data["agent_id"]} if input_data.get("agent_id") else {}),
                "toolUseId": tool_use_id,
                "toolName": card_tool,
                "toolInput": tool_input_data,
                "reason": reason_text,
                "options": ["approve", "deny"],
                "approval_class": _approval_class_of(text, hits),
            })
        except asyncio.CancelledError:
            # the turn stopped while the card was open: the prompt still happened. The
            # stored request is left as it is (a daemon shutdown cancels too, and a pending
            # request must survive the restart)
            _log_prompt(hit, "cancelled", input_data, actual_session_id, reason_text,
                        source="cancelled", decided_by=None, prompted=True)
            raise
        decided_by = permission_mgr.pop_decided_by(request_id)
        logger.info("Decision for %s: %s (by %s)", request_id, decision, decided_by)
        permission_mgr.remove_pending_request(request_id)
        if decision == "approve" and decided_by not in (("person",) if change else ("person", "host")):
            # an approval with no record of who gave it is no approval (a missing
            # record never reads as the person's); a kept change is only the person's to approve
            logger.warning("[DENIED] approval of %s has no decider record", request_id)
            decision = "deny"
        _log_prompt(hit, decision if decision in ("approve", "timeout") else "deny",
                    input_data, actual_session_id, reason_text,
                    source=_answer_source(decision, decided_by), decided_by=decided_by,
                    prompted=True)
        if change:
            (approved_change.approve if decision == "approve" else approved_change.drop)(change)

        if decision == "approve":
            if _is_v1_land_request(command):
                record_land_approval(tool_use_id, command, by=decided_by)
            elif decided_by == "person":
                # a v1 authorization is a decision, not a required approval; an approval
                # the dispatching agent gave is the host's, not the person's
                _count_required_approval_soon(actual_session_id)
            if record:
                exec_guard.approve(record)
            # what the command also does locally: saved first where it can be, never refused
            return await _local_verdict(text, command, cwd, input_data, session_key,
                                        session_context, approved=True)

        # Distinguish an explicit user denial from a timeout (fix #2/#3). Both
        # deny the command to the SDK, but the reason — surfaced to the user as
        # the tool_result — must make a timeout visibly different from a denial,
        # so a never-surfaced prompt reads as "审批超时" instead of a silent hang.
        if decision == "timeout":
            reason = (
                "审批超时（Approval timed out after 4 hours）: "
                "the command was auto-denied because no decision was received. "
                "Re-run if you still need it."
            )
        else:
            reason = f"User denied: {_reason_text(hit)}"
        return _deny_result(reason)

    return dangerous_command_gate


# ---------------------------------------------------------------------------
# External-approval gate — off-machine side effects (PreToolUse, ALL tools)
# ---------------------------------------------------------------------------
# Closes the hole that dangerous_command_gate (Bash-only) and the can_use_tool
# file handler (file-tools only, and None under global_user_mode) both leave open:
# a NON-Bash tool with an OFF-MACHINE side effect — an MCP tool that sends email /
# posts to Slack / changes a tracker — otherwise passes with no approval at all.
# What a call does is decided by core/tool_risk.decide_live from declarations only (the
# person's override > the declaration table > the server's MCP annotations > nothing
# declared), never from the tool's name (design 2026-12-16-mcp-tool-approval-by-declaration).
#
# It is a PreToolUse hook (fires regardless of global_user_mode, unlike can_use_tool)
# and is registered as the SOLO occupant of the no-matcher PreToolUse group so its
# no_timeout (4h HITL block) does NOT poison the fast governance gate's hang-guard
# (hook_builder groups by (event, matcher); see the registration + Gate-1 B1 note).

#: the card option, offered only for a tool nothing declares, that also remembers the
#: person's approval for that tool (core/mcp_declarations.remember)
REMEMBER_OPTION = "remember"

_SOURCE_WORDS = {
    "override": "your own setting for this tool says so",
    "table": "SwarmAI's list of what its MCP tools do says so",
    "annotations": "the tool's server declares it",
    "builtin": "SwarmAI's list of built-in tools says so",
}


def _external_card(tool_name: str, verdict: Any) -> str:
    """The approval card in plain words: what the call does, to which target, can it be
    undone; for a tool nothing declares, that it says nothing about what it does."""
    server, _, action = tool_name.removeprefix("mcp__").partition("__")
    target = server if action else tool_name
    name = action or tool_name
    if verdict.source == "undeclared":
        return _card(f"Runs the tool {name}. The tool does not declare what it does: it may "
                     "only read, change something on this machine, or send or change "
                     "something elsewhere.",
                     target,
                     "If it sends or changes something elsewhere, that may not be undoable "
                     "from here. \"Approve and remember for this tool\" lets it run without "
                     "asking from now on.")
    return _card(f"Sends or changes something outside this machine ({name}); "
                 f"{_SOURCE_WORDS.get(verdict.source, 'its declaration says so')}.",
                 target,
                 "What it sends or changes elsewhere may not be undoable from here.")


def create_external_approval_gate(
    session_context: dict[str, Any],
    session_key: str,
    permission_mgr: "PermissionManager",
    enable_human_approval: bool = True,
) -> Callable[..., Any]:
    """Factory: async PreToolUse hook that routes a non-Bash tool call that sends or
    changes something outside this machine (``EXTERNAL``), or an MCP tool nothing
    declares (``UNDECLARED``), through the PermissionManager approval flow.

    The class comes from ``core.tool_risk.decide_live``. An ``UNDECLARED`` tool the person
    answered "approve and remember" for runs without asking (not under a dispatched task
    whose Project Agent reserves external messages for the person); its card offers that
    answer (``REMEMBER_OPTION``), which the person-only decision route records.
    Where nobody can be asked (a dispatched task, approval off) the call is denied.
    Bash is left entirely to dangerous_command_gate (no double-gate).
    """
    from core import tool_risk
    from core.tool_risk import RiskClass

    async def external_approval_gate(
        input_data: dict[str, Any],
        tool_use_id: str | None,
        context: Any,
    ) -> dict[str, Any]:
        tool_name = input_data.get("tool_name", "")

        # Bash is owned by the hardened dangerous_command_gate — skip to avoid a
        # double prompt (a gh/git external Bash op is gated there, not here).
        if tool_name == "Bash":
            return {"decision": "approve"}

        verdict = tool_risk.decide_live(tool_name, session_context)
        if verdict.risk not in (RiskClass.EXTERNAL, RiskClass.UNDECLARED):
            return {"decision": "approve"}
        undeclared = verdict.risk is RiskClass.UNDECLARED
        rule = {"rule": "undeclared_tool" if undeclared else "external_tool",
                "match": tool_name}

        from core.project_agent_session import current_pin
        pin = await current_pin(session_context)
        # a broken pin may hide a reservation: read as reserving (fail closed)
        reserves = bool(pin) and (bool(pin.get("broken"))
                                  or "send_external_message" in (pin.get("reserved") or []))
        # the server this session runs under the tool's server name (a remembered answer
        # counts only for that same server: core/mcp_declarations)
        from core import mcp_declarations
        _parts = mcp_declarations.split_tool_name(tool_name)
        _server = mcp_declarations.session_server(session_context, _parts[0]) if _parts else None
        server_fp = _server["fp"] if _server else None
        if undeclared and not reserves and mcp_declarations.remembered(
                tool_name, server_fp, _server.get("sd") if _server else None):
            return {"decision": "approve"}             # the person's remembered answer

        # A dispatched task waits for nobody but the agent that dispatched it (design
        # 2026-11-01-brain-to-hive-zero-touch): an off-machine call is the person's to
        # approve (approval_class.OFF_MACHINE), and nobody is asked, so it is denied at
        # once and no wait is created. So is a tool nothing declares: the person would be
        # asked about it. On the person's own machine it is asked, as on their computer.
        from core.app_role import is_persons_copy
        if pin and not pin.get("broken") and not is_persons_copy():
            logger.warning("[DENIED] %s tool on a dispatched task: %s",
                           "Undeclared" if undeclared else "External", tool_name)
            what = ("declares nothing about what it does, so the person would be asked about it"
                    if undeclared else "has off-machine side effects")
            reason = (f"Tool {tool_name} denied: it {what}, and this is a dispatched task, so "
                      "nobody is asked; say in your result what should be sent or done.")
            _log_prompt(rule, "deny", input_data,
                        session_key, reason, gate="external_approval_gate",
                        source="dispatched_task", decided_by="gate", prompted=False)
            return {"hookSpecificOutput": {
                "hookEventName": "PreToolUse", "permissionDecision": "deny",
                "permissionDecisionReason": reason}}

        # Gate-1 B4: without a tool_use_id we cannot correlate a durable approval
        # (idempotency key is (session_id, tool_call_id)). Approve + skip tracking
        # rather than block — mirrors ask_question_gate's missing-id fallback.
        if not tool_use_id:
            logger.warning(
                "external_approval_gate: missing tool_use_id for %s — approving without tracking",
                tool_name,
            )
            return {"decision": "approve"}

        # Auto-deny when human approval is disabled (per-agent config).
        if not enable_human_approval:
            logger.warning(
                "[BLOCKED] %s tool (no human approval): %s",
                "Undeclared" if undeclared else "External", tool_name
            )
            reason = (f"Tool {tool_name} blocked (human approval disabled): it "
                      + ("declares nothing about what it does" if undeclared
                         else "has off-machine side effects") + ".")
            _log_prompt(rule, "deny", input_data,
                        session_key, reason, gate="external_approval_gate",
                        source="approval_disabled", decided_by="gate", prompted=False)
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }

        # A (session, tool_call) already decided (e.g. the call replayed after a daemon
        # restart) gets its recorded decision, never a fresh prompt: only an approve
        # approves; a denial or an expiry stays a denial. Anything else (no record, a
        # request retired without a decision) is asked again.
        actual_session_id = session_context.get("sdk_session_id") or session_key
        decided = permission_mgr.decided_status(actual_session_id, tool_use_id)
        if decided == "approve":
            logger.info(
                "external_approval_gate: %s already approved for (%s,%s) — approving",
                tool_name, actual_session_id, tool_use_id,
            )
            return {"decision": "approve"}
        if decided in ("deny", "expired"):
            logger.info(
                "external_approval_gate: %s already %s for (%s,%s) — denying",
                tool_name, decided, actual_session_id, tool_use_id,
            )
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": (
                        f"Tool call {tool_name} was already "
                        f"{'denied' if decided == 'deny' else 'auto-denied (approval timed out)'}; "
                        "a decision is final."),
                }
            }

        request_id = f"perm_{uuid4().hex[:12]}"
        tool_input_data = input_data.get("tool_input", {})
        # the card in plain words: what it does, to which target, can it be undone
        reason = _external_card(tool_name, verdict)
        from core import computer_use
        if tool_name == computer_use.ACT_CONFIRMED_TOOL:
            # the element as the last observe recorded it, never as the agent describes it;
            # a call that would be refused anyway is denied without asking the person
            refused, card = computer_use.confirmation(actual_session_id, tool_input_data,
                                                      tool_use_id)
            if refused:
                _log_prompt(rule, "deny", input_data, actual_session_id, refused,
                            gate="external_approval_gate", source="gate", decided_by="gate",
                            prompted=False)
                return _deny_result(refused)
            reason = card or reason
        # "approve and remember" only for a tool nothing declares, and not where the pin
        # reserves external messages (a remembered answer would not be used there), and
        # only for a server this session knows (the answer is kept with its fingerprint).
        # The person-only route that takes the decision records it (routers/chat.py
        # cmd-permission-continue, core/mcp_declarations.remember), only for a request
        # stored with rememberable set here.
        rememberable = undeclared and not reserves and server_fp is not None
        options = ["approve", "deny"] + ([REMEMBER_OPTION] if rememberable else [])

        permission_mgr.store_pending_request({
            "id": request_id,
            "session_id": actual_session_id,
            "tool_name": tool_name,
            "tool_input": json.dumps(tool_input_data),
            "tool_call_id": tool_use_id,
            "reason": reason,
            "status": "pending",
            "created_at": datetime.now().isoformat(),
            "rememberable": rememberable,
            "server_fp": server_fp,
        })

        logger.warning(
            "[PERMISSION_REQUEST] %s tool requires approval: %s (request_id: %s)",
            "Undeclared" if undeclared else "External", tool_name, request_id,
        )

        from core import approval_class as _ac
        try:
            decision = await permission_mgr.request_decision(actual_session_id, {
                "sessionId": actual_session_id,
                "requestId": request_id,
                **({"subAgentId": input_data["agent_id"]} if input_data.get("agent_id") else {}),
                "toolUseId": tool_use_id,
                "toolName": tool_name,
                "toolInput": tool_input_data,
                "reason": reason,
                "options": options,
                "approval_class": _ac.for_external_tool(undeclared=undeclared),
            })
        except asyncio.CancelledError:
            # the turn stopped while the card was open: the prompt still happened (the
            # stored request is left as it is, as for the Bash gate)
            _log_prompt(rule, "cancelled",
                        input_data, actual_session_id, reason, gate="external_approval_gate",
                        source="cancelled", decided_by=None, prompted=True)
            raise
        permission_mgr.remove_pending_request(request_id)
        decided_by = permission_mgr.pop_decided_by(request_id)
        if decision == "approve" and decided_by not in ("person", "host"):
            # an approval with no record of who gave it is no approval
            logger.warning("[DENIED] approval of %s has no decider record", request_id)
            decision = "deny"
        # one row per prompt, so this gate's prompt volume can be measured (r2 §G)
        _log_prompt(rule,
                    decision if decision in ("approve", "timeout") else "deny",
                    input_data, actual_session_id, reason, gate="external_approval_gate",
                    source=_answer_source(decision, decided_by), decided_by=decided_by,
                    prompted=True)

        if tool_name == computer_use.ACT_CONFIRMED_TOOL:
            # the element the card named may be acted on once only when approved
            computer_use.decided(actual_session_id, tool_use_id, decision == "approve")
        if decision == "approve":
            if decided_by == "person":
                _count_required_approval_soon(actual_session_id)
            return {"decision": "approve"}

        if decision == "timeout":
            reason = (
                "审批超时（Approval timed out after 4 hours）: the external tool call "
                "was auto-denied because no decision was received. Re-run if still needed."
            )
        else:
            reason = f"User denied external tool call: {tool_name}"

        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": reason,
            }
        }

    return external_approval_gate


# ---------------------------------------------------------------------------
# Background-command guard — runaway/hang prevention (PreToolUse, Bash)
# ---------------------------------------------------------------------------
# The CLI bounds every command: in the foreground by its timeout (at it the command moves to
# the background), with run_in_background by the background timeout, at which it is stopped;
# either way its end is reported. Refused is what leaves the call, so no limit ends it and
# nobody sees it (anthropics/claude-code#61568): a detached process, and an `&` with no `wait`
# or `kill` after it. A help against mistakes: which job those mean is not followed.

_BG_DETACHERS = frozenset({"nohup", "gnohup", "disown", "setsid"})
#: the words that wait for a job or end one
_ENDS_JOBS_RE = re.compile(r"(?<![\w-])(?:wait|kill|pkill|killall)(?![\w-])")
#: the ``&`` that puts a job in the background, among separators (not ``&&``, ``|&``)
_JOB_SEP_RE = re.compile(r"(?<![&|])&(?!&)")


def _is_backgrounded(command: str) -> bool:
    """True if *command* leaves a process running after its call: a detach word that runs
    (``nohup x``, ``timeout 9 setsid x``, ``disown``), or an ``&`` with none of _ENDS_JOBS_RE
    after the last one (``pkill -f srv; ./srv &`` leaves a server behind)."""
    seps: "list[str]" = []
    segments = _gate_shell_segments(command, seps) or []
    for seg in segments:
        launchers = seg[:len(seg) - len(_command_words(seg)) + 1]
        if any(os.path.basename(w) in _BG_DETACHERS for w in launchers):
            return True
    jobs = [k for k, sep in enumerate(seps) if _JOB_SEP_RE.search(sep)]
    return bool(jobs) and not any(_ENDS_JOBS_RE.search(" ".join(seg)) for seg in segments[jobs[-1]:])


async def background_command_guard(
    input_data: dict[str, Any],
    tool_use_id: str | None,
    context: Any,
) -> dict[str, Any]:
    """PreToolUse (Bash): refuse a command that leaves a process running after its call."""
    if input_data.get("tool_name") != "Bash":
        return {"decision": "approve"}
    tool_input = input_data.get("tool_input", {}) or {}
    command = tool_input.get("command", "") or ""
    if not command or not _is_backgrounded(command):
        return {"decision": "approve"}
    logger.warning("[BLOCKED] Command that leaves a process running denied: %s", command[:80])
    return _deny_result(
        "This command leaves a process running after it ends: no time limit stops it and nobody "
        "is told when it ends. Run a long command or a server as a Bash call of its own with "
        "run_in_background: true and a `timeout`, without nohup, setsid, disown or a trailing "
        "`&`. To run several commands side by side in one call, put `wait` (or `kill`) after "
        "the last `&`.")


# ---------------------------------------------------------------------------
# commit-command parsing (active_run_commit_gate)
# ---------------------------------------------------------------------------
# _AGENT_AUDIT_DIR: every pipeline run's event log and the Bot stores
# (audit_marker_write_gate guards it).

_AGENT_AUDIT_DIR = get_app_data_dir() / "state" / "pipeline_agent_audit"

# Shell redirection OPERATORS whose own token is NEVER a pathspec. Two shapes, handled
# differently in the pathspec walk (run_68245424 Gate-2 correctness finding):
#   • BARE operator (`>`, `>>`, `<`, `&>`, `2>`, `1>>`, `>&`, `&>>`): its OPERAND is a
#     SEPARATE following token (`git commit -m x > out.log`) — BOTH the operator AND the
#     operand must be skipped, else the operand (`out.log`) is collected as a FALSE
#     pathspec → a legitimate reviewed commit is FALSE-DENIED.
#   • SELF-CONTAINED (`>out.log`, `2>&1`, `<<EOF`, `<<-EOF`): operator+target are one
#     token — skip just that one token.
# Matching only these unambiguous shapes keeps a real filename (which never starts with a
# redirection operator) from being skipped — fail-safe in BOTH directions.
_REDIR_BARE_OP_RE = re.compile(r"^\d*(?:>>|<<<|>&|&>>|&>|>|<)$")       # operand is NEXT token
_REDIR_SELF_CONTAINED_RE = re.compile(r"^\d*(?:>>|>|<)\S+$|^<<-?\S*$|^\d*>&\d+$|^&>\S+$")


# A heredoc opener `<<[-][ ]WORD` whose WORD is an IDENTIFIER, bare or fully quoted
# ('EOF' / "EOF" / \\EOF). Requiring an identifier keeps `$((1<<2))` / `$[1<<2]` (shift
# operators) from ever being read as a heredoc; real heredoc delimiters are words.
# The opener must END at a word boundary (whitespace / operator / end), so `<<EOF.txt`
# or `<<EO"F"` (shapes this model does not cover) are simply not recognised → kept.
_HEREDOC_OPENER_RE = re.compile(
    r"<<(?P<dash>-?)[ \t]*(?P<delim>'(?P<q1>[A-Za-z_]\w*)'|\"(?P<q2>[A-Za-z_]\w*)\""
    r"|\\(?P<bs>[A-Za-z_]\w*)|(?P<bare>[A-Za-z_]\w*))(?=[\s;&|<>()]|$)"
)


def _redirect_glued_to_word(command: str, i: int) -> bool:
    """True iff the unquoted `<`/`>` at *i* starts a redirect operator that is glued to
    the preceding WORD (`commit>out`, `commit<<EOF`). False when nothing precedes it,
    it follows whitespace / an operator char, it continues an operator (`>>`, `&>`), or
    the preceding word is an all-digit fd number at a word start (`2>&1`)."""
    if i == 0 or command[i - 1] in " \t\n\r;&|()<>":
        return False
    j = i - 1
    while j >= 0 and command[j].isdigit():
        j -= 1
    if j < i - 1 and (j < 0 or command[j] in " \t\n\r;&|("):
        return False  # `2>&1` / `0<<EOF`: an fd number, part of the operator
    return True


def _normalize_newlines_quote_aware(command: str) -> str:
    """*command* with each newline that ends a command written as ` ; ` and heredoc BODIES
    dropped, so the shlex split that runs next sees only shell code.

    Quotes are read as POSIX shells read them (a divergence from shlex would hide a command):
    single quotes literal, ``$'...'`` with backslash escapes, a backslash quoting the next
    character in double quotes and in plain text, ``$(`` inside double quotes plain text
    again until its ``)``; a newline inside quotes stays in its word. A ``\\<newline>`` joins
    the lines. A comment is kept to the end of its line; a ``#`` inside a word is escaped, so
    shlex keeps it. An unquoted ``<`` / ``>`` glued to a word gets a space before it.

    A heredoc (``<<[-]WORD``, an identifier, bare or quoted; not ``<<<``, not a shift inside
    ``$((…))``) is dropped only when its terminator line is found: dropping real command text
    would hide a command, keeping data only collects too much."""
    out: list[str] = []
    # Context stack: "top" (unquoted command text), "dq" (inside "..."), "cmd" (inside
    # `$(...)` / `(...)` — unquoted rules again, even when nested in a "..."), "arith"
    # (the two paren frames of `$((...))` / `((...))` — same rules as "cmd").
    stack: list[str] = ["top"]
    pending: list[tuple[str, bool]] = []  # heredocs opened on the current line
    # A comment runs to the end of its line: no `<<WORD` in it is a heredoc (recognising
    # one would drop the real code below it, fail-OPEN), and the newline that ends it is
    # kept raw in front of the separator.
    hash_on_line = False
    escaped_to = -1          # where the last backslash escape in unquoted text ended
    i = 0
    n = len(command)
    # a word no line is can end no heredoc: said once, not searched for per opener
    lines = {ln.strip("\r").lstrip("\t") for ln in command.split("\n")} if "<<" in command else ()

    def _sep() -> str:
        # A newline nested anywhere inside "..." is literal DATA inside one shlex token;
        # only an unquoted newline separates commands.
        return "\n" if "dq" in stack else " ; "

    while i < n:
        c = command[i]
        ctx = stack[-1]
        if ctx == "dq":
            # double-quote: backslash escapes the next char, so `\"` stays inside.
            if c == "\\" and i + 1 < n:
                out.append(command[i:i + 2]); i += 2; continue
            if command.startswith("$((", i):
                out.append("$(("); stack += ["arith", "arith"]; i += 3; continue
            if command.startswith("$(", i):
                out.append("$("); stack.append("cmd"); i += 2; continue
            out.append(c)
            if c == '"':
                stack.pop()
            i += 1
            continue
        # ctx is "top" or "cmd": unquoted shell rules.
        # A backslash escapes the next char (a `\'`/`\"` does NOT open a span).
        # A `\<newline>` continues the line: bash removes both, so `git -C x \`+newline
        # +`reset --hard` is one command (kept, it left a "\n" token that hid the
        # subcommand). A comment is copied to the end of its line below, so a
        # continuation is never read inside one.
        if c == "\\" and i + 1 < n:
            if command[i + 1] == "\n" and not hash_on_line:
                i += 2
                continue
            out.append(command[i:i + 2]); i += 2; escaped_to = i; continue
        if command.startswith("$'", i):
            # ANSI-C quoting `$'...'`: backslash escapes inside, so `$'\''` is ONE quote
            # char — modelled so it cannot invert the quote state.
            j = i + 2
            while j < n and command[j] != "'":
                j += 2 if command[j] == "\\" else 1
            # written as plain quotes: shlex knows no `$'...'`
            out.append(shlex.quote(re.sub(r"\\(['\\])", r"\1", command[i + 2:j])) if j < n else command[i:])
            i = j + 1; continue
        if c == "'":
            # single-quote: literal; only `'` ends it (backslash NOT special in POSIX).
            # An UNCLOSED quote copies the rest verbatim (fail-closed: merges segments).
            j = command.find("'", i + 1)
            j = n if j == -1 else j + 1
            out.append(command[i:j]); i = j; continue
        if c == '"':
            out.append(c); stack.append("dq"); i += 1; continue
        if command.startswith("$((", i) or command.startswith("((", i):
            # Arithmetic: two ordinary paren frames (each closes on `)`, newlines are
            # handled as in any frame), tagged so `<<` inside is a SHIFT, never a heredoc.
            k = 3 if c == "$" else 2
            out.append(command[i:i + k]); stack += ["arith", "arith"]; i += k; continue
        if command.startswith("$(", i):
            out.append("$("); stack.append("cmd"); i += 2; continue
        if c == "(":
            out.append(c); stack.append("cmd"); i += 1; continue
        if c == ")" and ctx in ("cmd", "arith"):
            out.append(c); stack.pop(); i += 1; continue
        if c == "#":
            if i and (command[i - 1] not in " \t\n\r;&|(" or escaped_to == i):
                # bash starts a comment only at a word's start: `a#b`, `${#x}`, `$(x)#`
                # and `a\ #` keep their `#`. Escaped, so shlex (which would read any `#`
                # as a comment) keeps it as a character too.
                out.append("\\#"); i += 1; continue
            # a comment, to the end of its line: bash reads no quote in it, so it is copied
            # as it is (shlex skips it up to the raw newline the separator keeps)
            hash_on_line = True
            j = command.find("\n", i)
            j = n if j == -1 else j
            out.append(command[i:j]); i = j; continue
        if c == "&" and ctx == "arith":
            out.append("\\&"); i += 1; continue              # a bitwise and, no job
        if c in "<>" and "arith" not in stack and (_redirect_glued_to_word(command, i)
                                                   or i and command[i - 1] == ")"):
            # `git commit<<EOF` / `git commit>out`: bash splits the operator off the word,
            # shlex does not — a glued `commit<<EOF` token would hide the commit (fail-OPEN,
            # pre-existing). Emit a space so the word and the operator tokenize apart.
            out.append(" ")
        if (command.startswith("<<", i) and not command.startswith("<<<", i)
                and (i == 0 or command[i - 1] != "<") and "arith" not in stack
                and not hash_on_line):
            m = _HEREDOC_OPENER_RE.match(command, i)
            if m:
                word = m.group("q1") or m.group("q2") or m.group("bs") or m.group("bare")
                pending.append((word, bool(m.group("dash"))))
                # Glue `<< EOF` → `<<EOF` so the token walker skips it as ONE
                # self-contained redirect (its delimiter is never a pathspec).
                out.append("<<" + (m.group("dash") or "") + m.group("delim"))
                i = m.end()
                continue
            out.append("<<"); i += 2; continue
        if c in ("\n", "\r"):
            # after a comment the separator keeps a raw newline in front: shlex reads a
            # comment up to a newline, so the comment ends at its own line as in bash
            out.append("\n" + _sep() if hash_on_line and "dq" not in stack else _sep())
            i += 1
            hash_on_line = False
            if c == "\n" and pending:
                # Drop each pending heredoc body, in order — but ONLY when its exact
                # terminator line (bash rule; `<<-` strips leading TABs) is found. No
                # terminator → the text is KEPT and scanned as code: wrongly dropping real
                # command text would be fail-OPEN, keeping data is only over-collection.
                for word, strip_tabs in pending:
                    k = i if word in lines else n
                    found = None
                    while k < n:
                        j = command.find("\n", k)
                        line = command[k:] if j == -1 else command[k:j]
                        nxt = n if j == -1 else j + 1
                        cand = line.rstrip("\r")
                        if strip_tabs:
                            cand = cand.lstrip("\t")
                        if cand == word:
                            found = nxt
                            break
                        k = nxt
                    if found is None:
                        break  # keep this body (and any later ones) as code
                    i = found
                    out.append(_sep())
                pending = []
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _segment_is_git_commit(tokens: list[str]) -> bool:
    """True iff this ONE already-separator-split segment is a `git commit`.

    Mirrors _segment_remote_effect's wrapper/env-assignment strip + git global-option
    skip so `env X=y git -C path commit`, `sudo git commit`, `git -c k=v commit`,
    `timeout 600 git commit` all match. Only the `commit` subcommand — NOT
    add/status/log/diff/push."""
    tokens = _skip_leading_wrappers(tokens)
    if not tokens or tokens[0] != "git":
        return False
    k = 1
    while k < len(tokens):
        t = tokens[k]
        if t in ("-C", "-c", "--namespace"):
            k += 2  # option that consumes a value
        elif t.startswith(("--git-dir", "--work-tree", "--namespace=", "-C", "-c")):
            k += 1  # =form, self-contained
        elif t.startswith("-"):
            k += 1  # any other global flag
        else:
            break  # the subcommand
    return k < len(tokens) and tokens[k] == "commit"


def _command_has_git_commit(command: str) -> bool:
    """A command of *command* is a ``git commit`` (one that does not parse: its text says so)."""
    segments = _gate_shell_segments(command)
    if segments is None:
        return bool(re.search(r"\bgit\b[^;&|]*\bcommit\b", command))
    return any(_segment_is_git_commit(seg) for seg in segments)


_GATE_GIT_TIMEOUT = 3  # per git subprocess — a gate that shells git must never hang the commit
# (The hook chain bounds each gate as a whole: hook_builder.HOOK_TIMEOUT_SECONDS.)


def _gate_repo_root_for(dir_path: str) -> str | None:
    """realpath of `git -C <dir> rev-parse --show-toplevel`, or None if not a repo
    / git error."""
    if not dir_path:
        return None
    try:
        r = subprocess.run(  # lifetime: a short local git command; starts no long-lived children
            ["git", "-C", dir_path, "rev-parse", "--show-toplevel"],
            capture_output=True, text=True, timeout=_GATE_GIT_TIMEOUT,
        )
        if r.returncode != 0:
            return None
        top = r.stdout.strip()
        return os.path.realpath(top) if top else None
    except (OSError, subprocess.SubprocessError):
        return None


# Sentinel: the commit retargets git at another repo via a global option
# (`git -C <other> commit`); we cannot bind coverage there → the gate DENYs
# (never fail-open) — Gate-2 HIGH (git -C bypass).
_PENDING_CROSS_REPO = object()


# ── Single-commit pathspec ("--only") fast path ─────────────────────────────────
# `git commit [--] <paths>` (no -a/-i/-p) commits ONLY those paths and leaves every
# other staged entry staged. The general path below still seeds pending with the WHOLE
# staged index, so a file a PARALLEL session staged was demanded as review coverage and
# the commit false-DENIED. The fast path narrows pending to the literal paths, but ONLY
# for the one command shape whose meaning we can prove; everything else keeps the
# general (wider) set. Each condition below closes a reproduced fail-open:
#   • the whole command is ONE simple command `git commit …` with NO shell operator
#     token at all, by an operator-aware tokenizer (plain shlex splits on whitespace
#     only, so `-m fix& a.py` reads as a value `fix&` while bash backgrounds a bare
#     `git commit` of the whole index). This also excludes `cd`, functions, `source`,
#     subshells, wrappers, a second unrecognised commit, and every redirect (a quoted
#     `'>x.py'` is a real file name once quotes are gone).
#   • no command substitution anywhere (`$(`, backtick, `<(`, `>(`) and no heredoc or
#     here-string (`<<`, `<<<`: an unquoted-delimiter heredoc body runs `$(…)`, and its
#     quotes are gone after tokenizing). One exception: the `-m "$(cat <<'EOF' … EOF)"`
#     message, whose delimiter quotes survive inside the double-quoted token.
#   • no expansion characters in ANY argument, option values included: `-m *.py a.py`
#     globs into extra pathspecs.
#   • every option an EXACT git-commit option (git 2.48 `git commit -h` plus the hidden
#     --allow-empty/--allow-empty-message). git accepts unambiguous long-option PREFIXES
#     (`--tra x` == `--trailer x`), so an unknown name could be an option whose value we
#     would misread as a path → not eligible. --amend is excluded: the rewritten commit
#     also carries the original HEAD's changes.
#   • every pathspec a plain path whose `git ls-files --full-name` match is EXACTLY
#     itself (not a directory prefix of a deleted tree, not a glob), whose HEAD-tree
#     match (`git ls-tree -r HEAD`) adds nothing else (a dir→file type change commits
#     the deletion of the old tree), and not a symlink or directory on disk. The
#     literal paths are then exactly the committed set.
# The general walk in _pending_commit_paths shares the option tables below.
_COMMIT_LONG_VALUE_OPTS = frozenset({
    "--file", "--author", "--date", "--message", "--reedit-message", "--reuse-message",
    "--fixup", "--squash", "--trailer", "--template", "--cleanup",
})
_COMMIT_LONG_FLAG_OPTS = frozenset({
    "--quiet", "--verbose", "--reset-author", "--signoff", "--edit", "--status",
    "--gpg-sign", "--only", "--no-verify", "--verify", "--dry-run", "--short",
    "--branch", "--ahead-behind", "--porcelain", "--long", "--null",
    "--no-post-rewrite", "--post-rewrite", "--untracked-files", "--allow-empty",
    "--allow-empty-message",
})
# Options that pull in paths/files beyond the literal pathspecs → never eligible.
_COMMIT_INDEX_SWEEP_OPTS = frozenset({
    "--all", "--include", "--interactive", "--patch", "--pathspec-from-file",
    "--pathspec-file-nul", "--amend",
})
_COMMIT_SHORT_VALUE = frozenset("FmcCt")   # value is the rest of the cluster or next token
_COMMIT_SHORT_FLAG = frozenset("qvsenoz")  # value-less
_COMMIT_SHORT_OPTARG = frozenset("Su")     # optional value, only ever STUCK (-Skey, -uno)
# Characters bash expands in an unquoted word (quotes are gone after tokenizing, so a
# quoted `*` is rejected too — that only costs the fast path, never safety).
_ARG_UNSAFE_CHARS = frozenset("*?[{~$`")
# ...plus what git or bash read specially inside a pathspec word.
_PATHSPEC_UNSAFE_CHARS = _ARG_UNSAFE_CHARS | frozenset("]}\\!:'\"#")
_SUBSTITUTION_MARKERS = ("$(", "`", "<(", ">(")
_SHELL_OPERATOR_CHARS = frozenset("();<>|&")
# `-m "$(cat <<'EOF' … EOF)"` — the commit-message convention. The command text has been
# through _normalize_newlines_quote_aware, which has ALREADY DROPPED a heredoc body
# once its terminator line is found, so a safe message heredoc reads exactly
# `$(cat <<'EOF'` + whitespace + `)`. Anything else left between them is text bash
# would run (an early terminator followed by commands, an unterminated body). QUOTED
# delimiter only: with an unquoted one bash expands `$(…)` inside the (dropped) body.
_SAFE_MSG_HEREDOC_RE = re.compile(r"\A(?:--message=)?\$\(cat <<-?(['\"])\w+\1\s*\)\Z")


def _is_safe_message_heredoc(token: str) -> bool:
    return bool(_SAFE_MSG_HEREDOC_RE.match(token))


def _operator_aware_tokens(normalized: str) -> list[str] | None:
    """Tokenize like a shell word splitter: unquoted operator characters become their own
    tokens (`fix&` → `fix`, `&`), quoted spans stay whole, `#` is never a comment (a
    dropped comment could hide a real pathspec). None if the text does not tokenize."""
    import shlex as _shlex
    lexer = _shlex.shlex(normalized, posix=True, punctuation_chars=True)
    lexer.whitespace_split = True
    lexer.commenters = ""
    try:
        return list(lexer)
    except ValueError:
        return None


def _commit_only_mode_pathspecs(args: list[str]) -> list[str] | None:
    """Pathspecs of a `git commit` argv (tokens after `commit`) iff every option is an
    exact known git-commit option and none sweeps the index; else None."""
    paths: list[str] = []
    after_dashdash = False
    i = 0
    while i < len(args):
        t = args[i]
        if after_dashdash:
            paths.append(t)
            i += 1
            continue
        if t == "--":
            after_dashdash = True
            i += 1
            continue
        if t.startswith("--"):
            name, eq, _val = t.partition("=")
            negated = "--" + name[5:] if name.startswith("--no-") else None
            if name in _COMMIT_INDEX_SWEEP_OPTS:
                return None
            if name in _COMMIT_LONG_VALUE_OPTS:
                if not eq:
                    if i + 1 >= len(args):
                        return None
                    i += 1  # the value token
            elif name in _COMMIT_LONG_FLAG_OPTS:
                pass
            elif negated and (negated in _COMMIT_LONG_FLAG_OPTS
                              or negated in _COMMIT_LONG_VALUE_OPTS):
                pass  # --no-<option>: value-less
            else:
                return None  # unknown or abbreviated long option
        elif t.startswith("-") and len(t) > 1:
            cluster = t[1:]
            j = 0
            while j < len(cluster):
                c = cluster[j]
                if c in _COMMIT_SHORT_VALUE:
                    if j + 1 == len(cluster):  # value is the next token
                        if i + 1 >= len(args):
                            return None
                        i += 1
                    break  # rest of the cluster (if any) is the value
                if c in _COMMIT_SHORT_OPTARG:
                    break  # optional value is the rest of the cluster
                if c not in _COMMIT_SHORT_FLAG:
                    return None  # -a/-i/-p (index sweep) or unknown
                j += 1
        else:
            paths.append(t)
        i += 1
    return paths


def _single_commit_only_paths(root: str, dir_path: str, normalized: str) -> set[str] | None:
    """The exact pending set for a provable single-command pathspec commit, or None when
    the command is not that shape (caller then uses the general, wider computation).
    `normalized` is the command after _normalize_newlines_quote_aware."""
    tokens = _operator_aware_tokens(normalized)
    if not tokens or len(tokens) < 3 or tokens[0] != "git" or tokens[1] != "commit":
        return None
    for tok in tokens:
        if _is_safe_message_heredoc(tok):
            continue
        if not tok or all(c in _SHELL_OPERATOR_CHARS for c in tok):
            return None  # a shell operator: a second command, a redirect, a group
        if "<<" in tok or any(m in tok for m in _SUBSTITUTION_MARKERS):
            return None
        if any(c in _ARG_UNSAFE_CHARS for c in tok):
            return None
    paths = _commit_only_mode_pathspecs(tokens[2:])
    if not paths:
        return None
    base = dir_path or root
    out: set[str] = set()
    rels: set[str] = set()
    for p in paths:
        if not p or p.startswith("-") or any(c in _PATHSPEC_UNSAFE_CHARS for c in p):
            return None
        ap = p if os.path.isabs(p) else os.path.join(base, p)
        if os.path.islink(ap) or os.path.isdir(ap):
            return None
        real = os.path.realpath(ap)
        rel = os.path.relpath(real, root)
        if rel.startswith(".."):
            return None
        out.add(real)
        rels.add(rel.replace(os.sep, "/"))
    try:
        r = subprocess.run(  # lifetime: a short local git command; starts no long-lived children
            ["git", "-C", base, "ls-files", "-z", "--full-name", "--", *paths],
            capture_output=True, timeout=_GATE_GIT_TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if r.returncode != 0:
        return None
    matched = {m.decode("utf-8", "surrogateescape") for m in r.stdout.split(b"\0") if m}
    if matched != rels:
        return None  # untracked, a directory prefix, or a case/normalization mismatch
    # A partial commit also matches the pathspec against HEAD: a path that was a
    # DIRECTORY in HEAD and is a file now commits the deletion of everything under it.
    # Unborn HEAD (ls-tree fails) → not provable here → general path.
    try:
        t = subprocess.run(  # lifetime: a short local git command; starts no long-lived children
            ["git", "-C", base, "ls-tree", "-r", "-z", "--full-name", "--name-only",
             "HEAD", "--", *paths],
            capture_output=True, timeout=_GATE_GIT_TIMEOUT,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if t.returncode != 0:
        return None
    in_head = {m.decode("utf-8", "surrogateescape") for m in t.stdout.split(b"\0") if m}
    if not in_head <= rels:
        return None
    return out


def _same_repo(option: str, value: str, root: str) -> bool:
    """Whether git option *option* (``-C`` / ``--work-tree`` / ``--git-dir``) at *value*
    still names the repository at *root*. A ``-C`` that resolves to no repo is git's
    own error (nothing commits). A ``--git-dir`` is that repo's git directory: the same
    repo when it is *root*'s own ``.git`` (a main checkout) or its common dir."""
    if option == "--git-dir":
        real = os.path.realpath(value)
        if real == os.path.realpath(os.path.join(root, ".git")):
            return True
        try:
            r = subprocess.run(["git", "-C", root, "rev-parse", "--git-common-dir"],  # lifetime: a short local git command; starts no long-lived children
                               capture_output=True, text=True, timeout=_GATE_GIT_TIMEOUT)
            common = r.stdout.strip() if r.returncode == 0 else ""
        except (OSError, subprocess.SubprocessError):
            return False
        return bool(common) and real == os.path.realpath(os.path.join(root, common))
    other = _gate_repo_root_for(value)
    return other == root or (other is None and option == "-C")


def _commit_dirs(dir_path: str, command: str) -> "tuple[str, str]":
    """(the shell's directory when the first ``git … commit`` of *command* starts, the
    directory that commit runs in): *dir_path*, moved by each ``cd <dir>`` before it (R1
    review r2), then by each ``git -C <dir>`` before ``commit``, in order (a relative
    one against the previous directory, as the shell and git do). *dir_path* twice when
    there is none or the command does not split (R1 review r1: a ``git -C <repo>
    commit`` from a non-repo cwd was unbound)."""
    import shlex as _shlex
    try:
        tokens = _shlex.split(_normalize_newlines_quote_aware(command))
    except ValueError:
        return dir_path, dir_path
    cwd = dir_path
    for i, tok in enumerate(tokens):
        if tok == "cd" and (i == 0 or tokens[i - 1] in (";", "&&", "||")) \
                and i + 1 < len(tokens) and tokens[i + 1] not in (";", "&&", "||", "|", "&"):
            cwd = os.path.join(cwd, os.path.expanduser(tokens[i + 1]))
            continue
        if os.path.basename(tok) != "git":
            continue
        here, j = cwd, i + 1
        while j < len(tokens) and tokens[j] != "commit":
            if tokens[j] == "-C" and j + 1 < len(tokens):
                here = os.path.join(here, os.path.expanduser(tokens[j + 1]))
                j += 2
                continue
            if tokens[j] in (";", "&&", "||", "|", "&"):
                break
            j += 1
        if j < len(tokens) and tokens[j] == "commit":
            return cwd, here
    return dir_path, dir_path


def _commit_identity(path: str) -> str:
    """The canonical identity of a file a commit names (R1 review r2): its PARENT is
    realpath'd (so two spellings of the same directory agree), but the final component
    is kept verbatim. A tracked symlink is committed AS the link, not as what it points
    at, so resolving the leaf would move it out of the repo and past the gate."""
    path = path if os.path.isabs(path) else os.path.abspath(path)
    parent, name = os.path.split(path)
    return os.path.join(os.path.realpath(parent), name)


def _pending_commit_paths(dir_path: str, command: str):
    """The set of ABSOLUTE paths a `git commit` is about to commit; or None if
    uncomputable (not a repo / git error / timeout → gate fails OPEN); or the
    _PENDING_CROSS_REPO sentinel if a global option retargets another repo (→ DENY).

    A command that is exactly one provable pathspec commit (`git commit [opts] -- f1 f2`,
    see _single_commit_only_paths) returns just those files: git commits only them, so
    files a parallel session staged are not demanded. Every other shape folds EVERY
    sweep form: staged (`--cached`), `-a/--all` / `--pathspec-from-file` working-tree,
    positional pathspec, `-o/--only` — a deliberately wide set. Git-diff paths are
    repo-root-relative; a positional pathspec is COMMITTER-CWD-relative (git
    semantics), NOT root-relative."""
    import shlex as _shlex
    origin, dir_path = _commit_dirs(dir_path, command)
    root = _gate_repo_root_for(dir_path)
    if root is None:
        return None

    # Isolate the `git commit` command's own argv BEFORE token-walking. A heredoc/`-F -`
    # message body or OTHER commands in a multi-line Bash script must NOT leak their words
    # as FALSE positional pathspecs (false-DENY, run_463715dc), AND a real positional
    # pathspec must NOT be dropped (fail-OPEN, run_68245424).
    #
    # ROOT FIX (run_68245424 — replaces the old raw-text `_HEREDOC_BODY_RE` pre-strip):
    # the pre-strip ran a MULTILINE/DOTALL regex on RAW command text with NO shell-quote
    # context, so a shell-QUOTED `<<A` inside `-m "<<A\n"` was mis-read as a real heredoc;
    # its phantom body swallowed the real `secret.py` pathspec → pending missed it →
    # fail-OPEN (verified: bash commits secret.py, the gate did not see it). The fix is to
    # stop guessing shell syntax on raw text: normalize newlines QUOTE-AWARELY (a newline
    # inside a quoted span is literal data, not a separator), then let shlex tokenize.
    #   • quoted `<<A\n` → stays inside the `-m` value token; `secret.py` stays a token in
    #     the SAME commit segment → collected as a pathspec → covered-check sees it.
    #   • a REAL (unquoted) heredoc body → DROPPED by the normalizer once its terminator
    #     line is found (it is stdin DATA),
    #     so its words never become pathspecs and a stray `'`/`"` in it (`don't`, an
    #     odd `"`) can no longer invert quote state and push shlex into the whitespace
    #     fallback that turned every body word into a pathspec (the `-F - <<'EOF'`
    #     false-DENY).
    # No regex on raw text: heredocs are recognised only in UNQUOTED context. An unclosed quote only MERGES segments (over-collect →
    # fail-CLOSED). `-a`/`--cached` sweeps still come from `git diff` below, independent.
    _normalized = _normalize_newlines_quote_aware(command)
    _shlex_ok = True
    try:
        _all = _shlex.split(_normalized)
    except ValueError:
        # ONE segment like HEAD (over-collect = fail-closed): drop only the separators
        # the normalizer inserted; terminated heredoc bodies stay dropped.
        _all = _normalized.replace(" ; ", " ").split()
        _shlex_ok = False
    _resplit: list[str] = []
    for _tok in _all:
        if ";" in _tok and _tok != ";":
            _parts = _tok.split(";")
            for _idx, _p in enumerate(_parts):
                if _p:
                    _resplit.append(_p)
                if _idx < len(_parts) - 1:
                    _resplit.append(";")
        else:
            _resplit.append(_tok)
    _all = _resplit
    _SEP = {";", "&&", "||", "|", "&"}
    _segments: list[list[str]] = []
    _cur: list[str] = []
    for _tok in _all:
        if _tok in _SEP:
            if _cur:
                _segments.append(_cur)
            _cur = []
        else:
            _cur.append(_tok)
    if _cur:
        _segments.append(_cur)
    # A provable single-segment pathspec commit is gated on exactly its literal paths,
    # so a file a parallel session staged is no longer demanded (see the fast-path block
    # above _single_commit_only_paths). Any other shape falls through to the wider set.
    if _shlex_ok:
        _only = _single_commit_only_paths(root, dir_path, _normalized)
        if _only is not None:
            return _only
    # (3) W3: select EVERY segment that is a `git commit` (via _segment_is_git_commit,
    #     which strips wrappers/env-assignments/git global options) — NOT a bare
    #     `"commit" in seg` (which would match a `-m "commit the fix"` message value).
    #     ALL commit segments, not just the first: a chained `git commit A && git commit B`
    #     is ONE PreToolUse command, and the gate computes pending ONCE for it — so a
    #     SECOND commit's positional pathspec must enter pending too, or an unreviewed
    #     path it commits (one NOT in `git diff --cached`, e.g. a modified-not-staged file
    #     committed by a positional pathspec) silently sneaks past `pending ⊆ covered`
    #     (Gate-2 HIGH fail-open, run_463715dc — the single-segment version I first shipped
    #     had exactly this hole). Fall back to the whole token stream if NO segment matches
    #     (defensive: over-collect rather than silently empty pending → never fail-open).
    commit_segments = [seg for seg in _segments if _segment_is_git_commit(seg)]
    if not commit_segments:
        commit_segments = [_all]

    # GLOBAL options BEFORE `commit` retarget git: `-C <dir>` / `--git-dir=` /
    # `--work-tree=` can point at ANOTHER repo → the pending set computed against
    # dir_path would be wrong (Gate-2 HIGH bypass: `git -C /other commit` unreviewed).
    # If a retarget resolves to a DIFFERENT root, we cannot bind it → DENY sentinel.
    # Checked for EVERY commit segment — a retarget in ANY chained commit poisons the bind.
    for _seg in commit_segments:
        try:
            _ci = _seg.index("commit")
        except ValueError:
            _ci = len(_seg)
        _g = 1  # skip tokens[0] == "git"
        while _g < _ci:
            gt = _seg[_g]
            # a retarget that names another repo, or one that cannot be resolved to a
            # work tree (a bare --git-dir), cannot be bound: refused (R1 review r1)
            if gt in ("-C", "--git-dir", "--work-tree") and _g + 1 < _ci:
                if not _same_repo(gt, os.path.join(origin, _seg[_g + 1]), root):
                    return _PENDING_CROSS_REPO
                _g += 2; continue
            if gt.startswith(("--git-dir=", "--work-tree=")):
                name, value = gt.split("=", 1)
                if not _same_repo(name, os.path.join(origin, value), root):
                    return _PENDING_CROSS_REPO
            if gt == "-c" and _g + 1 < _ci:
                _g += 2; continue  # -c key=val consumes a value
            _g += 1

    def _diff(*extra: str) -> list[str] | None:
        try:
            r = subprocess.run(  # lifetime: a short local git command; starts no long-lived children
                ["git", "-C", root, "diff", "--name-only", *extra],
                capture_output=True, text=True, timeout=_GATE_GIT_TIMEOUT,
            )
            if r.returncode != 0:
                return None
            return [ln.strip() for ln in r.stdout.splitlines() if ln.strip()]
        except (OSError, subprocess.SubprocessError):
            return None

    root_rels: set[str] = set()  # repo-root-relative (git diff output)
    cwd_paths: list[str] = []     # committer-cwd-relative (positional pathspec / -o)
    staged = _diff("--cached")
    if staged is None:
        return None  # git couldn't answer → uncomputable → caller fails open
    root_rels.update(staged)

    # Decode EACH commit segment's flags/pathspec. Walk tokens AFTER the `commit`
    # subcommand, accumulating cwd_paths/dash_a across ALL commit segments (so a
    # chained second commit's positional pathspec is captured, not dropped — see the
    # per-segment rationale above).
    dash_a = False
    for tokens in commit_segments:
        try:
            ci = tokens.index("commit")
        except ValueError:
            ci = 0
        i = ci + 1
        while i < len(tokens):
            t = tokens[i]
            # Shell REDIRECTION tokens are not pathspecs. Two shapes (run_68245424 Gate-2
            # correctness finding — the earlier version skipped only the operator token
            # and left `> out.log`'s OPERAND `out.log` to be collected as a FALSE pathspec
            # → a reviewed commit false-DENIED):
            #   • BARE operator (`>`,`>>`,`<`,`2>`,`&>`,`>&`…): operand is the NEXT token →
            #     skip BOTH.
            #   • SELF-CONTAINED (`>out.log`,`2>&1`,`<<EOF`,`<<-EOF`): one token → skip it.
            # Only these unambiguous shapes match; a real filename never starts with a
            # redirection operator, so nothing real is skipped (fail-safe both ways).
            if _REDIR_BARE_OP_RE.match(t):
                i += 2  # operator + its operand (the redirect target), both non-pathspec
                continue
            if _REDIR_SELF_CONTAINED_RE.match(t):
                i += 1
                continue
            if t == "--":
                cwd_paths.extend(tokens[i + 1:]); break
            if t.startswith("--"):
                name, eq, inline_val = t.partition("=")
                if name == "--all":
                    dash_a = True
                elif name == "--only":
                    if eq:
                        cwd_paths.append(inline_val)               # --only=path
                    elif i + 1 < len(tokens):
                        cwd_paths.append(tokens[i + 1]); i += 1    # --only path
                elif name in _COMMIT_LONG_VALUE_OPTS or name == "--pathspec-from-file":
                    if name == "--pathspec-from-file":
                        # Its paths live in a file we do not read; any tracked change could
                        # be listed there, so sweep the working tree like -a (widen).
                        dash_a = True
                    if not eq and i + 1 < len(tokens):
                        i += 1  # space form consumes next token (equals form does not)
                # --gpg-sign[=keyid] / --amend / --no-edit / --signoff → no path arg
            elif t.startswith("-") and len(t) > 1:
                # Decode a short-flag cluster. VALUE flags whose value is a SEPARATE token
                # when trailing: -m -C -c -F -t. NOT -S / -u (their value is OPTIONAL and
                # must be STUCK: -Skey, -uno) and NOT -s / -o (no value) — consuming a next
                # token for any of them would swallow a real pathspec (Gate-2 MED:
                # -S secret.py; `-u mine.py` commits mine.py). -o's path is positional.
                cluster = t[1:]
                j = 0
                consumed_next = False
                while j < len(cluster):
                    c = cluster[j]
                    if c == "a":
                        dash_a = True; j += 1; continue
                    if c in _COMMIT_SHORT_OPTARG:
                        break  # optional value, stuck to the flag: rest of cluster
                    if c in _COMMIT_SHORT_VALUE:
                        inline = cluster[j + 1:]  # rest of cluster is this flag's value
                        if not inline and i + 1 < len(tokens):
                            consumed_next = True  # value is the next token; skip it
                        break  # rest of cluster (if any) was this flag's value
                    # value-less short flag (-q -v -e -s -o -n -z…) → skip
                    j += 1
                if consumed_next:
                    i += 1
            else:
                cwd_paths.append(t)  # positional pathspec (cwd-relative in git)
            i += 1

    if dash_a:
        wt = _diff()  # tracked working-tree modifications -a will sweep
        if wt is None:
            return None
        root_rels.update(wt)

    out: set[str] = set()
    for rel in root_rels:  # git-diff output → relative to repo ROOT
        out.add(_commit_identity(rel if os.path.isabs(rel) else os.path.join(root, rel)))
    for p in cwd_paths:    # positional pathspec / -o → relative to committer CWD
        out.add(_commit_identity(p if os.path.isabs(p) else os.path.join(dir_path or root, p)))
    return out


# ---------------------------------------------------------------------------
# active-run commit gate — a live v1 run's files land only through its landing (Bash)
# ---------------------------------------------------------------------------
# A v1 run lands its change (code + its REPORT deliverable) with `pipeline_v1.py land`,
# which checks the logged tests and review first. An agent `git commit` of a path the
# run changed (RunEngine.owned_paths: its logged code facts) would put the change on
# main without those checks, so it is denied and pointed at the landing. The landing
# commits in its own subprocess, never through the agent's Bash tool, so it never
# reaches this gate. A relevant run that cannot be read, or a commit retargeted at
# another repo (`git -C`, `--git-dir`), is denied rather than let through (R1 review).

# Scan root for active pipeline runs: the SwarmWS (config.get_swarmws); runs live at
# Projects/*/.artifacts/runs/*/run.json. A test may pin it by setting this to a path.
_ACTIVE_RUN_GLOB_ROOT: "str | None" = None


def _runs_scan_root() -> str:
    """The workspace whose runs the gates scan: a test's pin, else get_swarmws()."""
    if _ACTIVE_RUN_GLOB_ROOT:
        return _ACTIVE_RUN_GLOB_ROOT
    from config import get_swarmws
    return str(get_swarmws())


class _UnreadableContract(Exception):
    """A run directory's protected contract exists but cannot be read."""

    def __init__(self, run_id: str) -> None:
        super().__init__(run_id)
        self.run_id = run_id


def _runs_touching(pending: set) -> "list[tuple[str, str]]":
    """(project, run_id) of every v1 run whose code a pending path lies in: its
    protected contract names a repo root, or the run has a worktree, that holds the
    path. Read from the run directory's own location and the protected contract only:
    nothing an agent can edit in run.json (R1 review r1). No git, no event fold."""
    from config import get_app_data_dir
    from core import run_worktree
    from core.run_protocol.engine import logged_terminal
    from core.run_protocol.contract import read_contract
    data_dir = get_app_data_dir()
    projects = os.path.join(_runs_scan_root(), "Projects")
    out: list = []
    try:
        project_names = os.listdir(projects)
    except OSError:
        return out
    for project in project_names:
        runs_dir = os.path.join(projects, project, ".artifacts", "runs")
        try:
            run_ids = os.listdir(runs_dir)
        except OSError:
            continue
        for run_id in run_ids:
            if not re.fullmatch(r"run_[A-Za-z0-9_-]+", run_id):
                continue                                 # not a run directory
            # A contract that EXISTS but cannot be read leaves the run's repos unknown:
            # raise, so the caller refuses instead of treating it as owning nothing.
            try:
                contract = read_contract(data_dir, run_id)
            except Exception as exc:  # noqa: BLE001
                # A run whose SIGNED log says it finished cannot own anything now: skip
                # it, so one broken old run does not block every commit (re-audit
                # 84b72ec1 MED). Read from the logged events, never run.json (c772dd92).
                if logged_terminal(data_dir, run_id):
                    logger.warning("run %s: contract unreadable, run finished — skipped",
                                   run_id)
                    continue
                raise _UnreadableContract(run_id) from exc
            if not isinstance(contract, dict):
                continue                                 # no contract: not a v1 run
            homes = []
            for name, root in (contract.get("repo_roots") or {}).items():
                if isinstance(root, str):
                    homes.append(os.path.realpath(root))
                try:
                    homes.append(os.path.realpath(str(run_worktree.wt_path(run_id, name))))
                except Exception as exc:  # noqa: BLE001 — no worktree path for this repo
                    logger.debug("run %s repo %s: no worktree path: %s", run_id, name, exc)
            # homes are realpath'd dirs; a pending identity's parent is realpath'd too
            if any(p == h or p.startswith(h + os.sep) for p in pending for h in homes):
                out.append((project, run_id))
    return out


def _active_run_ownership(touching: "list[tuple[str, str]]") -> "dict[str, tuple[str, set]]":
    """{run_id: (logged owner session, real paths it owns)} for those runs that are not
    terminal. Each run's state, owner and paths come from the run itself (``RunEngine``:
    the logged events' lifecycle and owner transfers, its contract, its code). A run
    that cannot be read raises; the caller then allows the commit with a note."""
    from config import get_app_data_dir
    from core.run_protocol import lifecycle
    from core.run_protocol.engine import RunEngine
    out: dict = {}
    data_dir = get_app_data_dir()
    for project, run_id in touching:
        engine = RunEngine.load(data_dir=data_dir, workspace=_runs_scan_root(),
                                project=project, run_id=run_id)
        if engine.projection()["status"] in lifecycle.TERMINAL:
            continue
        out[run_id] = (engine.owner_session(), engine.owned_paths())
    return out


# A run's reserved directory is <repo>/.aidlc/deliverables/<run_id>/ in every repo it
# lands in (nothing of the run's own is committed there; its REPORT stays in the run's
# records), so it is matched by path shape, not by root.
_DELIVERABLE_PATH_RE = re.compile(r"[\\/]\.aidlc[\\/]deliverables[\\/]([A-Za-z0-9_-]{1,64})[\\/]")


def _active_run_deliverables(pending: set, run_ids: set) -> list:
    """Pending paths under an active run's reserved .aidlc/deliverables/<run_id>/: a
    copy of its REPORT or anything else of the run's own, which is never committed into
    a repository (the REPORT stays in the run's records)."""
    return sorted(p for p in pending
                  if (m := _DELIVERABLE_PATH_RE.search(p)) and m.group(1) in run_ids)


def active_run_commit_deny_text(offending: "list[str]", run_ids: "list[str]") -> str:
    """The active-run commit gate's deny (E): names the landing command that exists."""
    run = run_ids[0] if len(run_ids) == 1 else "<run_id>"
    return (
        "git commit → DENY: this commit touches file(s) owned by an ACTIVE pipeline run ("
        + ", ".join(list(offending)[:5]) + "; run " + ", ".join(list(run_ids)[:3]) + "). "
        "A run's code lands in ONE commit made by the run's DELIVER landing, the reviewed "
        "and tested tree; a commit by hand splits it. FIX: do not `git commit` the run's "
        "code yourself: in DELIVER run `"
        + _v1_cli(f"land --project <project> --run-id {run} --message '<message>'")
        + "`. A run's REPORT stays in the run's records (.artifacts/runs/<run_id>/REPORT.md) "
        "and is never committed, so nothing under .aidlc/deliverables/<run_id>/ is "
        "committed by hand either. If "
        "this is genuinely NOT a pipeline-run file (false match), tell the user: only the "
        "operator can bypass this gate, with SWARM_GATE_FORCE=active_run_commit_gate in "
        "the backend/daemon environment.")


def create_active_run_commit_gate(session_context: dict[str, Any]):
    """Factory: PreToolUse (Bash) gate that DENYs a `git commit` by an ACTIVE v1 run's
    own owner session (its logged owner, ``RunEngine.owner_session``) whose pending
    paths are that run's code or anything under its reserved directory, routing it to
    the run's ``land``. Keeps a run the user started landing as its one reviewed tree.

    Native work is never blocked (design 2026-10-24-swarmai-usable-by-anyone §3.4):
    another session committing a run's files, a session with no id, a run that cannot
    be read, and a commit that retargets another repo are all ALLOWED, with an
    ``additionalContext`` note naming the run. session_context carries the live app
    session id in ``sdk_session_id`` (read at call time)."""

    def _allow(note: str) -> dict:
        # a note only: no permission decision, so the chain's later gates and the CLI's
        # own permission checks still decide the call
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                       "additionalContext": note}}

    async def _gate(
        input_data: dict[str, Any],
        tool_use_id: str | None,
        context: Any,
    ) -> dict[str, Any]:
        if input_data.get("tool_name") != "Bash":
            return {"decision": "approve"}
        command = (input_data.get("tool_input", {}) or {}).get("command", "") or ""
        if not command or not _command_has_git_commit(command):
            return {"decision": "approve"}

        if force_enabled("active_run_commit_gate", input_data):
            return {"decision": "approve"}

        cwd = input_data.get("cwd", "") or ""


        # The pending commit path-set, off the loop (each git call has its own timeout;
        # the hook chain bounds the gate). ANY failure fails OPEN.
        try:
            pending = await executors.run_in("gate", _pending_commit_paths, cwd, command)
        except Exception:
            logger.warning("_gate: gate infrastructure error — failing open", exc_info=True)
            return {"decision": "approve"}

        # None (uncomputable: not a repo / git error) / empty (no-op/amend-no-diff) →
        # nothing to bind → fail-open approve. A retarget to another repo that cannot be
        # bound is refused (R1 review r1): it may be a run's repo.
        if pending is _PENDING_CROSS_REPO:
            return _allow(
                "Note: this commit points git at another repository (-C / --git-dir / "
                "--work-tree) than the one it runs in, so it was not checked against active "
                "pipeline runs. If that repository belongs to a run you are driving, land "
                "the run's code with the run's own `land` instead of committing it by hand.")
        if pending is None or not pending:
            return {"decision": "approve"}
        if not isinstance(pending, set):
            return {"decision": "approve"}

        try:
            touching = await executors.run_in("gate", _runs_touching, pending)
        except _UnreadableContract as exc:   # its repos are unknown: allow, say so
            logger.warning("active_run_commit_gate: contract of %s unreadable — allowing",
                           exc.run_id)
            return _allow(
                f"Note: pipeline run {exc.run_id} has a protected contract that cannot be "
                "read, so this commit was not checked against it. If you are driving that "
                "run, check it (`status`) and abandon it if it is broken.")
        except Exception:
            logger.warning("_gate: gate infrastructure error — failing open", exc_info=True)
            return {"decision": "approve"}
        if not touching:
            return {"decision": "approve"}
        try:
            runs = await executors.run_in("gate", _active_run_ownership, touching)
        except Exception as exc:  # a run this commit touches could not be read
            names = ", ".join(rid for _p, rid in touching[:3])
            logger.warning("active_run_commit_gate: runs %s unreadable (%r) — allowing",
                           names, exc)
            return _allow(
                f"Note: this commit touches the code of pipeline run(s) {names}, whose "
                f"state could not be read ({type(exc).__name__}). If you are "
                "driving that run, land its code with the run's own `land` instead.")
        sid = session_context.get("sdk_session_id", "") or ""
        mine: dict = {rid: paths for rid, (owner, paths) in runs.items() if sid and owner == sid}
        theirs: dict = {rid: paths for rid, (owner, paths) in runs.items() if rid not in mine}

        def _hits(group: dict) -> "tuple[list, list]":
            owned = set().union(*group.values()) if group else set()
            reports = _active_run_deliverables(pending, set(group))
            return sorted({*(p for p in pending if p in owned), *reports}), sorted(group)

        other_hits, other_ids = _hits(theirs)
        offending, own_ids = _hits(mine)
        if not offending:
            if other_hits:
                hit_ids = [rid for rid in other_ids
                           if any(p in theirs[rid] for p in other_hits)
                           or _active_run_deliverables(other_hits, {rid})]
                return _allow(
                    "Note: this commit includes file(s) that pipeline run(s) "
                    + ", ".join(hit_ids[:3]) + " (driven by another session) also changed: "
                    + ", ".join(other_hits[:5]) + ". The commit is allowed; that run will "
                    "see the change when it lands.")
            return {"decision": "approve"}
        run_ids = own_ids

        logger.warning(
            "[BLOCKED] git commit of active-run path(s) %s — lands only through the "
            "run's DELIVER landing (command=%s)", offending[:5], command[:80],
        )
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": active_run_commit_deny_text(
                    offending, sorted(run_ids)),
            }
        }

    return _gate


# ---------------------------------------------------------------------------
# "this session's active run" (PreToolUse, Bash)
# ---------------------------------------------------------------------------
# The run gates key on "this session's active run" (contract C6): a run.json under
# <workspace>/Projects/*/.artifacts/runs/*/run.json with status active / reflecting and
# session_id == the hook's APP session id. The app session id arrives as
# session_context["sdk_session_id"] (historical name).
#
# FAIL-OPEN on every infra error or timeout.
# Each session is judged ONLY by runs whose session_id equals its own id: a run with
# no session_id (pre-C1) is nobody's run, so it neither gates its creator nor exempts
# anyone else. A v1 run's contract always names an owner: the calling session, or
# (with no session id in its environment) a run-level one, which is no session's
# until a session takes the run over. Only runs active within
# _RUN_ACTIVE_WINDOW_SECONDS (3 h) count: an active run's projection is rewritten on
# every pipeline_v1.py call, so an idle "active" one is a run nobody drives and must
# not pin a gate.


# An active run counts only while it shows recent activity (its newest logged event):
# a run nobody drives must not gate for days.
_RUN_ACTIVE_WINDOW_SECONDS = 3 * 3600
_RUN_SCAN_TIMEOUT = _GATE_GIT_TIMEOUT

def _pipeline_runs_root() -> str:
    """Workspace root whose Projects/*/.artifacts/runs/*/run.json hold pipeline runs:
    the same root the pipeline writes them under (config.get_swarmws)."""
    return _runs_scan_root()


def _signed_activity_time(view: dict) -> float:
    """Last activity of a run: its newest SIGNED event's time (never run.json's mtime
    or ``updated_at``, which the agent can write). Unknown -> 0 (not active)."""
    raw = view.get("_last_event_at")
    if not isinstance(raw, str) or not raw:
        return 0.0
    try:
        from datetime import datetime as _dt, timezone as _tz
        parsed = _dt.fromisoformat(raw.replace("Z", "+00:00"))
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=_tz.utc)
        return parsed.timestamp()
    except (ValueError, OverflowError):
        return 0.0


def _session_run_state(app_session_id: str) -> "dict[str, str] | None":
    """C6 scan → ``{"project", "id"}`` of THIS session's active run, else None.

    Active = ``status`` active / reflecting AND ``session_id == app_session_id`` AND last
    activity (_signed_activity_time) within _RUN_ACTIVE_WINDOW_SECONDS; the most recently
    active match wins. A session is judged ONLY by its own runs: a run with another
    session_id, or with no session_id at all (unowned), is simply not this session's
    run and changes nothing for it — no global fail-open. A corrupt or unreadable
    run.json is skipped. A glob failure propagates; each caller fails OPEN on it."""
    import time as _time
    from core.run_worktree import _iter_runs

    if not app_session_id:
        return None
    cutoff = _time.time() - _RUN_ACTIVE_WINDOW_SECONDS
    best: dict[str, str] | None = None
    best_t = -1.0
    # status, owner, id and project from the SIGNED view (events + contract + run dir),
    # never run.json's own fields (B-class re-check: a forged status/session_id lifted
    # the run gates)
    for _path, data in _iter_runs(_pipeline_runs_root()):
        f = str(_path)
        try:
            t = _signed_activity_time(data)
            if t < cutoff:
                continue
            if data.get("status") not in ("active", "reflecting"):   # a v1 run at work
                continue
            if data.get("session_id") != app_session_id:
                continue
        except Exception:
            logger.debug("_session_run_state: skipped unreadable %s", f, exc_info=True)
            continue
        if t < cutoff or t <= best_t:
            continue
        run_dir = os.path.dirname(f)
        project_dir = os.path.dirname(os.path.dirname(os.path.dirname(run_dir)))
        best = {"project": os.path.basename(project_dir), "id": os.path.basename(run_dir)}
        best_t = t
    if best is None:
        # pipeline-run-worktree §4.2: an isolated run with a live worktree is this
        # session's run however long BUILD has been quiet (no 3-hour window).
        from core.run_worktree import own_isolated_run, wt_root
        if wt_root().is_dir():
            own = own_isolated_run(app_session_id, _pipeline_runs_root())
            if own is not None:
                best = {"project": own["project"], "id": own["id"]}
    return best


_GATE_PUNCT_CHARS = ";&|()<>"
#: quoted text, an escaped character, a comment, as shlex reads them
_QUOTED_RE = re.compile(r"'[^']*'|\"(?:\\.|[^\"\\])*\"|\\.|#[^\n]*", re.DOTALL)
#: a quoted operator (``grep '>' f``) is written as another character while the text is split
_HELD = {ord(c): 0xE100 + k for k, c in enumerate(_GATE_PUNCT_CHARS)}
_HELD_BACK = {v: k for k, v in _HELD.items()}
#: what ends a simple command (``&`` too, not ``>&`` or ``&>``)
_GATE_SEPARATOR_CHARS = frozenset(";|()")


def _gate_shell_segments(command: str, seps: "list[str] | None" = None,
                         writes: "list[str] | None" = None) -> "list[list[str]] | None":
    """THE reader of what a Bash command runs, for every gate: *command* as simple commands
    (word lists), or None when it does not parse. In its plain form: split at ``;`` ``&&``
    ``||`` ``|`` ``&`` ``(`` ``)``, backticks and unquoted newlines; heredoc bodies dropped
    (_normalize_newlines_quote_aware); redirects dropped with their file and descriptor
    number. What stands in a quoted string, a variable, ``bash -c`` or a script file is not
    read: a call that must be seen there is judged by its wrapper when it runs
    (core/exec_shims).

    *seps* receives, per command, the separators that PRECEDE it ("" for the first; e.g.
    ");" or "&&("), and last those after the final command; *writes* the files the redirects overwrite, as ``> file``.
    The split is cached per command text; every call gets its own lists."""
    split = _split_segments(command)
    if split is None:
        return None
    if seps is not None:
        seps.extend(split[1])
    if writes is not None:
        writes.extend(split[2])
    return [list(seg) for seg in split[0]]


@functools.lru_cache(maxsize=32)
def _split_segments(command: str) -> "tuple[tuple[tuple[str, ...], ...], tuple[str, ...], tuple[str, ...]] | None":
    """_gate_shell_segments' split: (commands, the separators before each and after the last,
    the writes)."""
    normalized = _drop_redirect_fds(
        _normalize_newlines_quote_aware(command).replace("`", " ; "))
    try:
        lex = shlex.shlex(_QUOTED_RE.sub(lambda m: m.group().translate(_HELD), normalized), posix=True,
                          punctuation_chars=_GATE_PUNCT_CHARS)
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return None
    segments: list[list[str]] = []
    seps: list[str] = []
    writes: list[str] = []
    cur: list[str] = []
    pending_sep = ""
    redirect = ""
    for tok in tokens:
        if redirect:                     # the file a redirect names
            if ">" in redirect and ">>" not in redirect:
                writes.append("> " + tok.translate(_HELD_BACK))
            redirect = ""
        elif not tok or not set(tok) <= set(_GATE_PUNCT_CHARS):
            cur.append(tok.translate(_HELD_BACK))
        elif set(tok) & _GATE_SEPARATOR_CHARS and tok != ">|" or tok in ("&", "&&"):
            if cur:
                segments.append(cur)
                seps.append(pending_sep)
                pending_sep, cur = "", []
            pending_sep += tok
        else:
            redirect = tok
    if cur:
        segments.append(cur)
        seps.append(pending_sep)
        pending_sep = ""
    seps.append(pending_sep)
    return tuple(tuple(seg) for seg in segments), tuple(seps), tuple(writes)


def _drop_redirect_fds(text: str) -> str:
    """*text* without the file-descriptor numbers glued to a redirect operator: an
    unquoted run of digits that starts a word and is followed at once by ``<`` or ``>``
    (``2>/dev/null``, ``1>>log``, ``0<in``). shlex would otherwise split ``2`` off as a
    word of its own and every predicate would read it as an operand."""
    if "<" not in text and ">" not in text:
        return text
    out: list[str] = []
    quote = ""
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if quote:
            out.append(c)
            if c == "\\" and quote == '"' and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == quote:
                quote = ""
            i += 1
            continue
        if c == "\\" and i + 1 < n:
            out.append(text[i:i + 2])
            i += 2
            continue
        if c in "'\"":
            quote = c
        elif c.isdigit() and (i == 0 or text[i - 1] in " \t\n;&|()<>"):
            j = i
            while j < n and text[j].isdigit():
                j += 1
            if j < n and text[j] in "<>":
                i = j
                continue
            out.append(text[i:j])
            i = j
            continue
        out.append(c)
        i += 1
    return "".join(out)


def _resolve_dir(base: str, sub: str) -> str:
    """Directory *sub* (`~` expanded) resolved against *base*; "" = unknown (a
    relative *sub* with an unknown base, or one containing $ ` * ? [ { or an
    unexpanded ~user)."""
    if any(ch in sub for ch in "$`*?[{"):
        return ""
    p = os.path.expanduser(sub)
    if p.startswith("~"):
        return ""
    if os.path.isabs(p):
        return os.path.normpath(p)
    return os.path.normpath(os.path.join(base, p)) if base else ""


def _shell_c_parts(args: list[str]) -> "tuple[str, list[str]] | None":
    """``(STRING, positional)`` of `<shell> [opts] -c STRING [ARG0 ARG1 ...]`, else None.
    *positional* are the words after STRING (the shell's $0, $1, ...).

    Skips `-o NAME` / `+o NAME` / `-O NAME` / `+O NAME` (also inside a flag group
    such as `-eo pipefail`), `--rcfile FILE` / `--init-file FILE` and other `--long`
    options; the string is the first operand after a flag group containing `c`.
    fish's `--command STRING` / `--command=STRING` is the same form."""
    saw_c = False
    i = 0
    while i < len(args):
        a = args[i]
        if a == "--":
            i += 1
            break
        if a == "--command" and i + 1 < len(args):
            return args[i + 1], args[i + 2:]
        if a.startswith("--command="):
            return a.split("=", 1)[1], args[i + 1:]
        if a in ("--rcfile", "--init-file"):
            i += 2
            continue
        if a.startswith("--"):
            i += 1
            continue
        if len(a) > 1 and a[0] in "-+":
            flags = a[1:]
            if a[0] == "-" and "c" in flags:
                saw_c = True
            i += 1 + sum(1 for ch in flags if ch in "oO")  # each o/O takes a value
            continue
        break
    if saw_c and i < len(args):
        return args[i], args[i + 1:]
    return None


def _cd_segment_target(tokens: list[str], cur: str) -> "str | None":
    """None if *tokens* is not cd / pushd / popd; else the directory it switches to
    ("" = unknown: `cd -`, `popd`, `pushd +N`, `$VAR`, globs, a relative path from an
    unknown dir). `cd` alone goes to ~; `pushd -n` does not change the directory."""
    t = _unwrap_program(tokens)
    if not t or t[0] not in ("cd", "pushd", "popd"):
        return None
    if t[0] == "popd":
        return ""
    no_change = False
    i = 1
    while i < len(t) and t[i].startswith("-") and t[i] != "-":
        if t[i] == "--":
            i += 1
            break
        if t[0] == "pushd" and t[i] == "-n":
            no_change = True
        elif t[0] == "pushd" or not set(t[i][1:]) <= set("LPe@"):
            return ""  # pushd -N rotates the stack; unknown cd option
        i += 1
    if no_change:
        return cur
    if i >= len(t):
        return "" if t[0] == "pushd" else _resolve_dir(cur, "~")
    arg = t[i]
    if arg == "-" or arg.startswith("+"):
        return ""
    return _resolve_dir(cur, arg)


def create_run_amend_gate(session_context: dict[str, Any]):
    """Factory: PreToolUse (Bash) gate. While THIS session has an active pipeline run
    (``_session_run_state``), DENY ``git commit
    --amend`` outright instead of letting dangerous_command_gate park the run on a
    human approval prompt (run_c5eb0858 waited 2 h on one). A run's commit message is
    built by its landing (``pipeline_v1.py land --message``); the deny says so. No run → no
    effect (an interactive amend still goes through dangerous_command_gate).
    Fail-open on any error (the command then reaches dangerous_command_gate)."""

    async def _gate(
        input_data: dict[str, Any],
        tool_use_id: str | None,
        context: Any,
    ) -> dict[str, Any]:
        if input_data.get("tool_name") != "Bash":
            return {"decision": "approve"}
        command = (input_data.get("tool_input", {}) or {}).get("command", "") or ""
        try:
            if not command or not _is_commit_amend(command):
                return {"decision": "approve"}  # cheap path: no IO for ordinary commands
        except Exception:
            logger.debug("run_amend_gate: classify failed — failing open", exc_info=True)
            return {"decision": "approve"}
        session_id = session_context.get("sdk_session_id", "") or ""
        if not session_id:
            return {"decision": "approve"}
        try:
            own_run = await asyncio.wait_for(
                executors.run_in("gate", _session_run_state, session_id),
                timeout=_RUN_SCAN_TIMEOUT,
            )
        except Exception:  # incl. asyncio.TimeoutError
            logger.warning("run_amend_gate: run scan failed — failing open", exc_info=True)
            return {"decision": "approve"}
        if own_run is None:
            return {"decision": "approve"}
        logger.warning("[BLOCKED] run_amend_gate in run %s: %s", own_run["id"], command[:120])
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": (
                    "DENY (git commit --amend): pipeline run " + own_run["id"]
                    + " is active in this session, and a run never rewrites a commit by "
                    "hand. 要改提交信息就在 DELIVER 落地时改 message: the run's landing "
                    "(`" + _v1_cli("land --message ...") + "`, or the two-step human "
                    "`run-land`) builds the commit and adds the trailer itself. If the commit has "
                    "already landed, leave it as is and note the wording in the run's "
                    "report; the user decides after the run whether to reword it. Do not "
                    "ask the user to approve an amend."
                ),
            }
        }

    return _gate


# ---------------------------------------------------------------------------
# audit_marker_write_gate (PreToolUse: Write|Edit|MultiEdit|NotebookEdit)
# ---------------------------------------------------------------------------
# _AGENT_AUDIT_DIR holds every pipeline run's event log (run_protocol's store) and the
# Bot stores; only the backend's own modules and pipeline commands write it. This gate
# DENIES a Write/Edit/MultiEdit/NotebookEdit whose path (~ expanded, relative to the
# hook's cwd, realpath) is the directory or anything under it, so an agent's file tool
# does not hand-edit a marker or a run log by mistake. Names are compared lower-cased
# (macOS/Windows file systems ignore case; a differently-cased twin directory on Linux
# over-matches).
# Bash is not parsed: a gate decides only from records the system produced, never from
# command text an agent can write, and command text cannot show `cp DIR`, rsync, dd,
# $VAR or a script. The run event log's checksum is keyless and computed CLI-side
# (run_protocol.events.EventAuthority: a sha256 any writer can recompute), so command
# parsing protected nothing real. A Bash write into the directory is an accepted known
# limit. SWARM_GATE_FORCE=audit_marker_write_gate lets a call through. Fail-open on
# any internal error.


def _audit_dir_parts() -> list[tuple[str, ...]]:
    """Lower-cased path components of the audit directory, as configured and resolved."""
    out: list[tuple[str, ...]] = []
    for raw in (str(_AGENT_AUDIT_DIR), os.path.realpath(str(_AGENT_AUDIT_DIR))):
        parts = tuple(c.lower() for c in Path(os.path.normpath(raw)).parts)
        if parts not in out:
            out.append(parts)
    return out


_AUDIT_FILE_TOOLS = {
    "Write": "file_path", "Edit": "file_path", "MultiEdit": "file_path",
    "NotebookEdit": "notebook_path",
}


def _audit_file_tool_hit(path: str, cwd: "str | None" = None) -> bool:
    """True when a file tool's *path* (~ expanded, relative to *cwd*, symlinks
    resolved) is the audit directory or inside it."""
    if not path:
        return False
    path = os.path.expanduser(path)
    if cwd and not os.path.isabs(path):
        path = os.path.join(cwd, path)
    # Compare by path components (os.sep-agnostic) so a Windows backslash path and the
    # root's trailing-slash handling can't disagree (review finding 6).
    resolved = tuple(c.lower() for c in Path(os.path.realpath(path)).parts)
    for d in _audit_dir_parts():
        if resolved[:len(d)] == d:
            return True
    return False


def create_audit_marker_write_gate(session_context: dict[str, Any]):
    """Factory: PreToolUse gate (Write|Edit|MultiEdit|NotebookEdit) that DENIES a file
    tool call whose resolved path is in _AGENT_AUDIT_DIR. Every other tool passes; Bash
    is not parsed (section comment above). SWARM_GATE_FORCE=audit_marker_write_gate lets
    a call through (S6-3: the run logs it protects are checksummed, not logged).
    Fail-open on any internal error.
    session_context is the mutable dict SessionUnit updates (read at call time)."""

    async def audit_marker_write_gate(
        input_data: dict[str, Any],
        tool_use_id: str | None,
        context: Any,
    ) -> dict[str, Any]:
        tool = input_data.get("tool_name", "")
        tool_input = input_data.get("tool_input", {}) or {}
        cwd = input_data.get("cwd")
        cwd = cwd if isinstance(cwd, str) and cwd.startswith("/") else None
        try:
            if tool in _AUDIT_FILE_TOOLS:
                subject = str(tool_input.get(_AUDIT_FILE_TOOLS[tool]) or "")
                hit = (f"{tool} into the audit directory"
                       if _audit_file_tool_hit(subject, cwd) else None)
            else:
                return {"decision": "approve"}
        except Exception:  # noqa: BLE001
            logger.warning("audit_marker_write_gate: classify failed — failing open",
                           exc_info=True)
            return {"decision": "approve"}
        if hit is None or force_enabled("audit_marker_write_gate", input_data):
            return {"decision": "approve"}
        session_id = session_context.get("sdk_session_id", "") or ""
        logger.warning("[BLOCKED] audit_marker_write_gate (%s) in session %s: %s",
                       hit, session_id, subject[:120])
        return {
            "hookSpecificOutput": {
                "hookEventName": "PreToolUse",
                "permissionDecision": "deny",
                "permissionDecisionReason": (
                    "DENY (" + hit + "): this writes a file in "
                    + str(_AGENT_AUDIT_DIR) + ". Only the backend's hooks and pipeline "
                    "commands write "
                    "there. It holds every pipeline run's event log (runs/<run_id>/); "
                    "a hand-edited or deleted file damages that run, which then stops "
                    "for a person. Reading is fine: cat, ls, grep or jq by an "
                    "absolute path. If this is wrong, tell the user."
                ),
            }
        }

    return audit_marker_write_gate


# ---------------------------------------------------------------------------
# bash-syntax guard — hang prevention via parse-check (PreToolUse, Bash)
# ---------------------------------------------------------------------------
# A syntactically INCOMPLETE bash command (unterminated quote/backtick, unclosed
# if/brace/paren) makes bash enter PS2 continuation mode WAITING ON STDIN. In a
# headless session no stdin arrives, so the command BLOCKS FOREVER — run-real, an
# unterminated `echo "=== jobs/bedro` ran 12 minutes (it escaped the 120s
# foreground timeout via harness auto-backgrounding) inside a pipeline step.
#
# None of the existing layers catches this: the 120s foreground timeout is
# wall-clock disaster-recovery (O030 — it can't tell HANG from SLOW, and is
# escaped by auto-backgrounding); background_command_guard only refuses a process that
# leaves its call; dangerous_command_gate pattern-MATCHES, it does not PARSE.
#
# Fix (P7: defense outside the agent — prose "close your quotes" cannot hold):
# run `bash -n` (parse-only, NO execution, ~ms) before the command runs. The set
# of commands `bash -n` rejects (exit!=0) is EXACTLY the PS2-continuation set ==
# the hang set (verified live: unterminated "/'/`/if/{ → exit 2; valid
# multiline/heredoc/$()/quoted/long → exit 0). So denying exit!=0 prevents the
# hang at ZERO false-kill cost for valid commands.
#
# FAIL-OPEN is the cardinal rule: the guard must NEVER block a command because of
# its OWN failure (bash missing, the check timing out, any unexpected error). A
# guard that false-kills legitimate work is worse than the hang it prevents — so
# every non-"clean syntax error" path APPROVES. The bash -n subprocess is itself
# wrapped in a short wait_for cap + killed-on-timeout so the guard cannot become a
# new hang source (the exact irony this guard exists to prevent).
#
# NOTE on the one KNOWN gap (documented, not hidden): an UNTERMINATED HEREDOC
# (`cat <<EOF` with no closing EOF) passes `bash -n` (exit 0) — but it also does
# NOT hang in headless mode (bash reads the heredoc body to end-of-string, it does
# not wait on a TTY), so approving it is correct. The hang set and the bash -n
# exit!=0 set coincide; heredoc-unterminated is in neither.

# Shell used for the parse check. CRITICAL: it MUST be the SAME shell the Bash
# tool actually executes commands in, or we false-kill valid syntax. On macOS the
# Claude Code Bash tool runs **zsh** ($SHELL=/bin/zsh, ZSH_VERSION set) — and a
# bare `/bin/bash -n` REJECTS valid zsh syntax (e.g. a one-line brace function
# `foo() { echo hi }`, zsh `for x { }` loops), which would DENY legitimate
# commands (Gate-2 adversarial HIGH, run_07fd1d8f — the builder hardcoded
# /bin/bash and never verified the exec shell). zsh -n catches the SAME real-hang
# set (unterminated quote/backtick/if/brace → exit!=0, verified) AND approves
# zsh-valid syntax, so checking with the exec shell is both safer (no false-kill)
# and complete (still catches the hang set). Resolve $SHELL first, then fall back
# to zsh then bash. Resolved once at import (cheap, stable).
def _resolve_syntax_check_shell() -> str:
    for cand in (os.environ.get("SHELL"), "/bin/zsh", "/bin/bash", "bash"):
        if cand and (cand in ("bash",) or os.path.exists(cand)):
            return cand
    return "bash"


_SYNTAX_CHECK_SHELL = _resolve_syntax_check_shell()
# zsh expands `=word` (EQUALS: the path of command `word`) even under -n, so
# `echo ======` failed the parse check with "===== not found" and was denied as a
# hang. It is not one: at run time it fails fast. 140 of the 144 denials found in
# session transcripts (2026-10-17..20) were this, mostly `echo ===` separators.
# noequals turns that expansion off for the check only; real parse errors
# (unmatched quote, unclosed block) still exit non-zero.
_SYNTAX_CHECK_ARGS: tuple[str, ...] = (
    ("-n", "-o", "noequals") if os.path.basename(_SYNTAX_CHECK_SHELL) == "zsh" else ("-n",)
)
# A pathological command (e.g. ~1M-deep `$()` nesting) can make the parse check
# spin a core; cap input size so it never reaches the shell. Real commands are
# tiny; 256KB is orders of magnitude above any legit command. (Gate-2 LOW.)
_SYNTAX_CHECK_MAX_CMD_BYTES = 256 * 1024
# The parse check is sub-millisecond; this cap is pure defense-in-depth so the
# guard itself can never hang. On timeout we KILL the subprocess and fail-OPEN.
# 3.0s (was 1.0): the cap also covers the fork/exec of this large process, which
# under host memory pressure took over 1s (2026-10-22: two fail-opens at 1.0s,
# parse itself instant). Still far below the Bash call's own budget.
_BASH_SYNTAX_CHECK_TIMEOUT_S = 3.0


# Fast path (F3, 2026-10-21; quote-aware 2026-10-22): a command can only be
# parse-incomplete through an open quote / backtick / substitution / brace /
# bracket / heredoc / compound keyword, or a trailing operator or backslash.
# _syntax_cannot_be_incomplete approves a command none of these can leave open
# without starting a shell.
_SYNTAX_KEYWORDS = frozenset({"if", "then", "elif", "else", "fi", "for", "while", "until",
                              "do", "done", "case", "esac", "select", "function", "repeat",
                              "coproc", "time", "!"})
_SYNTAX_TRAILING = ("|", "&&", "||", "\\")


def _syntax_cannot_be_incomplete(command: str) -> bool:
    """True only when *command* is certainly complete: the caller then approves it
    without starting a shell. False means "not sure", never "incomplete": the shell's
    own ``-n`` parse decides those.

    Heredocs, compound keywords outside quotes, a trailing operator or backslash,
    backticks and ANSI-C ``$'...'`` quoting are not judged here (False). Otherwise one pass tracks
    single and double quotes (backslash escapes outside single quotes) and the
    ( { [ nesting outside quotes; a ``$(`` or `` ` `` inside double quotes is not
    judged either. Complete = no open quote and every bracket closed. A ``#`` is an
    ordinary character here, so a quote inside a comment only makes it unsure."""
    if "<<" in command or "`" in command or "$'" in command:
        return False
    if command.rstrip().endswith(_SYNTAX_TRAILING):
        return False
    closing = {"(": ")", "{": "}", "[": "]"}
    stack: list[str] = []
    quote = ""  # "", "'" or '"'
    bare: list[str] = []  # the command outside quotes, for the keyword check
    i, n = 0, len(command)
    while i < n:
        c = command[i]
        bare.append(c if not quote and c not in "'\"" else " ")
        if quote == "'":
            if c == "'":
                quote = ""
        elif c == "\\":
            i += 1  # the next character is escaped (also inside double quotes)
        elif quote == '"':
            if c == '"':
                quote = ""
            elif c == "$" and i + 1 < n and command[i + 1] == "(":
                return False
        elif c in "'\"":
            quote = c
        elif c in closing:
            stack.append(closing[c])
        elif c in ")}]":
            if not stack or stack.pop() != c:
                return False
        i += 1
    if quote or stack:
        return False
    return not any(w in _SYNTAX_KEYWORDS for w in re.split(r"[\s;&|()]+", "".join(bare)))


# Verdicts of commands already parsed: (exit code, stderr) by sha1 of the command.
_SYNTAX_VERDICTS: "dict[bytes, tuple[int, bytes]]" = {}
_SYNTAX_VERDICTS_MAX = 512


def _run_syntax_check(cmd_bytes: bytes) -> "tuple[int | None, bytes]":
    """``<shell> -n`` on *cmd_bytes* (blocking: run in a pool) → (exit code, stderr);
    (None, b"") when it exceeds _BASH_SYNTAX_CHECK_TIMEOUT_S (subprocess.run kills
    the child)."""
    try:
        r = subprocess.run([_SYNTAX_CHECK_SHELL, *_SYNTAX_CHECK_ARGS], input=cmd_bytes,  # lifetime: bash -n only parses the command and runs nothing
                           capture_output=True, timeout=_BASH_SYNTAX_CHECK_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return None, b""
    return r.returncode, r.stderr


async def bash_syntax_guard(
    input_data: dict[str, Any],
    tool_use_id: str | None,
    context: Any,
) -> dict[str, Any]:
    """PreToolUse (Bash): DENY a command the EXEC-SHELL's `-n` parse rejects as
    syntactically incomplete (the headless-hang set); APPROVE everything else,
    fail-OPEN.

    Prevents the unterminated-quote / unclosed-block hang (a PARSE-incomplete
    command blocks forever waiting on stdin that never comes — run-real 12-minute
    hang). The check uses the SAME shell the Bash tool runs (`_SYNTAX_CHECK_SHELL`,
    zsh on macOS) so it never false-kills valid exec-shell syntax. The DENY set ==
    `<shell> -n` exit!=0 == the parse-continuation set; valid commands (incl.
    multiline/heredoc/$()/quoted/long, and zsh brace functions) exit 0, approved.

    SCOPE (honest): this catches PARSE-incomplete hangs only. A syntactically
    VALID command that blocks on stdin at RUNTIME (`cat`, `read`, `grep` w/o a
    file) parses fine (exit 0) and is approved — that is a different hang class,
    not the incident this guard targets, and not claimed to be covered.

    Fail-OPEN on EVERYTHING that is not a clean, reproduced syntax error:
    non-Bash, empty command, oversized command, valid syntax, shell missing,
    check timeout, or any unexpected exception. The guard must never block a
    legitimate command because of its OWN infra failure — worse than the hang.
    """
    if input_data.get("tool_name") != "Bash":
        return {"decision": "approve"}
    command = (input_data.get("tool_input", {}) or {}).get("command", "") or ""
    if not command:
        return {"decision": "approve"}
    # Oversized command → fail-open without invoking the shell (a pathological
    # deeply-nested command could otherwise pin a core for the whole cap). Real
    # commands are KB at most; 256KB is far above any legit command. (Gate-2 LOW.)
    cmd_bytes = command.encode("utf-8", errors="replace")
    if len(cmd_bytes) > _SYNTAX_CHECK_MAX_CMD_BYTES:
        logger.warning(
            "[bash_syntax_guard] command %d bytes > %d cap — failing open",
            len(cmd_bytes), _SYNTAX_CHECK_MAX_CMD_BYTES,
        )
        return {"decision": "approve"}

    if _syntax_cannot_be_incomplete(command):
        return {"decision": "approve"}
    key = hashlib.sha1(cmd_bytes, usedforsecurity=False).digest()  # cache key
    cached = _SYNTAX_VERDICTS.get(key)
    if cached is not None:
        rc, stderr = cached
    else:
        try:
            # fork/exec of this ~300MB, ~50-thread process took up to 3.2s on the
            # event loop thread (2026-10-21 stack): run it in the gate pool
            from core import executors
            rc, stderr = await executors.run_in("gate", _run_syntax_check, cmd_bytes)
        except Exception as e:  # noqa: BLE001
            # shell missing / spawn failure / anything unexpected → FAIL-OPEN. Never
            # block a real command on the guard's own infra failure. (GC19: log the
            # exception type, don't swallow silently.)
            logger.warning(
                "[bash_syntax_guard] parse check failed (%s: %s) — failing open",
                type(e).__name__,
                e,
            )
            return {"decision": "approve"}
        if rc is None:
            logger.warning(
                "[bash_syntax_guard] %s -n exceeded %.1fs — failing open",
                _SYNTAX_CHECK_SHELL, _BASH_SYNTAX_CHECK_TIMEOUT_S,
            )
            return {"decision": "approve"}
        if len(_SYNTAX_VERDICTS) >= _SYNTAX_VERDICTS_MAX:
            _SYNTAX_VERDICTS.clear()
        _SYNTAX_VERDICTS[key] = (rc, stderr)

    # exit 0 → parseable (incl. valid multiline/heredoc/$()/quoted) → APPROVE.
    if rc == 0:
        return {"decision": "approve"}

    # exit!=0 → syntax error == the headless-hang set → DENY, echo the shell's own
    # diagnostic so the agent rewrites the command instead of hanging on it.
    diagnostic = (stderr or b"").decode("utf-8", errors="replace").strip()
    # Keep the reason bounded — the first lines carry the unexpected-EOF message.
    if len(diagnostic) > 400:
        diagnostic = diagnostic[:400] + " …"
    logger.warning(
        "[BLOCKED] shell syntax error (would hang on stdin): %s", command[:80]
    )
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": (
                "This Bash command has a SYNTAX ERROR — the shell's `-n` parse "
                "rejected it. In headless mode an unterminated quote/backtick or "
                "unclosed block makes the shell wait on stdin that never arrives, "
                "so the command would HANG indefinitely (not error fast). Rewrite "
                "it: close every quote/backtick, balance if/then/fi and braces, "
                "put ONE command per line, and move multi-line logic into a script "
                "file you then execute. The parse check said:\n"
                f"{diagnostic or '(no stderr captured)'}"
            ),
        }
    }


# ---------------------------------------------------------------------------
# Image-read dedup guard — PreToolUse(Read), per-session token-bloat backstop
# ---------------------------------------------------------------------------

# Image extensions the Read tool pulls into model context as a (large) vision
# payload. A single hi-DPI slide can cost tens of thousands of tokens, and the
# same unchanged image re-Read N times re-injects that payload N times
# (observed: s8.png/s9.png each read 5×, prompt 155K→235-596K). Dedup is by
# IDENTITY (path + mtime), never content — no whack-a-mole string matching.
_IMAGE_READ_EXTS: frozenset[str] = frozenset(
    {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".tiff", ".tif", ".heic", ".svg"}
)


#: the hook session context key of the images each conversation has read:
#: ``{agent id ("" = the main conversation): {abspath: st_mtime_ns}}``
_IMAGES_READ_KEY = "_images_read"


def forget_images_read(session_context: "dict[str, Any]", hook_input: Any) -> None:
    """A conversation was compacted (*hook_input*: the PreCompact / PostCompact input): the
    images it read are gone from it, so each may be read again. An input that names no
    sub-agent does not say whose conversation it was (the documented input has no such
    field), so then every conversation's reads are forgotten: a read too many costs tokens
    once, a refusal of an image that is gone leaves the agent without it."""
    seen = session_context.get(_IMAGES_READ_KEY)
    if not seen:
        return
    agent = hook_input.get("agent_id") if isinstance(hook_input, dict) else None
    if agent:
        seen.pop(agent, None)
    else:
        seen.clear()


def create_image_read_dedup_guard(
    session_context: "dict[str, Any] | None" = None,
) -> Callable[..., Any]:
    """Factory: returns a PreToolUse(Read) hook that dedupes redundant image reads.

    What was read is kept per conversation: the main one and each sub-agent (a sub-agent's
    call carries ``agent_id``) see only their own images. The record is made here, once per
    ``build_hooks``, so it is per-session BY CONSTRUCTION: it can never false-deny a
    different session's first read. It lives in *session_context* so that the compaction
    hooks can clear it (``forget_images_read``).

    Behavior (fail-SAFE — anything uncertain is approved, never denied):
      • non-Read tool / no file_path / non-image extension → approve
      • path cannot be stat'd (missing/permission) → approve (can't dedup what we
        can't identify; never crash, never false-deny)
      • Read carries an ``offset`` or ``limit`` param → approve. This is the
        ESCAPE VALVE: a deliberate partial/forced re-read (e.g. the CLI dropped the
        image without a compaction, which no hook reports) is never blocked.
      • image seen before at the SAME mtime → DENY with an informative stub. The
        ``permissionDecisionReason`` IS the substitute output — the SDK forwards
        it to the model (types.py "that reason is forwarded"), and the first
        read's payload is already above in the conversation.
      • image not seen, or seen at a DIFFERENT mtime (regenerated) → record + approve.

    Why deny (not "return a stub") — a PreToolUse hook cannot synthesize a fake
    tool result; it can only allow/deny/ask. Deny + reason achieves the goal: the
    model gets the reason instead of the ~tens-of-K payload, having already seen
    the image once. Token-bloat is structurally bounded, not politely requested.
    """
    _seen: "dict[str, dict[str, int]]" = {}
    if session_context is not None:
        session_context[_IMAGES_READ_KEY] = _seen

    async def image_read_dedup_guard(
        input_data: dict[str, Any],
        tool_use_id: str | None,
        context: Any,
    ) -> dict[str, Any]:
        if input_data.get("tool_name") != "Read":
            return {"decision": "approve"}
        tool_input = input_data.get("tool_input", {}) or {}
        file_path = tool_input.get("file_path") or tool_input.get("path", "")
        if not file_path:
            return {"decision": "approve"}

        # Escape valve: a deliberate partial/forced re-read is never deduped.
        if tool_input.get("offset") is not None or tool_input.get("limit") is not None:
            return {"decision": "approve"}

        # Image extension only — everything else passes untouched.
        try:
            ext = Path(file_path).suffix.lower()
        except (TypeError, ValueError):
            return {"decision": "approve"}
        if ext not in _IMAGE_READ_EXTS:
            return {"decision": "approve"}

        # Identity = (resolved abspath, mtime_ns). Unstat-able → fail-safe approve.
        # ValueError guards an embedded-null-byte path (Path() + .suffix succeed,
        # but .resolve()/os.stat raise ValueError, not OSError) — without it the
        # hook would crash instead of failing safe (Gate-2 operational HIGH).
        try:
            abspath = str(Path(file_path).resolve())
            mtime_ns = os.stat(abspath).st_mtime_ns
        except (OSError, ValueError):
            return {"decision": "approve"}

        mine = _seen.setdefault(str(input_data.get("agent_id") or ""), {})
        if mine.get(abspath) == mtime_ns:
            logger.info("[DEDUP] redundant image re-read denied: %s", abspath[:80])
            return {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": (
                        "This image was already read earlier in THIS conversation and "
                        "has not changed since — it is still visible above. Re-reading "
                        "it re-injects the full image payload (often tens of thousands "
                        "of tokens) for zero new information. Refer to the copy above. "
                        "If you genuinely can no longer see it (e.g. it scrolled out of "
                        "context), re-read with an explicit offset/limit param to force it."
                    ),
                }
            }

        mine[abspath] = mtime_ns
        return {"decision": "approve"}

    return image_read_dedup_guard


# ---------------------------------------------------------------------------
# Governance file gate — agent writes to the injected context files are staged
# ---------------------------------------------------------------------------

#: the file tools the gate decides on; its matcher in hook_builder names them. Bash is
#: not parsed: a gate decides only from records the system produced, never from command
#: text (which cannot show `cp DIR`, rsync, dd, $VAR or a script). A Bash write to a
#: protected file is an accepted known limit: for the repo's template files git and
#: review diffs are the fallback; a workspace `.context` file is
#: not git-tracked, so a Bash write there has none.
GOVERNANCE_GATE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit")


#: staging writes one small JSON file; past this the call is denied, never let through
_STAGE_TIMEOUT_S = 10.0


def _screen_names_protected(tool_name: str, tool_input: Any) -> bool:
    """Whether the file tool's path mentions a protected context file name at all: a
    string search with no parsing, so it cannot fail on any input. Only a call that
    passes this screen reaches the code that can fail (see the gate)."""
    try:
        blob = str((tool_input or {}).get("file_path") or (tool_input or {}).get("notebook_path") or "")
        low = blob.lower()
        from core.context_staging import screen_names
        names = screen_names()
    except Exception:  # noqa: BLE001
        # Not reachable for a dict input; if it were, the names cannot be compared, and
        # the only total answer that keeps unrelated work running is "no protected name".
        logger.error("governance_file_gate: screen failed", exc_info=True)
        return False
    return any(n in low for n in names)


def _resolves_to_protected(tool_name: str, tool_input: dict[str, Any], cwd: str) -> bool:
    """Whether a file tool call whose path names no protected file still writes one: a
    path whose real target is one (a symlink under another name). May raise; the gate
    approves then (the path names no protected file)."""
    from core import context_staging

    path = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")
    return context_staging.protected_target(path, cwd) is not None


def _staged_reason(name: str, tool_name: str, record_id: str) -> str:
    route = (
        " To keep something you learned, use s_persist: it submits a candidate to CDF "
        "(`\"$SWARM_BACKEND_BIN\" ingest submit`), which checks the evidence and writes the "
        "file; what the person tells you about themselves or how you should work goes the "
        "same way, with their own words quoted. A change to SOUL or AGENT goes through "
        "s_self-evolution.")
    head = (f"Not applied: {name} is read into every future system prompt, so an "
            f"agent's {tool_name} of it is never written directly. SwarmAI staged it as "
            f"change {record_id} for the person, who adopts or discards it in Needs You; "
            f"tell them you proposed it and why.")
    return head + " Do not retry it or write the file another way." + route


def _unstaged_reason(name: str, why: str) -> str:
    return (f"Not applied: this call may write {name}, which is read into every future "
            f"system prompt; {why} Nothing was staged. If you only need to read {name}, use "
            "Read or cat. To keep something you learned, use s_persist (CDF, "
            "`\"$SWARM_BACKEND_BIN\" ingest submit`).")


def _deny(reason: str) -> dict[str, Any]:
    return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                   "permissionDecision": "deny",
                                   "permissionDecisionReason": reason}}


def _growth_note(name: str, record: dict[str, Any]) -> str:
    """What the staged change adds to every later session, with the standard it is held to;
    nothing when it adds nothing. A note, never a refusal: the person decides."""
    from core import context_staging
    from core.context_directory_loader import CONTEXT_FILES
    if any(spec.filename == name and spec.selector for spec in CONTEXT_FILES):
        return ""             # CDF's files have no on-demand parts: their units go by scope
    try:
        grown = context_staging.every_session_growth(record)
    except Exception:  # noqa: BLE001 -- the change is staged either way
        logger.debug("staged growth not measured", exc_info=True)
        return ""
    if grown <= 0:
        return ""
    return (f" It adds {grown} characters to every later session. Only a sentence that changes "
            f"what you do in any session belongs there as plain text; what one kind of work needs "
            f"goes between `<!-- on-demand <key>: <when it is needed> -->` and `<!-- /on-demand -->` "
            f"in {name}, and a rule already said is edited, not added. If this change is not like "
            f"that, stage the better version and tell the person which one to adopt.")


async def _protected_write_verdict(tool_name: str, tool_input: dict[str, Any], cwd: str,
                                   session_id: str) -> "dict[str, Any] | None":
    """The deny for a call that writes a protected context file (staging the change when
    it can be staged), or None when it writes none. May raise: the gate decides."""
    from core import context_staging

    path = str(tool_input.get("file_path") or tool_input.get("notebook_path") or "")
    hit = context_staging.protected_target(path, cwd)
    if hit is None:
        return None
    if tool_name == "NotebookEdit":
        return _deny(_unstaged_reason(hit["name"], "a NotebookEdit cannot be staged."))
    if not hit["path"]:
        return _deny(_unstaged_reason(hit["name"], "its relative path has no working "
                                      "directory to resolve it, so it cannot be staged."))
    try:
        record = await asyncio.wait_for(asyncio.to_thread(
            context_staging.stage, hit["path"], hit["name"], hit["location"],
            tool_name, tool_input, session_id=session_id), _STAGE_TIMEOUT_S)
    except context_staging.StagedEditInvalid as exc:
        return _deny(_unstaged_reason(hit["name"], f"and the edit does not apply: {exc}."))
    return _deny(_staged_reason(hit["name"], tool_name, record["id"])
                 + _growth_note(hit["name"], record))


def create_governance_file_gate() -> Callable[..., Any]:
    """Factory: async PreToolUse hook (Write|Edit|MultiEdit|NotebookEdit).

    A file tool call that writes a protected context file (``core.context_staging``:
    every file the prompt builder injects, in a ``.context`` directory) is DENIED, and
    an Edit, MultiEdit or Write is staged for the person to adopt. The deny reason names
    the staged change and routes the agent to CDF (s_persist / ``ingest submit``) or
    s_self-evolution. The person's own editor saves and the backend's writers never
    reach a PreToolUse hook, so they are unaffected.

    Bash is not parsed (``GOVERNANCE_GATE_TOOLS``): command text cannot show what a
    command writes (``cp DIR``, rsync, dd, ``$VAR``, a script), so a gate reading it
    protects nothing real. A Bash write to a protected file is an accepted known limit:
    the repo's template files are git-tracked, so git and review diffs are their
    fallback; a workspace ``.context`` file (MEMORY,
    USER, STEERING, EVOLUTION) is not tracked, so a Bash write there has no fallback.

    Errors: the gate runs solo under its matcher (no chain timeout or try/except), so it
    guards itself. A string screen that cannot fail runs first; a call whose path names
    no protected file then has its real target resolved (a symlink under another name),
    and an error there approves, so a bug can never block unrelated work. Past the
    screen, an exception in path resolution or staging, or staging taking longer than
    ``_STAGE_TIMEOUT_S`` (a hook the CLI times out lets the tool run), DENIES: the input
    names a protected file, and approving on error would let exactly the injected write
    through that the gate exists to stop (fail closed where the harm is a permanent rule
    in every prompt, fail open nowhere else).
    """

    async def governance_file_gate(
        input_data: dict[str, Any],
        tool_use_id: str | None,
        context: Any,
    ) -> dict[str, Any]:
        tool_name = input_data.get("tool_name", "")
        if tool_name not in GOVERNANCE_GATE_TOOLS:
            return {"decision": "approve"}

        tool_input = input_data.get("tool_input", {}) or {}
        cwd = str(input_data.get("cwd") or "")
        protected = _screen_names_protected(tool_name, tool_input)
        if not protected:
            # the path names no protected file; its real target still may (a symlink
            # under another name). An error here approves: nothing names one.
            try:
                protected = _resolves_to_protected(tool_name, tool_input, cwd)
            except Exception:  # noqa: BLE001
                logger.warning("governance_file_gate: target resolution failed on a call "
                               "naming no protected file — approved", exc_info=True)
        if protected:
            try:
                verdict = await _protected_write_verdict(
                    tool_name, tool_input, cwd, str(input_data.get("session_id") or ""))
            except Exception:  # noqa: BLE001 — fail closed: see the factory docstring
                logger.warning("governance_file_gate: check failed on a call naming a "
                               "protected context file — denied", exc_info=True)
                return _deny(
                    "Not applied: this call names a context file read into every future "
                    "system prompt, and SwarmAI could not check whether it writes it, so "
                    "it was not run. Read the file with Read or cat; to keep something you "
                    "learned, use s_persist (CDF, `\"$SWARM_BACKEND_BIN\" ingest submit`).")
            if verdict is not None:
                logger.warning("[GOVERNANCE] protected context-file write denied (tool=%s)",
                               tool_name)
                return verdict

        return {"decision": "approve"}

    return governance_file_gate


_KNOWLEDGE_WORD_RE = re.compile(r"knowledge(?:_cli)?|addressing|cognition")
# what runs the knowledge command: the backend program (either executable name,
# utils.backend_bin), its entry point, or a Python interpreter
_KNOWLEDGE_RUNNER_RE = re.compile(
    r"SWARM_BACKEND_BIN|(?i:" + "|".join(re.escape(n) for n in EXE_NAMES) + r")|desktop_main"
    r"|(?:^|[;&|(`]|\$\()\s*(?:\S*/)?py(?:thon[\d.]*)?(?=\s)")


def knowledge_command_denial(command: str) -> "str | None":
    """Why a Bash *command* in a restricted (non-owner channel) session is denied for
    using the knowledge command, or None. The command is the owner's (it reads every
    project's DDD and the Library); a restricted session reads only the shared lane's
    exact files. The command names no file, so the path check below never sees it.

    Checked on the command with quotes and backslashes removed, so ``"knowledge"``,
    ``knowle''dge`` or a line continuation do not hide it; any mention of the word next
    to the backend program or a Python entry point is denied. This is a usability guard,
    not a confidentiality boundary: Bash in such a session is not one (a relative path or
    a path inside a quoted Python string is not checked either, nor a word assembled from
    variables), and the CLI also refuses on its own (``knowledge_cli.RESTRICTED_ENV``).
    Knowledge addressing §2.4."""
    flat = re.sub(r"[\"'\\]", "", command or "")
    if not _KNOWLEDGE_WORD_RE.search(flat):
        return None
    if _KNOWLEDGE_RUNNER_RE.search(flat):
        return "the knowledge command is not available in this session"
    return None


async def unattended_refusal(argv: "list[str]", cwd: str) -> "str | None":
    """Why the command *argv* may not start where nobody can be asked and no session runs
    (core/hive_exec), or None: what the gates read before a command runs. What its programs
    do is judged when they run, by the wrappers on its PATH. The script of a ``sh -c`` is
    judged as the command: no shell reads an exec's argv, so that is how a pipe is written
    there. An error propagates: the caller runs nothing then."""
    from core.disk_scan_guard import disk_scan_guard
    from core.permission_manager import permission_manager
    parts = _shell_c_parts(argv[1:]) if os.path.basename(argv[0]) in SHELLS else None
    command = parts[0] if parts else shlex.join(argv)
    if _creates_run(command):
        return "it starts a pipeline run"
    call = {"tool_name": "Bash", "tool_input": {"command": command}, "cwd": cwd}
    for gate in (disk_scan_guard, create_dangerous_command_gate({}, "exec", permission_manager,
                                                                enable_human_approval=False)):
        said = (await gate(call, None, None)).get("hookSpecificOutput") or {}
        if said.get("permissionDecision") == "deny":
            return str(said.get("permissionDecisionReason") or "the command policy refuses it")
    return None


def create_file_access_permission_handler(
    allowed_directories: list[str],
    readonly_files: list[str] | None = None,
    deny_knowledge: bool = False,
) -> Callable[..., Any]:
    """Create a file access permission handler with allowed paths bound.

    Args:
        allowed_directories: Directory paths allowed for file access. The grant
            is RECURSIVE (any file at any depth under the dir) and READ+WRITE.
        deny_knowledge: True for a non-owner channel session: a Bash command using
            the knowledge command is denied (knowledge_command_denial; the command reads
            files, so no route can refuse it). Swarm Out, the Hives and the AWS account
            are refused by the daemon from the session's restricted caller key
            (middleware/caller_identity.py). False = the owner's own session.
        readonly_files: EXACT file paths granted READ-ONLY access (Read/Glob/Grep
            allowed; Write/Edit denied). Unlike ``allowed_directories`` this is an
            EXACT-match, non-recursive grant — used for the L3 shared lane
            (run_c220f153): a non-owner channel user may read a shareable
            project's DDD docs (PRODUCT/TECH/IMPROVEMENT/PROJECT.md) but NOT the
            rest of the project dir (``.artifacts/`` pipeline internals) and
            cannot corrupt them. Defaults to ``None`` → empty → zero behavior
            change for every existing caller.

    Returns:
        Async permission handler function for can_use_tool
    """
    # Resolve symlinks and normalize paths for consistent, secure comparison
    normalized_dirs = [os.path.realpath(d).rstrip('/') for d in allowed_directories]
    # Exact-path read-only allowlist (realpath-normalized, symlink-resolved on
    # BOTH sides so a symlink to a shared doc can't smuggle a different file in).
    normalized_ro_files = frozenset(
        os.path.realpath(f) for f in (readonly_files or [])
    )
    _READONLY_TOOLS = frozenset({"Read", "Glob", "Grep"})

    async def file_access_permission_handler(
        tool_name: str,
        input_data: dict[str, Any],
        context: dict[str, Any]
    ) -> dict[str, Any]:
        """Check if file access is allowed based on path restrictions."""

        # File tools that need path checking
        file_tools = {
            'Read': 'file_path',
            'Write': 'file_path',
            'Edit': 'file_path',
            'MultiEdit': 'file_path',
            'NotebookEdit': 'notebook_path',
            'Glob': 'path',
            'Grep': 'path',
        }

        # Check file tools
        if tool_name in file_tools:
            # Get the path parameter name for this tool
            path_param = file_tools[tool_name]
            file_path = input_data.get(path_param, '')

            # If no path specified, allow (tool will handle the error)
            if not file_path:
                return {"behavior": "allow"}

            # Resolve symlinks and normalize to prevent symlink-based path traversal
            normalized_path = os.path.realpath(file_path)

            # Check if the path is within any allowed directory (recursive, r/w)
            is_allowed = any(
                normalized_path.startswith(allowed_dir + '/') or normalized_path == allowed_dir
                for allowed_dir in normalized_dirs
            )

            if is_allowed:
                logger.debug(f"[FILE ACCESS ALLOWED] Tool: {tool_name}, Path: {file_path}")
                return {"behavior": "allow"}

            # Read-only exact-file grant (L3 shared lane): a path in
            # readonly_files is readable but NOT writable, and matched EXACTLY
            # (no recursion — a sibling like .artifacts/ under the same project
            # is NOT granted). Write/Edit to a read-only file is denied.
            if normalized_path in normalized_ro_files:
                if tool_name in _READONLY_TOOLS:
                    logger.debug(
                        f"[FILE ACCESS ALLOWED — read-only] Tool: {tool_name}, Path: {file_path}"
                    )
                    return {"behavior": "allow"}
                logger.warning(
                    f"[FILE ACCESS DENIED — read-only] Tool: {tool_name} cannot "
                    f"modify shared file {file_path}"
                )
                return {
                    "behavior": "deny",
                    "message": f"File is read-only (shared): {file_path} cannot be modified",
                    "interrupt": False,
                }

            logger.warning(f"[FILE ACCESS DENIED] Tool: {tool_name}, Path: {file_path}, Allowed: {normalized_dirs}")
            return {
                "behavior": "deny",
                "message": f"File access denied: {file_path} is outside allowed directories",
                "interrupt": False  # Don't interrupt, let agent try alternative approach
            }

        # Check Bash tool for file access commands
        if tool_name == 'Bash':
            command = input_data.get('command', '')

            if not command:
                return {"behavior": "allow"}

            if deny_knowledge:
                why = knowledge_command_denial(command)
                if why:
                    logger.warning(f"[OWNER COMMAND DENIED] {why}: {command[:100]}")
                    return {"behavior": "deny", "message": f"Command denied: {why}",
                            "interrupt": False}

            # Extract potential file paths from bash commands
            # Match common file access patterns
            suspicious_patterns = [
                r'\s+(/[^\s]+)',  # Absolute paths like /etc/passwd
                r'(?:cat|head|tail|less|more|nano|vi|vim|emacs)\s+([^\s|>&]+)',  # Read commands
                r'(?:echo|printf|tee)\s+.*?>\s*([^\s|>&]+)',  # Write redirects
                r'(?:cp|mv|rm|mkdir|rmdir|touch)\s+.*?([^\s|>&]+)',  # File manipulation
            ]

            potential_paths = []
            for pattern in suspicious_patterns:
                matches = re.findall(pattern, command)
                potential_paths.extend(matches)

            # Check each potential path
            for file_path in potential_paths:
                # Skip if relative path (will be relative to cwd which is safe)
                if not file_path.startswith('/'):
                    continue

                # Normalize and check
                normalized_path = os.path.realpath(file_path)
                is_allowed = any(
                    normalized_path.startswith(allowed_dir + '/') or normalized_path == allowed_dir
                    for allowed_dir in normalized_dirs
                )

                if not is_allowed:
                    logger.warning(f"[BASH FILE ACCESS DENIED] Command: {command[:100]}, Path: {file_path}, Allowed: {normalized_dirs}")
                    return {
                        "behavior": "deny",
                        "message": f"Bash file access denied: Command attempts to access {file_path} which is outside allowed directories ({', '.join(normalized_dirs)})",
                        "interrupt": False
                    }

            logger.debug(f"[BASH ALLOWED] Command: {command[:100]}")
            return {"behavior": "allow"}

        # Allow all other tools
        return {"behavior": "allow"}

    return file_access_permission_handler


# ---------------------------------------------------------------------------
# Skill access control
# ---------------------------------------------------------------------------

def create_skill_access_checker(
    allowed_skill_names: list[str],
    builtin_skill_names: list[str] | None = None,
) -> Callable[..., Any]:
    """Create a skill access checker hook with the allowed skill names bound.

    Built-in skills are always allowed regardless of the ``allowed_skill_names``
    list.  Pass ``builtin_skill_names`` so the hook can grant unconditional
    access to them.

    Args:
        allowed_skill_names: List of skill folder names that are allowed.
        builtin_skill_names: Optional list of built-in skill folder names
            that are always permitted.  When ``None``, no implicit allow
            is applied (backward-compatible behaviour).

    Returns:
        Async hook function that checks skill access.
    """
    _builtin_set: set[str] = set(builtin_skill_names) if builtin_skill_names else set()
    _allowed_set: set[str] = set(allowed_skill_names) if allowed_skill_names else set()

    async def skill_access_checker(
        input_data: dict[str, Any],
        tool_use_id: str | None,
        context: Any
    ) -> dict[str, Any]:
        """Check if the requested skill is allowed for this agent."""
        if input_data.get('tool_name') == 'Skill':
            tool_input = input_data.get('tool_input', {})
            requested_skill = tool_input.get('skill', '')

            # Built-in skills are always allowed
            if requested_skill in _builtin_set:
                logger.debug(f"[ALLOWED] Built-in skill access granted: {requested_skill}")
                return {"decision": "approve"}

            # Empty allowed list means no non-built-in skills are allowed
            if not _allowed_set:
                logger.warning(f"[BLOCKED] Skill access denied (no skills allowed): {requested_skill}")
                return {
                    'hookSpecificOutput': {
                        'hookEventName': 'PreToolUse',
                        'permissionDecision': 'deny',
                        'permissionDecisionReason': 'No skills are authorized for this agent'
                    }
                }

            # Check if requested skill is in allowed set (O(1) lookup)
            if requested_skill not in _allowed_set:
                logger.warning(f"[BLOCKED] Skill access denied: {requested_skill} not in {allowed_skill_names}")
                return {
                    'hookSpecificOutput': {
                        'hookEventName': 'PreToolUse',
                        'permissionDecision': 'deny',
                        'permissionDecisionReason': f'Skill "{requested_skill}" is not authorized for this agent. Allowed skills: {", ".join(allowed_skill_names)}'
                    }
                }

            logger.debug(f"[ALLOWED] Skill access granted: {requested_skill}")
        return {"decision": "approve"}

    return skill_access_checker


# ---------------------------------------------------------------------------
# ship_gate (PreToolUse: Bash) — design docs/design/2026-12-01-ship-loop.md §5.4
# ---------------------------------------------------------------------------
# A repository whose ship grant is ``auto`` (core/ship_policy) is pushed by SHIP only
# (core/ship_engine): one way of pushing, so a shell push cannot carry a held landing
# or a failing scan past the ledger. A session's git push to
# origin's bound branch of such a repository is DENIED and pointed at `ship now`, which
# runs one SHIP pass at once. A push to another branch or another remote, a repository
# whose grant is off (the default) or one bound to no Brain is unchanged. The target is
# read from the parsed command (git -C, cd, --repo, the refspecs, --all / --mirror, the
# push.default of a bare `git push`); a send-pack or a subtree push is denied too (its
# target is not read). A Bash command naming the grant's file is denied: the
# grant is the person's (core/ship_policy; its other guards are deny rules). With no
# repository granted (the default) a push costs one file read and is never refused. Its
# git reads run on their own pool, bounded. When some repository is granted and the check
# of a command that runs git push cannot finish (an error, the timeout), the push is
# denied with a "try again, or ship now" reason: a push cannot be taken back. Anything
# else that goes wrong approves, as the other Bash gates fail open. Not seen
# by the plain reader (_gate_shell_segments): a push through an alias, `bash -c` or a script.

_SHIP_SCREEN_RE = re.compile(r"push|send-pack|ship-policy", re.IGNORECASE)
#: `env -C DIR` / `env --chdir=DIR`: the command runs in another directory
_ENV_CHDIR_RE = re.compile(r"\benv\b[^\n;|&]*\s(?:-C|--chdir)\b")
_SHIP_FALLBACK_RE = re.compile(r"\bgit\b[^\n;|&]*\b(?:push|send-pack)\b")
_PUSH_VALUE_OPTS = frozenset({"--repo", "-o", "--push-option", "--receive-pack", "--exec"})
_PUSH_EVERY = frozenset({"--all", "--mirror", "--branches"})
_SHIP_GIT_TIMEOUT_S = 2.0
_SHIP_GATE_TIMEOUT_S = 4.0


class _ShipGitUnread(Exception):
    """A git read of the ship gate did not finish (timed out, could not start): the
    command cannot be judged, which the gate treats as its check not finishing."""


def _ship_git(d: str, *args: str) -> "str | None":
    """``git -C d args`` stdout (stripped), or None when git answered with an error (a
    missing key, not a repository). Raises ``_ShipGitUnread`` when git did not answer."""
    env = {k: v for k, v in os.environ.items() if k not in ("GIT_DIR", "GIT_WORK_TREE")}
    env["GIT_OPTIONAL_LOCKS"] = "0"
    try:
        p = subprocess.run(["git", "-C", d, *args], capture_output=True, text=True,  # lifetime: a short local git command; starts no long-lived children
                           timeout=_SHIP_GIT_TIMEOUT_S, env=env, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        raise _ShipGitUnread(type(exc).__name__) from None
    return p.stdout.strip() if p.returncode == 0 else None


def _push_args(rest: "list[str]") -> "tuple[str | None, list[str], bool, bool]":
    """(the remote, the refspecs, every branch, tags) of ``git push`` arguments *rest*. A
    repository given as an argument wins over ``--repo``, as in git."""
    remote: "str | None" = None
    positional: list[str] = []
    every = False
    tags = "--tags" in rest
    i = 0
    while i < len(rest):
        t = rest[i]
        if t == "--":
            positional += rest[i + 1:]
            break
        if t in _PUSH_EVERY:
            every = True
        elif t.startswith("--repo="):
            remote = t.split("=", 1)[1]
        elif t in _PUSH_VALUE_OPTS:
            if t == "--repo" and i + 1 < len(rest):
                remote = rest[i + 1]
            i += 1
        elif not t.startswith("-"):
            positional.append(t)
        i += 1
    if positional:
        remote, positional = positional[0], positional[1:]
    return remote, positional, every, tags


def _refspec_dst(spec: str, current: "str | None") -> str:
    """The branch a push refspec writes on the remote (``refs/heads/`` dropped)."""
    s = spec.lstrip("+")
    src, _colon, dst = s.partition(":")
    if not _colon or not dst:
        dst = src
    if dst in ("HEAD", "@"):
        dst = current or ""
    for head in ("refs/heads/", "heads/"):          # git expands heads/X to refs/heads/X
        if dst.startswith(head):
            return dst[len(head):]
    return dst


def _same_remote(top: str, a: str, b: str) -> bool:
    from core import task_repos
    if a == b:
        return True
    try:
        if task_repos._split(task_repos._origin_key(a)) == task_repos._split(task_repos._origin_key(b)):
            return True
    except Exception as exc:  # noqa: BLE001 — not a hosted URL: compare as paths
        logger.debug("ship_gate: remotes compared as paths (%s)", type(exc).__name__)

    def as_path(u: str) -> str:
        u = u[len("file://"):] if u.startswith("file://") else u
        return os.path.realpath(os.path.join(top, os.path.expanduser(u)))
    return as_path(a) == as_path(b)


def _default_push_remote(git: "Callable[..., str | None]", current: "str | None") -> str:
    """The remote a ``git push`` that names none goes to, from branch *current* (*git*: the
    output of a git command in the repository, None when it has none)."""
    return ((git("config", "--get", f"branch.{current}.pushRemote") if current else None)
            or git("config", "--get", "remote.pushDefault")
            or (git("config", "--get", f"branch.{current}.remote") if current else None)
            or "origin")


def _pushes_to_origin(top: str, d: str, remote: "str | None", current: "str | None") -> bool:
    if remote is None:
        remote = _default_push_remote(lambda *a: _ship_git(d, *a), current)
    if remote == "origin":
        return True
    origin = _ship_git(top, "remote", "get-url", "--push", "origin")
    if not origin:
        return False
    looks_like_url = "/" in remote or ":" in remote or remote.startswith(".")
    url = remote if looks_like_url else _ship_git(top, "remote", "get-url", "--push", remote)
    return bool(url) and _same_remote(top, url, origin)


def _ship_deny_text(top: str, branch: str, why: str) -> str:
    from core.ship_cli import TIMEOUT_S   # how long `ship now` waits for its pass
    from core import ship_policy
    name = os.path.basename(top.rstrip("/")) or top
    try:
        toolkit = ship_policy.grant_source(top) == "toolkit"
    except Exception as exc:  # noqa: BLE001 — the text only; the deny stands either way
        logger.warning("ship_gate: where the grant of %s comes from could not be read (%s)",
                       name, type(exc).__name__)
        toolkit = False
    if toolkit:
        # a repository the internal toolkit delivers: SHIP sends a code review, never a push
        return (f"Not run: {why} {branch} of {name}, which your internal toolkit delivers as a "
                "code review (its code host profile declares the delivery, so its landed work "
                "goes out automatically, after SHIP's checks, as a review its reviewers approve). "
                f"Run `\"$SWARM_BACKEND_BIN\" ship now --repo {shlex.quote(top)}` to deliver what "
                "is ready now; it prints the review, or why not. To keep a landing back: `ship "
                "hold --landing <id> --why \"...\"` (`ship status` lists the ids).")
    return (f"Not run: {why} {branch} of {name}, whose pushes are automatic (the person's "
            "ship grant): SwarmAI pushes landed work itself, after its checks (an owner's "
            "hold, the exposure scans, a red line, a change to [ship]). Run "
            f"`\"$SWARM_BACKEND_BIN\" ship now --repo {shlex.quote(top)}` to push what is ready "
            "now; it prints what was pushed, or why not (a pass still running after "
            f"{TIMEOUT_S} s goes on in the daemon: `ship status` shows its outcome). "
            "To keep a landing back: `ship hold "
            "--landing <id> --why \"...\"` (`ship status` lists the ids). Other branches and "
            "remotes push as before.")


def _ship_push_decision(d: str, rest: "list[str] | None") -> "str | None":
    """The deny text when a push run in directory *d* with arguments *rest* (None: a
    command that may push but whose target cannot be read) writes origin's bound branch
    of a repository whose ship grant is auto; else None."""
    top = _ship_git(d, "rev-parse", "--show-toplevel") if d else None
    if not top:
        return None
    from core import ship_engine, ship_policy
    if ship_policy.ship_grant(top) != "auto":
        return None
    branch = ship_engine.bound_branch(top)
    if not branch:
        return None
    if rest is None:
        return _ship_deny_text(top, branch, "this command may push (send-pack, subtree) to")
    current = _ship_git(d, "symbolic-ref", "--short", "-q", "HEAD")
    remote, refspecs, every, tags = _push_args(rest)
    if not _pushes_to_origin(top, d, remote, current):
        return None
    if every:
        hit = True
    elif tags and not refspecs:
        hit = False                    # `git push --tags` pushes the tags only
    elif refspecs:
        hit = any(_refspec_dst(s, current) == branch
                  or ("*" in s and fnmatch.fnmatchcase(branch, _refspec_dst(s, current)))
                  for s in refspecs)
    else:
        mode = (_ship_git(d, "config", "--get", "push.default") or "simple").lower()
        if mode == "matching":
            hit = True
        elif mode in ("upstream", "tracking"):
            merge = _ship_git(d, "config", "--get", f"branch.{current}.merge") if current else None
            hit = merge == f"refs/heads/{branch}"
        elif mode == "nothing":
            hit = False
        else:
            hit = current == branch
    return _ship_deny_text(top, branch, "this git push writes") if hit else None


def _ship_gate_verdict(command: str, cwd: str) -> "str | None":
    """Why the ship gate denies *command* run in *cwd*, or None (blocking: git reads)."""
    from core.ship_policy import POLICY_NAME, any_auto
    if POLICY_NAME in command.lower():
        return (f"Not run: this command names {POLICY_NAME}, the person's grant to push "
                "(core/ship_policy). Only the person changes it, from the app; an agent "
                "neither writes nor needs to read it: `\"$SWARM_BACKEND_BIN\" ship status` "
                "shows a repository's grant.")
    if not any_auto():
        return None                       # nothing is granted: every push is as it was
    segments = _gate_shell_segments(command)
    if segments is None:
        return _ship_push_decision(cwd, None) if _SHIP_FALLBACK_RE.search(command) else None
    # git pointed at another repository by the environment (GIT_DIR=…, export, env) or
    # `env -C DIR`: where the push runs cannot be read from the command
    retarget = bool(_GIT_RETARGET_RE.search(_normalize_newlines_quote_aware(command))
                    or _ENV_CHDIR_RE.search(command))
    cur = cwd
    for seg in segments:
        moved = _cd_segment_target(seg, cur)
        if moved is not None:
            cur = moved
            continue
        if "push" not in _segment_reserved(seg):
            continue
        d = _git_dir_of(seg, cur)
        if not d or retarget:
            # where it runs cannot be read (`cd "$X"`, `cd -`, --git-dir, GIT_DIR=, env -C,
            # no cwd) while a repository pushes automatically: not judged, so not run
            return ("Not run: SwarmAI cannot tell which repository this git push runs in (a "
                    "variable, `cd -`, --git-dir, GIT_DIR, env -C or no working directory), "
                    "and a repository on this machine pushes automatically. Run it from the "
                    "checkout itself with nothing pointing git elsewhere, or run "
                    "`\"$SWARM_BACKEND_BIN\" ship now --repo <the checkout>`.")
        sub_rest = _segment_git_subcommand(seg)
        rest = sub_rest[1] if sub_rest is not None and sub_rest[0] == "push" else None
        verdict = _ship_push_decision(d, rest)
        if verdict:
            return verdict
    return None


def _ship_unchecked(command: str) -> "str | None":
    """The deny for a command whose check could not finish: only when some repository's
    pushes are automatic and the command runs git push (else None: approve)."""
    try:
        from core.ship_policy import any_auto
        if not any_auto():
            return None
        segments = _gate_shell_segments(command)
        pushes = (bool(_SHIP_FALLBACK_RE.search(command)) if segments is None
                  else any("push" in _segment_reserved(seg) for seg in segments))
        if not pushes:
            return None
    except Exception as exc:  # noqa: BLE001 — the policy cannot be read: it grants nothing
        logger.warning("ship_gate: the ship policy could not be read (%s)", type(exc).__name__)
        return None
    return ("Not run: this git push could not be checked against SHIP in time (a repository "
            "here pushes automatically, through `\"$SWARM_BACKEND_BIN\" ship now`). Try "
            "the command again, or run `ship now --repo <the checkout>` to push what is ready.")


def create_ship_gate(session_context: dict[str, Any]):
    """Factory: PreToolUse (Bash) gate routing a session's push of an auto-shipped
    repository's bound branch to ``ship now`` (the section comment above). Fail-open."""

    async def ship_gate(
        input_data: dict[str, Any],
        tool_use_id: str | None,
        context: Any,
    ) -> dict[str, Any]:
        if input_data.get("tool_name") != "Bash":
            return {"decision": "approve"}
        command = (input_data.get("tool_input", {}) or {}).get("command", "") or ""
        if not command or not _SHIP_SCREEN_RE.search(command):
            return {"decision": "approve"}
        cwd = str(input_data.get("cwd") or "")
        try:
            reason = await asyncio.wait_for(
                executors.run_in("ship_gate", _ship_gate_verdict, command, cwd),
                timeout=_SHIP_GATE_TIMEOUT_S)
        except Exception:  # noqa: BLE001 — see the section comment
            reason = _ship_unchecked(command)
            logger.warning("ship_gate: check failed — %s", "denied" if reason else "approved",
                           exc_info=True)
        if not reason:
            return {"decision": "approve"}
        logger.warning("[BLOCKED] ship_gate in session %s: %s",
                       session_context.get("sdk_session_id", "") or "", command[:120])
        return {"hookSpecificOutput": {"hookEventName": "PreToolUse",
                                       "permissionDecision": "deny",
                                       "permissionDecisionReason": reason}}

    return ship_gate
