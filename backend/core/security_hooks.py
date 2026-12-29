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
from typing import TYPE_CHECKING, Any, Callable, NamedTuple, Optional, Sequence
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
    _after_exec, _LAUNCHERS, _strip_wrappers,
    _command_words, program_forms, shell_lines, SHELLS, ELSEWHERE,
    _INTERPRETER_RE, _FIND_EXEC, _launch_end,
    _skip_leading_wrappers, _SHELL_KEYWORDS, _PRECOMMAND_MODIFIERS,
    _NPM_VALUE_OPTS, _JS_PM_VALUE_OPTS, _JS_PM_EXEC_SUBCOMMANDS,
    _JS_EXEC_VALUE_OPTS, _skip_dash_opts, _unwrap_program, _JS_PM_SHELL_MODE_SUBCOMMANDS,
    _JS_PM_SHELL_PROGRAMS, _PNPM_SHORT_VALUE_FLAGS, _npm_call_command,
    _js_pm_shell_c_command, _wrapper_chdir, _chdir_join, _BACKEND_REFS, _PLAIN, RUN_ANOTHER,
)

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Dangerous command gate — single permission layer
# ---------------------------------------------------------------------------

DEFAULT_DANGEROUS_PATTERNS: list[str] = [
    # NOTE: the blanket "rm -rf *" glob was removed (fix #3). A glob cannot
    # express "block / but allow /tmp", so recursive-rm danger is judged by the
    # fail-closed `_is_dangerous_rm` predicate below — which allows harmless
    # temp cleanups (/tmp, /var/folders) but blocks every other recursive rm.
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
    "> /dev/sda*",
    "> /dev/hda*",
    "> /dev/nvme*",
    "> /dev/vda*",
    "> /etc/*",
    ":()*{*:*|*:*&*}*;*:*",
]

# Prefixes under which a recursive rm is considered harmless (OS temp dirs).
# Everything else is fail-closed dangerous.  macOS per-user temp lives under
# /var/folders (and the /private symlink); Linux/general temp is /tmp.
_SAFE_RM_PREFIXES: tuple[str, ...] = (
    "/tmp/",
    "/var/folders/",
    "/private/var/folders/",
    "/private/tmp/",
)
_SAFE_RM_EXACT: frozenset[str] = frozenset({"/tmp", "/private/tmp"})


def _is_dangerous_rm(command: str, _depth: int = 0, cwd: str = "") -> bool:
    """``_dangerous_rm_segment`` as a predicate."""
    return _dangerous_rm_segment(command, _depth, cwd) is not None


# `N=$(mktemp -d)` written as one word (quoted: `N="$(mktemp -d)"`), with an optional
# `-t <template>` that names no directory and an optional fixed `/sub` suffix.
_MKTEMP_WORD_RE = re.compile(
    r"^([A-Za-z_]\w*)=\$\(mktemp -d(?: -t [^\s/)~$]+)?\)(/[^\s$`~]*)?$")
_MKTEMP_INNER = re.compile(r"^mktemp -d(?: -t [^\s/)~$]+)?$")
# `$N`, `${N}`, optionally followed by `/sub/path`.
_VAR_OPERAND_RE = re.compile(r"^\$(?:\{([A-Za-z_]\w*)\}|([A-Za-z_]\w*))(/.*)?$")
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
#: value marker: the variable holds a fresh `mktemp -d` directory (+ the suffix after it)
_TEMP_DIR_VALUE = "\0mktemp-d"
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


def _mktemp_value(name: str, segments: "list[list[str]]", seps: "list[str]", i: int,
                  text: str) -> "str | None":
    """_TEMP_DIR_VALUE (+ a fixed suffix) when segment *i* assigns *name* from
    ``$(mktemp -d)``, else None. Two shapes: one word ``N=$(mktemp -d)[/sub]``, or the
    tokens the segmenter makes of the unquoted form (``N=$`` / ``( mktemp -d )`` /
    ``/sub``), which must then be followed by ``;`` / ``&&`` / ``||`` / a newline or the
    end, and whose suffix must be glued to the ``)`` in the text (``N=$(mktemp -d) /x``
    is an env prefix of the command ``/x``, not a shell variable)."""
    seg = segments[i]
    if len(seg) != 1:
        return None
    m = _MKTEMP_WORD_RE.match(seg[0])
    if m:
        suffix = m.group(2) or ""
        return None if ".." in suffix.split("/") else _TEMP_DIR_VALUE + suffix
    if seg[0] != name + "=$" or i + 1 >= len(segments) or seps[i + 1] != "(":
        return None
    if not _MKTEMP_INNER.match(" ".join(segments[i + 1])):
        return None
    after = seps[i + 2] if i + 2 < len(seps) else ")"
    if not after.startswith(")"):
        return None
    ends = (";", "&&", "||")
    if i + 2 >= len(segments) or after[1:].startswith(ends):
        return _TEMP_DIR_VALUE
    nxt = segments[i + 2]
    if after != ")" or len(nxt) != 1 or not re.fullmatch(r"/[^\s$`~]*", nxt[0]) \
            or ".." in nxt[0].split("/"):
        return None
    if i + 3 < len(segments) and not seps[i + 3].startswith(ends):
        return None
    glued = (r"(?<![\w$])" + re.escape(name) + r"=\$\(\s*mktemp -d(?: -t [^\s/)~$]+)?\s*\)"
             + re.escape(nxt[0]) + r"(?=[\s;&|]|$)")
    return _TEMP_DIR_VALUE + nxt[0] if re.search(glued, text) else None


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
    variables whose value the command itself fixes there: NAME → its literal value, or
    _TEMP_DIR_VALUE (+ suffix) for ``NAME=$(mktemp -d)[/sub]``. The one resolver the
    discard directory walk, the recursive-rm check and the store check share.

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
    - the value is a literal (_literal_value) or a mktemp directory (_mktemp_value);
    - no reference to NAME is single-quoted or escaped (literal text), NAME is not one
      the shell sets itself (_SPECIAL_VARS), and the command has no backtick, no IFS,
      no ``$'…'`` / ``$"…"`` quoting (a name spelled by escapes), no zsh parameter flags
      (``${(P)X::=…}``), no ``source`` / ``.`` / ``eval`` / ``trap`` / ``sched`` /
      ``autoload`` / ``fc`` and no ``declare -n`` (each can change any variable unseen).

    Cached per command text (the rm, store and discard checks each ask for the same
    command); the dicts are shared, read them only."""
    seps: list[str] = []
    segments = _gate_shell_segments(command, seps) or []
    n = len(segments)
    empty: "tuple[dict[str, str], ...]" = ({},) * n
    text = _normalize_newlines_quote_aware(command)
    # a backtick, IFS, ANSI-C / locale quoting (`$'\x57'` spells a name without its
    # letters) and zsh parameter flags (`${(P)X::=/}` assigns through a computed name):
    # any variable may change unseen
    if "`" in command or re.search(r"\bIFS\b", text) or "$'" in text or '$"' in text \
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
            v = _literal_value(name, value, text) or _mktemp_value(name, segments, seps, i, text)
            if v:
                known[name] = v
    return tuple(out)


def _subst_vars(word: str, known: "dict[str, str]") -> str:
    """*word* with every ``$NAME`` / ``${NAME}`` of a known literal variable replaced by
    its value, where the reference ends the word or a ``/`` follows it (zsh reads
    ``$W[1]`` as W's first character and ``$W:h`` as its dirname, so anything else after
    it stays a reference). A mktemp directory is not a path and stays a reference."""
    if "$" not in word or not known:
        return word

    def rep(m: "re.Match[str]") -> str:
        v = known.get(m.group(1) or m.group(2))
        if v is None or v.startswith(_TEMP_DIR_VALUE) \
                or (m.end() < len(word) and word[m.end()] != "/"):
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


def _rm_cd_target(seg: list[str]) -> "str | None":
    """None when *seg* is not cd / pushd / popd; else the directory a recursive rm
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


def _script_cwd(command: str, segments: "list[list[str]]", cwd: str) -> str:
    """The directory a script *command* hands to another shell runs in, as far as the text
    shows: *cwd* while no segment of *command* changes directory, else "" (unknown)."""
    return "" if any(_rm_cd_target(s) is not None for s in segments) else cwd


def _dangerous_rm_segment(command: str, _depth: int = 0, cwd: str = "") -> "str | None":
    """The recursive ``rm`` of *command* that is dangerous (its words joined), or None.
    Fail-closed. The text fallback for a recursive rm the exec-time rm shim does not see
    (core/exec_shims; dangerous_command_gate refuses what this returns, with the way
    through, and asks nobody: design 2026-12-16-approval-model-redesign §3.2).

    Replaced the blanket ``rm -rf *`` glob (fix #3), which caught every recursive rm,
    including harmless temp cleanups like ``rm -rf /tmp/build``.

    Rules:
    - Only ``rm`` invocations with BOTH recursive and force flags (``-rf`` /
      ``-r -f`` / ``-fr`` etc.) are candidates. Plain ``rm file`` is not the
      catastrophic pattern and is left to normal flow.
    - Dangerous UNLESS *every* path operand resolves under a known-safe temp
      prefix or names a regenerable tool cache (_is_cache_operand). Any operand that
      is a root/home/unknown/relative/glob target → dangerous (fail closed). Zero
      path operands → dangerous (e.g. ``rm -rf *`` where the shell would expand cwd).
    - Non-rm commands always return False (other patterns judge those).

    Judged per simple command (``_gate_shell_segments``, which drops a redirect with
    its fd number, so ``rm -rf /tmp/x 2>/dev/null`` has one operand): an rm chained
    with other commands (``rm -rf <tmp dir> && mkdir ...``) or inside a compound
    command (``do rm -rf …``) is judged on its own operands.

    What the command itself says is used to resolve a target (designs
    2026-10-26-approval-prompt-false-positives §3.1, 2026-11-25-…-r2): a relative
    operand is joined to the directory a wrapper in front of the rm switches to (``env -C``,
    ``scripts.mutation_check --cwd``: _wrapper_dir), else to the last
    ``cd <absolute path>`` followed by ``&&`` (a cd inside
    a subshell does not leak out of it), else to *cwd* (the hook input's) when that is
    absolute; any other directory change makes it unknown. A variable the command pins
    (_known_vars: one unconditional top-level assignment, never rebound) is substituted:
    ``S=/tmp/x; rm -rf "$S"`` is ``rm -rf /tmp/x``, and ``$N`` / ``${N}`` (plus a sub
    path) of ``N=$(mktemp -d)[/sub]`` is a temp directory.
    """
    seps: list[str] = []
    segments = _gate_shell_segments(command, seps)
    if segments is None:
        # Unparseable (unbalanced quotes) → cannot prove safe → fail closed,
        # but only if an rm command is visible in it.
        m = re.search(r"(?:^|[;&|(\n]\s*)((?:sudo\s+)?(?:\S*/)?rm\s[^\n;&|]*)", command)
        return m.group(1).strip() if m else None
    cur = _plain_abs_dir(cwd)
    stack: list[str] = []
    pending: "str | None" = None
    known_at = _known_vars(command)
    for i, (seg, sep) in enumerate(zip(_whole_commands(segments, seps), seps)):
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
        known = known_at[i]
        tokens = _command_words(seg)
        if _rm_segment_is_dangerous(tokens, _wrapper_dir(seg, cur), known):
            return " ".join(seg)
        if tokens and os.path.basename(tokens[0]) == "rm" and i + 1 < len(seps) \
                and seps[i + 1].startswith("("):
            # `rm x(…)`: no shell runs that as written except zsh, where `(…)` after a
            # word is a glob qualifier (`/tmp/a/b(:h:h:h)` is `/`): not provable
            return " ".join(seg)
        pending = _rm_cd_target(_subst_seg(seg, known))
    # A script handed to another shell (`sh -c '...'`, `bash <<EOF`) is judged too, in the
    # same directory when nothing before changed it
    if _depth < 2:
        inner = _script_cwd(command, segments, cwd)
        for s in _inner_shell_scripts(command, segments):
            hit = _dangerous_rm_segment(s, _depth + 1, cwd=inner)
            if hit is not None:
                return hit
    return None


#: directories a tool regenerates on its next run: deleting one loses nothing
_CACHE_DIR_NAMES = frozenset({"__pycache__", ".pytest_cache", ".mypy_cache", ".ruff_cache"})


def _is_cache_operand(op: str, cur: str) -> bool:
    """Is rm operand *op* (variables already substituted) a regenerable tool cache?
    Its last path component is one of _CACHE_DIR_NAMES, or a glob of files directly
    inside a ``__pycache__`` directory; no ``$``, backtick or ``..`` anywhere, no
    trailing ``/`` (rm then follows a symlink). Where it can be found on disk (absolute,
    or relative to a known *cur*), its real path must be so named too: a cache-named
    symlink to somewhere else is not a cache. A glob that cannot be checked on disk is
    not taken."""
    if not op or op.endswith("/") or any(c in op for c in "$`"):
        return False
    parts = op.split("/")
    if ".." in parts:
        return False
    last = parts[-1]
    in_pycache = (len(parts) >= 2 and parts[-2] == "__pycache__"
                  and any(c in last for c in "*?[") and not last.startswith("."))
    if last not in _CACHE_DIR_NAMES and not in_pycache:
        return False
    path = os.path.expanduser(op)
    if path.startswith("~"):
        return False
    if not os.path.isabs(path):
        if not cur:
            return not in_pycache
        path = os.path.join(cur, path)
    if in_pycache:
        parent = os.path.dirname(path)
        if any(c in parent for c in "*?[{"):
            return False
        return os.path.basename(os.path.realpath(parent)) == "__pycache__"
    if any(c in path for c in "*?[{"):
        return True         # a glob over the parents: every match ends in the cache name
    return os.path.basename(os.path.realpath(path)) in _CACHE_DIR_NAMES


def _rm_segment_is_dangerous(tokens: list[str], cur: str = "",
                             known: "dict[str, str] | None" = None) -> bool:
    """``_is_dangerous_rm`` for ONE simple command (already segmented). *cur* is the
    directory it runs in ("" = unknown); *known* the variables the command pins
    (_known_vars), a literal substituted, a mktemp directory a temp directory."""
    if not tokens or os.path.basename(tokens[0]) != "rm":
        return False
    known = known or {}

    flags: set[str] = set()
    operands: list[str] = []
    for tok in tokens[1:]:
        if tok.startswith("-") and tok != "-":
            # collect single-letter flags (handles -rf, -fr, -r, -f, --recursive)
            if tok.startswith("--"):
                flags.add(tok)
            else:
                flags.update(tok[1:])
        else:
            operands.append(tok)

    recursive = ("r" in flags) or ("R" in flags) or ("--recursive" in flags)
    force = ("f" in flags) or ("--force" in flags)
    if not (recursive and force):
        # Not the `rm -rf` catastrophic shape — not this predicate's concern.
        return False

    if not operands:
        # `rm -rf` with no explicit target (or only globs the shell expands in
        # cwd) — cannot prove safe → dangerous.
        return True

    for op in operands:
        if op.startswith("{}"):
            return True            # what xargs / find puts there is not in the command
        var = _VAR_OPERAND_RE.match(op)
        if var and known.get(var.group(1) or var.group(2), "").startswith(_TEMP_DIR_VALUE):
            rest = known[var.group(1) or var.group(2)][len(_TEMP_DIR_VALUE):] + (var.group(3) or "")
            if ".." not in rest.split("/") and not any(c in rest for c in "$~`"):
                continue
        op = _subst_vars(op, known)
        if _is_cache_operand(op, cur):
            continue
        # Fail closed on any path-traversal or env/glob token — a ".." segment
        # can escape a safe prefix (rm -rf /tmp/../etc), and $VARS/globs are
        # unexpanded here so their real target is unknown.
        if ".." in op.split("/") or "$" in op or "~" in op:
            return True
        if not op.startswith("/"):
            if not cur:
                return True        # relative to a directory the command does not say
            op = os.path.join(cur, op)
        norm = os.path.normpath(op)
        if norm in _SAFE_RM_EXACT:
            continue
        if norm.startswith(_SAFE_RM_PREFIXES):
            continue
        # root, home, relative paths, globs, unknown absolute → dangerous.
        return True
    return False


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


def _remote_effects(command: str) -> "list[tuple[str, str]]":
    """``(effect, the command's words)`` for every command *command* runs that does on a
    remote what the person approves every time (§3.1 items 1-3, ``_segment_remote_effect``),
    however it is launched (_read_command). Of what cannot be read (the command, or a line it
    hands to a shell): ``[("unknown", the match)]`` when a declared signature is literally in
    the text (``_remote_fallback_re``), else []. So is a command with more values of its
    variables than are tried (_filled)."""
    read = _read_command(command)
    out: list[tuple[str, str]] = []
    for f in map(list, read.forms):
        effect = _segment_remote_effect(f)
        hit = (effect, " ".join(f).replace(_LITERAL_DOLLAR, "$")) if effect else None
        if hit and hit not in out:
            out.append(hit)
    for text in [] if out else map(_normalize_newlines_quote_aware, read.unread):
        # Fail closed ONLY when a destructive signature is literally visible in the raw
        # text, not on the bare presence of "git"/"gh" (an apostrophe in a comment,
        # `Find ws_path's git repo`, made shlex choke and flagged a read-only `git log`).
        m = _remote_fallback_re().search(text)
        if m:
            return [("unknown", m.group(0))]
    return out or [("unknown", text) for text in read.unfilled]


#: what ``_mask_literal_dollars`` writes for a ``$`` the shell does not expand
_LITERAL_DOLLAR = "\ue000"


def _mask_literal_dollars(command: str) -> str:
    """*command* with each ``$`` inside single quotes written as ``_LITERAL_DOLLAR``, the
    quotes read as the shell reads them (a backslash quotes the next character outside single
    quotes; a ``#`` that starts a word starts a comment to the end of the line, where quotes
    do not count), so a ``$`` still in a word after splitting is one the shell expands
    (``"$Q"``, ``$(cat f)``) and a GraphQL variable in a single-quoted query
    (``'query($o:String!){…}'``) is not. Only a ``$`` the shell itself keeps is masked, so
    either splitter may read the result. A heredoc (``<<``) or ``$'…'`` quoting, which this
    does not read, or unbalanced quotes: *command* as it is."""
    if "$" not in command or "'" not in command or "<<" in command or "$'" in command:
        return command
    out: list[str] = []
    quote = ""
    i = 0
    while i < len(command):
        c = command[i]
        if quote == "'":
            quote = "" if c == "'" else quote
            out.append(_LITERAL_DOLLAR if c == "$" else c)
        elif c == "\\":
            out.append(command[i:i + 2])
            i += 2
            continue
        elif quote == '"':
            quote = "" if c == '"' else quote
            out.append(c)
        elif c == "#" and (i == 0 or command[i - 1] in " \t\n;&|()<>"):
            end = command.find("\n", i)
            end = len(command) if end < 0 else end
            out.append(command[i:end])
            i = end
            continue
        else:
            quote = c if c in "'\"" else ""
            out.append(c)
        i += 1
    return command if quote else "".join(out)


def _is_irreversible_external_op(command: str) -> bool:
    """Does *command* change a remote in a way the person approves every time (design
    2026-12-16-approval-model-redesign §3.1 items 1-3)? Rewriting remote history (a forced
    push, ``+refspec``, ``--mirror`` / ``--prune``), deleting on the remote (``git push
    --delete`` / ``:ref`` except tags, a code host CLI's declared delete verbs), and changing
    a repository's visibility, owner or collaborators (the CLI's declared verbs).

    Earned by C041 (an inferred ``gh repo edit … --visibility private`` on the public product
    repo wiped its stars: no undo). Token-aware, not glob: a glob cannot tell ``git push
    origin :branch`` (delete) from ``src:dst``, ``-f`` from a ``feature-f`` branch, or a tag
    delete (re-pushable) from a branch delete. The code host verbs are not written here:
    each code host profile declares its CLI's (core.code_host_profiles ``RemoteCli``; the
    shipped GitHub one is ``gh <noun> delete`` / ``delete-asset``, a ``gh api`` DELETE,
    ``gh repo edit --visibility``, a ``gh api`` write of ``visibility=`` or to a
    ``collaborators`` / ``transfer`` endpoint). Other ``gh api`` PUT / PATCH calls are not
    on the list: they change settings that can be changed back.

    Each segment is judged on its own (``git status && git push -f``, newline-separated
    lines too), with env assignments and wrappers stripped (``GH_TOKEN=x gh repo delete``,
    ``git -C p push -f``). Unparseable input: only a signature literally in the text counts
    (``_remote_fallback_re``). Known gap: an alias defined elsewhere is not seen."""
    return bool(_remote_effects(command))


# ── Project Agent reserved actions (design 2026-10-28-project-agent-flow §8.1) ──

#: command word -> the subcommands that publish (found past global options, see
#: _publishes; ``docker image push`` too)
_PUBLISHERS: dict[str, frozenset[str]] = {
    "npm": frozenset({"publish"}), "pnpm": frozenset({"publish"}), "yarn": frozenset({"publish"}),
    "bun": frozenset({"publish"}), "uv": frozenset({"publish"}), "poetry": frozenset({"publish"}),
    "hatch": frozenset({"publish"}), "twine": frozenset({"upload"}), "cargo": frozenset({"publish"}),
    "gem": frozenset({"push"}), "docker": frozenset({"push"}), "podman": frozenset({"push"}),
}
#: words after which a later "publish" / "push" is an argument, not the subcommand
_RUNNERS = frozenset({"run", "run-script", "exec", "dlx"})
#: gh options that take the next token as their value
_GH_VALUE_OPTS = frozenset({"-H", "--header", "-X", "--method", "-f", "-F", "--field", "--raw-field",
                            "--input", "-q", "--jq", "-t", "--template", "-p", "--preview",
                            "--hostname", "--cache", "-R", "--repo"})
_GH_FIELD_OPTS = ("-f", "-F", "--field", "--raw-field", "--input")
_SEP = r"[^\n;|&]*?"
_RESERVED_FALLBACK_RE = {
    "push": re.compile(r"\bgit\b" + _SEP + r"\b(?:push|send-pack)\b|\balias\."),
    "open_pr": re.compile(r"\bgh\b" + _SEP + r"\bpr\b" + _SEP + r"\b(?:create|merge|ready)\b"
                          r"|\bgh\s+api\b" + _SEP + r"(?:/pulls|pullrequest)", re.IGNORECASE),
    "publish_release": re.compile(
        r"\bgh\b" + _SEP + r"\brelease\b" + _SEP + r"\b(?:create|upload|edit)\b"
        r"|\bgh\s+api\b" + _SEP + r"release"
        r"|\b(?:npm|pnpm|yarn|bun|uv|poetry|hatch|cargo)\b" + _SEP + r"\bpublish\b"
        r"|\btwine\b" + _SEP + r"\bupload\b|\b(?:gem|docker|podman)\b" + _SEP + r"\bpush\b",
        re.IGNORECASE),
}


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
    """The reserved actions one command segment performs."""
    from core.shell_segments import command_tokens, git_subcommand_index
    # environment assignments are read before they are dropped: git takes aliases
    # from GIT_CONFIG_KEY_<n> / GIT_CONFIG_PARAMETERS too
    env_alias = any("=" in t and t.split("=", 1)[0].startswith(("GIT_CONFIG_KEY_", "GIT_CONFIG_PARAMETERS"))
                    and "alias." in t for t in tokens)
    tokens = command_tokens(tokens)
    if not tokens:
        return set()
    word = tokens[0].rsplit("/", 1)[-1]
    out: set[str] = set()
    if word == "git":
        k = git_subcommand_index(tokens)
        sub = tokens[k] if k < len(tokens) else ""
        globals_ = tokens[1:k]
        # an alias defined on the command line, in the environment or in the config
        # can hide a push
        if sub in ("push", "send-pack") or env_alias or any("alias." in t for t in globals_):
            out.add("push")
        if sub == "config" and any(t.startswith("alias.") for t in tokens[k + 1:]):
            out.add("push")
        if sub == "subtree" and "push" in tokens[k + 1:]:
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


def _creates_run(command: str, depth: int = 0) -> bool:
    """The command may run ``pipeline-v1 create`` (core/pipeline_command): a call whose
    subcommand is ``create``, or is not a literal word (``$S``, ``$(…)``) in a command
    that says create; a call through a program word held in a variable in a command that
    says create; the run CLI's module entry (``core.run_protocol.cli_main``) with
    create; the same inside ``sh -c`` / ``bash -c`` / ``eval`` / a heredoc a shell
    reads; or a command the parser cannot split that names the CLI and create. Naming
    the CLI without running it (a grep, an echo, a path argument) is not one. Calling
    the engine directly is out of reach here (run-spec §4.2: the result check sees it)."""
    from core import pipeline_command
    says_create = "create" in command
    if not says_create:
        return False
    if re.search(r"\brun_protocol[./]cli_(?:main|commands)\b", command):
        return True
    segments = _gate_shell_segments(command, [])
    if segments is None:
        return pipeline_command.mentions(command)
    calls, _single = pipeline_command.calls(command)
    for c in calls:
        sub = str(c.get("sub") or "")
        if c.get("tool") == "pipeline_v1" and (sub == "create" or "$" in sub or "`" in sub
                                               or (c.get("ambiguous") and sub == "")):
            return True
    for seg in segments:
        prog = _unwrap_program(seg)
        if prog and prog[0].startswith("$") and not pipeline_command._is_program_word(prog[0]) \
                and pipeline_command.SUBCOMMAND in prog:
            return True                              # "$X" pipeline-v1 …: X may be the backend
    return depth < 3 and any(_creates_run(inner, depth + 1) for inner in _nested_command_lines(command, segments))


def _is_reserved_action(command: str, reserved: "list[str] | set[str]") -> Optional[str]:
    """The first action in *reserved* that *command* performs, or None, however it is
    launched (_read_command); a text that cannot be read is matched as text, so it is asked
    rather than let through. Publish verbs are found past global options.

    Known gaps, as for the other predicates: an alias already in a git config file (``git
    p`` after ``alias.p`` was set earlier), or an interpreter running the command (``python
    -c 'subprocess.run(["git", "push"])'``) are not seen; the credentials a session gets
    are the control behind this one."""
    wanted = [a for a in ("push", "open_pr", "publish_release") if a in set(reserved or ())]
    if not wanted:
        return None
    read = _read_command(command)
    if read.unfilled:                    # more values of its variables than are tried (_filled)
        return wanted[0]
    found: set[str] = {a for a in wanted for text in read.unread
                       if _RESERVED_FALLBACK_RE[a].search(_normalize_newlines_quote_aware(text))}
    for f in read.forms:
        found |= _segment_reserved(list(f))
    return next((a for a in wanted if a in found), None)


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


def _hidden(text: str) -> bool:
    """*text* holds a variable or a substitution the shell expands (``_mask_literal_dollars``
    has already set aside a ``$`` inside single quotes)."""
    return "$" in text or "`" in text


def _cli_method_fields(rest: list[str], cli: Any
                       ) -> "tuple[str | None, list[str], bool, set[str]]":
    """The HTTP method, the fields, whether SwarmAI cannot read which fields are sent (a
    body from a file or stdin, a field whose name is in a variable) and the names of the
    fields whose value it cannot read (in a variable or a substitution, or read from a file
    by a ``file_field_options`` option: ``-F query=@q.graphql``), as a code host CLI's raw
    API call names them (*rest*: the words after the program), read with the CLI's own
    ``method_options`` / ``field_options`` / ``body_options`` (spaced, ``=``-joined, or glued
    to a short option: ``-XDELETE``, ``-fvisibility=x``)."""
    method: "str | None" = None
    fields: list[str] = []
    from_file: list[bool] = []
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
                from_file.append(o in cli.file_field_options)
    hidden: set[str] = set()
    for f, typed in zip(fields, from_file):
        name, eq, value = f.partition("=")
        if _hidden(name):
            body = True                # which field this is cannot be read
        elif eq and (_hidden(value) or (typed and value.startswith("@"))):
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
    ``transfer`` / ``collaborators``), or None. Only the profiles' declarations decide:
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


def _remote_fallback_re() -> "re.Pattern[str]":
    """The raw-text check for a command shlex cannot split: git push's signatures, and
    each declared code host verb's literal words, options, methods, fields and endpoints
    in order on one line (fail closed: a ``writes`` condition is not required). Built from
    the profiles' declarations, as the parsed check is."""
    clis = _remote_clis()
    if _remote_fallback_cache[0] is clis:      # the cache holds the list itself
        return _remote_fallback_cache[1]
    parts = [_GIT_PUSH_FALLBACK]
    for cli in clis:
        for verb in cli.verbs:
            p = r"\b" + re.escape(cli.program) + r"\b"
            for w in verb.words:
                p += _SEP + (r"\S+" if w == "*" else r"\b" + re.escape(w) + r"\b")
            if verb.options:
                p += _SEP + "(?:" + "|".join(re.escape(o) for o in verb.options) + ")"
            if verb.methods:
                p += (_SEP + "(?:" + "|".join(re.escape(o) for o in cli.method_options)
                      + r")[ =]?\s*(?:" + "|".join(re.escape(m) for m in verb.methods) + ")")
            if verb.fields or verb.field_contains:
                p += _SEP + "(?:" + "|".join(re.escape(f) for f in [*verb.fields,
                                                                    *verb.field_contains]) + ")"
            if verb.unread_body:
                p += _SEP + "(?:" + "|".join(re.escape(o) for o in cli.body_options) + ")"
            if verb.unread_fields:
                p += _SEP + "(?:" + "|".join(re.escape(f) for f in verb.unread_fields) + ")"
            if verb.endpoint:
                p += _SEP + "(?:" + "|".join(re.escape(e) for e in verb.endpoint) + ")"
            parts.append(p)
    rx = re.compile("|".join(parts), re.IGNORECASE)
    _remote_fallback_cache[:] = [clis, rx]
    return rx


_remote_fallback_cache: "list" = [None, None]
#: forced / deleting / history-rewriting push, in raw text
_GIT_PUSH_FALLBACK = (r"git\s+push\b[^\n;|&]*?(?:--force|--force-with-lease|--delete|--mirror"
                      r"|--prune|\s-\w*[fd]|\s\+\S|\s:\S)")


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


_POSITIONAL_RE = re.compile(r'"?\$(?:\{(\d+|@|\*)(?::\s*(\d+)(?::\s*\d+)?)?\}|(\d|@|\*))"?')


def _word_number(digits: str) -> int:
    """*digits* as the number of a word: ``00001`` is 1, and one too long for any call is past
    the last word (Python refuses to read thousands of digits, a shell does not)."""
    digits = digits.lstrip("0") or "0"
    return int(digits) if len(digits) <= 6 else 10 ** 6


def _inner_shell_scripts(command: str, segments: "list[list[str]]") -> list[str]:
    """Scripts a segment hands to another shell, to be judged like the outer one:
    ``sh -c STRING [ARG0 ARG1 ...]`` (_script_of) and, for a shell that reads its script from
    stdin (no ``-c``, no script file), every heredoc body of the command. Bodies are dropped
    by ``_gate_shell_segments`` (stdin is data to most programs, but code to ``bash <<EOF``)."""
    scripts: list[str] = []
    reads_stdin = False
    for seg in segments:
        # whatever launches the shell (keywords, exec and its options, precommand modifiers,
        # launchers, find -exec): `for …; do sh -c '…'; done`, `noglob bash <<EOF`
        for f in program_forms(seg):
            if os.path.basename(f[0]) not in _SHELL_INTERPRETERS:
                continue
            script, _stdin = _script_of(f)
            if script is not None:
                scripts.append(script)
            elif not any(not a.startswith("-") for a in f[1:]):
                reads_stdin = True  # `bash`, `bash -s`, `bash -euo pipefail`
    if reads_stdin:
        scripts.extend(_heredoc_bodies(command))
    return scripts


def _heredoc_bodies(command: str) -> list[str]:
    """The bodies of the command's heredocs (``<<WORD`` .. a line ``WORD``)."""
    bodies: list[str] = []
    lines = command.split("\n")
    i = 0
    while i < len(lines):
        openers = list(_HEREDOC_OPENER_RE.finditer(lines[i]))
        i += 1
        for m in openers:
            word = m.group("q1") or m.group("q2") or m.group("bs") or m.group("bare")
            body: list[str] = []
            while i < len(lines):
                line = lines[i].lstrip("\t") if m.group("dash") else lines[i]
                i += 1
                if line == word:
                    break
                body.append(lines[i - 1])
            bodies.append("\n".join(body))
    return bodies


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


def _targets_irreplaceable_store(command: str, _depth: int = 0) -> bool:
    """Does this command DESTROY/TRUNCATE a file in a workspace store? The fast first look
    of ``_store_file_plan`` (dangerous_command_gate's Bash store-file rule: a governance
    file refused, a file the text fixes saved first, any other target refused; design
    2026-12-16-approval-model-redesign §3.2), which then resolves each target.

    The Bash face of the destruction guard: a plain ``rm .context/MEMORY.md`` or ``mv
    Projects/ACME /tmp`` destroys or relocates an irreplaceable cognition/knowledge store
    with no undo; this flags a destructive verb whose target classifies as IRREPLACEABLE.

    Destructive verbs covered (security-review run_a456640f, verb-scope expansion):
    ``rm``/``mv`` (delete/relocate); the in-place OBLITERATORS ``truncate``, ``dd``,
    ``shred``, ``tee``, ``cp`` (``cp /dev/null <store>`` zeroes a file); and
    ``find <store> … -delete``/``-exec`` (tree delete while the verb is ``find``).
    Reuses ``data_safety.classify_store`` as the SINGLE classification authority
    (P8): a REPLACEABLE artifact (L1 cache, FTS index) is NOT gated.

    A variable the command pins (_known_vars: one unconditional top-level literal
    assignment, never rebound) is substituted first, so ``W=/tmp/x; cp a $W/Projects/``
    is judged on ``/tmp/x/Projects/``. An operand that is an absolute path written out
    in full whose real path lies under an OS temp directory (the prefixes the recursive
    rm rule trusts) is scratch, not a governed store (a copy of a DDD into /tmp).

    ACCEPTED RESIDUALS (documented, not hidden — same posture as the sibling
    predicates): a ``$VAR``-prefixed operand whose var holds the store segment and
    is NOT pinned by the command (``W=$(pwd)``, an inherited variable), a symlink
    INTO a store from outside a temp dir, and a store-destroy hidden in a pipeline /
    ``sh -c`` (``tokens[0]`` is ``sh``) EVADE this predicate — they need a real shell
    parser (the exec-time rm shim still sees a whole Brain deleted that way). The
    PRIMARY incident vectors (boot DB corruption,
    HTTP project-delete) are covered structurally by ``isolate_store`` / trash-move,
    not by this text gate. Redirection truncation (``> store``) is also not seen
    (no verb token). Unparseable → False (fallback regex path covers that class).

    Judged per simple command (``_gate_shell_segments``, which also opens
    subshells and ``$(...)``; leading keywords such as ``then`` / ``do`` skipped):
    before, the whole line was one command, so a store-destroy after ``cd x &&`` was
    missed (``tokens[0]`` was ``cd``) and a read followed by other commands was judged
    on their words.
    """
    return bool(_irreplaceable_store_actions(command, _depth))


def _irreplaceable_store_actions(command: str, _depth: int = 0) -> "set[str]":
    """What *command* does to an irreplaceable store: a subset of ``{"delete",
    "overwrite", "move"}`` (empty: nothing). ``_targets_irreplaceable_store`` is
    ``bool`` of this."""
    seps: list[str] = []
    segments = _gate_shell_segments(command, seps)
    if segments is None:
        return set()
    known_at = _known_vars(command)
    out: set[str] = set()
    for i, seg in enumerate(segments):
        out |= _store_segment_actions(_command_words(_subst_seg(seg, known_at[i])))
    if _depth < 2:
        for s in _inner_shell_scripts(command, segments):
            out |= _irreplaceable_store_actions(s, _depth + 1)
    return out


def _store_segment_actions(tokens: list[str]) -> "set[str]":
    """``_irreplaceable_store_actions`` for ONE simple command."""
    return {action for _op, action in _store_segment_targets(tokens)}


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
        # a governed store marker (.context / Projects/ / Knowledge/Library).
        low = op.lower().replace("\\", "/")
        # Path-boundary matches (not loose substrings) so `mydata.db`, `my-projects/`,
        # `metadata.dbx` don't false-gate. Each marker must sit at a path segment
        # boundary (string start or after a '/').
        segs = low.split("/")
        kn_lib_adjacent = any(
            segs[i] == "knowledge" and i + 1 < len(segs) and segs[i + 1] == "library"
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

    Fail-closed (mirrors ``_is_dangerous_rm``'s posture): requires the literal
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


def _discards_work(command: str) -> bool:
    """Fail-closed predicate: does *command* discard uncommitted working-tree changes?

    What git can lose (design 2026-10-24-swarmai-usable-by-anyone §3.8): a ref move
    (rebase, ``commit --amend``, a ``reset`` to another commit, ``branch -f``,
    ``update-ref``) keeps the old commits in the reflog, so it is recoverable and is not
    flagged. These destroy uncommitted changes and are flagged (_segment_discards):
    ``reset --hard`` / ``--merge``; ``checkout -f`` / ``-p`` / ``-- <path>`` / ``.``;
    ``restore`` of the working tree; ``switch -f`` / ``--discard-changes``;
    ``clean -f``; ``worktree remove --force``. ``git stash drop|clear`` is not: a
    stash is not a file another session wrote, so the gate's fact cannot speak for it
    (dangerous_command_gate saves the stash entries first instead: _drops_stash).

    Without a directory this cannot see ``git checkout <path>`` (one operand that
    names a file); _discard_dirs does. ``checkout --detach <x>`` is a branch move. A
    heredoc / here-string body is judged by what reads it (_executed_bodies): a shell
    body like a command line; a Python body (and ``python -c CODE``) only by the git
    calls it makes, so prose naming git words in a string or comment is data
    (_body_discards, design 2026-11-25-approval-prompt-false-positives-r2 §E).
    Unparseable input → the discard signature searched in the text with its terminated
    heredoc bodies removed (fail closed). Non-git → False.
    """
    return _judge_with_bodies(command, _segment_discards, _DISCARD_SIG_RE, 0, _body_discards)


def _segment_is_commit_amend(seg: list[str]) -> bool:
    sub_rest = _segment_git_subcommand(seg)
    return bool(sub_rest and sub_rest[0] == "commit"
                and any(a.startswith("--amend") for a in sub_rest[1]))


def _is_commit_amend(command: str) -> bool:
    """Is any segment of *command* a ``git commit --amend``? Same tokenizing and
    heredoc rule as ``_discards_work``: a Python body (and ``python -c CODE``) counts
    only by the git calls it makes (_body_amends); unparseable input naming ``commit``
    and ``--amend`` → True."""
    return _judge_with_bodies(command, _segment_is_commit_amend, _AMEND_SIG_RE, 0,
                              _body_amends)


# Fail-closed text signature for a discard (unparseable input, interpreter bodies).
# Only the shape of a git CALL matches (design 2026-10-26 §3.2 B1), so prose naming
# "git … checkout" does not: shell text, where the subcommand is the first non-option
# word after `git` on the same line (`-C dir` / `-c k=v` take a value), or a python argv
# list, where it is the next string element after 'git' and its option elements.
_SH_GIT_OPTS = r"(?:[ \t]+(?:-[Cc][ \t]+\S+|-\S+))*"
_PY_Q = r"""['"]"""
_PY_GIT_OPTS = (r"(?:\s*,\s*" + _PY_Q + r"-[Cc]" + _PY_Q + r"\s*,\s*[^,\]\)]+"
                r"|\s*,\s*" + _PY_Q + r"-[^'\"]*" + _PY_Q + r")*")
_DISCARD_SIG_RE = re.compile(
    r"\bgit" + _SH_GIT_OPTS + r"[ \t]+(?:reset(?:[ \t]+-\S+)*?[ \t]+--(?:hard|merge)"
    r"|checkout|restore|switch|clean[ \t]+-|worktree[ \t]+remove)\b"
    r"|" + _PY_Q + r"git" + _PY_Q + _PY_GIT_OPTS + r"\s*,\s*" + _PY_Q
    + r"(?:reset" + _PY_Q + r"(?:\s*,\s*" + _PY_Q + r"-[^'\"]*" + _PY_Q + r")*?\s*,\s*"
    + _PY_Q + r"--(?:hard|merge)|checkout|restore|switch|clean" + _PY_Q + r"\s*,\s*"
    + _PY_Q + r"-|worktree" + _PY_Q + r"\s*,\s*" + _PY_Q + r"remove)\b")
# A script that changes where git runs: cwd=, chdir, or a git -C.
_SCRIPT_RETARGET_RE = re.compile(r"\bcwd\s*=|\bchdir\b|" + _PY_Q + r"-C" + _PY_Q
                                 + r"|\bgit[ \t]+-C\b|\bGIT_(?:DIR|WORK_TREE)\b")
# The discard check runs `git status` per repo (2.5 s cap each, shared_checkout).
_DISCARD_CHECK_TIMEOUT = 6.0
_AMEND_SIG_RE = re.compile(r"\bcommit\b.*--amend\b", re.S)
# a python body: both words in either order (the code may set the flag before it names
# commit); anchored, so a body without them costs one linear scan
_PY_AMEND_SIG_RE = re.compile(r"\A(?=.*\bcommit\b)(?=.*--amend\b)", re.S)
_STDIN_SHELLS = frozenset({"sh", "bash", "zsh", "dash", "ksh"})
# Script operands that are stdin itself.
_STDIN_PATHS = frozenset({"-", "/dev/stdin", "/dev/fd/0", "/proc/self/fd/0"})
# Shell long options that take a value.
_SHELL_VALUE_OPTS = frozenset({"--rcfile", "--init-file"})
_STDIN_INTERPRETER_RE = re.compile(r"^(?:python[\d.]*|perl|ruby|node|php)$")
_BODY_DEPTH = 3


def _reads_script_from_stdin(prog: list[str]) -> "str | None":
    """'shell' / 'python' / 'code' when the program of a segment (wrappers already
    unwrapped) runs a script it reads from stdin, else None. A shell does so with
    ``-s``, with no script operand, or with a stdin path as the script (_STDIN_PATHS);
    option values (``-o pipefail``, bundled ``-euo pipefail``, ``--rcfile f``) are not
    operands; ``-c`` is inline code. ``source`` / ``.`` read stdin only through a stdin
    path. An interpreter with no script / inline code / module, or a stdin path."""
    if not prog:
        return None
    name = os.path.basename(prog[0])
    if name in ("source", "."):
        ops = [a for a in prog[1:] if not a.startswith("-")]
        return "shell" if ops and ops[0] in _STDIN_PATHS else None
    if name in _STDIN_SHELLS:
        i = 1
        while i < len(prog):
            a = prog[i]
            if a == "--":
                i += 1
                break
            if a in _SHELL_VALUE_OPTS:
                i += 2
                continue
            if a.startswith("--"):
                i += 1
                continue
            if len(a) > 1 and a[0] in "-+":
                letters = a[1:]
                if "c" in letters:
                    return None              # inline code
                if "s" in letters:
                    return "shell"           # script from stdin, operands are its args
                i += 2 if letters[-1] in "oO" else 1
                continue
            break
        if i >= len(prog):
            return "shell"
        return "shell" if prog[i] in _STDIN_PATHS else None
    if name.startswith("python") and _STDIN_INTERPRETER_RE.match(name):
        kind, inline = "python", ("-c", "-m")
    elif _STDIN_INTERPRETER_RE.match(name):
        kind, inline = "code", ("-e", "-E", "-p", "-r")
    else:
        return None
    i = 1
    while i < len(prog):
        a = prog[i]
        if a in _STDIN_PATHS:
            return kind
        if a in inline:
            return None          # inline code / a module: no script read from stdin
        if kind == "python" and a in ("-W", "-X"):
            i += 2
            continue
        if a.startswith("-"):
            i += 1
            continue
        return None              # a script operand: stdin is that script's data
    return kind


def _executed_bodies(command: str, segments: "list[list[str]]") -> "list[tuple[str, str]]":
    """(kind, body) for the heredoc / here-string bodies of *command* when some segment
    runs a script read from stdin ('shell' or 'code', _reads_script_from_stdin). Which
    body feeds which segment is not tracked, so every body is taken with every kind
    present: over-collecting only makes the caller stricter. No such segment → []
    (the bodies are data: ``cat > f <<EOF``, ``git commit -F - <<EOF``)."""
    kinds = {k for k in (_reads_script_from_stdin(_unwrap_program(seg)) for seg in segments) if k}
    if not kinds:
        return []
    return [(k, b) for b in _stdin_bodies(command) for k in sorted(kinds)]


def _judge_with_bodies(command: str, seg_pred, sig_re, depth: int,
                       body_pred=None) -> bool:
    """True when *seg_pred* holds for a segment of *command*, or for a segment of a
    heredoc body a shell runs, or a body an interpreter runs holds it: *body_pred*
    (kind, body) when given, which then also judges ``python -c CODE``; else *sig_re*
    matches the body and that code can execute something (_code_can_execute;
    non-python interpreters count as able). Unparseable → *sig_re* on the text with
    terminated heredoc bodies removed."""
    segments = _gate_shell_segments(command)
    if segments is None:
        return bool(sig_re.search(_normalize_newlines_quote_aware(command)))
    if any(seg_pred(seg) for seg in segments):
        return True
    # `sh -c STRING` and `eval STRING` run their argument as a command line
    if depth < _BODY_DEPTH and any(
            _judge_with_bodies(s, seg_pred, sig_re, depth + 1, body_pred)
            for s in _nested_command_lines(command, segments)):
        return True
    for kind, body in _executed_bodies(command, segments):
        if kind == "shell":
            if depth >= _BODY_DEPTH or _judge_with_bodies(body, seg_pred, sig_re, depth + 1,
                                                          body_pred):
                return True
        elif body_pred is not None:
            if body_pred(kind, body):
                return True
        elif sig_re.search(body) and (kind != "python" or _code_can_execute(body)):
            return True
    if body_pred is not None:
        for seg in segments:
            code = _python_c_code(seg)
            if code is not None and body_pred("python", code):
                return True
    return False


def _python_c_code(seg: list[str]) -> "str | None":
    """The CODE of a ``python [opts] -c CODE`` segment (wrappers unwrapped), else None."""
    prog = _unwrap_program(seg)
    if not prog or not _PY_INTERPRETER_RE.search(prog[0]):
        return None
    i = 1
    while i < len(prog):
        a = prog[i]
        if a == "-c":
            return prog[i + 1] if i + 1 < len(prog) else None
        if a in ("-W", "-X"):
            i += 2
            continue
        if not a.startswith("-") or a in ("-", "-m"):
            return None
        i += 1
    return None


#: python callables that start a process (or run a shell line), by their last name:
#: ``subprocess.run``, ``os.system``, ``asyncio.create_subprocess_shell``, ``pty.spawn``…
_PY_PROCESS_CALLS = frozenset({
    "run", "call", "check_call", "check_output", "Popen", "getoutput", "getstatusoutput",
    "system", "popen", "spawn", "startfile", "posix_spawn", "posix_spawnp",
    "create_subprocess_exec", "create_subprocess_shell",
    "execl", "execle", "execlp", "execlpe", "execv", "execve", "execvp", "execvpe",
    "spawnl", "spawnle", "spawnlp", "spawnlpe", "spawnv", "spawnve", "spawnvp", "spawnvpe"})
#: the variadic forms: os.execlp(file, arg0, arg1, …) / os.spawnlp(mode, file, arg0, …)
_PY_VARIADIC_CALLS = frozenset({"execl", "execle", "execlp", "execlpe",
                                "spawnl", "spawnle", "spawnlp", "spawnlpe"})
#: keyword arguments that carry the command of a process call
_PY_COMMAND_KWARGS = frozenset({"args", "cmd", "command", "argv"})
#: modules a cleared Python body may import: they cannot run code or a command by
#: themselves (process calls of os / subprocess are judged by name; any other call of
#: theirs must still be in _PY_DATA_CALLS). Allowlist: pickle, shelve, marshal,
#: webbrowser, importlib, runpy, timeit, cProfile, threading, multiprocessing, asyncio,
#: ctypes, any non-standard module … keep the signature rule
_PY_DATA_MODULES = frozenset({
    "re", "json", "pathlib", "os", "os.path", "sys", "subprocess", "shlex", "textwrap",
    "difflib", "collections", "itertools", "functools", "string", "typing", "math",
    "datetime", "time", "hashlib", "base64", "unicodedata", "dataclasses", "enum",
    "copy", "pprint", "fnmatch", "glob", "tomllib", "csv", "io", "ast", "tempfile",
    "shutil", "statistics", "random", "uuid", "decimal", "fractions", "heapq", "bisect",
    "struct", "zlib", "errno", "stat", "warnings", "contextlib", "traceback",
    "__future__", "urllib.parse", "html", "keyword", "token", "tokenize", "operator"})
#: callables (by their last name) known to only compute or move data: a Python body is
#: cleared only when every call in it is one of these, a process call whose command is a
#: literal, or a function / class the body defines itself (allowlist: anything else
#: keeps the signature rule)
_PY_DATA_CALLS = frozenset({
    "print", "len", "str", "int", "float", "bool", "bytes", "list", "dict", "set",
    "tuple", "frozenset", "sorted", "reversed", "enumerate", "range", "zip", "min", "max",
    "sum", "any", "all", "abs", "round", "isinstance", "issubclass", "hasattr", "repr",
    "format", "ord", "chr", "hex", "oct", "bin", "divmod", "pow", "hash", "id", "type",
    "iter", "next", "map", "filter", "open", "input", "Path", "PurePath", "PosixPath",
    "read_text", "write_text", "read_bytes", "write_bytes", "read", "write", "readline",
    "readlines", "writelines", "close", "flush", "seek", "tell", "exists", "is_file",
    "is_dir", "mkdir", "makedirs", "joinpath", "with_suffix", "with_name", "relative_to",
    "resolve", "absolute", "glob", "rglob", "iterdir", "touch", "as_posix", "expanduser",
    "replace", "split", "rsplit", "splitlines", "join", "strip", "lstrip", "rstrip",
    "startswith", "endswith", "find", "rfind", "index", "rindex", "count", "lower",
    "upper", "title", "capitalize", "casefold", "swapcase", "partition", "rpartition",
    "encode", "decode", "format_map", "zfill", "ljust", "rjust", "center", "expandtabs",
    "removeprefix", "removesuffix", "isdigit", "isalpha", "isalnum", "isspace",
    "isidentifier", "islower", "isupper", "translate", "maketrans", "append", "extend",
    "insert", "pop", "remove", "clear", "copy", "deepcopy", "update", "get",
    "setdefault", "keys", "values", "items", "add", "discard", "sort", "union",
    "intersection", "difference", "issubset", "issuperset", "sub", "subn", "match",
    "fullmatch", "search", "findall", "finditer", "compile", "escape", "group", "groups",
    "groupdict", "span", "start", "end", "loads", "dumps", "load", "dump", "dedent",
    "indent", "fill", "wrap", "shorten", "exit", "basename", "dirname", "abspath",
    "realpath", "normpath", "isfile", "isdir", "isabs", "splitext", "getcwd", "relpath",
    "commonpath", "getsize", "getmtime", "now", "today", "strftime", "strptime",
    "isoformat", "fromisoformat", "timestamp", "time", "sleep", "monotonic",
    "perf_counter", "Counter", "defaultdict", "OrderedDict", "namedtuple", "deque",
    "most_common", "dataclass", "field", "asdict", "chain", "groupby", "islice",
    "product", "permutations", "combinations", "accumulate", "reduce", "partial",
    "lru_cache", "wraps", "unified_diff", "ndiff", "SequenceMatcher", "get_close_matches",
    "fnmatch", "parse", "unparse", "walk", "literal_eval", "dump", "NodeVisitor",
    "visit", "generic_visit", "iter_child_nodes", "get_docstring", "sha256", "sha1",
    "md5", "hexdigest", "digest", "b64encode", "b64decode", "quote", "unquote",
    "urlparse", "reader", "writer", "DictReader", "DictWriter", "writerow", "writerows",
    "StringIO", "BytesIO", "getvalue", "TemporaryDirectory", "NamedTemporaryFile",
    "mkdtemp", "mkstemp", "gettempdir", "rename", "unlink", "rmdir", "copyfile",
    "copy2", "copytree", "move", "listdir", "scandir", "stat", "chmod", "environ",
    "getenv", "setattr", "getpid", "super", "object", "property", "staticmethod",
    "classmethod", "Exception", "ValueError", "KeyError", "TypeError", "RuntimeError",
    "AssertionError", "SystemExit", "FileNotFoundError", "OSError", "warn",
    "splitext", "lineno"})
_PY_UNKNOWN_WORD = "$_X"


def _py_last_name(node) -> str:
    import ast
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return ""


def _py_text(node) -> "str | None":
    """A string literal's text, or an f-string's with each ``{…}`` as ``$_X`` (a word the
    shell judges as unknown); None for anything else."""
    import ast
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.JoinedStr):
        return "".join(v.value if isinstance(v, ast.Constant) and isinstance(v.value, str)
                       else _PY_UNKNOWN_WORD for v in node.values)
    return None


def _py_argv_line(node) -> "str | None":
    """The shell line of a list / tuple literal whose first element is a string
    (``['git', '-C', d, 'reset', '--hard']`` → ``git -C $_X reset --hard``), else None."""
    import ast
    if not isinstance(node, (ast.List, ast.Tuple)) or not node.elts:
        return None
    first = node.elts[0]
    if not (isinstance(first, ast.Constant) and isinstance(first.value, str)):
        return None
    words = []
    for e in node.elts:
        t = _py_text(e)
        words.append(_PY_UNKNOWN_WORD if t is None or _PY_UNKNOWN_WORD in t
                     else shlex.quote(t))
    return " ".join(words)


@functools.lru_cache(maxsize=32)
def _python_runs(code: str, judge) -> "bool | None":
    """Does Python *code* run a command *judge* (a shell-line predicate:
    _discards_work, _is_commit_amend) holds for? Only a call git would run counts: an
    argv list / tuple literal (anywhere) whose shell line *judge* holds for, or a string
    / f-string handed to a process call (_PY_PROCESS_CALLS by its last name, or a name
    imported as one) whose text *judge* holds for. Prose in other string literals and in
    comments is data. False only when every call is visible and
    known: a process call with a literal command, a callee of _PY_DATA_CALLS, or a
    function / class the code defines (allowlist). None (cannot tell, the caller keeps
    its signature rule) otherwise: a process call runs a shell, an interpreter or a path
    (it may read the command from stdin or a file the body wrote) or is handed ``input=``;
    the code does not parse, imports a module not in
    _PY_DATA_MODULES, uses dynamic execution (_DYNAMIC_RE), uses a process function as a
    value (passed, stored, partially applied), calls any other callee (a computed one
    such as ``vars(os)['system'](…)`` or ``attrgetter('system')(os)(…)``, a variable, an
    unlisted function), or hands a process call a command that is not a literal."""
    import ast
    if _DYNAMIC_RE.search(code):
        return None
    try:
        tree = ast.parse(code)
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None
    calls = set(_PY_PROCESS_CALLS)
    nodes = list(ast.walk(tree))
    defined = {n.name for n in nodes
               if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))}
    for node in nodes:
        # a module outside _PY_DATA_MODULES may run anything (on import, or through a
        # data-looking call such as pickle.loads or webbrowser.get(...).open)
        if isinstance(node, ast.Import) and any(
                a.name not in _PY_DATA_MODULES for a in node.names):
            return None
        if isinstance(node, ast.ImportFrom):
            if node.level or (node.module or "") not in _PY_DATA_MODULES:
                return None
            for alias in node.names:
                if alias.name in _PY_PROCESS_CALLS:
                    calls.add(alias.asname or alias.name)
    # a process function used as a value (`partial(subprocess.run, …)`,
    # `map(os.system, …)`, `Thread(target=os.system)`, `r = subprocess.run`): what it
    # runs is not seen → cannot tell
    called = {id(n.func) for n in nodes if isinstance(n, ast.Call)}
    if any(isinstance(n, (ast.Name, ast.Attribute)) and _py_last_name(n) in calls
           and id(n) not in called for n in nodes):
        return None
    unknown = False
    for node in nodes:
        line = _py_argv_line(node)
        if line is not None and "git" in line and judge(line):
            return True
        if not isinstance(node, ast.Call):
            continue
        fn = _py_last_name(node.func)
        if fn not in calls:
            if fn not in _PY_DATA_CALLS and fn not in defined:
                unknown = True     # a callee not known to only move data
            continue
        if fn in _PY_VARIADIC_CALLS:
            # execlp(file, arg0, …) / spawnlp(mode, file, arg0, …): the argv starts at arg0
            words = [_py_text(a) for a in node.args[1 if fn.startswith("exec") else 2:]]
            if not words or any(w is None for w in words):
                unknown = True
            elif judge(" ".join(shlex.quote(w) for w in words)):
                return True
            continue
        exprs = node.args[:1] + [k.value for k in node.keywords
                                 if k.arg in _PY_COMMAND_KWARGS or k.arg is None]
        if any(k.arg in ("input", "stdin") for k in node.keywords):
            unknown = True         # the command reads what the code hands it on stdin
        for e in exprs:
            text = _py_text(e)
            line = text if text is not None else _py_argv_line(e)
            if line is None:
                unknown = True     # a variable, a call, a list not starting with a literal
                continue
            if "git" in line and judge(line):
                return True
            if _py_runs_a_script(line):
                unknown = True     # a shell or interpreter reading stdin / a file, or a path
    return None if unknown else False


_PY_SCRIPT_RUNNERS_RE = re.compile(r"^(?:python[\d.]*|perl|ruby|node|php|deno|bun|env)$")


def _py_runs_a_script(line: str) -> bool:
    """Does the literal command *line* of a process call run code it is not shown: a
    shell or interpreter (it reads stdin or a script file the body may have written;
    ``-c`` code was judged as part of the line), or a program named by a path?"""
    try:
        words = _command_words(shlex.split(line))
    except ValueError:
        return True
    if not words:
        return False
    prog = words[0]
    return "/" in prog or os.path.basename(prog) in _SHELL_INTERPRETERS \
        or bool(_PY_SCRIPT_RUNNERS_RE.match(os.path.basename(prog)))


def _body_runs(kind: str, body: str, sig_re, judge) -> bool:
    """Does a script body an interpreter runs (kind 'python' / 'code') run a command
    *judge* holds for? Python: only when the code can execute something, the call-shape
    signature *sig_re* is in it, and the parsed code makes such a git call
    (_python_runs); when the code cannot be told, the signature alone. So a body
    without the signature never holds it (and is not parsed); for a body with it, only
    a parse that shows no such git call clears it (measured: a 38 KB edit script that
    matches costs about 22 ms more to judge, once per body and judge: _python_runs is
    cached). Other interpreters: the signature."""
    if not sig_re.search(body):
        return False
    if kind != "python":
        return True
    if not _code_can_execute(body):
        return False
    verdict = _python_runs(body, judge)
    return True if verdict is None else verdict


def _body_discards(kind: str, body: str) -> bool:
    """Does a script body an interpreter runs discard work? (_body_runs)"""
    return _body_runs(kind, body, _DISCARD_SIG_RE, _discards_work)


# git's global options and ``commit``'s options that take the next word as their value:
# a computed word there is a path, a config pair, a message, never the --amend flag
_GIT_GLOBAL_VALUE_OPTS = frozenset({"-C", "-c", "--git-dir", "--work-tree", "--namespace",
                                    "--exec-path", "--config-env"})
_COMMIT_VALUE_OPTS = frozenset({"-m", "--message", "-F", "--file", "-C", "--reuse-message",
                                "-c", "--reedit-message", "--author", "--date", "--fixup",
                                "--squash", "-t", "--template", "--cleanup", "--trailer",
                                "--pathspec-from-file"})


def _py_line_amends(line: str) -> bool:
    """_is_commit_amend for a command line python code makes: a word the code computes
    (``$_X``: a variable, a call, a ``*`` splat) may be ``--amend`` where git reads an
    option or the subcommand: before the subcommand (unless it is a global option's
    value), or among ``commit``'s options before ``--`` (unless it is an option's value).
    Only reached for a body whose text names ``commit`` and ``--amend`` (_body_runs)."""
    if _is_commit_amend(line):
        return True
    for seg in _gate_shell_segments(line) or []:
        prog = _unwrap_program(seg)
        if not prog or os.path.basename(prog[0]) != "git":
            continue
        i = 1
        while i < len(prog):
            word = prog[i]
            if _PY_UNKNOWN_WORD in word:
                return True                 # a computed global option or subcommand
            if word in _GIT_GLOBAL_VALUE_OPTS:
                i += 2
            elif word.startswith("-"):
                i += 1
            else:
                break
        if i >= len(prog) or prog[i] != "commit":
            continue
        i += 1
        while i < len(prog) and prog[i] != "--":
            word = prog[i]
            if word in _COMMIT_VALUE_OPTS:
                i += 2
                continue
            if _PY_UNKNOWN_WORD in word and not (word.startswith("--") and "=" in word):
                return True
            i += 1
    return False


def _body_amends(kind: str, body: str) -> bool:
    """Does a script body an interpreter runs make a ``git commit --amend``? A python
    edit script whose text only names ``--amend`` makes none. (_body_runs)"""
    sig = _PY_AMEND_SIG_RE if kind == "python" else _AMEND_SIG_RE
    return _body_runs(kind, body, sig, _py_line_amends)


def _nested_command_lines(command: str, segments: "list[list[str]]") -> list[str]:
    """The command lines a segment hands to a shell to run: ``sh -c STRING``
    (_inner_shell_scripts, which also returns the heredoc a stdin shell reads), and ``eval
    ARGS`` and the launchers that take a line (``watch``, ``su -c``: shell_lines)."""
    return _inner_shell_scripts(command, segments) + [
        line for seg in segments for f in program_forms(seg) for line in shell_lines(f) if line]


_GIT_RETARGET_RE = re.compile(r"\bGIT_(?:DIR|WORK_TREE|COMMON_DIR|INDEX_FILE)\b"
                             # a wrapper that changes directory: env -C, sudo -D/--chdir
                             r"|\b(?:env|sudo|doas)\b[^;&|\n]*?\s(?:-[A-Za-z]*[CD]\b|--chdir)")


def _discard_dirs(command: str, cwd: str) -> "list[str] | None":
    """The directory each working-tree discard of *command* (_segment_discard_target)
    runs in, following ``cd X &&`` chains and ``git -C``; ``worktree remove`` gives the
    worktree it removes. A variable the command pins to a literal path (_known_vars:
    ``W=/abs; git -C $W …``, ``cd $W && …``) is substituted first, so its directory is
    known. "" = that discard's directory is unknown; [] = no discard.
    None (cannot tell) when the command does not parse; when a heredoc body a shell runs
    may hold a discard, or a script body (a Python heredoc or ``python -c``, judged by
    _body_discards: prose naming git is not a discard) that holds one names where git
    runs (cwd=, chdir, -C; a script that does not is judged in the directory of the
    interpreter reading it); when it names GIT_DIR / GIT_WORK_TREE /
    GIT_COMMON_DIR / GIT_INDEX_FILE (git retargeted through the environment) or a
    wrapper changes directory (``env -C DIR``, ``sudo --chdir``,
    ``scripts.mutation_check --cwd DIR``: _wrapper_chdir); or when
    it has a backtick or an ``eval`` / ``source`` / ``.`` (a directory change not
    followed)."""
    seps: list[str] = []
    segments = _gate_shell_segments(command, seps)
    if segments is None:
        return None
    if "`" in command or _GIT_RETARGET_RE.search(_normalize_newlines_quote_aware(command)):
        return None
    if any((_unwrap_program(seg) or [""])[0] in ("eval", "source", ".") for seg in segments):
        return None
    if any(_wrapper_chdir(seg) is not None for seg in segments):
        return None             # env -C / sudo -D / mutation_check --cwd: another directory
    script_discard = False
    for kind, body in _executed_bodies(command, segments):
        if kind == "shell":
            if _DISCARD_SIG_RE.search(body):
                return None             # a shell body may cd: not followed
        elif _body_discards(kind, body):
            if _SCRIPT_RETARGET_RE.search(body):
                return None             # a script that names where git runs
            script_discard = True   # runs where the interpreter reading it runs (§3.2 B2)
    # a discard inside `sh -c '…'`: where it runs is not followed into the string
    if any(_discards_work(s) for s in _nested_command_lines(command, segments)):
        return None
    known_at = _known_vars(command)
    out: list[str] = []
    cur = cwd or ""
    stack: list[str] = []
    pending: "str | None" = None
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
                # only `cd X && …` is known to run in X: after `;` a failed cd leaves
                # the old directory
                cur = pending if op == "&&" else ""
            pending = None
        seg = _subst_seg(seg, known_at[i])
        target = _segment_discard_target(seg, cur)
        if target is not None:
            out.append(target)
        if script_discard and _reads_script_from_stdin(_unwrap_program(seg)) in (
                "python", "code"):
            out.append(cur)
        code = _python_c_code(seg)
        if code is not None and _body_discards("python", code):
            if _SCRIPT_RETARGET_RE.search(code):
                return None
            out.append(cur)
        pending = _cd_segment_target(seg, cur)
    return out


def _segment_discard_target(seg: list[str], cur: str) -> "str | None":
    """None when *seg* discards nothing; else the directory whose uncommitted changes it
    discards ("" = unknown): where git runs, or the worktree ``worktree remove`` removes."""
    sub_rest = _segment_git_subcommand(seg)
    if sub_rest is None:
        return None
    sub, rest = sub_rest
    d = _git_dir_of(seg, cur)
    if sub == "worktree":
        if not _segment_discards(seg):
            return None
        ops = [a for a in rest[1:] if not a.startswith("-")]
        return _resolve_dir(d, ops[0]) if ops else ""
    return d if _segment_discards(seg, d or None) else None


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


_PY_INTERPRETER_RE = re.compile(r"(?:^|/)python[\d.]*$")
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


def _foreign_uncommitted(dirs: "list[str] | None", mine: "dict | None",
                         deadline: "float | None" = None, ignored: bool = False) -> str:
    """What a discard in *dirs* (_discard_dirs; None or "" = unknown directory) would
    destroy of other sessions' work: "" when nothing, else a short description for the
    refusal (dangerous_command_gate's text fallback, for a discard the exec-time git shim
    does not see; the shim asks the daemon for the same facts). The facts are shared_checkout's: files another session wrote
    (its file tracker) that git still reports as uncommitted, read fresh. An unknown
    directory is judged against every repo another session wrote in. A repo that is
    no longer a git work tree (a sibling's session worktree removed since it wrote
    there) holds nothing to lose and reads clean (sibling_uncommitted). Raises
    shared_checkout.GitUnknown when git cannot tell on a live work tree, or when *deadline* (a
    time.monotonic() value) passes before every repo was read: the gate has given up
    by then, so no more git is started. *ignored* (a ``git clean -x`` / ``-X``, which
    also deletes ignored files): a sibling's ignored files count too, such as a large
    new file core/workspace_git kept out of the history. Runs git: call off the event
    loop."""
    import time
    from core import shared_checkout
    from core.repo_guidance import _repo_root
    roots: set[str] = set()
    if dirs is None or "" in dirs:
        roots |= shared_checkout.sibling_repos(mine)
    for d in dirs or ():
        if d:
            r = _repo_root(d)
            if r:
                roots.add(r)
    parts = []
    for root in sorted(roots):
        if deadline is not None and time.monotonic() >= deadline:
            raise shared_checkout.GitUnknown(root)
        for _sid, rels in shared_checkout.sibling_uncommitted(root, mine, strict=True,
                                                              ignored=ignored):
            shown = ", ".join(rels[:5]) + (f" (+{len(rels) - 5} more)" if len(rels) > 5 else "")
            parts.append(f"{root}: {shown}")
    if not parts:
        return ""
    return ("Discards uncommitted changes another session made — " + "; ".join(parts))


# ── git discards the exec-time shim does not see: the text fallback ──────────────
# A discard that runs through the git shim (core/exec_shims) is judged there, on the
# repository git itself names. For one that bypasses it (or a session without it), a
# discard run in the session's own directory is saved first here: the whole
# repository's uncommitted state (index, tracked changes, untracked files) as one
# stash-shaped commit at refs/swarm-preserved/<id> (core.preserve), whatever paths the
# command names, so no target is inferred from its text. The same for `git stash drop` /
# `clear`: every stash entry's commit is kept first. Anything that can make the
# repository another one than the session's directory, or rebind a word a later one
# reads, takes the foreign-work check instead: refused when another session's
# uncommitted files are at stake or that cannot be checked, never asked. So does a
# failed save, and the agent is told the discard was not saved first.

#: a word that moves where git runs (cd, pushd, -C, --git-dir, --work-tree, GIT_*,
#: core.worktree, env --chdir) or assigns a variable (NAME=, export, read, printf -v,
#: for, ${x:=}, `. file`, …). Over-matching (a word in a quoted message) only keeps
#: the old path; it never skips a save the gate could make.
_PRESERVE_RETARGET_RE = re.compile(
    r"(?<![\w.-])(?:cd|pushd|popd|chdir|export|declare|typeset|local|readonly|read|let"
    r"|mapfile|readarray|getopts|for|select|eval|source|alias|function|printf|set|unset"
    r"|exec|trap)(?![\w-])"
    r"|(?:^|[\s'\",\[(])-[Cc]"
    r"|--(?:git-dir|work-tree|git-common-dir|chdir)\b|\bGIT_[A-Z_]+|core\.worktree"
    r"|(?:^|[\s;&|(){}`!])[A-Za-z_][A-Za-z0-9_]*(?:\[[^\]]*\])?\+?="
    r"|\$\{[^}]*=|(?:^|[;&|(\n])\s*\.\s")
#: what the save does not keep: `git clean -x` / `-X` also deletes ignored files;
#: `git worktree remove` deletes another directory than the session's;
#: `--recurse-submodules` also resets the work inside submodules (a doubled force on
#: clean, which deletes untracked nested repositories, is _clean_forces_twice)
_PRESERVE_UNCOVERED_RE = re.compile(r"(?:^|[\s'\",\[])-[A-Za-z]*[xX]|(?<![-\w])worktree\b"
                                    r"|recurse-submodules")
_CLEAN_X_RE = re.compile(r"(?:^|[\s,])-[A-Za-z]*[xX]")
#: a word the shell passes on as written: no quoting, escape, brace, glob or expansion
_PLAIN_WORD = re.compile(r"[A-Za-z0-9_./=:@%+,&;|<>()#~-]*")


def _cleans_ignored(text: str) -> bool:
    """Can *text* run ``git clean -x`` / ``-X`` (which also deletes ignored files)?
    Fail closed: the shell can build a flag word the text never shows (quotes and
    backslashes it removes, ``-fd"x"``; brace, glob, variable and command expansion,
    ``-f{d,x}``), so a text with any word that is not plain characters
    (``_PLAIN_WORD``) counts as yes, and a plain one is judged by its ``-x``. Over-matching
    only keeps the old path, whose foreign-work check then counts ignored files too."""
    if "clean" not in text:
        return False
    if any(not _PLAIN_WORD.fullmatch(w) for w in text.split()):
        return True
    return bool(_CLEAN_X_RE.search(text))


def _clean_forces_twice(text: str) -> bool:
    """``git clean -ff`` (two f's in the options of *text*, or ``--force`` twice) also
    deletes untracked nested repositories, which the save leaves out. Counted over the
    whole text: over-counting only keeps the old path."""
    flags = re.findall(r"(?:^|[\s'\",\[])-([A-Za-z]+)", text)
    return sum(f.count("f") for f in flags) + text.count("--force") >= 2
#: one save covers both calls below (git work bounded by core.preserve's own deadline)
_PRESERVE_TIMEOUT = 20.0
_STASH_DROP_SIG_RE = re.compile(
    r"\bgit\b[^\n;|&]*\bstash[ \t]+(?:drop|clear)\b"
    r"|" + _PY_Q + r"stash" + _PY_Q + r"\s*,\s*" + _PY_Q + r"(?:drop|clear)" + _PY_Q)


def _segment_drops_stash(tokens: list[str]) -> bool:
    sub_rest = _segment_git_subcommand(tokens)
    return bool(sub_rest and sub_rest[0] == "stash" and sub_rest[1]
                and sub_rest[1][0] in ("drop", "clear"))


def _drops_stash(command: str) -> bool:
    """Does *command* run ``git stash drop`` or ``git stash clear`` (in a segment, a
    shell body, or a script's call shape)? Unparseable → its signature in the text."""
    return _judge_with_bodies(command, _segment_drops_stash, _STASH_DROP_SIG_RE, 0)


def _preserve_repo(text: str, cwd: str, dirs: "list[str] | None") -> "str | None":
    """The session directory *cwd* when saving its repository first covers everything
    *text* discards (every discard of *dirs*, _discard_dirs, runs right there, and no
    word of the text can make it run elsewhere: _PRESERVE_RETARGET_RE); else None, and
    the discard keeps the old path. None too outside a git work tree (git refuses the
    discard there, so there is nothing to save or ask)."""
    if not cwd or not os.path.isabs(cwd) or not os.path.isdir(cwd) or dirs is None:
        return None
    if _PRESERVE_RETARGET_RE.search(text):
        return None
    if ("clean" in text or "worktree" in text or "recurse" in text) \
            and _PRESERVE_UNCOVERED_RE.search(text):
        return None
    if _cleans_ignored(text):           # a -x the shell may build: the save does not keep it
        return None
    if "clean" in text and _clean_forces_twice(text):
        return None
    real = os.path.realpath(cwd)
    if any(not d or os.path.realpath(d) != real for d in dirs):
        return None
    from core.repo_guidance import _repo_root
    return cwd if _repo_root(cwd) else None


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
#: blanket rm globs; recursive rm is judged by ``_is_dangerous_rm``, which allows /tmp)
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
    first copied byte for byte (``shutil.copy2``) to ``<name>.bak-<UTC timestamp>``;
    when that copy cannot be written the file is left as it is."""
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


def _list_parts(line: str) -> list[str]:
    """*line* split at ``&&`` / ``||`` / ``;`` outside quotes (a pipe is kept: a rule
    such as ``curl *|bash*`` reads across it). For display only."""
    parts: list[str] = []
    cur: list[str] = []
    quote = ""
    i = 0
    while i < len(line):
        c = line[i]
        if c == "\\" and quote != "'" and i + 1 < len(line):
            cur.append(line[i:i + 2])
            i += 2
            continue
        if quote:
            quote = "" if c == quote else quote
        elif c in "'\"":
            quote = c
        elif line.startswith(("&&", "||"), i) or c == ";":
            parts.append("".join(cur))
            cur = []
            i += 1 if c == ";" else 2
            continue
        cur.append(c)
        i += 1
    parts.append("".join(cur))
    return [p.strip() for p in parts if p.strip()]


#: shortcut: past this size the card keeps the first line (each line is judged again
#: on the event loop); raise it if long multi-line scripts are asked often
_MATCHED_PART_MAX = 20_000


def _matched_part(command: str, *matches: Callable[[str], Any], limit: int = 160) -> str:
    """The part of *command* a rule matched, shown on the approval card and logged as
    ``match``: the first line (``\\``-continuations joined) that the first predicate of
    *matches* finding one matches on its own; a line longer than *limit* is narrowed to
    its first ``&&`` / ``||`` / ``;`` part that matches. Else the first non-empty line
    (``_excerpt``). Display only: whether the command is asked was already decided on
    the whole command, and a predicate error here only falls back."""
    if len(command) > _MATCHED_PART_MAX:
        return _excerpt(command, limit)
    lines = [ln.strip() for ln in command.replace("\\\n", " ").split("\n")]
    for match in matches:
        def _hit(s: str) -> bool:
            try:
                return bool(match(s))
            except Exception:  # noqa: BLE001 — display only, never breaks the gate
                logger.debug("matched-line predicate failed; falling back", exc_info=True)
                return False
        line = next((ln for ln in lines if ln and _hit(ln)), None)
        if line is None:
            continue
        if len(line) > limit:
            line = next((p for p in _list_parts(line) if _hit(p)), line)
        return line if len(line) <= limit else line[:limit - 1] + "…"
    return _excerpt(command, limit)


def _discard_part(command: str) -> str:
    """The part of *command* that discards working-tree changes, for the card: a line
    ``_discards_work`` flags, else one with a discard's call shape (a script body)."""
    return _matched_part(command, _discards_work, _DISCARD_SIG_RE.search)


_PATTERN_WHY = {
    "sudo *": "runs as administrator",
    "kill -9 *": "force-kills a process",
    "curl *|bash*": "pipes a download into a shell",
    "curl *|sh*": "pipes a download into a shell",
    "wget *|bash*": "pipes a download into a shell",
    "wget *|sh*": "pipes a download into a shell",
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
    (``_RUNS_A_SHELL_RE``, or whose body the reader finds handed to a shell: ``"$B" x.sh``,
    ``env ./x.sh``)."""
    if "<<" not in command:
        return command
    lines = command.split("\n")
    out: list[str] = []
    blanked: list[str] = []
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
        text: list[str] = []
        while i < len(lines):
            body = lines[i]
            i += 1
            if (body.lstrip("\t") if dash else body) == m.group(2):
                out.append(body)
                break
            out.append("" if data else body)
            text.append(body)
        if data and any(text):
            blanked.append("\n".join(text).strip())
    if not blanked:
        return command
    shown = "\n".join(out)
    if _RUNS_A_SHELL_RE.search(shown):
        return command
    run = _read_command(command).lines
    return command if any(b and b in line for b in blanked for line in run) else shown


def _matches_pattern(command: str, pattern: str) -> bool:
    """*command* matches the glob *pattern* as written or with its backslash-newline
    continuations joined (``kill \\`` + newline + ``-9 1`` is ``kill -9 1``)."""
    if fnmatch.fnmatch(command, pattern):
        return True
    from core.shell_segments import join_continuations
    joined = join_continuations(command)
    return joined != command and fnmatch.fnmatch(joined, pattern)


#: the built-in patterns about a download a shell runs: read from the command's structure
#: (_run_downloads), whatever the spacing and whatever stands between the two
_DOWNLOAD_PATTERNS = {"curl *|bash*": ("curl", True), "curl *|sh*": ("curl", False),
                      "wget *|bash*": ("wget", True), "wget *|sh*": ("wget", False)}


def _as_patterns_read(form: "Sequence[str]") -> "tuple[str, ...]":
    """The command line of *form*, as written and, for a program written with its path
    (``/usr/bin/sudo ls``), by its name: the patterns name programs."""
    line = " ".join(form).replace(_LITERAL_DOLLAR, "$")
    if "/" not in form[0] or _ASSIGN_WORD_RE.match(form[0]):
        return (line,)
    return line, " ".join([os.path.basename(form[0]), *form[1:]]).replace(_LITERAL_DOLLAR, "$")


def _runs_pattern(command: str, pattern: str) -> bool:
    """*command* is what the danger pattern *pattern* describes, wherever in it that stands
    and whatever launches it (_read_command): a command it runs, a file it writes (``>
    /etc/*``), a download it hands to a shell. As written it counts too (a person's own
    pattern may span commands), except for the built-in patterns about a program, which the
    reader decides: ``chown -R me . && ls /`` is no ``chown -R * /``."""
    read = _read_command(command)
    if pattern in _DOWNLOAD_PATTERNS:
        program, bash = _DOWNLOAD_PATTERNS[pattern]
        return any(p == program and (shell == "bash") == bash for p, shell in read.downloads)
    if pattern not in _PROGRAM_PATTERNS and (
            _matches_pattern(command, pattern) or any(_matches_pattern(t, pattern) for t in read.lines)):
        return True
    return any(fnmatch.fnmatch(t, pattern) for t in
               (*(line for f in read.forms for line in _as_patterns_read(f)), *read.writes))


#: the built-in patterns that begin with a program's name
_PROGRAM_PATTERNS = frozenset(p for p in DEFAULT_DANGEROUS_PATTERNS if p[0].isalpha()) - _DOWNLOAD_PATTERNS.keys()


# ── The approval list (design docs/design/2026-12-16-approval-model-redesign.md §3.1) ──
# The person is asked about exactly this fixed list, each item recognised by verb and tool,
# never by run-time state: 1-3 a remote's history, contents, owner or visibility
# (_remote_effects), 4 publishing (_PUBLISHERS / gh release), 6 deleting or moving a whole
# Brain or store root (_store_root_hits), 7 the system-level patterns
# (DEFAULT_DANGEROUS_PATTERNS + the person's own), 8 a Pipeline v1 authorization; 5 is
# external_approval_gate's. Everything else a Bash command does on this machine is decided
# here without asking (§3.2, _local_verdict): allowed, saved first and allowed, or refused
# with what to do instead.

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
    "unknown": ("Changes the remote in a way that may not be undoable (the command could "
                "not be read in full).",
                "Check the command before approving."),
}

#: the built-in patterns in plain words: what the command does, can it be undone
_PATTERN_CARD = {
    "sudo *": ("Runs a command as administrator.", "SwarmAI cannot undo what it does."),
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
    for i, (seg, sep) in enumerate(zip(_whole_commands(segments, seps), seps)):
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
        pending = _rm_cd_target(sub)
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


#: the target of an rm / mv of a whole Brain or store root, as a word of a text
_STORE_ROOT_WORD_RE = re.compile(r"(?:.*/)?(?:Projects(?:/[^/]+)?|Knowledge(?:/Library)?|\.context)/?")


def _store_roots_in_text(text: str) -> "list[tuple[str, str]]":
    """``(rm | mv, target)`` for each whole Brain or store root a text no shell grammar could
    be read from names after ``rm`` / ``mv`` (_readings, and with quotes as blanks: ``su -c'rm
    "Projects/X"'``). A parenthesis ends no command: ``rm -rf "$(pwd)/Projects/X"``."""
    out: list[tuple[str, str]] = []
    for reading in [re.sub(r"['\"\\]", " ", text), *_readings(text)[1:]]:
        for piece in re.split(r"[\n;&|]+", reading):
            words = re.sub(r"[()`]", " ", piece).split()
            k = next((k for k, w in enumerate(words) if os.path.basename(w) in ("rm", "mv")), len(words))
            out += [(os.path.basename(words[k]), w) for w in words[k + 1:] if _STORE_ROOT_WORD_RE.fullmatch(w)]
    return list(dict.fromkeys(out))


def _store_root_hits(command: str, cwd: str = "", _depth: int = 0) -> "list[tuple[str, str, str]]":
    """``(action, what it is, path)`` for each whole Brain or store root that an ``rm``
    deletes or an ``mv`` moves away, as written in *command* (a literal target, or a variable
    the command pins: §3.1 item 6). A relative target counts by its shape (``Projects/X``,
    ``.context``), and its path is the one the directory the command states, else the
    hook's *cwd*, gives it; an absolute one counts when it is the workspace's."""
    rows = _segments_with_dirs(command, cwd)
    read = _read_command(command) if not _depth else None
    # of what cannot be read only the signature literally in the text counts
    out: "list[tuple[str, str, str]]" = [
        ("delete" if verb == "rm" else "move",
         _store_root_name(target.rstrip("/")) or "a whole Brain or store root", target)
        for text in (read.unread if read else () if rows else (command,))
        for verb, target in _store_roots_in_text(text)]
    if rows is None:
        return out
    for seg, cur in rows:
        for verb, op in [(os.path.basename(f[0]), op) for f in program_forms(seg)
                         if os.path.basename(f[0]) in ("rm", "mv")
                         for op in _rm_mv_targets(os.path.basename(f[0]), f[1:])]:
            path = _resolved_operand(op, cur)
            if path is None and any(c in op for c in "$`*?[{~"):
                continue                 # not literal: the rm shim sees the real target
            # a relative target is judged as written (the hook's directory need not be the
            # shell's), an absolute one against the workspace
            rel = not os.path.isabs(os.path.expanduser(op))
            name = _store_root_name(op) if rel else None
            name = name or (_store_root_name(path) if path else None)
            if name:
                out.append(("delete" if verb == "rm" else "move", name, path or op))
    for line in read.lines if read else ():
        out += _store_root_hits(line, cwd, _depth + 1)
    # `A='Projects/X /tmp'; mv $A`, in each directory the command goes to
    filled = [f for f in read.filled if os.path.basename(f[0]) in ("rm", "mv")] if read and not out else []
    dirs = dict.fromkeys(cur for text in ((command, *read.lines) if filled else ())
                         for _seg, cur in _segments_with_dirs(text, cwd) or ())
    return out + list(dict.fromkeys(hit for f in filled for cur in dirs for hit in _store_root_hits(shlex.join(f), cur, 1)))


def _publish_parts(command: str) -> "str | None":
    """The part of *command* that publishes outside this machine (§3.1 item 4:
    ``gh release create/upload/edit``, ``npm/pnpm/yarn/bun/uv/poetry/hatch/cargo publish``,
    ``twine upload``, ``gem/docker/podman push``, a ``gh api`` write of a release), or None."""
    if not _is_reserved_action(command, ["publish_release"]):
        return None
    return _matched_part(command, lambda s: _is_reserved_action(s, ["publish_release"]))


def _danger_match(command: str, patterns: "list[str]", cwd: str = "") -> "dict | None":
    """Which item of the approval list (§3.1) *command* is: ``{"rule", "match", "why",
    "card"}`` (rule id, the part of the command, one sentence for the agent and the log, the
    plain-language card for the person), or None. None means nobody is asked: what the
    command does locally is then decided by _local_verdict."""
    for p in patterns:
        if _runs_pattern(command, p):
            part = _matched_part(command, lambda s, p=p: _runs_pattern(s, p))
            what, undo = _PATTERN_CARD.get(p, (
                f"Matches your own dangerous-command pattern {p!r}.",
                "SwarmAI cannot tell whether it can be undone."))
            return {"rule": f"pattern:{p}", "match": part,
                    "why": _PATTERN_WHY.get(p, f"matches the dangerous pattern {p!r}"),
                    "card": _card(what, part, undo)}
    effects = _remote_effects(command)
    if effects:
        effect, words = effects[0]
        what, undo = _EFFECT_CARD.get(effect, _EFFECT_CARD["unknown"])
        part = _matched_part(command, _is_irreversible_external_op)
        return {"rule": "irreversible_external", "match": part,
                "why": "changes a remote irreversibly (force push, delete, visibility, owner "
                       "or collaborators)",
                "card": _card(what, words[:200], undo)}
    part = _publish_parts(command)
    if part:
        return {"rule": "publish", "match": part,
                "why": "publishes outside this machine",
                "card": _card("Publishes a package, image or release outside this machine.",
                              part, "Once published, others may already have it: it cannot "
                                    "be taken back.")}
    roots = _store_root_hits(command, cwd)
    if roots:
        action, name, path = roots[0]
        verb = "Deletes" if action == "delete" else "Moves away"
        undo = ("It is not saved first; SwarmAI cannot bring it back." if action == "delete"
                else "It can be moved back; until then SwarmAI does not find it.")
        return {"rule": "store_root", "match": _matched_part(
                    command, lambda s: _store_root_hits(s, cwd)),
                "why": f"{verb.lower()} {name}, a whole Brain or store root",
                "card": _card(f"{verb} {name}.", path, undo)}
    if _is_v1_land_request(command):
        return {"rule": "v1_authorization",
                "match": _matched_part(command, _is_v1_land_request),
                "why": "consumes one Pipeline v1 human authorization",
                "card": ""}
    return None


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


def _approval_class_of(command: str, patterns: "list[str]", cwd: str, hit: dict,
                       reserved_action: Optional[str]) -> str:
    """The wait's approval_class (core/approval_class) from every list item *command* is,
    not only the first one ``_danger_match`` reports (a command that also force-pushes
    is the person's), and a host class only for a shape the dispatching agent may
    answer (``_host_answerable_shape``); otherwise ``unknown``, the person's."""
    from core import approval_class as _ac
    rules = [hit["rule"]] + [f"pattern:{p}" for p in patterns if _runs_pattern(command, p)]
    if _is_irreversible_external_op(command):
        rules.append("irreversible_external")
    if _publish_parts(command):
        rules.append("publish")
    if _store_root_hits(command, cwd):
        rules.append("store_root")
    if _is_v1_land_request(command):
        rules.append("v1_authorization")
    if reserved_action:
        rules.append("reserved_action")
    cls = _ac.for_rules(rules, command)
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

#: a word that makes a call run git or rm past the exec-time shims: PATH (zsh's ``path``
#: too) or git's own variables set by the command, the command hash table, an environment
#: reset, an administrator wrapper
_SHIM_BYPASS_RE = re.compile(
    r"(?<![\w-])(?:PATH|path)\+?=|(?<![\w-])path\["
    r"|\bGIT_(?:EXEC_PATH|INDEX_FILE)\b|\bhash\s+-[A-Za-z]*p\b"
    r"|\benv\b[^\n;|&]*?\s(?:-[A-Za-z]*[iu]\b|--ignore-environment|--unset)"
    r"|\bcommand\s+-[A-Za-z]*p\b|\bexec\s+-[A-Za-z]*c\b"
    r"|\b(?:sudo|doas|busybox|toybox|chroot)\b")
#: programs that run another program named among their arguments
_RUNS_ITS_ARGS = frozenset({"find", "exec", *_LAUNCHERS})


def _is_pipe(sep: str) -> bool:
    """*sep* (the separators before a segment) pipes the previous segment's output into it:
    ``|`` or ``|&``, not ``||``."""
    return "|" in sep.replace("||", "")


#: the first word of a segment that opens / closes a compound command
_GROUP_OPEN = frozenset({"{", "for", "while", "until", "if", "case", "select"})
_GROUP_CLOSE = frozenset({"}", "done", "fi", "esac"})
#: a shell function defined in a command (``f() …``, ``function f …``); a name found in a
#: quoted string only makes ``_stdin_shells`` read more
_FUNCTION_DEF_RE = re.compile(
    r"(?:^|[;&|\s{(])(?:function\s+([A-Za-z_][\w-]*)|([A-Za-z_][\w-]*)\s*\(\s*\))")


def _feeding_segments(segments: "list[list[str]]", seps: list[str], i: int) -> list[int]:
    """The segments whose output shell segment *i* reads: the commands piped into it
    (``|`` / ``|&``), a group or loop piped in whole (``{ …; } | sh``, ``for …; done |
    sh``, ``( … ) | sh``), and a process substitution after it (``sh <(…)``)."""
    out: list[int] = []
    if _is_pipe(seps[i]):
        depth, j = 0, i
        while j > 0:
            j -= 1
            out.append(j)
            first = segments[j][0] if segments[j] else ""
            depth += (first in _GROUP_CLOSE) + seps[j + 1].count(")")
            depth -= (first in _GROUP_OPEN) + seps[j].count("(")
            if depth > 0:
                continue
            depth = 0
            if not _is_pipe(seps[j]):
                break
    if i + 1 < len(segments) and "<(" in seps[i + 1]:
        depth, j = 0, i + 1
        while j < len(segments):
            depth += seps[j].count("(")
            out.append(j)
            if j + 1 < len(seps):
                depth -= seps[j + 1].count(")")
            if depth <= 0:
                break
            j += 1
    return out


def _script_candidates(words: list[str]) -> list[str]:
    """The texts a shell may run from a command's argument words (``echo …``, ``printf
    …``): all of them as one line, each alone, and the line from each word that names rm
    or git or holds a variable (``echo -n /bin/rm -rf ~/x``)."""
    out = [" ".join(words), *words]
    out += [" ".join(words[k:]) for k, w in enumerate(words)
            if k and (os.path.basename(w) in ("rm", "git") or "$" in w or "`" in w)]
    return list(dict.fromkeys(t for t in out if t))


def _stdin_shells(command: str) -> list[str]:
    """The scripts a shell in *command* reads, as far as the command's text shows them: a
    here-string or heredoc body it reads from stdin, and the argument words of the commands
    whose output it reads (``_feeding_segments``: ``echo '/bin/rm -rf ~/x' | sh``, ``{ echo
    …; } | sh``, ``sh <(echo …)``; ``_script_candidates``), and every other command's when
    one of those calls a function the command defines (``f() { echo …; }; f | sh``: its
    body is elsewhere in the text). Every one is read, none dropped.
    What a pipe brings from elsewhere (``curl … | sh``, ``cat s.sh | sh``) is a script
    SwarmAI cannot read, as a script file is (``sh s.sh``): it runs with the shims on PATH,
    like any other program."""
    seps: list[str] = []
    segments = _gate_shell_segments(command, seps) or []
    reads = False
    fed: list[str] = []
    defined = {a or b for a, b in _FUNCTION_DEF_RE.findall(command)}
    for i, seg in enumerate(segments):
        words = _command_words(seg)
        if not words or os.path.basename(words[0]) not in _SHELL_INTERPRETERS:
            continue
        stdin = _shell_reads_stdin(words[1:])
        reads = reads or stdin
        if "<(" in command:
            fed += _script_candidates(words[1:])      # `sh < <(…)` splits into sh's words
        feeding = _feeding_segments(segments, seps, i) if (stdin or "<(" in command) else []
        if defined and any((_command_words(segments[j]) or [""])[0] in defined
                           for j in feeding):
            feeding = [j for j in range(len(segments)) if j != i]
        for j in feeding:
            fed += _script_candidates(_command_words(segments[j])[1:])
    return (_stdin_bodies(command) if reads else []) + list(dict.fromkeys(fed))


def _shim_bypassed(command: str, _depth: int = 0) -> bool:
    """*command* may run ``git`` or ``rm`` past the exec-time shims (core/exec_shims). An
    allowlist: a call counts as seen by the shims only when every word naming rm or git is
    the bare word, and no program is named by a variable. A bypass is a word with a path
    whose last part is rm or git (``/bin/rm``, ``./git``, ``xargs -0 /bin/rm``), a program
    word held in a variable or a substitution (``"$R" -rf``, ``/bin/$x``), a variable among
    the arguments of a program that runs its arguments (``xargs $X``), PATH (or zsh's
    ``path``) or the hash table changed, the environment reset, or an administrator
    wrapper. A script handed to a shell is judged the same way: ``sh -c``, ``eval``, a
    heredoc or here-string a shell reads, and the words a pipe feeds a shell
    (``_stdin_shells``). An unparseable command counts as a bypass. Over-matching only keeps
    the text fallback, whose verdict is also allow or refuse."""
    if _SHIM_BYPASS_RE.search(command):
        return True
    segments = _gate_shell_segments(command)
    if segments is None:
        return True
    for seg in segments:
        words = _command_words(seg)
        if not words:
            continue
        if any(c in words[0] for c in "$`"):
            return True
        if any("/" in t and os.path.basename(t) in ("rm", "git") for t in words):
            return True
        if os.path.basename(words[0]) in _RUNS_ITS_ARGS and any("$" in t or "`" in t
                                                                for t in words[1:]):
            return True
    return _depth < 2 and any(_shim_bypassed(s, _depth + 1)
                              for s in _nested_command_lines(command, segments)
                              + _stdin_shells(command))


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


def _store_file_plan(command: str, _depth: int = 0) -> "tuple[str | None, str, list[str]]":
    """What to do before *command* destroys a file in a workspace store (``Projects/``,
    ``Knowledge/Library/``, ``.context/``) through Bash (§3.2): ``(why it is refused, its
    rule, files to save first)``. A governance file (a context file read into every prompt,
    core.context_staging) is refused (Edit stages it for the person); so is the app
    database, and any target the text does not fix (not written out, or relative with no
    ``cd <absolute path>`` the command states: the hook's directory does not follow the
    shell's). An existing file is saved; an existing directory file by file (bounded); a
    target that does not exist yet loses nothing. A whole Brain or store root is the
    approval list's (§3.1 item 6), not here."""
    if not _targets_irreplaceable_store(command, _depth):
        return None, "", []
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
    if _depth < 2:
        for s in _inner_shell_scripts(command, _gate_shell_segments(command) or []):
            why, rule, more = _store_file_plan(s, _depth + 1)
            if why:
                return why, rule, []
            saves += more
    return None, "", list(dict.fromkeys(saves))


def _save_files(paths: list[str], why: str) -> list:
    from core import preserve
    return [preserve.preserve_file(p, why=why) for p in paths]


def _rm_fallback_reason(command: str, cwd: str, _depth: int = 0) -> "str | None":
    """The text fallback for a recursive ``rm`` the exec-time shim will not see (§3.2): why it
    is refused, or None. ``_dangerous_rm_segment`` decides (a target it cannot resolve to a
    temporary directory or a tool cache), and the same judgment for an rm another program
    runs (``xargs -0 /bin/rm -rf``, ``find -exec rm -rf``) or a program held in a variable
    given rm's recursive flags (``"$R" -rf ~/x``), and for a script handed to a shell (``sh
    -c``, ``eval``, a heredoc or here-string, the words a pipe feeds it: ``_stdin_shells``),
    judged in the same directory while the command does not change it
    (``_script_cwd``): what the shim would have checked."""
    seg = _dangerous_rm_segment(command, cwd=cwd)
    if seg is None:
        known_at = _known_vars(command)
        seps: list[str] = []
        for i, s in enumerate(_whole_commands(_gate_shell_segments(command, seps) or [], seps)):
            words = _command_words(_subst_seg(s, known_at[i] if i < len(known_at) else {}))
            if not words:
                continue
            cands = [["rm", *words[1:]]] if any(c in words[0] for c in "$`") else \
                [f for f in program_forms(words)[1:] if os.path.basename(f[0]) == "rm"]
            if any(_rm_segment_is_dangerous(f, "", known_at[i] if i < len(known_at) else {}) for f in cands):
                seg = " ".join(words)
                break
    if seg is None and _depth < 2:
        segments = _gate_shell_segments(command) or []
        inner = _script_cwd(command, segments, cwd)
        for body in _nested_command_lines(command, segments) + _stdin_shells(command):
            if _rm_fallback_reason(body, inner, _depth + 1):
                seg = _excerpt(body)
                break
    if seg is None:
        return None
    return (f"`{seg[:160]}` deletes a folder SwarmAI cannot check before it runs, and this "
            "call skips SwarmAI's run-time check of rm (a path to rm, a PATH or environment "
            "reset, sudo, or a session without it). Run it as plain `rm` with the target "
            "written out, so SwarmAI checks the real target when it runs.")


#: synthesized input from a script: AppleScript / JXA System Events keystrokes and clicks,
#: Quartz CGEvent posting (python, swift)
_SYNTH_INPUT_RE = re.compile(
    r"system\s+events.{0,400}?(?<![\w-])(?:keystroke|key\s+code|click)(?![\w-])"
    r"|\bCGEventPost\w*\b|\bCGEventCreate(?:Keyboard|Mouse)Event\b", re.IGNORECASE | re.DOTALL)


#: a command substitution that names peekaboo used as a program, and the rest of its
#: simple command (`$(command -v peekaboo) --json click`, `` `which peekaboo` type ``)
_PEEKABOO_SUBST_RE = re.compile(
    r"(?:\$\([^()]*peekaboo[^()]*\)|`[^`]*peekaboo[^`]*`)[\"']?([^;&|\n]*)", re.IGNORECASE)


def _peekaboo_subst_inputs(command: str) -> bool:
    """A substitution that names peekaboo, run as the program with an input subcommand
    (``commands.input_subcommand``: leading options skipped; line continuations joined)."""
    from core.computer_use.commands import input_subcommand
    from core.shell_segments import join_continuations
    for m in _PEEKABOO_SUBST_RE.finditer(join_continuations(command)):
        try:
            words = shlex.split(m.group(1))
        except ValueError:
            words = m.group(1).split()
        if input_subcommand(words) is not None:
            return True
    return False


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


def _find_exec_programs(prog: list[str]) -> list[list[str]]:
    """The commands ``find … -exec|-execdir|-ok|-okdir CMD … ;`` runs."""
    if not prog or os.path.basename(prog[0]) != "find":
        return []
    out: list[list[str]] = []
    i = 0
    while i < len(prog):
        if prog[i] in _FIND_EXEC:
            j = i + 1
            while j < len(prog) and prog[j] not in (";", "\\;", "+"):
                j += 1
            out.append(prog[i + 1:j])
            i = j
        i += 1
    return out


def _merge_find_continuations(segments: "list[list[str]]",
                              seps: "list[str]") -> "tuple[list[list[str]], list[str]]":
    """The segmenter splits ``find . -exec a \\; -exec b \\;`` at the escaped ``;``: a
    segment that starts with an ``-exec`` option goes back onto the ``find`` before it."""
    out: list[list[str]] = []
    out_seps: list[str] = []
    for seg, sep in zip(segments, seps):
        if out and seg and seg[0] in _FIND_EXEC and ";" in sep \
                and os.path.basename((_command_words(_unwrap_program(list(out[-1]))) or [""])[0]) == "find":
            out[-1] = [*out[-1], ";", *seg]
            continue
        out.append(list(seg))
        out_seps.append(sep)
    return out, out_seps


def _osascript_segment_inputs(seg: list[str]) -> bool:
    """One simple command runs ``osascript`` with a script (``-e``) that makes System
    Events type or click."""
    prog = _command_words(_unwrap_program(list(seg)))
    return (bool(prog) and os.path.basename(prog[0]) == "osascript"
            and bool(_SYNTH_INPUT_RE.search(" ".join(prog[1:]))))


def _osascript_reads_input(segments: "list[list[str]]", seps: "list[str]", i: int,
                           raw: str) -> bool:
    """Segment *i* runs ``osascript`` and the script it reads makes System Events type or
    click: its ``-e`` arguments, what the segment before pipes into it, a heredoc of the
    command, or a file it names that this command writes after spelling such a script."""
    prog = _command_words(_unwrap_program(list(segments[i])))
    if not prog or os.path.basename(prog[0]) != "osascript":
        return False
    if _osascript_segment_inputs(segments[i]):
        return True
    sep = seps[i] if i < len(seps) else ""
    if i > 0 and "|" in sep and "||" not in sep \
            and _SYNTH_INPUT_RE.search(" ".join(segments[i - 1])):
        return True
    if any(_SYNTH_INPUT_RE.search(b) for b in _stdin_bodies(raw)):
        return True
    for operand in (w for w in prog[1:] if not w.startswith("-")):
        m = re.search(rf"(?:>>?|\btee\s+(?:-a\s+)?)\s*['\"]?{re.escape(operand)}", raw)
        if m and _SYNTH_INPUT_RE.search(raw[:m.start()]):
            return True
    return False


def _peekaboo_body_re() -> "re.Pattern[str]":
    from core.computer_use.commands import INPUT
    words = "|".join(sorted((re.escape(w) for w in INPUT), key=len, reverse=True))
    return re.compile(rf"peekaboo[^\n]{{0,80}}?(?<![\w-])(?:{words})(?![\w-])", re.IGNORECASE)


def _peekaboo_segment_inputs(seg: list[str], cwd: str = "") -> bool:
    """One simple command runs peekaboo with a subcommand that sends input
    (core/computer_use/commands: any but the read-only ones), under any path spelling,
    through a link to it, or behind any wrapper (``env``, ``sudo``, ``timeout``, ``xargs`` …)."""
    from core.computer_use.commands import input_subcommand
    prog = _command_words(_unwrap_program(list(seg)))
    return bool(prog) and _runs_peekaboo(prog[0], cwd) and input_subcommand(prog[1:]) is not None


def _ui_input(command: str, raw: str = "", cwd: str = "", _depth: int = 0) -> bool:
    """*command* sends keys or clicks to the person's apps outside the ``swarm_computer``
    tools (design 2026-12-18-computer-use §3.2): peekaboo with an input subcommand, or a
    script that makes System Events type or click or posts Quartz events. Judged on the
    parsed command: each simple command (variables the command itself fixes resolved, a
    path resolved through its links against the call's *cwd*), each command ``find -exec``
    runs (judged like a whole command line), the ``sh -c`` / ``eval`` strings and the
    heredoc bodies a shell or interpreter runs (``_judge_with_bodies``), and what
    ``osascript`` reads (``_osascript_reads_input``; *raw*: the command before its data
    heredocs were blanked). A helper against the mistake the design names (keys landing
    in the app that has the focus), not a boundary: a name built from fragments, or a link
    made by the same command, passes."""
    raw = raw or command
    low = command.lower()
    peek = "peekaboo" in low
    synth = bool(_SYNTH_INPUT_RE.search(raw))
    seps: list[str] = []
    segments, seps = _merge_find_continuations(_gate_shell_segments(command, seps) or [], seps)
    progs = [_command_words(_unwrap_program(list(seg))) for seg in segments]
    # what find -exec runs is a command line of its own
    if _depth < 2:
        for prog in progs:
            for inner in _find_exec_programs(prog):
                if inner:
                    line = shlex.join(inner)
                    if _ui_input(line, line, cwd, _depth + 1):
                        return True
    if not peek and not synth:
        # a link to peekaboo under another name (made by an earlier command)
        return any(bool(p) and "/" in p[0] and _peekaboo_segment_inputs(seg, cwd)
                   for seg, p in zip(segments, progs))
    known_at = _known_vars(command)
    from core.computer_use.commands import input_subcommand
    for i, seg in enumerate(segments):
        resolved = _subst_seg(seg, known_at[i] if i < len(known_at) else {})
        if _peekaboo_segment_inputs(resolved, cwd) or (synth and _osascript_reads_input(
                [*segments[:i], resolved, *segments[i + 1:]], seps, i, raw)):
            return True
        # a program named by a variable or a command substitution, in a command that names
        # peekaboo (`P=peekaboo; $P type …`, `$(command -v peekaboo) click`): judged as
        # peekaboo (fail closed: neither is resolved)
        prog = _command_words(_unwrap_program(list(resolved)))
        if peek and prog and prog[0].startswith("$") and input_subcommand(prog[1:]) is not None:
            return True
    if peek and _peekaboo_subst_inputs(raw):
        return True
    sig = _peekaboo_body_re()

    def seg_inputs(seg: list[str]) -> bool:
        return _peekaboo_segment_inputs(seg, cwd) or _osascript_segment_inputs(seg)

    def body_runs(kind: str, body: str) -> bool:   # code an interpreter runs (python -c too)
        hit = bool(sig.search(body)) or bool(_SYNTH_INPUT_RE.search(body))
        return hit and (kind != "python" or _code_can_execute(body) or "CGEvent" in body)
    either = re.compile(f"(?:{sig.pattern})|(?:{_SYNTH_INPUT_RE.pattern})",
                        re.IGNORECASE | re.DOTALL)
    return _judge_with_bodies(command, seg_inputs, either, 0, body_runs)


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

    - Bash writes to store files: _store_file_plan (refuse, or save then allow).
    - A recursive rm or a git discard the exec-time shims will see (core/exec_shims: this
      session runs through them and nothing in the text bypasses them) is theirs to judge
      when it runs. Otherwise the text fallback: rm by _rm_fallback_reason; a discard saved
      first when it runs in the session's own directory, else refused when it would destroy
      another session's uncommitted files or that cannot be checked."""
    from core import executors, exec_shims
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

    covered = exec_shims.covers_session(session_context) and not _shim_bypassed(text)
    if covered:
        return _allow_result(notes)

    if not approved:
        why = _rm_fallback_reason(text, cwd)
        if why:
            reason = f"Command denied: {why} [rule: rm_unresolved_target]"
            _log_prompt({"rule": "rm_unresolved_target", "match": _excerpt(text)}, "deny",
                        input_data, session_key, reason, source="gate", decided_by="gate",
                        prompted=False)
            return _deny_result(reason)

    # git discards the shims will not see: saved first in the session's own directory,
    # else refused only when another session's uncommitted files are at stake
    dirs = _discard_dirs(text, cwd)
    if dirs is None and not _discards_work(text):
        dirs = []
    drops_stash = _drops_stash(text)
    repo = _preserve_repo(text, cwd, dirs) if (dirs != [] or drops_stash) else None
    unsaved = False
    if repo is not None:
        part = _discard_part(text) if dirs != [] else _matched_part(text, _drops_stash)
        try:
            entries = await asyncio.wait_for(
                executors.run_in("discard", _preserve_before_discard, repo,
                                 dirs != [], drops_stash, command),
                timeout=_PRESERVE_TIMEOUT)
        except Exception as exc:  # noqa: BLE001 — not saved: the foreign-work rule decides
            why = (str(exc) or "timed out")[:200]
            logger.warning("[DISCARD] save failed (%s): %s", why, command[:80])
            unsaved = True
            notes.append(f"SwarmAI could not save {repo}'s uncommitted state before this "
                         f"command ({why}); it was not saved first. Tell the person this in "
                         "one line.")
            _log_prompt({"rule": "discard_not_preserved", "match": part}, "unpreserved",
                        input_data, session_key, notes[-1], source="gate",
                        decided_by="gate", prompted=False)
        else:
            if entries:
                notes.append(_preserved_note(entries))
                logger.info("[DISCARD] saved first, allowed: %s", command[:80])
                _log_prompt({"rule": "discard_preserved", "match": part}, "preserved",
                            input_data, session_key, notes[-1], source="gate",
                            decided_by="gate", prompted=False)
            return _allow_result(notes)
    if dirs != [] and not approved:
        deadline = time.monotonic() + _DISCARD_CHECK_TIMEOUT
        rule = "discard_foreign_uncommitted"
        try:
            found = await asyncio.wait_for(
                executors.run_in("discard", _foreign_uncommitted, dirs, session_context,
                                 deadline, _cleans_ignored(text)),
                timeout=_DISCARD_CHECK_TIMEOUT)
        except Exception:  # noqa: BLE001 — cannot tell: refused, with the way through
            logger.debug("discard check could not read git", exc_info=True)
            rule = "discard_unchecked"
            found = ("it discards uncommitted changes and SwarmAI could not check whether "
                     "another session has uncommitted work there. Run it as plain `git` in "
                     "the repository (git -C <repo> …) so SwarmAI saves the work first when "
                     "it runs, or commit what you want to keep")
        if found:
            way = ("" if rule == "discard_unchecked" else
                   ". Tell that session (or the person) what you need, or make your change in "
                   "your own worktree: \"$SWARM_BACKEND_BIN\" py -m scripts.session_worktree "
                   "create <repo>")
            reason = (f"Command denied: {found}{' (saving them first failed)' if unsaved else ''}"
                      f"{way}. [rule: {rule}]")
            logger.warning("[DISCARD] refused (%s): %s", rule, command[:80])
            _log_prompt({"rule": rule, "match": _discard_part(text)}, "deny", input_data,
                        session_key, reason, source="gate", decided_by="gate",
                        prompted=False)
            return _deny_result(reason)
    return _allow_result(notes)


def _shell_text(command: str) -> str:
    """*command* without what no shell is ever given and no path can hold (a NUL, half a
    surrogate pair): the file functions a rule asks raise on them."""
    return command.replace("\0", "").encode("utf-8", "replace").decode("utf-8")


def _listed_in_text(command: str, patterns: "list[str]") -> "str | None":
    """The first piece of *command* that is on the approval list when it is read as plain text
    (_text_forms), or None: what decides when the gate itself failed."""
    text = _shell_text(command)
    forms, writes, downloads = _text_forms(text)
    if downloads:
        return f"{downloads[0][0]} … | {downloads[0][1]}"
    for words, line in [(f, line) for f in forms for line in _as_patterns_read(f)] + [([], w) for w in writes]:
        if any(fnmatch.fnmatch(line, p) for p in patterns) or (words and (
                _segment_remote_effect(words) or "publish_release" in _segment_reserved(words))):
            return line
    return next((" ".join(hit) for hit in _store_roots_in_text(text)), None)


def judged_even_when_it_fails(gate: Callable[..., Any]) -> Callable[..., Any]:
    """*gate* (dangerous_command_gate) for a session's hooks, where a hook that raises is
    skipped and the command runs unjudged. When it raises, the text alone decides
    (_listed_in_text): a command that names something on the approval list is refused with
    what to do instead, any other runs, as after a skipped hook."""
    async def dangerous_command_gate(input_data: dict[str, Any], tool_use_id: "str | None",
                                     context: Any) -> dict[str, Any]:
        try:
            return await gate(input_data, tool_use_id, context)
        except Exception:  # noqa: BLE001 — see above
            logger.exception("[GATE] dangerous_command_gate failed; the text decides")
            command = str((input_data.get("tool_input") or {}).get("command") or "")
            part = _listed_in_text(command, load_dangerous_patterns())
            if part is None:
                return {"decision": "approve"}
            return _deny_result(
                f"Command denied: SwarmAI could not read this command, and it names one the person "
                f"approves first (`{_excerpt(part)}`). Write that command plainly, in a call of its own.")
    return dangerous_command_gate


def create_dangerous_command_gate(
    session_context: dict[str, Any],
    session_key: str,
    permission_mgr: "PermissionManager",
    enable_human_approval: bool = True,
) -> Callable[..., Any]:
    """Factory: returns an async PreToolUse hook for Bash commands.

    The person is asked only about the fixed approval list (``_danger_match``, design
    2026-12-16-approval-model-redesign §3.1), every time it comes up: no approval is
    remembered. Everything else is decided by ``_local_verdict`` without asking (§3.2).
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
        if _ui_input(text, command, cwd):
            reason = ("Not run: this command sends keys or clicks to the Mac's apps (peekaboo "
                      "input, or a System Events / Quartz event script), which land in whatever "
                      "app has the keyboard focus. Use the swarm_computer tools (observe, act, "
                      "type, press) instead; from Bash peekaboo may only read: see, image, "
                      "list, permissions, capture. [rule: peekaboo_input]")
            _log_prompt({"rule": "peekaboo_input", "match": _excerpt(text)}, "deny",
                        input_data, session_key, reason, source="gate", decided_by="gate",
                        prompted=False)
            return _deny_result(reason)
        hit = _danger_match(text, patterns, cwd)
        # An action the product reserves for a person (core.project_agent.RESERVED_ACTIONS):
        # its class is the person's, so on a dispatched task it is denied at once (below).
        reserved_action = None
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
            reserved = pin.get("reserved") or []
            reserved_action = _is_reserved_action(text, reserved)
            if reserved_action and hit is None:
                hit = {"rule": "reserved_action",
                       "match": _matched_part(text, lambda s: _is_reserved_action(s, reserved)),
                       "why": f"'{reserved_action}' is reserved for the person: a dispatched "
                              "task never does it", "card": ""}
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
        # person's to approve, and nobody is asked, so it is denied at once with the rule
        # (a reserved action included): the session does it another way or reports it.
        if pin and not pin.get("broken"):
            from core import approval_class as _ac
            if _approval_class_of(text, patterns, cwd, hit, reserved_action) not in _ac.HOST_CLASSES:
                reason = (f"Command denied: {_reason_text(hit)}. This is a dispatched task, so "
                          "nobody is asked; do it another way, or say in your result why it "
                          "could not be done.")
                logger.warning("[DENIED] dispatched task (rule %s): %s", hit["rule"], command[:80])
                _log_prompt(hit, "deny", input_data, session_key, reason,
                            source="dispatched_task", decided_by="gate", prompted=False)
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
        tool_input_data = input_data.get("tool_input", {})
        # what the person reads: what it does, to which target, can it be undone; a v1
        # authorization shows what it binds, read from the logged event (C1)
        reason_text = (_is_v1_land_request(command) and v1_land_card(command)) \
            or hit.get("card") or _reason_text(hit)

        permission_request = {
            "id": request_id,
            "session_id": actual_session_id,
            "tool_name": "Bash",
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
                "toolName": "Bash",
                "toolInput": tool_input_data,
                "reason": reason_text,
                "options": ["approve", "deny"],
                "approval_class": _approval_class_of(text, patterns, cwd, hit, reserved_action),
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
        if decision == "approve" and decided_by not in ("person", "host"):
            # an approval with no record of who gave it is no approval (a missing
            # record never reads as the person's)
            logger.warning("[DENIED] approval of %s has no decider record", request_id)
            decision = "deny"
        _log_prompt(hit, decision if decision in ("approve", "timeout") else "deny",
                    input_data, actual_session_id, reason_text,
                    source=_answer_source(decision, decided_by), decided_by=decided_by,
                    prompted=True)

        if decision == "approve":
            if _is_v1_land_request(command):
                record_land_approval(tool_use_id, command, by=decided_by)
            elif decided_by == "person":
                # a v1 authorization is a decision, not a required approval; an approval
                # the dispatching agent gave is the host's, not the person's
                _count_required_approval_soon(actual_session_id)
            roots = [p for action, _n, p in _store_root_hits(text, cwd)
                     if action == "delete" and os.path.isabs(p)]
            if roots:
                # the rm shim lets rm delete exactly these for a while (core/exec_shims)
                from core import exec_shims
                try:
                    exec_shims.approve_deletes(roots, actual_session_id)
                except OSError:
                    logger.warning("store-root delete approval not recorded", exc_info=True)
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
        # asked about it.
        if pin and not pin.get("broken"):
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
# The CLI's per-command timeout (BASH_DEFAULT_TIMEOUT_MS=120s) bounds FOREGROUND
# commands only. Background commands (run_in_background, or shell &/nohup/disown/
# setsid) ignore it and can run indefinitely with no visibility
# (anthropics/claude-code#61568) — exactly how a bare `find` scanning
# node_modules hung ~10min. Prose rules don't hold (the agent backgrounded it
# despite AGENT.md); a PreToolUse hook is the only deterministic enforcement.
#
# Policy: DEFAULT-DENY backgrounding. Only a narrow allowlist of genuinely
# long-lived services (dev servers, --watch, tail -f) may background. Everything
# else (find/grep/pytest/build/install — all result-bearing) runs foreground,
# where the 120s timeout applies and the agent sees the result. Truly long
# detached work belongs on the daemon job system, not a background shell.

_BG_KEYWORD_RE = re.compile(r"\b(?:nohup|disown|setsid)\b")
_BG_DETACHERS = frozenset({"nohup", "gnohup", "disown", "setsid"})
# Cap on `<<` occurrences before the heredoc bodies are dropped: N unterminated openers make
# the search for their terminators O(N^2), and a pathological command could exceed the <5s
# PreToolUse budget (a Gate-2 finding). Over the cap they are kept (fail-SAFE: a body-`&` is
# then counted as backgrounding → an extra DENY on a 64+-heredoc command, NEVER a
# fail-open). Real commands have 0–2 heredocs.
_HEREDOC_MAX_OPENERS = 64
# Narrow allowlist: deliberately long-lived services that SHOULD background.
_BG_SERVICE_ALLOWLIST_RE = re.compile(
    r"\b(?:npm|yarn|pnpm)\s+(?:run\s+)?(?:dev|start|serve)\b"
    r"|\bvite\b|\bnodemon\b|\bnext\s+dev\b"
    r"|\buvicorn\b|--reload\b|\bflask\s+run\b"
    r"|\bhttp\.server\b|\bhttp-server\b"
    r"|--watch\b"
    r"|\btail\s+-[fF]\b"
    r"|\./dev\.sh\b",
    re.IGNORECASE,
)


def _is_backgrounded(command: str, tool_input: dict[str, Any]) -> bool:
    """True if the Bash call would run in the background (tool flag OR shell).

    Shell detection drops every NON-backgrounding use of ``&`` — heredoc bodies (DATA, not
    shell: _normalize_newlines_quote_aware, which ends a body only at its exact terminator
    line, so a real ``&`` after it stays), logical-AND (``&&``), redirects (``&>``/``&>>``),
    fd-dups (``2>&1``), and quoted literals — so any ``&`` left over is a backgrounding
    control operator (``cmd &`` or ``cmd & next``). Plus a detach keyword that runs
    (_detaches).

    ACCEPTED RESIDUAL (documented, not fixed):
    ``&`` inside other DATA contexts that are NOT heredocs — command substitution
    ``$(...)``, backticks, process substitution ``<(...)`` — is still counted. These
    are far rarer than heredocs and each added strip is a new fail-open surface on a
    security gate (a real ``&`` inside ``<(cmd &)`` is genuinely ambiguous), so the
    trade is deliberately declined.
    """
    if tool_input.get("run_in_background") is True:
        return True
    if _BG_KEYWORD_RE.search(command) and _detaches(command):
        return True
    # Drop heredoc bodies (DATA) FIRST — but skip on a pathological opener count
    # (fail-safe: a kept body-& only over-DENYs, never fail-opens).
    s = _normalize_newlines_quote_aware(command) if 0 < command.count("<<") <= _HEREDOC_MAX_OPENERS \
        else command
    s = re.sub(r"'[^']*'", "", s)         # strip single-quoted literals
    s = re.sub(r'"[^"]*"', "", s)         # strip double-quoted literals
    s = s.replace("&&", "")               # logical-AND, not background
    s = re.sub(r"&>>?", "", s)            # &> / &>> redirect
    s = re.sub(r"\d*>&\d*", "", s)        # 2>&1 / >&2 fd dup
    return "&" in s                        # any remaining & = backgrounding


#: awk text that runs a command: ``system(…)``, a pipe to or from one
_AWK_RUNS_RE = re.compile(r"\bsystem\s*\(|\|")


def _inline_code_runs(words: "list[str]") -> "str | None":
    """The code *words* give an interpreter on its command line when it can start a process
    (``python -c``, ``node -e``, ``deno eval``, ``perl -e``, ``awk '…system(…)…'``), else None. A script
    file's arguments are not code."""
    name = os.path.basename(words[0])
    if name.startswith("py"):
        code = _python_c_code(words)
        return code if code and _code_can_execute(code) else None
    text = " ".join(words[1:])
    if name.endswith("awk"):
        return text if _AWK_RUNS_RE.search(text) else None
    return text if "eval" in words[1:2] or any(
        re.fullmatch(r"-[A-Za-z]*[eErp]|--(?:eval|print)(?:=.*)?", w, re.S) for w in words[1:]) else None


def _detaches(command: str) -> bool:
    """A detach keyword in *command* is a program it runs (_read_command: whatever launches
    it, in a script it hands to a shell too), not a word of a text it searches, prints or
    writes to a file. Also when what runs cannot be read from the text: the command does not
    parse, the keyword is in code an interpreter is given that can start a process, in what
    another machine or a container is told to run, or in text another program turns into a
    shell's input (``sed 's/^/nohup /' f | sh``)."""
    read = _read_command(command)
    if any(_BG_KEYWORD_RE.search(text) for text in read.unread):
        return True
    for f in read.forms:
        name = os.path.basename(f[0])
        if name in _BG_DETACHERS:
            return True
        if name in ELSEWHERE and any(_BG_KEYWORD_RE.search(w) for w in f):
            return True
        if _INTERPRETER_RE.fullmatch(name) and _BG_KEYWORD_RE.search(_inline_code_runs(list(f)) or ""):
            return True
    for line in (command, *read.lines):
        split = _split_segments(line)
        for i, seg in enumerate(split.segments if split else ()):
            forms = program_forms(list(seg))
            # an interpreter held in a variable (`$PY - <<E`) reads code too
            kinds = {_reads_script_from_stdin(f) or ("python" if f[0].startswith("$") and all(
                a.startswith("-") for a in f[1:]) else None) for f in forms} - {None}
            if kinds & {"code", "python"} and any(
                    _BG_KEYWORD_RE.search(b) and ("code" in kinds or _code_can_execute(b))
                    for b in split.stdin[i]):
                return True
            if "shell" in kinds and any(_BG_KEYWORD_RE.search(w) for j in _upstream(split, i)
                                        for w in split.segments[j]
                                        if os.path.basename(split.segments[j][0]) not in _PRINTERS):
                return True
    return False


async def background_command_guard(
    input_data: dict[str, Any],
    tool_use_id: str | None,
    context: Any,
) -> dict[str, Any]:
    """PreToolUse (Bash): default-deny backgrounding except long-lived services.

    Closes the background-runaway hole (#61568) the foreground 120s timeout
    cannot: a backgrounded command escapes the timeout and can hang forever.
    """
    if input_data.get("tool_name") != "Bash":
        return {"decision": "approve"}
    tool_input = input_data.get("tool_input", {}) or {}
    command = tool_input.get("command", "") or ""
    if not command:
        return {"decision": "approve"}
    if not _is_backgrounded(command, tool_input):
        return {"decision": "approve"}
    # Backgrounded — allow only genuine long-lived services.
    if _BG_SERVICE_ALLOWLIST_RE.search(command):
        return {"decision": "approve"}
    logger.warning("[BLOCKED] Background execution denied: %s", command[:80])
    return {
        "hookSpecificOutput": {
            "hookEventName": "PreToolUse",
            "permissionDecision": "deny",
            "permissionDecisionReason": (
                "Background execution is disabled for this command. Re-run it in "
                "the FOREGROUND (remove run_in_background and any trailing "
                "'&'/nohup/setsid) — the 120s timeout then bounds it and you see "
                "the result. Background is reserved for long-lived services "
                "(dev servers, --watch, tail -f). For genuinely long detached "
                "work use the daemon job system, not a background shell."
            ),
        }
    }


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


class _Inside:
    """What _normalize_newlines_quote_aware found in a command besides its own words:
    *bodies*, each heredoc's body in the order they open ("": no terminator, the text stayed
    in the command), with whether the shell expands it; *substitutions*, the text of each
    ``$(…)`` and backtick pair inside double quotes; *open_array*, an array literal has no end
    (no shell runs that, and what follows it was read as elements)."""

    def __init__(self) -> None:
        self.bodies: "list[tuple[str, bool]]" = []
        self.substitutions: list[str] = []
        self.pieces: list[str] = []
        self.open_array = False

    def keep(self, text: str) -> str:
        """The mark that stands for *text* inside a double-quoted word (word gives it back)."""
        self.pieces.append(self.word(re.sub(_BODY_MARK + r"\d+", "", text)))
        return f"\ue003{len(self.pieces) - 1}\ue003"

    def word(self, text: str) -> str:
        """*text* as the shell's word: pieces back in, marks out."""
        return _PIECE_RE.sub(lambda m: self.pieces[int(m.group(1))], text).replace(_WORD_MARK, "")


#: written after a heredoc's delimiter when an _Inside is filled: the number of its body
_BODY_MARK = "\ue001"
#: written before a quoted or escaped operator (``';'``, ``\\(``) when an _Inside is filled:
#: shlex drops the quotes, and the word would read as the operator; and before a ``$`` inside
#: double quotes, whose value stays one word
_WORD_MARK = "\ue002"
#: around the number of an _Inside piece: a substitution inside double quotes, whose own
#: quotes shlex would read as the word's
_PIECE_RE = re.compile("\ue003(\\d+)\ue003")
#: the same characters in a command, written out or in ``$'\\ue003'``: another character
#: stands for them, or the command could forge a mark
_FORGED_MARKS = dict.fromkeys(map(ord, "\ue001\ue002\ue003"), "\ufffd")
_QUOTED_OPERATOR_RE = re.compile(r"'[;&|()<>]+'|\"[;&|()<>]+\"")
#: what an array literal's ``(`` is written against: ``x=``, ``x+=``, ``x[0]=``
_ARRAY_NAME_RE = re.compile(r"(?:^|[\s;&|(])[A-Za-z_]\w*(?:\[[^\]\s]*\])?\+?=\Z")


def _backtick_end(command: str, i: int) -> "tuple[str, int]":
    """``(the command in it, the index past it)`` of the backtick pair that opens at *i*."""
    j = i + 1
    while j < len(command) and command[j] != "`":
        j += 2 if command[j] == "\\" else 1
    return re.sub(r"\\([`$\\])", r"\1", command[i + 1:j]), j + 1


def _ansi_c(text: str) -> str:
    """The characters of ``$'text'``: up to the first NUL, where the shell ends it, with
    another character for half a surrogate pair, which no file name or output can hold."""
    names = {"n": "\n", "t": "\t", "r": "\r", "a": "\a", "b": "\b", "f": "\f", "v": "\v", "e": "\x1b", "E": "\x1b"}

    def char(m: "re.Match[str]") -> str:
        e = m.group(1)
        if e[0] in "xuU" and len(e) > 1:
            code = int(e[1:], 16)
            return "\ufffd" if code > 0x10FFFF or 0xD800 <= code <= 0xDFFF else chr(code)
        if e[0] in "01234567":
            return chr(int(e, 8) & 0xFF)
        return names.get(e, e)

    return re.sub(r"\\(x[0-9A-Fa-f]{1,2}|u[0-9A-Fa-f]{1,4}|U[0-9A-Fa-f]{1,8}|[0-7]{1,3}|.)", char, text,
                  flags=re.S).split("\0", 1)[0]


def _normalize_newlines_quote_aware(command: str, inside: "_Inside | None" = None,
                                    first: str = "top") -> str:
    """Replace command-separating newlines with ` ; ` — only newlines in UNQUOTED command
    text — and drop heredoc BODIES, so the shlex split that runs next sees only shell
    code. A newline inside `'...'`/`"..."` (incl. inside a `"$(...)"`) is literal DATA (a
    multiline -m message) and stays a newline inside its token.

    Why quote-aware (run_68245424): the old blind `command.replace("\\n", " ; ")` turned
    a newline inside a quoted `-m "<<A\\n"` value into a separator, which split the real
    positional pathspec (`secret.py`) into a NON-commit segment → the pending-path set
    missed it → unreviewed file committed (fail-OPEN).

    Quote tracking mirrors POSIX shell quoting so it does NOT diverge from shlex (a
    divergence is a fail-OPEN: run_68245424 Gate-2 found that treating `\\"` inside a
    double-quoted span as a CLOSING quote inverts the quote state). So:
      • single-quote `'...'`: everything literal, only `'` ends it — backslash is NOT
        special (POSIX single-quote rule); `$'...'` (ANSI-C) honours backslash escapes;
      • double-quote `"..."`: a backslash escapes the next char, so `\\"` stays INSIDE;
        `$(` re-enters unquoted rules until its `)`, so `"$(cat <<'EOF' … EOF)"` works;
      • unquoted: a backslash escapes the next char too, so `\\'`/`\\"` do NOT open a
        span; a `\\<newline>` line-continuation is removed as bash removes it (after an
        unquoted `#` on its line it is kept as before: it ends the shlex comment).

    Heredoc bodies (the false-DENY fix): a heredoc body is stdin DATA, but it used to be
    scanned as code — an apostrophe or odd `"` in a message (`git commit -F - <<'EOF'` …
    `don't` … `EOF`) inverted the quote state, shlex raised, and the callers' whitespace
    fallback turned every body word into a "pathspec". Now an UNQUOTED `<<[-]WORD` opener
    with an IDENTIFIER delimiter (bare, `'EOF'`, `"EOF"`, `\\EOF`; see
    _HEREDOC_OPENER_RE) registers a heredoc, and at the next unquoted newline its body is
    dropped up to the exact terminator line (`<<-` strips leading tabs). Not recognised
    inside quotes (`-m "<<A"` is a literal), for `<<<`, or inside `$((…))`/`((…))` (shift).
    A spaced `<< EOF` is emitted glued (`<<EOF`) so the token walker skips it as ONE
    redirect. FAIL-CLOSED by construction: text is dropped ONLY when the terminator line
    is actually found — with no terminator the body is kept and scanned as code, because
    wrongly dropping real command text would hide a commit (fail-OPEN) while keeping data
    only over-collects. A comment is read as bash reads it: an unquoted `#` at a word's
    start (after a blank, `;`, `&`, `|`, `(` or the line's start) runs to the end of its
    line and holds no quote, so it is copied as it is and the separator after it keeps a
    raw newline (shlex, which reads a comment up to a newline, ends it there, not at the
    end of the command); no `<<WORD` in it opens a heredoc. A `#` inside a word (`a#b`,
    `${#x}`, `$(x)#`, `a\\ #`) is no comment: it is escaped, so shlex keeps it too (it
    would read any `#` as a comment and hide the rest of the line). An unquoted `<`/`>` glued to a
    word (`git commit<<EOF`, `git commit>out`) gets a space before it, so shlex splits it
    off the word the way bash does (see _redirect_glued_to_word).

    With *inside*, that is filled too, and the text says what shlex cannot see once it has
    dropped the quotes: each heredoc opener carries the number of its body (_BODY_MARK), a
    quoted operator is marked as a word (_WORD_MARK), ``$'…'`` is written as the characters it
    stands for, a backtick pair as ``$(…)``, a substitution inside double quotes stays one
    piece of its word, and an array literal's elements are the arguments of a ``:`` (``x=(a
    $(b))`` is ``x= ; : a $(b) ;``: words, with the substitution a command). *first* "body" reads *command* as the body of a heredoc the shell expands:
    only its substitutions are code, a quote there is a character.

    This is a pre-tokenizer only — shlex does the authoritative split next. An UNCLOSED
    quote leaves the tail unconverted, which only MERGES lines — bash rejects such a
    command anyway, so nothing that merges here can run."""
    out: list[str] = []
    # Context stack: "top" (unquoted command text), "dq" (inside "..."), "cmd" (inside
    # `$(...)` / `(...)` — unquoted rules again, even when nested in a "..."), "arith"
    # (the two paren frames of `$((...))` / `((...))` — same rules as "cmd").
    stack: list[str] = [first]
    opened: "list[tuple[int, int]]" = [(0, 0)]  # where each context starts, in the text and in out
    pending: list[tuple[str, bool, int]] = []  # heredocs opened on the current line
    # A comment runs to the end of its line: no `<<WORD` in it is a heredoc (recognising
    # one would drop the real code below it, fail-OPEN), and the newline that ends it is
    # kept raw in front of the separator.
    hash_on_line = False
    escaped_to = -1          # where the last backslash escape in unquoted text ended
    i = 0
    n = len(command)

    def _sep() -> str:
        # A newline nested anywhere inside "..." is literal DATA inside one shlex token;
        # only an unquoted newline separates commands.
        return "\n" if "dq" in stack or stack[-1] == "array" else " ; "

    while i < n:
        c = command[i]
        ctx = stack[-1]
        if ctx in ("dq", "body"):
            # double-quote: backslash escapes the next char, so `\"` stays inside.
            if c == "\\" and i + 1 < n:
                out.append(command[i:i + 2]); i += 2; continue
            if command.startswith("$((", i):
                out.append("$(("); stack += ["arith", "arith"]; opened += [(i, 0)] * 2; i += 3; continue
            if command.startswith("$(", i):
                stack.append("cmd"); i += 2; opened.append((i, len(out))); out.append("$("); continue
            if c == "`" and inside is not None:
                text, i = _backtick_end(command, i)
                inside.substitutions.append(text)
                out.append(inside.keep(f"$({text})")); continue
            out.append(_WORD_MARK + c if c == "$" and ctx == "dq" and inside is not None else c)
            if c == '"' and ctx == "dq":
                stack.pop(); opened.pop()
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
            if inside is not None and command[i + 1] in _GATE_PUNCT_CHARS:
                out.append(_WORD_MARK)
            out.append(command[i:i + 2]); i += 2; escaped_to = i; continue
        if inside is not None and c == "`":
            text, i = _backtick_end(command, i)
            out.append("$(" + _normalize_newlines_quote_aware(text, inside) + ")"); continue
        if inside is not None and c in "'\"" and (m := _QUOTED_OPERATOR_RE.match(command, i)):
            out.append(c + _WORD_MARK + m.group(0)[1:]); i = m.end(); continue
        if command.startswith("$'", i):
            # ANSI-C quoting `$'...'`: backslash escapes inside, so `$'\''` is ONE quote
            # char — modelled so it cannot invert the quote state.
            j = i + 2
            while j < n and command[j] != "'":
                j += 2 if command[j] == "\\" else 1
            j = min(j + 1, n)
            if inside is not None and command[j - 1] == "'" and j > i + 2:
                out.append(_WORD_MARK + shlex.quote(_ansi_c(command[i + 2:j - 1]).translate(_FORGED_MARKS)))
            else:
                out.append(command[i:j])
            i = j; continue
        if c == "'":
            # single-quote: literal; only `'` ends it (backslash NOT special in POSIX).
            # An UNCLOSED quote copies the rest verbatim (fail-closed: merges segments).
            j = command.find("'", i + 1)
            j = n if j == -1 else j + 1
            out.append(command[i:j]); i = j; continue
        if c == '"':
            out.append(c); stack.append("dq"); i += 1; opened.append((i, 0)); continue
        if command.startswith("$((", i) or command.startswith("((", i):
            # Arithmetic: two ordinary paren frames (each closes on `)`, newlines are
            # handled as in any frame), tagged so `<<` inside is a SHIFT, never a heredoc.
            k = 3 if c == "$" else 2
            out.append(command[i:i + k]); stack += ["arith", "arith"]; opened += [(i, 0)] * 2; i += k; continue
        if command.startswith("$(", i):
            out.append("$("); stack.append("cmd"); i += 2; opened.append((i, 0)); continue
        if c == "(":
            array = inside is not None and _ARRAY_NAME_RE.search(command, max(0, i - 200), i)
            out.append(" ; : " if array else c)
            stack.append("array" if array else "cmd"); i += 1; opened.append((i, 0)); continue
        if c == ")" and ctx == "array":
            out.append(" ; "); stack.pop(); opened.pop(); i += 1; continue
        if c == ")" and ctx in ("cmd", "arith"):
            out.append(c); stack.pop()
            start, at = opened.pop()
            if inside is not None and ctx == "cmd" and stack[-1] in ("dq", "body"):
                inside.substitutions.append(command[start:i])
                out[at:] = [inside.keep("".join(out[at:]))]
            i += 1; continue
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
        if c in "<>" and "arith" not in stack and _redirect_glued_to_word(command, i):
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
                number = ""
                if inside is not None:
                    number = f"{_BODY_MARK}{len(inside.bodies)}"
                    inside.bodies.append(("", m.group("bare") is not None))
                pending.append((word, bool(m.group("dash")), len(inside.bodies) - 1 if inside else -1))
                # Glue `<< EOF` → `<<EOF` so the token walker skips it as ONE
                # self-contained redirect (its delimiter is never a pathspec).
                out.append("<<" + (m.group("dash") or "") + m.group("delim") + number)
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
                for word, strip_tabs, number in pending:
                    k = i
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
                    if inside is not None:
                        inside.bodies[number] = (command[i:k], inside.bodies[number][1])
                    i = found
                    out.append(_sep())
                pending = []
            continue
        out.append(c)
        i += 1
    if inside is not None and "array" in stack:
        inside.open_array = True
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
    """True iff any shell segment of *command* is a `git commit`. Uses the QUOTE-AWARE
    newline→';' normalization (so a newline inside a quoted `-m` value is NOT a false
    separator), glued-';' resplit, and separator-split. Fail-safe: unparseable input →
    substring fallback (only a real `git commit` token pattern)."""
    normalized = _normalize_newlines_quote_aware(command)
    try:
        all_tokens = shlex.split(normalized)
    except ValueError:
        # Substring check on the NORMALIZED text with the separators it inserted
        # removed: only heredoc bodies with a found terminator are gone (stdin data),
        # so a body that merely MENTIONS `git commit` cannot make a non-commit
        # look like one, and no inserted separator can split a real `git … commit`.
        return bool(re.search(r"\bgit\b[^;&|]*\bcommit\b",
                              normalized.replace(" ; ", " ")))
    if not all_tokens:
        return False
    _resplit: list[str] = []
    for tok in all_tokens:
        if ";" in tok and tok != ";":
            parts = tok.split(";")
            for idx, p in enumerate(parts):
                if p:
                    _resplit.append(p)
                if idx < len(parts) - 1:
                    _resplit.append(";")
        else:
            _resplit.append(tok)
    all_tokens = _resplit
    _SEPARATORS = {";", "&&", "||", "|", "&"}
    segments: list[list[str]] = []
    current: list[str] = []
    for tok in all_tokens:
        if tok in _SEPARATORS:
            if current:
                segments.append(current)
            current = []
        else:
            current.append(tok)
    if current:
        segments.append(current)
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
# Shells whose `-c STRING` is classified like the outer command (csh / tcsh / fish
# take -c too).
_SHELL_INTERPRETERS = SHELLS


def _gate_shell_segments(
    command: str, seps: "list[str] | None" = None,
) -> "list[list[str]] | None":
    """Split *command* into simple-command token lists, or None if unparseable.

    Heredoc bodies are dropped and unquoted newlines become separators
    (_normalize_newlines_quote_aware). Backticks become separators so a
    `` `cmd` `` substitution is scanned as its own segment. A POSIX shlex with
    punctuation_chars splits `;` `&&` `||` `|` `(` `)` off words the way bash does,
    so `$(pytest)` and `a;pytest` expose pytest as a command word. A quoted or escaped
    operator is a word (`find . \\( -name a \\) -exec b \\;` is one command), and the elements
    of an array (`x=(sudo git)`) are words, a substitution among them a command. Redirect operators
    (`>`, `2>`, `>&`, `<<`) are dropped together with their target, and so is the file
    descriptor number written against one (`2>/dev/null`, `2>&1`): it is part of the
    operator, never a word of the command (`echo 2 > f` keeps its `2`).

    When *seps* is a list it receives, per returned segment, the concatenated
    separator tokens that PRECEDE it ("" for the first; e.g. ");" or "&&(") — the
    cd/pushd chain tracking reads them.

    Each predicate of a gate splits the same command again, so the split is cached per
    command text (_split_segments); every call gets its own lists."""
    split = _split_segments(command)
    if split is None:
        return None
    if seps is not None:
        seps.extend(split.seps)
    return [list(seg) for seg in split.segments]


class _OneWord(str):
    """A word whose every ``$`` stands in double quotes: whatever they give, it stays one."""


class _Split(NamedTuple):
    """One command line as _split_segments reads it; the tuples are per segment."""
    segments: "tuple[tuple[str, ...], ...]"
    seps: "tuple[str, ...]"                    # the separators before it
    writes: "tuple[tuple[str, ...], ...]"      # the files its redirects write: ``> f``, ``>> f``
    stdin: "tuple[tuple[str, ...], ...]"       # its heredoc bodies and here-strings
    reads: "tuple[tuple[str, ...], ...]"       # the files its ``<`` redirects read
    bare_writes: "tuple[str, ...]"             # writes of no command or a group: ``> f``, ``( … ) > f``
    substitutions: "tuple[str, ...]"           # of the line: in double quotes, in expanded bodies
    bare_stdin: "tuple[str, ...]"              # read by no command here: ``$(which sh) <<E``
    arithmetic: "frozenset[int]"               # the segments a ``((`` opens that ``))`` closes


#: the shell's operators in a run of punctuation (shlex gives ``);(`` as one token)
_OPERATOR_RE = re.compile(r"&&|\|\||\|&|;;|<<<|<<|<>|<&|&>>|&>|>>|>\||>&|<\(|>\(|[;&|()<>]")
#: the operators that write a file, as the pattern list writes them
_WRITE_OPERATORS = {">": "> ", ">|": "> ", "&>": "> ", ">&": "> ", ">>": ">> ", "&>>": ">> "}


@functools.lru_cache(maxsize=32)
def _split_segments(command: str) -> "_Split | None":
    """_gate_shell_segments' split, with what each segment writes to and reads. An error in
    it reads as "does not parse", which every rule judges as text (_read_command)."""
    try:
        return _split_text(command.translate(_FORGED_MARKS))
    except Exception:  # noqa: BLE001 — a hook that raises is skipped: the command would run
        logger.exception("command splitter failed; the command is judged as text")
        return None


def _split_text(command: str) -> "_Split | None":
    seps: list[str] = []
    inside = _Inside()
    normalized = _drop_redirect_fds(
        _normalize_newlines_quote_aware(command, inside).replace("`", " ; "))
    try:
        lex = shlex.shlex(normalized, posix=True, punctuation_chars=_GATE_PUNCT_CHARS)
        lex.whitespace_split = True
        tokens = list(lex)
    except ValueError:
        return None
    if inside.open_array:
        return None
    segments: list[list[str]] = []
    writes: list[tuple[str, ...]] = []
    stdin: list[tuple[str, ...]] = []
    reads: list[tuple[str, ...]] = []
    cur: list[str] = []
    out: list[str] = []
    read: list[str] = []
    files: list[str] = []
    bare: list[str] = []
    bare_read: list[str] = []
    arithmetic: "set[int]" = set()
    parens: "list[int | None]" = []      # open ones; the outer of a ``((``: the segment it opens
    pending_sep = ""

    def close() -> None:
        nonlocal cur, out, read, files, pending_sep
        if files and not cur and pending_sep.endswith("("):
            cur = ["cat", *files]        # `$(< f)` is `$(cat f)`
        if cur:
            segments.append(cur)
            seps.append(pending_sep)
            writes.append(tuple(out))
            stdin.append(tuple(read))
            reads.append(tuple(files))
            pending_sep = ""
        else:
            bare.extend(out)
            bare_read.extend(read)
        cur, out, read, files = [], [], [], []

    operator = ""                        # a redirect waiting for its file
    for tok in tokens:
        if not tok or not set(tok) <= set(_GATE_PUNCT_CHARS):
            word = inside.word(tok)
            if _WORD_MARK + "$" in tok and not re.search(rf"(?<!{_WORD_MARK})\$", tok):
                word = _OneWord(word)
            if not operator:
                cur.append(word)
            elif operator in _WRITE_OPERATORS:
                out.append(_WRITE_OPERATORS[operator] + word)
            elif operator == "<<<":
                read.append(word)
            elif operator == "<<" and _BODY_MARK in word:
                read.append(inside.bodies[int(word.rsplit(_BODY_MARK, 1)[1])][0])
            elif operator == "<":
                files.append(word)
            operator = ""
            continue
        double = re.search(r"(?<![<>])\(\($", tok)
        if double:
            close()
        for k, c in enumerate(tok):
            if c == "(":
                parens.append(len(segments) if double and k == double.start() else None)
            elif c == ")" and parens:
                parens.pop()
                if parens and parens[-1] is not None and tok[k + 1:k + 2] == ")":
                    arithmetic.add(parens[-1])       # `(( … ))`; `((a) )` is two subshells
        for op in _OPERATOR_RE.findall(tok):
            if op in _WRITE_OPERATORS or op in ("<", "<<", "<<<", "<>", "<&"):
                operator = op
            else:
                operator = ""            # `< <(…)`: the substitution, not a file
                close()
                pending_sep += op
    close()
    for body in list(inside.bodies):
        if body[1] and ("$(" in body[0] or "`" in body[0]):
            _normalize_newlines_quote_aware(body[0], inside, "body")
    return _Split(tuple(tuple(seg) for seg in segments), tuple(seps), tuple(writes), tuple(stdin),
                  tuple(reads), tuple(bare), tuple(inside.substitutions), tuple(bare_read),
                  frozenset(arithmetic))


class _Read(NamedTuple):
    """What a command runs (_read_command), all levels together."""
    # command_wrappers.program_forms of every command; a ``$`` the shell does not expand is
    # _LITERAL_DOLLAR in them
    forms: "tuple[tuple[str, ...], ...]"
    lines: "tuple[str, ...]"                   # the command lines it hands to a shell
    unread: "tuple[str, ...]"                  # the texts not read: they do not parse, or are
                                               # past the limit below; _text_forms are in forms
    writes: "tuple[str, ...]"                  # what its redirects write: ``> f``, ``>> f``
    downloads: "tuple[tuple[str, str], ...]"   # (downloader, shell) of each download a shell runs
    deep: bool                                 # there is more than is read
    filled: "tuple[tuple[str, ...], ...]"      # of forms, those _filled gave
    unfilled: "tuple[str, ...]"                # the command whose values were too many to try


class _Noted:
    """What one command writes down and may run later, and the files it runs, gathered over
    all its lines, whichever of them writes and whichever runs (_follow_names, _handed_lines)."""

    def __init__(self) -> None:
        # per variable, what it may hold (``x``), and an array's elements one by one (``x[]``)
        self.values: "dict[str, dict[str, None]]" = {"SHELL": {"sh": None}}
        self.texts: "dict[str, None]" = {}                         # heredocs, here-strings, what is printed
        self.files: "dict[str, dict[str, None]]" = {}              # per file name, what is written to it
        self.run: "set[str]" = set()                               # the names of the files run ...
        self.named: "set[str]" = set()                             # ... and `$f` that is a program
        self.followed = 0                                          # values read so far, for the bound
        self.filled: "list[list[str]]" = []                        # the forms _filled gave
        self.unfilled: list[str] = []                              # what it had no room left for
        # characters it may still write, for a program a rule may be about or that may launch
        # one, and for any other (`for f in …; do echo $f; done`): that takes none of the first
        self.room = {True: 2_000_000, False: 200_000}

    def held(self, one: "re.Match[str]") -> list[str]:
        """What the variable *one* (_ONE_VARIABLE_RE) may hold, as far as the command says."""
        index = one.group(3) not in (None, "", "@", "*")
        return list((index and self.values.get(f"{one.group(2)}[]")) or self.values.get(one.group(2), ()))

    def all(self) -> list[str]:
        """Every one of them; not one that is a bare ``$x`` or a value ``$(…)``, which is no
        text the command wrote. A heredoc (it ends in a newline) is, whatever it holds."""
        files = (texts for n, texts in self.files.items() if not n.isdigit())       # `>&2` is no file
        return [t for texts in (self.texts, *self.values.values(), *files) for t in texts
                if _ONE_VARIABLE_RE.fullmatch(t.strip()) is None
                and (not _expands(t) or re.search(r"[\s;&|<>]", _collapsed(t)))]

    def scripts(self) -> list[str]:
        """The texts of the files the command writes and runs. One run by a variable or a glob
        may be any of them; ``cat > "$f"; "$f"`` is the same word, so that file."""
        any_file = any(c in name for name in self.run for c in "$*?`")
        return [t for n, texts in self.files.items()
                if any_file or n in self.run or re.sub("[{}]", "", n) in self.named for t in texts]


#: the command lines read for one command, at any depth: far past any real one, a bound on
#: the work
_READ_LINES = 500
_DOWNLOADERS = frozenset({"curl", "wget"})
#: programs that print their words: what they feed a shell is written in the command
_PRINTERS = frozenset({"echo", "printf"})


def _readings(text: str) -> list[str]:
    """*text* as the rules read one no shell grammar could be read from; what any reading
    shows counts. With quotes and backslashes as breaks (``echo 'sudo ls``); with them dropped
    (``s'u'do ls``); and dropped after each ``$'…'`` is written as the characters it stands
    for. That one only adds: where a quote opens cannot be told here, so the others keep the
    text as it is, and a decoded separator or blank separates nothing."""
    def inert(chars: str) -> str:
        return re.sub(r"[\s;&|(){}<>`]", "_", chars)

    # `$'…'` from the first `$'` on, and from each one that no word ends with (`'a$'` does)
    decoded = [re.sub(opens + r"\$'((?:[^'\\]|\\.)*)'", lambda m: inert(_ansi_c(m.group(1))), text, flags=re.S)
               for opens in ("", r"(?<![\w$])")]
    # a separator inside a quoted word ends no command, and a line that ends in a pipe goes on
    whole = re.sub(r"'[^'\n]*'|\"[^\"\n]*\"", lambda m: inert(m.group(0)), re.sub(r"\|\s*[\n;]", "| ", text))
    return [re.sub(r"['\"\\]", "\n", text),
            *(re.sub(r"['\"\\]", "", t) for t in dict.fromkeys((text, *decoded, whole)))]


_SHELL_WORD_RE = re.compile(r"(?<![\w.-])(" + "|".join(sorted(SHELLS, key=len, reverse=True)) + r")(?![\w.-])")
_DOWNLOADER_WORD_RE = re.compile(r"(?<![\w.-])(curl|wget)(?![\w.-])")


def _text_forms(text: str) -> "tuple[list[list[str]], list[str], list[tuple[str, str]]]":
    """``(forms, writes, downloads)`` of a text no shell grammar could be read from: its
    pieces between separators and parentheses, each read as a command (_readings). It takes
    quoted words for commands too, so it is only for a text nothing else can judge."""
    forms: list[list[str]] = []
    writes: list[str] = []
    downloads: list[tuple[str, str]] = []
    for reading in _readings(text):
        for piece in re.split(r"[\n;&|(){}`]+", reading):
            forms += program_forms(piece.replace("$", " ").split())
        writes += ["> " + m for m in re.findall(r"(?<!>)>\|?\s*([^\s;&|<>]+)", reading)]
    # a quote may stand between the two (`curl 'u' | sh`): not in the reading it breaks
    for line in [ln for reading in _readings(text)[1:] for ln in re.split(r"[\n;]", reading)]:
        loader = None
        for part in line.split("|"):
            shell = _SHELL_WORD_RE.search(part) if loader else None
            if shell:
                downloads.append((loader, shell.group(1)))
            found = _DOWNLOADER_WORD_RE.search(part)
            loader = found.group(1) if found else loader
    return forms, writes, downloads


@functools.lru_cache(maxsize=32)
def _read_command(command: str) -> "_Read":
    """THE reader of "what does this command run": every place a program stands in it, however
    it is launched. Each rule about a program asks it, so one a launcher runs gets the answer
    of the plain one, and a word that is data gets none.

    Read are each simple command from each place a program stands (program_forms) and, the
    same way, each command line it hands to a shell (_handed_lines), whatever the depth, up
    to _READ_LINES. A program named by an expansion (``$SHELL x.sh``, ``$x``, ``$(cat f)``) is
    what the command says it stands for; when it does not say, it may run whatever the command
    wrote down before (_follow_names). A variable among the arguments is its value where the
    command gives one (_filled), and a file any line writes and any line runs is read as one
    more line (_Noted.scripts). A text that does not parse, that is past that, or on
    which a step here fails, is read by _text_forms: this never raises for a command, because a
    hook that raises is skipped and the command would run unjudged."""
    forms: "dict[tuple[str, ...], None]" = {}
    lines: "dict[str, None]" = {}
    unread: list[str] = []
    writes: list[str] = []
    downloads: "dict[tuple[str, str], None]" = {}
    deep = unknown = False
    noted = _Noted()
    level = [command]
    while level:
        handed: list[str] = []
        for text in level:
            try:
                split = None if deep else _split_segments(_mask_literal_dollars(text))
                if split is not None:
                    of = [program_forms(words) for words in _whole_commands(split.segments, split.seps)]
                    named, unread_name = _follow_names(split, of, noted)
                    ran = _run_downloads(split, of)
                    more = [*named, *_handed_lines(split, of, noted)]
                    unknown = unknown or unread_name
            except Exception:  # noqa: BLE001 — see the docstring
                logger.exception("command reader failed; the command is judged as text")
                split = None
            if split is None:
                unread.append(text)
                found, wrote, ran = _text_forms(_normalize_newlines_quote_aware(text))
                forms.update((tuple(f), None) for f in found)
                writes += wrote
            else:
                forms.update((tuple(f), None) for fs in of for f in fs)
                writes += [*split.bare_writes, *(w for ws in split.writes for w in ws)]
                handed += more
            downloads.update(dict.fromkeys(ran))
        handed += noted.scripts()
        if unknown:                      # a program nothing here names may run any of it
            handed += noted.all()
        level = []
        for line in dict.fromkeys(handed):
            line = line.replace(_LITERAL_DOLLAR, "$").strip()     # the inner shell expands it
            if line and line not in lines and line != command:
                lines[line] = None
                level.append(line)
        deep = len(lines) > _READ_LINES
    return _Read(tuple(forms), tuple(lines), tuple(unread), tuple(writes), tuple(downloads), deep,
                 tuple(map(tuple, noted.filled)), tuple(noted.unfilled))


def _whole_commands(segments: "Sequence[Sequence[str]]", seps: "Sequence[str]") -> list[list[str]]:
    """The words of each segment's command: a segment that only goes on after a substitution
    (``echo $(date) sudo ls`` is split into ``echo $``, ``date`` and ``sudo ls``) with the
    words before it, so its first word is not taken for a program."""
    out: list[list[str]] = []
    opened: "list[int | None]" = []              # per open parenthesis: the command it is a word of
    for i, (seg, sep) in enumerate(zip(segments, seps)):
        outer: "int | None" = None
        for op in _OPERATOR_RE.findall(sep):
            if op in ("(", "<(", ">("):
                word = i and (op != "(" or segments[i - 1][-1].endswith("$"))
                opened.append(i - 1 if word else None)
                outer = None
            elif op == ")":
                outer = opened.pop() if opened else None
            else:
                outer = None
        out.append([*(out[outer] if outer is not None else ()), *seg])
    return out


#: builtins that may set a variable an argument names, to something not in the text: ``read x``
_MAY_BIND = _SHELL_BUILTINS - _SAFE_BUILTINS - _DECLARATION_BUILTINS
#: one variable and nothing else: ``$x``, ``${x}``, ``${x[@]}``, ``$@``
_ONE_VARIABLE_RE = re.compile(r"\$(\{)?(\w+|[@*])(?:\[([^\[\]]*)\])?(?(1)\})")
#: ``${x:-word}``, ``${x:=word}``: the variable, the word (it may be another ``${…}``)
_DEFAULT_RE = re.compile(r"\$\{(\w+):?[-=](.*)\}", re.S)
#: ``${x:=word}`` anywhere in a command sets x
_SETS_DEFAULT_RE = re.compile(r"\$\{(\w+):?=([^{}]*)\}")
#: a substitution, with the last word in it: ``$(echo git)`` most likely gives ``git``
_LAST_WORD_RE = re.compile(r"\$\((?:.*\s)?([\w./-]+)\s*\)", re.S)
#: ... one that looks a program up gives that program
_LOOKED_UP_RE = re.compile(r"\$\(\s*(?:which|command -v|type -P)\s+([\w./-]+)(?:\s+2>\s*/dev/null)?\s*\)")


def _collapsed(text: str) -> str:
    """*text* with what stands inside its braces and parentheses left out: ``$(cat /a/b)`` is ``$``."""
    for _ in range(8):                                   # nested ones, the inner first
        text, found = re.subn(r"\{[^{}]*\}|\([^()]*\)", "", text)
        if not found:
            break
    return text


def _expands(word: str) -> bool:
    """The program *word* names is known only once the shell expands it: ``$x``, ``/bin/$x``,
    ``$(which sh)``. Not ``$D/run.sh``, which names it, nor the backend program's variable."""
    return "$" in word and word not in _BACKEND_REFS and not _ASSIGN_WORD_RE.match(word) \
        and "$" in os.path.basename(_collapsed(word))


def _may_be_listed(program: str) -> bool:
    """A rule may be about *program* (a name or a path), or it may launch one a rule is about."""
    name = os.path.basename(program)
    return name not in _PLAIN or name in ("git", "rm", "mv") or name in _PUBLISHERS or name in RUN_ANOTHER \
        or any(p.split()[0] == name for p in _PROGRAM_PATTERNS) or any(c.program == name for c in _remote_clis())


def _filled(form: "list[str]", noted: _Noted) -> "list[list[str]]":
    """What *form* runs once the variables among its arguments are the values the command gives
    them (``A='push --force'; git $A``), one choice of values at a time, put in as the shell
    does: one word inside double quotes (_OneWord), else split at blanks. A variable whose value
    is not in the text (``read``, ``$(…)``, one set elsewhere) stays as it is. A variable is
    filled in once, so one that holds itself ends. All of a command's values together write at
    most noted.room characters, so no chain of variables grows past it; a program a rule may be
    about that needs more goes to noted.unfilled, and the person is asked."""
    listed = _may_be_listed(form[0])
    # after an assignment stands the command, a form of its own
    if _ASSIGN_WORD_RE.match(form[0]) or not noted.room[listed] or not _ONE_VARIABLE_RE.search(" ".join(form[1:])):
        return []
    out: "list[list[str]]" = []
    todo = [(form[1:], frozenset[str]())]
    while todo:
        words, done = todo.pop()
        for one in (m for w in words if "$" in w for m in _ONE_VARIABLE_RE.finditer(w)):
            texts = [] if one.group(0) in done else [
                t for t in (_collapsed(t) if "$(" in t else t for t in noted.held(one)) if t.strip() != "$"]
            if texts:
                break
        else:
            out += program_forms([form[0], *words]) if done else []
            continue
        name = one.group(0)
        array = one.group(3) is not None or one.group(2) in ("@", "*")
        uses = sum(w.count(name) for w in words)
        for text in texts:
            size = 400 + sum(map(len, words)) + uses * len(text)      # a form costs time too
            if size > noted.room[listed]:
                noted.room[listed] = 0
                noted.unfilled += [" ".join(form)] if listed else []
                return out
            noted.room[listed] -= size
            put: list[str] = []
            for w in words:
                value = _ONE_VARIABLE_RE.sub(lambda m: text if m.group(0) == name else m.group(0), w)
                if value == w:
                    put.append(w)
                elif array:
                    try:
                        put += map(type(w), shlex.split(value))
                    except ValueError:                   # a quote of its own beside the array
                        put += value.split()
                else:
                    put += [_OneWord(value)] if isinstance(w, _OneWord) else value.split()
            todo.append((put, done | {name}))
    return out


def _follow_names(split: "_Split", forms: "list[list[list[str]]]",
                  noted: _Noted) -> "tuple[list[str], bool]":
    """Read the programs of *split* that an expansion names (_expands) as what they stand for:
    each value the command gives the variable (``x=…``, ``for x in …``, ``set -- …``) adds its
    forms to *forms*, and so does each value of a variable among a program's arguments
    (_filled). Returns the programs' values as command lines (``eval "$x"`` runs all of one),
    and whether some program stays unknown: a variable the command does not set, or sets from
    what is not in its text (a substitution, ``read``). What *split* itself writes down
    goes into *noted*. Forms are only added, so an answer only gets stricter."""
    noted.texts.update(dict.fromkeys(t for texts in (*split.stdin, split.bare_stdin) for t in texts))
    segments, seps = [list(s) for s in split.segments], list(split.seps)
    piped = {j for i in range(1, len(seps)) if _is_pipe(seps[i]) and not _is_pipe("".join(seps[i + 1:i + 2]))
             for j in _feeding_segments(segments, seps, i)}
    depth = 0
    opened: list[str] = []                               # per segment: the last `$(…)` that is a program
    for i, fs in enumerate(forms):
        opened += opened[-1:] or ["$"]
        depth += seps[i].count("(") - seps[i].count(")")
        for f in fs:
            if os.path.basename(f[0]) in _PRINTERS and (i in piped or depth > 0 or f[1:2] == ["-v"]):
                noted.texts.update(dict.fromkeys(_printed(f[1:])))     # not what only reaches the screen
            values: "list[tuple[str, str]]" = []
            after = split.segments[i + 1] if i + 1 < len(forms) else ()
            looked_up = "$"
            if after and seps[i + 1].startswith("("):
                more = i + 2 < len(seps) and not seps[i + 2].startswith(")")     # `$(a || b)`
                looked_up = f"$({' '.join(after)}{' |' if more else ''})"
            if f == ["$"]:
                opened[i] = looked_up
            if f[0] in ("for", "select"):
                for w in f[3:]:                                     # `for c in "${x[@]}"`: each element
                    one = _ONE_VARIABLE_RE.fullmatch(w)
                    values += [(f[1], e) for e in noted.values.get(f"{one.group(2)}[]", ())] if one else []
                    values.append((f[1], w))
            elif f[0] == "set" and f[1:2] and (f[1] == "--" or f[1][0] not in "-+"):
                args = f[1 + (f[1] == "--"):]
                values = [("@", shlex.join(args)), ("*", shlex.join(args)),
                          *((str(k), w) for k, w in enumerate(args, 1)), *(("@[]", w) for w in args)]
            elif f[0] in _MAY_BIND:
                values = [(w, "$") for w in f[1:] if w.isidentifier()]
            if any("${" in w for w in f):
                values += _SETS_DEFAULT_RE.findall(" ".join(f))
            for w in f[1:] if f[0] in _DECLARATION_BUILTINS else f:
                m = _ASSIGN_WORD_RE.match(w)
                if m is None and not w.startswith("-"):
                    break
                if m is None:
                    continue
                name, _index, plus, value = m.groups()
                if value == "$":
                    value = looked_up
                elif not value and after[:1] == (":",):
                    elements = [re.sub(r"^\[[^\]]*\]=", "", e) for e in after[1:]]
                    value = " " + shlex.join(elements)                      # `x=(a b)`, `x+=(c)`
                    values += [(f"{name}[]", e) for e in elements]
                if plus and noted.values.get(name):
                    noted.values[name] = {before + value: None for before in noted.values[name]}
                else:
                    values.append((name, value))
            for name, value in values:
                noted.values.setdefault(name, {})[value.replace(_LITERAL_DOLLAR, "$")] = None
    lines: list[str] = []
    filled: "set[int]" = set()                           # the forms _filled gave
    unknown = in_test = False
    for i, fs in enumerate(forms):
        in_test = in_test or any(f[0] == "[[" for f in fs)
        if in_test:                                      # `[[ -n $a && $b == c ]]` runs neither
            in_test = "]]" not in split.segments[i]
            continue
        for f in fs:                                     # grows: a value may start with a variable
            if f[0].startswith("${") and f[0].count("{") > f[0].count("}"):
                # `${x:-git push} -f`: the splitter breaks the default at its blanks
                end = next((k for k in range(1, len(f)) if "}" in f[k]), 0)
                f = [" ".join(f[:end + 1]), *f[end + 1:]]
            if not _expands(f[0]):
                if id(f) not in filled:                  # each is filled in once: `A="$A x"` ends
                    more = [g for g in _filled(f, noted) if g not in fs]
                    filled.update(map(id, more))
                    noted.filled += more
                    fs += more
                continue
            word = opened[i] if f[0] == "$" else f[0]
            one, default = _ONE_VARIABLE_RE.fullmatch(word), _DEFAULT_RE.fullmatch(word)
            looked_up, last = _LOOKED_UP_RE.fullmatch(word), _LAST_WORD_RE.fullmatch(word)
            texts = [m.group(1) for m in (looked_up or last,) if m]
            if one:
                texts = noted.held(one)
            elif default:
                texts = [*noted.values.get(default.group(1), ()), default.group(2).strip("'\"")]
            if i in split.arithmetic and all("$" in t for t in texts):
                continue                                 # `$(( $n + 1 ))`: a number
            noted.followed += len(texts)
            if noted.followed > _READ_LINES:
                texts = []
            if not (one or looked_up) or not texts or (f == ["$"] and split.bare_stdin):
                unknown = True
                script = _script_of(f)[0]                # it may be a shell: `$X -c LINE`
                lines += [script] if script else []
            for text in texts:
                words = [text] if text.startswith("$(") else text.split()
                if len(words) > 1 or "$(" in text or os.path.basename(text) in SHELLS:     # else its form does
                    lines.append(" ".join([text, *map(shlex.quote, f[1:])]))
                fs += [g for g in program_forms([*words, *f[1:]]) if g not in fs]
    return lines, unknown


def _script_of(words: "list[str]") -> "tuple[str | None, bool]":
    """``(the STRING, whether it reads its script from stdin)`` of a shell call *words*:
    ``sh -c STRING ARG0 ARG1 …`` with ``$1`` / ``$@`` replaced by the ARGs, so ``sh -c 'rm
    "$1"' _ f`` is ``rm f``."""
    parts = _shell_c_parts(words[1:])
    if parts is None:
        return None, _reads_script_from_stdin(words) == "shell" or _shell_reads_stdin(words[1:])
    script, positional = parts
    script = script.replace(_LITERAL_DOLLAR, "$")    # this shell expands it
    args = positional[1:]                        # positional[0] is $0

    def _sub(m: "re.Match[str]") -> str:
        key = m.group(1) or m.group(3)
        if key in ("@", "*"):                    # `${@:2}`: from the second on (`:N:M` too)
            return " ".join(shlex.quote(a) for a in positional[_word_number(m.group(2) or "1"):])
        idx = _word_number(key)
        if idx == 0:
            return shlex.quote(positional[0]) if positional else ""
        return shlex.quote(args[idx - 1]) if idx <= len(args) else ""

    return _POSITIONAL_RE.sub(_sub, script), False


def _script_operand(args: "list[str]") -> list[str]:
    """The script file of a shell call that has one (``bash -o errexit f``), in a list."""
    i = 0
    while i < len(args) and len(args[i]) > 1 and args[i][0] in "-+" and args[i] != "--":
        flags = args[i]
        i += 2 if flags in _SHELL_VALUE_OPTS else 1
        if not flags.startswith("--"):
            i += sum(1 for ch in flags[1:] if ch in "oO")
    return [a for a in args[i:] if a != "--"][:1]


def _upstream(split: "_Split", i: int) -> list[int]:
    """The segments whose output segment *i* may read: what is piped or substituted into it
    (_feeding_segments), into the ``tee`` it hangs off (``tee >(sh)``), or into a loop or
    group it is in (``… | while read l; do sh; done``)."""
    segments, seps = [list(s) for s in split.segments], list(split.seps)
    out = _feeding_segments(segments, seps, i)
    if ">(" in seps[i] and i:
        out += [i - 1, *_feeding_segments(segments, seps, i - 1)]
    depth = 0
    for j in range(i, -1, -1):
        first = segments[j][0]
        depth += (first in _GROUP_CLOSE) + (seps[j + 1].count(")") if j < i else 0)
        if first in _GROUP_OPEN or "(" in seps[j]:
            if depth == 0 and _is_pipe(seps[j]):
                out += _feeding_segments(segments, seps, j)
            depth = max(0, depth - 1)
    return out


def _printed(words: "list[str]") -> list[str]:
    """The command lines *words* of ``echo`` / ``printf`` may be to a shell that reads them:
    all as one line, and each that is a line of its own."""
    return [" ".join(words), *(w for w in words if any(c.isspace() for c in w))]


def _files_shown_by(split: "_Split") -> list[str]:
    """The files whose text a command line runs: those a substitution that stands as a command
    in it may read (``eval "cd x; $(cat f | head -1)"``, ``sh -c "$(< f)"``)."""
    out: list[str] = []
    inside = 0                                   # parentheses open since such a substitution
    for i, seg in enumerate(split.segments):
        opened = split.seps[i].count("(") - split.seps[i].count(")")
        if inside:
            inside = max(0, inside + opened)
        elif i and split.segments[i - 1] == ("$",) and split.seps[i].startswith("("):
            inside = opened
        if inside:
            out += [*split.reads[i], *(w for w in seg[1:] if not w.startswith("-"))]
    return out


def _handed_lines(split: "_Split", forms: "list[list[list[str]]]", noted: _Noted) -> list[str]:
    """The command lines *split*'s commands hand to a shell, as far as its text shows them:
    ``sh -c`` strings, ``eval`` and the launchers that take a line (shell_lines); what a
    shell reads from stdin (its heredoc or here-string, what ``echo`` / ``printf`` or a
    heredoc pipes into it), what those give ``xargs``; substitutions inside double quotes. A
    heredoc any other program reads is data. *noted* gathers what is written to files and the
    files that run (``sh f``, ``./f``, ``. f``, ``sh < f``, ``cat f | sh``): another line of
    the command may be the one that runs what this one writes (_Noted.scripts)."""
    out = list(split.substitutions)
    written: "dict[str, list[str]]" = {}
    grouped = [w.split(" ", 1)[1] for w in split.bare_writes]
    run: list[str] = []

    def printed(i: int) -> list[str]:
        return [ln for f in forms[i] if os.path.basename(f[0]) in _PRINTERS for ln in _printed(f[1:])]

    def files(i: int) -> list[str]:                # what segment i may read: `cat f`, `head -9 f`
        return [*split.reads[i], *(a for f in forms[i][:1] if os.path.basename(f[0]) not in _PRINTERS
                                   for a in f[1:] if not a.startswith("-"))]

    def fed(i: int) -> list[str]:
        lines = []
        for j in dict.fromkeys(_upstream(split, i)):
            lines += [*split.stdin[j], *printed(j)]
        return lines

    for i, fs in enumerate(forms):
        programs = [os.path.basename(f[0]) for f in fs]
        reads = False
        for f, name in zip(fs, programs):
            out += shell_lines(f)
            if name in SHELLS:
                script, stdin = _script_of(f)
                reads = reads or stdin
                if script is not None:
                    out.append(script)
                elif not stdin:
                    run += _script_operand(f[1:])
            elif name in ("source", "."):
                run += f[1:2]
                reads = reads or f[1:2] in (["/dev/stdin"], ["$"]) or (
                    i + 1 < len(forms) and "<(" in split.seps[i + 1])
            elif name in ELSEWHERE:              # a script for a shell there
                reads = reads or name in ("ssh", "mosh") or any(os.path.basename(a) in SHELLS for a in f[1:])
            elif "/" in f[0] and "=" not in f[0]:
                run.append(f[0])
            elif _expands(f[0]):
                noted.named.add(re.sub("[{}]", "", f[0]))
            if f[-1] == "$" and (len(f) == 1 or name == "eval") and i + 1 < len(forms) \
                    and split.seps[i + 1].startswith("("):
                run += files(i + 1)              # `$(cat f)` is the command
                out += printed(i + 1)            # ... and so is `$(echo ls)`
        if reads:
            out += [*split.stdin[i], *fed(i)]
            run += [*split.reads[i], *(name for j in _upstream(split, i) for name in files(j))]
        elif "xargs" in programs or "gxargs" in programs:
            k = programs.index("xargs" if "xargs" in programs else "gxargs")
            command = " ".join(shlex.quote(w) for w in (fs[k + 1] if k + 1 < len(fs) else []))
            shell = any(p in SHELLS for p in programs)
            for line in fed(i):
                out.append(f"{command} {line}")
                out += [line] if shell else []
        targets = [*(w.split(" ", 1)[1] for w in split.writes[i]), *(a for f in fs if os.path.basename(f[0]) == "tee" for a in f[1:]
                                       if not a.startswith("-"))]
        if targets and split.segments[i][0] in _GROUP_CLOSE:
            grouped += targets
        elif targets:
            for t in targets:
                written.setdefault(os.path.basename(t), []).extend([*split.stdin[i], *fed(i), *printed(i)])
    for t in grouped:                            # `{ echo …; } > f`: any of what is printed
        for i in range(len(forms)):
            written.setdefault(os.path.basename(t), []).extend([*split.stdin[i], *printed(i)])
    for n, content in written.items():
        # `F=x.sh; cat > $F; sh x.sh`: by the names the variable gives too, read as `sh $F`
        for name in (n, *(os.path.basename(f[1]) for f in _filled(["sh", n], noted) if len(f) > 1)):
            noted.files.setdefault(name, {}).update(dict.fromkeys(content))
    noted.run.update(map(os.path.basename, [*run, *_files_shown_by(split)]))
    return out


def _has_stdin_shell(script: str) -> bool:
    """A shell in *script* reads its own script from stdin."""
    split = _split_segments(script)
    return split is None or any(os.path.basename(f[0]) in SHELLS and _script_of(f)[1]
                                for seg in split.segments for f in program_forms(list(seg)))


def _run_downloads(split: "_Split", forms: "list[list[list[str]]]") -> list[tuple[str, str]]:
    """``(downloader, shell)`` for each download of *split* that goes straight into a shell:
    ``curl … | sh`` through whatever stands between (``| tee f |``, ``| sudo bash -s``, ``|
    bash -c 'cat | sh'``), ``sh <(curl …)``, ``sh < <(curl …)``, and a substitution that is
    itself the command (``$(curl …)``, ``eval $(curl …)``; in a string a shell is handed, ``sh
    -c "$(curl …)"``, _read_command reads that line). A download saved to a file is not one:
    the approval list names the download a shell runs at once."""
    where = {i: name for i, fs in enumerate(forms) for f in fs
             for name in [os.path.basename(f[0])] if name in _DOWNLOADERS}
    if not where:
        return []
    out = []
    for i, fs in enumerate(forms):
        for f in fs:
            name = os.path.basename(f[0])
            substituted = i + 1 < len(forms) and "<(" in split.seps[i + 1]
            if name in SHELLS:
                script, stdin = _script_of(f)
                if stdin or substituted or (script is not None and _is_pipe(split.seps[i])
                                            and _has_stdin_shell(script)):
                    out += [(where[j], name) for j in _upstream(split, i) if j in where]
            elif name in ("source", ".") and (substituted or f[1:2] == ["/dev/stdin"]):
                out += [(where[j], "sh") for j in _upstream(split, i) if j in where]
            elif f[-1] == "$" and (len(f) == 1 or name == "eval") and i + 1 in where \
                    and split.seps[i + 1].startswith("("):
                out.append((where[i + 1], "sh"))
    return out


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


# Modules inline / stdin code may import and still be unable to start a process or load
# other code: text, files, data. Anything else (subprocess, os, pty, runpy, importlib,
# pytest, a project module whose import runs code, ...) counts as able to run tests.
_INERT_IMPORTS = frozenset({"pathlib", "json", "re", "textwrap", "difflib", "string",
                            "collections", "itertools", "functools", "typing", "math",
                            "datetime", "time", "hashlib", "base64", "unicodedata",
                            "dataclasses", "enum", "copy", "pprint", "fnmatch", "glob",
                            "shlex", "tomllib", "csv", "io", "__future__"})
_IMPORT_RE = re.compile(r"\bimport\s+([\w.]+(?:\s*,\s*[\w.]+)*)|\bfrom\s+([\w.]+)\s+import\b")
_DYNAMIC_RE = re.compile(r"(?<![.\w])(?:exec|eval|compile|__import__|getattr|globals|"
                         r"breakpoint|open_code)\s*\(|__builtins__|__loader__|__spec__")


def _code_can_execute(text: str) -> bool:
    """True when python code in *text* could start a process or load other code: an
    import outside _INERT_IMPORTS, or a dynamic-execution primitive. Judges what the
    code can DO, not what it names, so an edit script that only writes text naming the
    test runner is not a test run. Fail-closed on anything it does not recognise."""
    if _DYNAMIC_RE.search(text):
        return True
    for many, one in _IMPORT_RE.findall(text):
        for name in (many.split(",") if many else [one]):
            if name.strip().split(".")[0] not in _INERT_IMPORTS:
                return True
    return False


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
# stdin scripts: what a shell or interpreter reads from a heredoc / here-string
# ---------------------------------------------------------------------------
def _shell_reads_stdin(args: list[str]) -> bool:
    """True iff `bash|sh|zsh|dash ARGS` reads its script from stdin: no `-c`, and
    `-s` or no script operand (``-`` ends the options too; options parsed as in
    _shell_c_parts)."""
    stdin_flag = False
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--", "-"):               # `bash -`: the end of options, then stdin
            i += 1
            break
        if a in ("--rcfile", "--init-file"):
            i += 2
            continue
        if a.startswith("--"):
            i += 1
            continue
        if len(a) > 1 and a[0] in "-+":
            flags = a[1:]
            if a[0] == "-" and "c" in flags:
                return False
            stdin_flag = stdin_flag or (a[0] == "-" and "s" in flags)
            i += 1 + sum(1 for ch in flags if ch in "oO")
            continue
        break
    return stdin_flag or i >= len(args)


_HERESTRING_RE = re.compile(
    r"(?<!<)<<<[ \t]*(?:'([^']*)'|\"((?:[^\"\\]|\\.)*)\"|([^\s;&|()<>]+))")


def _stdin_bodies(text: str) -> list[str]:
    """Here-string words (`<<< WORD`) and heredoc bodies (`<<[-]WORD` … WORD) of
    *text*. Line-based and not quote-aware, so it may over-collect, which only makes
    the stdin-shell check stricter. Linear in len(text)."""
    bodies = [next((g for g in m.groups() if g is not None), "")
              for m in _HERESTRING_RE.finditer(text)]
    lines = text.split("\n")
    i = 0
    while i < len(lines):
        line = lines[i]
        i += 1
        for m in _HEREDOC_OPENER_RE.finditer(line):
            if m.start() > 0 and line[m.start() - 1] == "<":
                continue  # the tail of a `<<<` here-string
            delim = m.group("q1") or m.group("q2") or m.group("bs") or m.group("bare")
            body: list[str] = []
            while i < len(lines):
                ln = lines[i].lstrip("\t") if m.group("dash") else lines[i]
                i += 1
                if ln == delim:
                    break
                body.append(ln)
            bodies.append("\n".join(body))
    return bodies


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
# escaped by auto-backgrounding); background_command_guard only matches EXPLICIT
# backgrounding; dangerous_command_gate pattern-MATCHES, it does not PARSE.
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


def create_image_read_dedup_guard() -> Callable[..., Any]:
    """Factory: returns a PreToolUse(Read) hook that dedupes redundant image reads.

    The returned closure owns a private ``{abspath: st_mtime_ns}`` cache. Because
    ``build_hooks`` runs once per session (``prompt_builder.build_system_prompt``),
    a fresh closure per session means the cache is per-session BY CONSTRUCTION —
    it can never false-deny a different session's first read (no module-global
    mutable state, no manual session keying). Mirrors ``create_dangerous_command_gate``.

    Behavior (fail-SAFE — anything uncertain is approved, never denied):
      • non-Read tool / no file_path / non-image extension → approve
      • path cannot be stat'd (missing/permission) → approve (can't dedup what we
        can't identify; never crash, never false-deny)
      • Read carries an ``offset`` or ``limit`` param → approve. This is the
        ESCAPE VALVE: a deliberate partial/forced re-read (e.g. the agent can no
        longer see an image evicted by soft-compaction) is never blocked.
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
    _seen: dict[str, int] = {}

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

        if _seen.get(abspath) == mtime_ns:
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

        _seen[abspath] = mtime_ns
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
    return _deny(_staged_reason(hit["name"], tool_name, record["id"]))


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


def _never_unattended(read: "_Read") -> "str | None":
    """Why a command is refused where nobody can be asked, whatever it runs, or None: it runs
    ``sudo`` / ``doas``, or ``env -S``, which splits a text into a command by rules of its own
    that no reader here follows."""
    for f in read.forms:
        name = os.path.basename(f[0])
        if name in ("sudo", "doas"):
            return f"it runs as administrator ({name})"
        # an option where a program stands is env's too, after its assignments
        if re.match(r"-[iv0]*S|--s", f[0]) or (
                name in ("env", "genv") and _launch_end(list(f))[1] is not None):
            return "`env -S` splits a text into a command: write the command out"
    return None


async def unattended_refusal(command: str, cwd: str, *, shims: bool) -> "str | None":
    """Why *command* may not run where nobody can be asked, or None: what a dispatched
    task's Bash is refused on a Hive, for a command no session runs (core/hive_exec). The
    gates themselves decide, with nobody to ask, so there is one set of rules; before them,
    the actions the product reserves for the person and starting a pipeline run, which the
    dangerous command gate reads from a session's pin. *shims*: the command runs with the
    exec-time ``git`` / ``rm`` shims first on its PATH, so they judge those when it runs.
    Judged are the command and each command line it hands to a shell (``sh -c``: no shell
    reads an exec's argv, so that is how a pipe or a chain is written there), as the shared
    reader finds them (_read_command); more of them than it reads is refused. An error
    propagates: the caller runs nothing then."""
    from core import exec_shims
    from core.disk_scan_guard import disk_scan_guard
    from core.permission_manager import permission_manager
    from core.project_agent import RESERVED_ACTIONS
    gates = (disk_scan_guard,
             create_dangerous_command_gate({exec_shims.CONTEXT_KEY: shims}, "exec", permission_manager,
                                           enable_human_approval=False))
    read = _read_command(command)
    why = _never_unattended(read)
    if why:
        return why
    if read.deep:
        return "it hands more command lines to shells than are judged"
    reserved = _is_reserved_action(_command_as_run(command), RESERVED_ACTIONS)
    if reserved:
        return f"'{reserved}' is reserved for the person"
    for line in (command, *read.lines):
        if _creates_run(line):
            return "it starts a pipeline run"
        call = {"tool_name": "Bash", "tool_input": {"command": line}, "cwd": cwd}
        for gate in gates:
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
# push.default of a bare `git push`); an alias or send-pack that may push it is denied
# too (the target cannot be read). A Bash command naming the grant's file is denied: the
# grant is the person's (core/ship_policy; its other guards are deny rules). With no
# repository granted (the default) a push costs one file read and is never refused. Its
# git reads run on their own pool, bounded. When some repository is granted and the check
# of a command that runs git push cannot finish (an error, the timeout), the push is
# denied with a "try again, or ship now" reason: a push cannot be taken back. Anything
# else that goes wrong approves, as the other Bash gates fail open. Not seen, as for the
# reserved-action predicate: a push inside a subshell, `bash -c` or an interpreter.

_SHIP_SCREEN_RE = re.compile(r"push|send-pack|alias\.|ship-policy", re.IGNORECASE)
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
    """(the remote, the refspecs, every branch, tags) of ``git push`` arguments *rest*."""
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
    if remote is None and positional:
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


def _pushes_to_origin(top: str, d: str, remote: "str | None", current: "str | None") -> bool:
    if remote is None:
        remote = ((_ship_git(d, "config", "--get", f"branch.{current}.pushRemote") if current else None)
                  or _ship_git(d, "config", "--get", "remote.pushDefault")
                  or (_ship_git(d, "config", "--get", f"branch.{current}.remote") if current else None)
                  or "origin")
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
        return _ship_deny_text(top, branch, "this command may push (an alias or send-pack) to")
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
    from core.shell_segments import split_segments
    if POLICY_NAME in command.lower():
        return (f"Not run: this command names {POLICY_NAME}, the person's grant to push "
                "(core/ship_policy). Only the person changes it, from the app; an agent "
                "neither writes nor needs to read it: `\"$SWARM_BACKEND_BIN\" ship status` "
                "shows a repository's grant.")
    if not any_auto():
        return None                       # nothing is granted: every push is as it was
    segments = split_segments(command)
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
        from core.shell_segments import split_segments
        if not any_auto():
            return None
        segments = split_segments(command)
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
