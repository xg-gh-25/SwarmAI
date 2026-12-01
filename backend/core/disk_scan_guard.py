"""disk_scan_guard — refuse a recursive search or listing of the whole disk or a home folder.

A recursive ``find`` / ``grep -r`` / ``rg`` / ``ag`` / ``ls -R`` / ``du`` / ``tree`` started
at ``/`` or at a home folder walks every directory under it. It takes minutes, and on
macOS it reads into folders the system protects (Photos, Music, Network Volumes, other
apps' data): the system then asks the person for access, in the name of the backend
every agent command runs under. Agents reach for it to find something whose location
they were not told (a review expert looking for a run's worktree did it twice in one
afternoon), so the guard says where to look instead.

Denied: one of those programs, recursive (``grep`` only with ``-r`` / ``-R`` /
``--recursive`` / ``-d recurse``; ``ls`` only with ``-R``), with a start directory that is
exactly ``/``, ``~``, ``$HOME``, ``${HOME}``, ``/Users``, ``/Users/<name>``, ``/Volumes``,
``/System/Volumes/Data``, Linux's ``/home`` and ``/home/<name>``, or the backend's own home
folder (trailing slashes ignored; ``<root>/*`` and ``<root>/.`` count as the root).
Everything else passes: the same programs on any deeper directory, ``find -maxdepth 0|1``,
``tree -L 1``, ``ls /``, a grep whose pattern is ``/``. The matcher is deliberately simple
(the shared shell split, wrappers unwrapped, no ``cd`` tracking): missing an exotic form
costs a slow command, blocking normal work costs more. Unparseable commands and any error
of its own pass (fail-open). ``SWARM_GATE_FORCE=disk_scan_guard`` lets a call through.

Exports: disk_scan_guard (an async PreToolUse hook for Bash), scan_root (the pure check).
"""
from __future__ import annotations

import logging
import os
import posixpath
import re
from typing import Any, Optional

from core.gate_force import force_enabled
from core.security_hooks import _gate_shell_segments, _unwrap_program

logger = logging.getLogger(__name__)

GATE_NAME = "disk_scan_guard"

_PROGRAMS = frozenset({"find", "grep", "egrep", "fgrep", "rg", "ag", "ls", "du", "tree"})
_PREFILTER = re.compile(r"\b(?:find|e?grep|fgrep|rg|ag|ls|du|tree)\b")
_FIXED_ROOTS = frozenset({"/", "~", "$HOME", "${HOME}", "/Users", "/Volumes",
                          "/System/Volumes/Data", "/home"})
# one person's home folder: macOS /Users/<name>, Linux /home/<name>
_USER_HOME = re.compile(r"^/(?:Users|home)/[^/]+$")
# a start that is every entry of a folder (`~/*`, `/*/`), every hidden one (`~/.*`) or the
# folder itself (`~/.`)
_EVERY_ENTRY = re.compile(r"/(?:\*|\.\*|\.)/?$")

# Options whose value is the next token (when not glued to the option), per program.
# A missing entry can only make the guard read a value as a path: an extra deny of an
# exotic form whose value is literally a root, never a missed whole-disk walk of a plain one.
_GREP_SHORT_VALUE = set("efmABCdD")
_GREP_LONG_VALUE = {"--regexp", "--file", "--max-count", "--after-context",
                    "--before-context", "--context", "--include", "--exclude",
                    "--exclude-dir", "--exclude-from", "--directories", "--devices",
                    "--label", "--binary-files", "--group-separator"}
_RG_SHORT_VALUE = set("efgtTmABCjMrEd")
_RG_LONG_VALUE = {"--regexp", "--file", "--glob", "--iglob", "--type", "--type-not",
                  "--max-count", "--after-context", "--before-context", "--context",
                  "--threads", "--max-columns", "--replace", "--encoding", "--max-depth",
                  "--maxdepth", "--sort", "--sortr", "--color", "--colors",
                  "--max-filesize", "--path-separator", "--pre", "--pre-glob",
                  "--type-add", "--type-clear", "--ignore-file", "--field-match-separator",
                  "--field-context-separator", "--context-separator", "--engine"}
_AG_SHORT_VALUE = set("GgABCmp")
_AG_LONG_VALUE = {"--file-search-regex", "--ignore", "--ignore-dir", "--after",
                  "--before", "--context", "--max-count", "--path-to-ignore", "--depth",
                  "--pager", "--color-match", "--color-path", "--color-line-number"}
_LS_SHORT_VALUE = set("ITw")
_DU_SHORT_VALUE = set("dBtX")
_TREE_SHORT_VALUE = set("LPIoHT")
_FIND_GLOBAL = {"-H", "-L", "-P", "-E", "-X", "-s", "-x", "-f"}
_FIND_GLOBAL_VALUE = {"-D", "-O"}


def _is_root(word: str) -> bool:
    """True when *word* names the whole disk or a home folder."""
    if not word:
        return False
    word = _EVERY_ENTRY.sub("/", word)
    norm = posixpath.normpath(word).rstrip("/") or "/"
    if norm in _FIXED_ROOTS or _USER_HOME.match(norm):
        return True
    home = os.path.expanduser("~").rstrip("/")
    return bool(home) and home != "~" and norm == home


def _operands(args: list[str], short_value: set[str],
              long_value: set[str]) -> tuple[list[str], list[str]]:
    """``(options, operands)`` of *args*: a value option takes the next token when its
    value is not glued to it; everything after ``--`` is an operand."""
    opts: list[str] = []
    ops: list[str] = []
    i = 0
    while i < len(args):
        t = args[i]
        if t == "--":
            ops.extend(args[i + 1:])
            break
        if t.startswith("--"):
            opts.append(t)
            if "=" not in t and t in long_value and i + 1 < len(args):
                opts.append(args[i + 1])
                i += 1
        elif t.startswith("-") and len(t) > 1:
            opts.append(t)
            for j, c in enumerate(t[1:], 1):
                if c in short_value:
                    if j == len(t) - 1 and i + 1 < len(args):
                        opts.append(args[i + 1])
                        i += 1
                    break
        else:
            ops.append(t)
        i += 1
    return opts, ops


def _short_flags(opts: list[str], short_value: set[str]) -> set[str]:
    """Single-letter flags present in *opts* (stops inside a cluster at a value option)."""
    out: set[str] = set()
    for t in opts:
        if t.startswith("-") and not t.startswith("--") and len(t) > 1:
            for c in t[1:]:
                out.add(c)
                if c in short_value:
                    break
    return out


def _long_value(opts: list[str], name: str) -> Optional[str]:
    for i, t in enumerate(opts):
        if t == name and i + 1 < len(opts):
            return opts[i + 1]
        if t.startswith(name + "="):
            return t.split("=", 1)[1]
    return None


def _short_value(opts: list[str], letter: str) -> Optional[str]:
    for i, t in enumerate(opts):
        if t.startswith("-") and not t.startswith("--") and len(t) > 1 and t[1] == letter:
            return t[2:] if len(t) > 2 else (opts[i + 1] if i + 1 < len(opts) else None)
    return None


def _names_pattern(opt: str) -> bool:
    """True when the long option *opt* gives the pattern (``--regexp`` / ``--file``, not
    ``--files-with-matches``), so no positional is the pattern."""
    return opt in ("--regexp", "--file") or opt.startswith(("--regexp=", "--file="))


def _shallow(value: Optional[str]) -> bool:
    return value is not None and value.isdigit() and int(value) <= 1


def _find_starts(args: list[str]) -> list[str]:
    """The start directories of a find, or [] when it is limited to depth 0 or 1."""
    i = 0
    while i < len(args) and (args[i] in _FIND_GLOBAL or args[i] in _FIND_GLOBAL_VALUE
                             or re.match(r"^-O\d$", args[i])):
        i += 2 if args[i] in _FIND_GLOBAL_VALUE else 1
    starts = []
    while i < len(args) and not (args[i].startswith("-") or args[i] in ("(", "!", ")")):
        starts.append(args[i])
        i += 1
    rest = args[i:]
    if any(t == "-maxdepth" and k + 1 < len(rest) and _shallow(rest[k + 1])
           for k, t in enumerate(rest)):
        return []
    return starts


def _starts(words: list[str]) -> list[str]:
    """The start directories *words* (one simple command) walks recursively; [] when it
    is not a recursive scan."""
    name = os.path.basename(words[0])
    args = words[1:]
    if name == "find":
        return _find_starts(args)
    if name in ("grep", "egrep", "fgrep"):
        opts, ops = _operands(args, _GREP_SHORT_VALUE, _GREP_LONG_VALUE)
        flags = _short_flags(opts, _GREP_SHORT_VALUE)
        recursive = bool(flags & {"r", "R"}) or any(
            t in ("--recursive", "--dereference-recursive") for t in opts) or (
            (_short_value(opts, "d") or _long_value(opts, "--directories")) == "recurse")
        if not recursive:
            return []
        given = bool(flags & {"e", "f"}) or any(
            _names_pattern(t) for t in opts)
        return ops if given else ops[1:]
    if name == "rg":
        opts, ops = _operands(args, _RG_SHORT_VALUE, _RG_LONG_VALUE)
        if _shallow(_long_value(opts, "--max-depth") or _long_value(opts, "--maxdepth")
                    or _short_value(opts, "d")):
            return []
        flags = _short_flags(opts, _RG_SHORT_VALUE)
        given = bool(flags & {"e", "f"}) or any(
            _names_pattern(t) or t in ("--files", "--type-list")
            for t in opts)
        return ops if given else ops[1:]
    if name == "ag":
        opts, ops = _operands(args, _AG_SHORT_VALUE, _AG_LONG_VALUE)
        if _shallow(_long_value(opts, "--depth")):
            return []
        flags = _short_flags(opts, _AG_SHORT_VALUE)
        given = bool(flags & {"g", "G"}) or any(
            t.startswith("--file-search-regex") for t in opts)
        return ops if given else ops[1:]
    if name == "ls":
        opts, ops = _operands(args, _LS_SHORT_VALUE, set())
        recursive = "R" in _short_flags(opts, _LS_SHORT_VALUE) or "--recursive" in opts
        return ops if recursive else []
    if name == "du":
        return _operands(args, _DU_SHORT_VALUE, {"--max-depth", "--exclude-from"})[1]
    if name == "tree":
        opts, ops = _operands(args, _TREE_SHORT_VALUE, {"--charset", "--filelimit"})
        return [] if _shallow(_short_value(opts, "L")) else ops
    return []


def scan_root(command: str) -> Optional[tuple[str, str]]:
    """``(program, start directory)`` of the first recursive scan in *command* rooted at
    the whole disk or a home folder, else None (also when *command* cannot be parsed)."""
    if not _PREFILTER.search(command):
        return None
    segments = _gate_shell_segments(command)
    if not segments:
        return None
    for seg in segments:
        words = _unwrap_program(seg)
        if not words or os.path.basename(words[0]) not in _PROGRAMS:
            continue
        for start in _starts(words):
            if _is_root(start):
                return os.path.basename(words[0]), start
    return None


async def disk_scan_guard(
    input_data: dict[str, Any], tool_use_id: str | None, context: Any,
) -> dict[str, Any]:
    """PreToolUse (Bash): deny a recursive scan of the whole disk or a home folder."""
    if input_data.get("tool_name") != "Bash":
        return {"decision": "approve"}
    command = (input_data.get("tool_input") or {}).get("command") or ""
    try:
        hit = scan_root(command) if command else None
    except Exception as exc:  # noqa: BLE001 — fail open: a guard bug must not block a command
        logger.warning("disk_scan_guard: could not judge the command (%s)", type(exc).__name__)
        return {"decision": "approve"}
    if hit is None:
        return {"decision": "approve"}
    if force_enabled(GATE_NAME, input_data):
        return {"decision": "approve"}
    program, start = hit
    logger.warning("[BLOCKED] disk_scan_guard: %s %s", program, start)
    return {"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": (
            f"Not run: `{program}` from `{start}` walks every folder on the disk or in the "
            "home folder, takes minutes, and on macOS makes the system ask the person for "
            "access to Photos, Music and other apps' data. Search the repository or the "
            "specific folder instead (your prompt or `git rev-parse --show-toplevel` names "
            "the repository; `git worktree list` lists its worktrees; "
            "`mdfind -onlyin <dir> <name>` finds a file by name)."
        ),
    }}
