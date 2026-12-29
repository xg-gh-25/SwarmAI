"""command_wrappers — the one definition of "this shell command runs CMD under a wrapper".

A wrapper is a word (and its own options and values) in front of a command that runs the
command instead of being it: an env assignment, a launcher (``_LAUNCHERS``, the one table of
their names and argument shapes: ``env``, ``sudo``, ``timeout``, ``xargs``, ``stdbuf``, ...),
the perl ``@ARGV`` cap, the backend's ``<python> -m scripts.capped <seconds> [--] CMD`` and
``<python> -m scripts.mutation_check <spec> [options] -- CMD``, shell keywords and ``exec``,
``uv|poetry|pdm run`` and the package-manager runners (``npx``, ``npm exec``, ``pnpm|yarn
dlx``, ``bunx``, ...).
``<python>`` is an interpreter by name or path, or the backend program
(``"$SWARM_BACKEND_BIN" [py]``, or a path to it).

Every reader that needs the command behind its wrappers asks here: the gates
(``core.security_hooks`` re-exports these names, so its callers and tests import them from
there as before), ``core.shell_segments.command_tokens``, and the readers that start from a
command string (``commands_in``: Swarm Out run results and ``core.declared_checks``, the
rerun nudge). The chat display has the same definition in
``desktop/src/pages/chat/commandWrappers.ts`` for the wrappers it strips; one case list
(``desktop/src/pages/chat/__fixtures__/command-wrapper-cases.json``) is read by the tests of
both, so a wrapper one side does not know turns that side red. A new wrapper is one row in
``_LAUNCHERS``; one the display strips too is one change there and its cases in that list.

Token readers (each works on one simple command's words):
- ``program_forms(tokens)`` — *tokens* from every place a program stands, each launcher
  included, those this module does not know too: what a rule about "what runs" asks of
  (``core.security_hooks._read_command`` for a whole command line).
- ``shell_lines(tokens)`` — the command lines a launcher hands to a shell as text.
- ``_skip_leading_wrappers(tokens)`` — a suffix of *tokens*: env assignments and wrapper
  words stripped from the front (callers rely on it being a suffix).
- ``_unwrap_program(tokens)`` — *tokens* from the program that really runs.
- ``_strip_wrappers(tokens)`` / ``_command_words(tokens)`` — the same with each wrapper's
  own options skipped (``env -iu NAME``, ``sudo -u root``, ``env -S STRING`` split).
- ``_runner_end(tokens)`` — where the command starts in ``scripts.capped``,
  ``scripts.mutation_check`` or a perl cap that only arms an alarm and execs (all three
  readers above skip them).
- ``_wrapper_chdir(tokens)`` — the directory those wrappers run the command in (``env
  -C``, ``sudo -D``, ``mutation_check --cwd``): a reader that resolves a directory uses it.
- ``leading_assignments(tokens)`` — the ``NAME=value`` words in front of the command.
- ``_cap_end(tokens)`` — past the wall-clock caps only (the chat display's set too).

String reader: ``commands_in(line)`` — the unwrapped commands of a shell line (its first
``MAX_LINE_CHARS``), split at ``&& || ; | &``, newlines, subshells and substitutions
outside quotes, nothing after a ``<<``.

Fail closed: a shape that does not parse leaves the tokens as they are (the wrapper
program is judged); a token that could be the command is never dropped.
"""
from __future__ import annotations

import os
import re
import shlex
from typing import NamedTuple

from utils.backend_bin import is_backend_program


def _after_exec(tokens: list[str]) -> list[str]:
    """*tokens* (``exec …``) from the command exec runs: its options ``-c`` / ``-l`` /
    ``-a NAME`` skipped, clustered too (``-ca NAME``, ``-la NAME``, ``-aNAME``), and
    ``--``. Any other option makes exec fail (bash and zsh take only these), so nothing
    after it runs."""
    i = 1
    while i < len(tokens) and tokens[i].startswith("-") and tokens[i] != "-":
        w = tokens[i]
        if w == "--":
            return tokens[i + 1:]
        m = re.fullmatch(r"-([cl]*)(a?)(.*)", w)
        if not m or (m.group(3) and not m.group(2)):
            return []
        i += 2 if m.group(2) and not m.group(3) else 1
    return tokens[i:]


class _Launcher(NamedTuple):
    """How a launcher's own words end: *letters*, its short options that take a value (in a
    cluster, ``env -iu NAME``, the value is the rest of the cluster or the next word);
    *longs*, its long options whose value is the next word (getopt's unique prefixes too:
    ``timeout --kill 5``); *operands*, its own words before the command (``timeout``'s
    duration, ``flock``'s file); *asks*, the options with which it runs nothing
    (``command -v``)."""
    letters: str = ""
    longs: "tuple[str, ...]" = ()
    operands: int = 0
    asks: str = ""


#: THE table of launchers: programs that run the command after their own words. A launcher
#: that is not here is still read where that cannot misread data (_unknown_launch); a row is
#: needed for one with operands of its own, or whose options that reading would misjudge.
_LAUNCHERS: "dict[str, _Launcher]" = {
    "env": _Launcher("uCSaP", ("--unset", "--chdir", "--argv0", "--split-string")),
    "nice": _Launcher("n", ("--adjustment",)),
    "time": _Launcher("of", ("--output", "--format")),
    "command": _Launcher(asks="vV"),
    "nohup": _Launcher(),
    "sudo": _Launcher("ugCDhprtUTRac", ("--user", "--group", "--close-from", "--chdir", "--host",
                                        "--prompt", "--role", "--type", "--other-user",
                                        "--command-timeout", "--chroot")),
    "doas": _Launcher("uCa"),
    "timeout": _Launcher("sk", ("--signal", "--kill-after"), operands=1),
    "xargs": _Launcher("nIPLdEsaJRS", ("--arg-file", "--delimiter", "--max-args", "--max-procs",
                                       "--max-chars", "--process-slot-var")),
    "stdbuf": _Launcher("ioe", ("--input", "--output", "--error")),
    "ionice": _Launcher("cnpPu", ("--class", "--classdata", "--pid", "--pgid", "--uid")),
    "setsid": _Launcher(),
    "chrt": _Launcher("TPD", ("--sched-runtime", "--sched-period", "--sched-deadline"), operands=1),
    "taskset": _Launcher(operands=1),
    "watch": _Launcher("nq", ("--interval", "--equexit")),
    "parallel": _Launcher("jnNLaISPdE", ("--jobs", "--max-args", "--arg-file", "--colsep", "--delay",
                                         "--timeout", "--retries", "--joblog", "--results",
                                         "--sshlogin", "--workdir", "--tmpdir", "--halt",
                                         "--tagstring", "--env", "--memfree", "--load")),
    "flock": _Launcher("wE", ("--wait", "--timeout", "--conflict-exit-code"), operands=1),
    "script": _Launcher("cEImoOTB", ("--command", "--echo", "--log-in", "--log-out", "--log-io",
                                     "--log-timing", "--logging-format", "--output-limit"), operands=1),
    "chroot": _Launcher("ugG", ("--userspec", "--groups"), operands=1),
    "caffeinate": _Launcher("tw"),
    "setarch": _Launcher(operands=1),
    "arch": _Launcher("ed"),
    **dict.fromkeys(("linux32", "linux64", "i386", "x86_64", "arm64", "busybox", "toybox", "unbuffer"),
                    _Launcher()),
}
#: the GNU tools under the ``g`` names Homebrew and the BSDs give them
_LAUNCHERS.update({"g" + n: _LAUNCHERS[n] for n in ("env", "nice", "time", "nohup", "timeout", "xargs",
                                                     "stdbuf", "chroot", "parallel")})


def _launcher_name(word: str) -> str:
    """The launcher *word* names, by name or by path (``/usr/bin/env``), else ""."""
    name = os.path.basename(word)
    return name if name in _LAUNCHERS else ""


#: the short letter and long option of a wrapper that runs its command in another
#: directory (``env -C DIR`` / ``--chdir DIR``, ``sudo -D DIR`` / ``--chdir DIR``)
_CHDIR_OPTS = {"env": ("C", "--chdir"), "sudo": ("D", "--chdir")}


def _wrapper_opts_end(name: str, tokens: list[str],
                      i: int) -> "tuple[int, str | None, str | None]":
    """``(j, glued, chdir)``. *j* is past wrapper *name*'s own options from ``tokens[i]``
    on (an option that takes a value with its value, ``--`` consumed). When an ``env -S``
    / ``--split-string`` option at ``tokens[j]`` holds the command, *glued* is the STRING
    written in the same word ("" when STRING is the next word), else None. *chdir* is the
    directory an option sends the command to (``env -C DIR``, ``sudo -D DIR``; the last
    one), else None."""
    launcher = _LAUNCHERS.get(name, _Launcher())
    letters_with_value = launcher.letters
    cd_letter, cd_long = _CHDIR_OPTS.get(name.removeprefix("g"), ("", ""))
    chdir = None
    while i < len(tokens) and tokens[i].startswith("-") and tokens[i] != "-":
        o = tokens[i]
        if o == "--":
            return i + 1, None, chdir
        if o.startswith("--"):
            word, eq, value = o.partition("=")
            # an option may be cut to a unique prefix (getopt): `timeout --kill 5`
            full = next((v for v in launcher.longs if v.startswith(word)), "")
            if full == "--split-string":
                return i, value, chdir
            if cd_long and full == cd_long:
                chdir = value if eq else (tokens[i + 1] if i + 1 < len(tokens) else "")
            i += 2 if full and not eq else 1
            continue
        # a short cluster: the first value-taking letter takes the rest or the next word
        letters = o[1:]
        k = next((j for j, ch in enumerate(letters) if ch in letters_with_value), -1)
        if k < 0:
            i += 1
            continue
        if name in ("env", "genv") and letters[k] == "S":
            return i, letters[k + 1:], chdir
        if letters[k] == cd_letter:
            chdir = letters[k + 1:] or (tokens[i + 1] if i + 1 < len(tokens) else "")
        i += 1 if letters[k + 1:] else 2
    return i, None, chdir


#: words that are a command, never a launcher's own operand: `timeout git commit` (no
#: duration) keeps git visible
_NEVER_OPERAND = frozenset({"git"})


def _launch_end(tokens: list[str], i: int = 0) -> "tuple[int, str | None, str | None] | None":
    """``(j, glued, chdir)`` for the launcher at ``tokens[i]`` (_LAUNCHERS): the command it
    runs starts at ``tokens[j]``, past its options and operands; *glued* and *chdir* as
    _wrapper_opts_end gives them. None when that word is no launcher, or its options say it
    runs nothing (``command -v git``)."""
    name = _launcher_name(tokens[i])
    if not name:
        return None
    launcher = _LAUNCHERS[name]
    if launcher.asks and i + 1 < len(tokens) and re.fullmatch(
            f"-[A-Za-z]*[{launcher.asks}][A-Za-z]*", tokens[i + 1]):
        return None
    j, glued, chdir = _wrapper_opts_end(name, tokens, i + 1)
    for _ in range(launcher.operands if glued is None else 0):
        # an operand is never the command itself (fail closed: a missing one hides nothing)
        if j < len(tokens) and tokens[j] not in _NEVER_OPERAND and not _launcher_name(tokens[j]):
            j = _wrapper_opts_end(name, tokens, j + 1)[0]
    return min(j, len(tokens)), glued, chdir


def _chdir_join(cur: "str | None", d: "str | None") -> "str | None":
    """The directory after a further change to *d* (None: no change) from *cur* (None:
    none so far, "": unknown)."""
    if d is None:
        return cur
    if d == "":
        return ""
    if cur is None or d.startswith("/"):
        return d
    return f"{cur.rstrip('/')}/{d}" if cur else ""


#: the program words that run Python: an interpreter of any version, by name or path
#: (``python``, ``python3.11``, ``.venv/bin/python``, ``py``, ``python.exe``)
_PYTHON_RE = re.compile(r"(?:python[0-9.]*|py)(?:\.exe)?", re.IGNORECASE)
#: the backend program as the agent writes it: the environment variable, unexpanded
_BACKEND_REFS = frozenset({"$SWARM_BACKEND_BIN", "${SWARM_BACKEND_BIN}"})
#: python's short options that take a value (glued, ``-Xdev``, or the next word)
_PY_VALUE_LETTERS = "XW"
#: the backend scripts that run a command given on their own command line
_CAPPED = "scripts.capped"
_MUTATION_CHECK = "scripts.mutation_check"
#: the perl wall-clock cap that does nothing but arm an alarm and exec its arguments
_PERL_CAP_RE = re.compile(r"\s*alarm\s+\d+\s*;\s*exec\s+@ARGV\s*;?\s*")


def _python_module(tokens: list[str]) -> "tuple[str, int] | None":
    """``(module, index after it)`` of ``<python> [options] -m MODULE ...``, where
    ``<python>`` is an interpreter (``_PYTHON_RE``) or the backend program
    (``$SWARM_BACKEND_BIN`` or a path to it, optionally followed by ``py``); else None.
    A script operand, ``-c``, ``-`` (stdin) or a long option is not this form."""
    if not tokens:
        return None
    word = tokens[0]
    i = 1
    if word in _BACKEND_REFS or is_backend_program(word):
        if i < len(tokens) and tokens[i] == "py":
            i += 1
    elif not _PYTHON_RE.fullmatch(word.replace("\\", "/").rsplit("/", 1)[-1]):
        return None
    while i < len(tokens):
        t = tokens[i]
        if not t.startswith("-") or t.startswith("--") or t == "-":
            return None
        letters = t[1:]
        for k, ch in enumerate(letters):
            if ch == "m":
                if letters[k + 1:]:
                    return letters[k + 1:], i + 1               # -mscripts.capped
                return (tokens[i + 1], i + 2) if i + 1 < len(tokens) else None
            if ch == "c":
                return None
            if ch in _PY_VALUE_LETTERS:
                if not letters[k + 1:]:
                    i += 1                                       # -X dev: the value
                break
        i += 1
    return None


def _is_seconds(word: str) -> bool:
    """A cap written as a number of seconds greater than 0 (``scripts.capped``'s own
    rule); a variable or anything else is not read as one."""
    try:
        return float(word) > 0
    except ValueError:
        return False


def _runner_end(tokens: list[str]) -> "int | None":
    """The index where the command starts in ``<python> -m scripts.capped <seconds> [--]
    CMD`` or ``<python> -m scripts.mutation_check <spec> [options] -- CMD`` (the part
    after the first ``--``, as mutation_check reads it), or in the perl cap
    ``perl -e 'alarm N; exec @ARGV' CMD``; None for any other shape, or when no command
    follows (fail closed: the caller keeps the wrapper program as the command)."""
    if not tokens:
        return None
    if os.path.basename(tokens[0]) == "perl":
        if len(tokens) > 3 and tokens[1] == "-e" and _PERL_CAP_RE.fullmatch(tokens[2]):
            return 3
        return None
    found = _python_module(tokens)
    if found is None:
        return None
    module, i = found
    if module == _CAPPED:
        if i >= len(tokens) or not _is_seconds(tokens[i]):
            return None
        i += 1
        if i < len(tokens) and tokens[i] == "--":
            i += 1
        return i if i < len(tokens) else None
    if module == _MUTATION_CHECK:
        if "--" not in tokens[i:]:
            return None
        end = tokens.index("--", i) + 1
        return end if end < len(tokens) else None
    return None


def _runner_cwd(words: list[str]) -> "str | None":
    """The ``--cwd DIR`` a ``scripts.mutation_check`` runner (*words*: up to its ``--``)
    runs its command in (argparse's ``--cwd=DIR`` and unique prefixes ``--c`` / ``--cw``
    too; the last one), else None."""
    found = _python_module(words)
    if found is None or found[0] != _MUTATION_CHECK:
        return None
    cwd = None
    i = found[1]
    while i < len(words) and words[i] != "--":
        w = words[i]
        name, eq, value = w.partition("=")
        if len(name) >= 3 and "--cwd".startswith(name):
            if eq:
                cwd = value
            else:
                cwd = words[i + 1] if i + 1 < len(words) else ""
                i += 1
        i += 1
    return cwd


def _is_assignment(word: str) -> bool:
    """*word* is a ``NAME=value`` in front of a command."""
    return "=" in word and word.split("=", 1)[0].replace("_", "").isalnum() and not word.startswith("-")


def _strip_wrappers(tokens: list[str]) -> list[str]:
    """*tokens* without leading env assignments and command wrappers, each with its own
    options (``env -i``, ``env -iu NAME``, ``nice -n 5``, ``command -p``, ``time -p``,
    ``sudo -u root``, ``doas -nu root``, ``timeout -k 5 60``), and the command runners
    (``_runner_end``: ``scripts.capped``, ``scripts.mutation_check``, the perl cap);
    ``env -S STRING`` gives STRING's words as env's own."""
    return _strip(tokens)[0]


def _wrapper_chdir(tokens: list[str]) -> "str | None":
    """The directory the wrappers _strip_wrappers skips run the command in: ``env -C
    DIR``, ``sudo -D DIR``, ``scripts.mutation_check --cwd DIR`` (one after another: each
    relative to the one before). None when no wrapper changes directory; "" when one does
    and the directory cannot be told (a relative change from no known directory). A
    reader that resolves the command's directory (an rm operand, a git repository) asks
    here, or it judges the command where it does not run."""
    return _strip(tokens)[1]


def _strip(tokens: list[str]) -> "tuple[list[str], str | None]":
    """``(_strip_wrappers(tokens), _wrapper_chdir(tokens))`` in one walk."""
    chdir: "str | None" = None
    while tokens:  # each pass strips at least one word, or returns
        end = _runner_end(tokens)
        if end is not None:
            chdir = _chdir_join(chdir, _runner_cwd(tokens[:end]))
            tokens = tokens[end:]
            continue
        if _is_assignment(tokens[0]):
            tokens = tokens[1:]
            continue
        found = _launch_end(tokens)
        if found is None:
            return tokens, chdir
        i, glued, d = found
        chdir = _chdir_join(chdir, d)
        if glued is not None:
            inner, d = _strip(_env_split_words(glued, tokens, i))
            return inner, _chdir_join(chdir, d)
        tokens = tokens[i:]
    return tokens, chdir


def _env_split_words(glued: str, tokens: list[str], i: int) -> list[str]:
    """``env … -S STRING rest`` as the words env runs: ``env``, STRING split into words
    (its own options first, so they are read as env's), then *rest*."""
    line = glued if glued else (tokens[i + 1] if i + 1 < len(tokens) else "")
    rest = tokens[i + 1:] if glued else tokens[i + 2:]
    try:
        words = shlex.split(line)
    except ValueError:
        words = [line]
    return ["env"] + words + rest


def _command_words(tokens: list[str]) -> list[str]:
    """*tokens* from the program that runs: leading shell keywords (``do``, ``then``,
    ``else``, ``{``, ``!``), ``exec [-cl] [-a NAME]``, the precommand modifiers
    (``builtin`` / ``noglob`` / ``nocorrect`` / ``-``, as _unwrap_program skips them) and
    env assignments and wrappers with their own options (_strip_wrappers) skipped in any
    order, so ``for x in a; do sudo rm -rf /; done``, ``exec rm -rf /``,
    ``noglob rm -rf /`` and ``nice -n 5 rm -rf /`` are judged as ``rm -rf /``."""
    while True:
        out = _strip_wrappers(tokens)
        while out and (out[0] in _SHELL_KEYWORDS or out[0] in _PRECOMMAND_MODIFIERS):
            out = _after_exec(out) if out[0] == "exec" else out[1:]
        if out == tokens:
            return out
        tokens = out


def _skip_leading_wrappers(tokens: list[str]) -> list[str]:
    """Strip env-assignments and command wrappers from the FRONT of a segment, returning
    the tokens starting at the real command word: every launcher of _LAUNCHERS goes with its
    own options and operands (`timeout -s KILL -k 5 600 git commit`, `sudo -u me git commit`,
    `stdbuf -oL git commit` are `git commit`), and so do the command runners (``_runner_end``).

    FAIL-CLOSED operand handling (_launch_end): a launcher's operand is never `git` or
    another launcher, so a malformed layout (`timeout git commit`, no duration) keeps the
    command visible. Taking a non-commit for a commit only adds a redundant check; missing a
    commit would fail OPEN.

    At ``env -S STRING`` the suffix starts at that option: STRING holds the command, and a
    suffix cannot split it."""
    return tokens[_leading_walk(tokens)[0]:]


def leading_assignments(tokens: list[str]) -> list[str]:
    """The ``NAME=value`` words _skip_leading_wrappers takes as assignments in front of
    the command (env's own included), never a wrapper option's value (``env -C a=b``,
    ``time -f x=%e``)."""
    return _leading_walk(tokens)[1]


def _leading_walk(tokens: list[str]) -> "tuple[int, list[str]]":
    """(index of the command word, the assignments taken on the way): the one walk of
    _skip_leading_wrappers and leading_assignments."""
    assigns: list[str] = []
    i = 0
    while i < len(tokens):
        runner = _runner_end(tokens[i:])
        if runner is not None:
            i += runner
            continue
        if _is_assignment(tokens[i]):
            assigns.append(tokens[i])
            i += 1
            continue
        found = _launch_end(tokens, i)
        if found is None:
            break
        i = found[0]
        if found[1] is not None:                       # env -S STRING
            break
    return i, assigns


def _cap_end(tokens: list[str]) -> int:
    """The index of the command after the wall-clock caps in front of it: ``timeout`` /
    ``gtimeout [opts] DUR``, the perl alarm cap (``perl -e 'alarm N; exec @ARGV'``) and
    ``scripts.capped N [--]``; 0 when there is none or nothing follows them. Only caps:
    an assignment, ``env``, ``nice`` or another runner changes what runs or where, so a
    reader that keeps the command as it ran (the chat display, the rerun nudge's "same
    command") keeps them."""
    i = 0
    while i < len(tokens):
        base = os.path.basename(tokens[i])
        if base in ("timeout", "gtimeout"):
            i = _launch_end(tokens, i)[0]
            continue
        end = _runner_end(tokens[i:])
        found = None if base == "perl" else _python_module(tokens[i:])
        if end is not None and (base == "perl" or (found is not None and found[0] == _CAPPED)):
            i += end
            continue
        break
    return i if i < len(tokens) else 0


_SHELL_KEYWORDS = frozenset({"!", "{", "}", "then", "do", "else", "elif", "if",
                             "while", "until", "exec"})
#: words that run the next word as the command (bash `builtin`, zsh precommand modifiers)
_PRECOMMAND_MODIFIERS = frozenset({"builtin", "noglob", "nocorrect", "-"})


_NPM_VALUE_OPTS = frozenset({"--prefix", "-C", "--workspace", "-w"})
# pnpm / yarn / bun: global options that take a separate value (skipped before the
# subcommand), and the subcommands that run a package binary like npx.
_JS_PM_VALUE_OPTS = {
    "pnpm": frozenset({"-C", "--dir", "--filter", "-F", "--filter-prod", "--reporter",
                       "--loglevel", "--workspace-concurrency", "--resume-from",
                       "--test-pattern", "--changed-files-ignore-pattern"}),
    "yarn": frozenset({"--cwd", "--modules-folder", "--cache-folder", "--global-folder",
                       "--link-folder", "--mutex", "--network-timeout", "--registry",
                       "--use-yarnrc", "--network-concurrency"}),
    "bun": frozenset({"--cwd", "--filter", "-F", "--config", "-c", "--preload", "-r",
                      "--env-file", "--tsconfig-override", "--elide-lines", "--shell"}),
}
_JS_PM_EXEC_SUBCOMMANDS = {
    "pnpm": frozenset({"exec", "dlx"}),
    "yarn": frozenset({"exec", "dlx"}),
    "bun": frozenset({"x"}),
}
#: the runners that run a program after ``run``, and those that run a package's at once
_RUN_SUBCOMMAND = frozenset({"uv", "poetry", "pdm"})
_PACKAGE_RUNNERS = frozenset({"npx", "bunx", "pnpx", "pnx"})
_JS_EXEC_VALUE_OPTS = frozenset({"-p", "--package", "--filter", "-F", "-C", "--dir", "--cwd"})


def _skip_dash_opts(tokens: list[str], i: int, value_opts: "frozenset[str]") -> int:
    """Advance *i* past leading `-` options; an option in *value_opts* also skips its
    value token. `--` ends the options and is consumed."""
    while i < len(tokens) and tokens[i].startswith("-"):
        if tokens[i] == "--":
            return i + 1
        i += 2 if (tokens[i] in value_opts and i + 1 < len(tokens)) else 1
    return i


def _unwrap_program(tokens: list[str]) -> list[str]:
    """Strip wrappers so tokens[0] is the program that really runs.

    Handles env assignments and every launcher of _LAUNCHERS (_skip_leading_wrappers), the
    command runners (``scripts.capped``, ``scripts.mutation_check``: _runner_end), shell
    keywords (`do`, `then`, `{`, `!`, `exec`), and what _unwrap_runner reads."""
    for _ in range(10):  # bounded: each pass strips at least one token
        tokens = _skip_leading_wrappers(tokens)
        if not tokens:
            return tokens
        if tokens[0] in _SHELL_KEYWORDS or tokens[0] in _PRECOMMAND_MODIFIERS:
            tokens = _after_exec(tokens) if tokens[0] == "exec" else tokens[1:]
            continue
        inner = _unwrap_runner(tokens)
        if inner is None:
            return tokens
        tokens = inner
    return tokens


def _unwrap_runner(tokens: list[str]) -> "list[str] | None":
    """The command a runner whose command follows a subcommand or a script runs, None when
    tokens[0] is no such runner: the perl-alarm cap (`perl -e '...@ARGV...' CMD`),
    `uv|poetry|pdm run`, `npx` / `npm exec` / `bunx` / `pnpx` / `pnpm|yarn [opts] exec|dlx` /
    `bun [opts] x` (whose package token becomes the program), and a `function NAME`
    prefix. A package-manager shell mode (`pnpm [opts] exec|dlx -c STRING`, `pnpx -c`,
    `npx -c`, `npm exec -c|--call`) is None: _js_pm_shell_c_command extracts its STRING."""
    if tokens[0] == "function":
        return tokens[2:]  # `function NAME { body` — the body starts after NAME
    w = os.path.basename(tokens[0])
    if w == "perl":
        i, script = 1, None
        while i < len(tokens) and tokens[i].startswith("-"):
            t = tokens[i]
            if not t.startswith("--") and t.endswith(("e", "E")) and i + 1 < len(tokens):
                script = tokens[i + 1]
                i += 2
                continue
            i += 1
        return tokens[i:] if script is not None and "@ARGV" in script and i < len(tokens) else None
    if w in _RUN_SUBCOMMAND and len(tokens) > 1 and tokens[1] == "run":
        return tokens[_skip_dash_opts(tokens, 2, frozenset()):]
    if w in _JS_PM_SHELL_PROGRAMS and _js_pm_shell_c_command(tokens) is not None:
        return None
    start = -1
    if w in _PACKAGE_RUNNERS:
        start = 1
    elif w == "npm" and len(tokens) > 1 and tokens[1] in ("exec", "x"):
        start = 2
    elif w in _JS_PM_VALUE_OPTS:
        j = _skip_dash_opts(tokens, 1, _JS_PM_VALUE_OPTS[w])
        if j < len(tokens) and tokens[j] in _JS_PM_EXEC_SUBCOMMANDS[w]:
            start = j + 1
    if start < 0:
        return None
    i = _skip_dash_opts(tokens, start, _JS_EXEC_VALUE_OPTS)
    if i >= len(tokens):
        return []
    pkg = tokens[i]
    if not pkg.startswith("@"):
        pkg = pkg.split("@", 1)[0]  # vitest@1.2 → vitest
    return [pkg] + tokens[i + 1:]


# Package-manager shell modes — the string runs like `sh -c STRING`:
#   • pnpm [opts] exec|dlx [opts] STRING... with `-c` / `--shell-mode`, which pnpm
#     accepts before or after the subcommand and inside a short flag group (`-rc`);
#     pnpx / pnx (= pnpm dlx) likewise. The operands are joined with spaces, as
#     pnpm does before handing them to the shell.
#   • npx [opts] -c|--call STRING and npm [opts] exec|x [opts] -c|--call STRING: the
#     string is the option's VALUE.
#   • yarn has no shell mode (`yarn dlx` takes only -p/--package and -q/--quiet), so
#     `yarn dlx -c STRING` fails in yarn itself; it is still classified like pnpm
#     (an inert alias that can only over-deny a command that cannot run).
# The value maps a program to the subcommands that take the shell mode (empty = the
# program itself is the dlx form).
_JS_PM_SHELL_MODE_SUBCOMMANDS = {
    "pnpm": frozenset({"exec", "dlx"}),
    "pnpx": frozenset(),
    "pnx": frozenset(),
    "yarn": frozenset({"dlx"}),
}
_JS_PM_SHELL_PROGRAMS = frozenset(_JS_PM_SHELL_MODE_SUBCOMMANDS) | {"npx", "npm"}
_PNPM_SHORT_VALUE_FLAGS = "CFp"  # in a short group, these take the rest as a value


def _npm_call_command(pm: str, tokens: list[str]) -> "str | None":
    """The `-c` / `--call` value of `npx [opts] -c STRING` or
    `npm [opts] exec|x [opts] -c STRING` (also `--call=STRING`), else None."""
    value_opts = _NPM_VALUE_OPTS | _JS_EXEC_VALUE_OPTS
    need_sub = pm == "npm"
    call = None
    i = 1
    while i < len(tokens):
        a = tokens[i]
        if a == "--":
            break
        if a.startswith("-") and len(a) > 1:
            if a in ("-c", "--call"):
                call = tokens[i + 1] if i + 1 < len(tokens) else call
                i += 2
            elif a.startswith("--call="):
                call = a.split("=", 1)[1]
                i += 1
            else:
                i += 2 if (a in value_opts and i + 1 < len(tokens)) else 1
            continue
        if not need_sub:
            break  # npx: the first operand is the package — options end here
        if a not in ("exec", "x"):
            return None
        need_sub = False
        i += 1
    return None if need_sub else call


def _js_pm_shell_c_command(tokens: list[str]) -> "str | None":
    """The shell string of a package-manager shell mode (forms in the comment above),
    else None. *tokens* start at the package-manager word. Options that take a value
    (`--filter X`, `-C DIR`, `-p PKG`, `--package PKG`) are skipped."""
    if not tokens:
        return None
    pm = os.path.basename(tokens[0])
    if pm in ("npx", "npm"):
        return _npm_call_command(pm, tokens)
    subs = _JS_PM_SHELL_MODE_SUBCOMMANDS.get(pm)
    if subs is None:
        return None
    value_opts = _JS_PM_VALUE_OPTS.get(pm, _JS_PM_VALUE_OPTS["pnpm"]) | _JS_EXEC_VALUE_OPTS
    need_sub = bool(subs)
    shell_mode = False
    i = 1
    while i < len(tokens):
        a = tokens[i]
        if a == "--":
            if need_sub:
                return None
            i += 1
            break
        if a.startswith("-") and len(a) > 1:
            if a in ("-c", "--shell-mode"):
                shell_mode = True
            elif pm != "yarn" and not a.startswith("--"):
                for ch in a[1:]:
                    if ch in _PNPM_SHORT_VALUE_FLAGS:
                        break
                    if ch == "c":
                        shell_mode = True
                        break
            i += 2 if (a in value_opts and i + 1 < len(tokens)) else 1
            continue
        if not need_sub:
            break
        if a not in subs:
            return None
        need_sub = False
        i += 1
    if need_sub or not shell_mode or i >= len(tokens):
        return None
    return tokens[i] if pm == "yarn" else " ".join(tokens[i:])


# ── program_forms: every place in a simple command where a program stands ──

#: shells: what follows ``-c``, or stdin, is a command line of its own
SHELLS = frozenset({"bash", "sh", "zsh", "dash", "ksh", "mksh", "csh", "tcsh", "fish"})
#: programs that take code, not a command, among their words
_INTERPRETER_RE = re.compile(r"(?:python[\d.]*|py|perl|ruby|node|nodejs|deno|php|lua|awk|gawk|mawk|osascript)"
                             r"(?:\.exe)?")
#: programs that run their words somewhere else: another machine, a container
ELSEWHERE = frozenset({"ssh", "mosh", "docker", "podman", "nerdctl", "kubectl", "oc", "lxc", "vagrant",
                       "multipass", "ansible"})
#: programs whose words are data to them: names, texts, paths, subcommands. A word here is
#: never read as a launcher, and it is what makes a word after an unknown program a program
#: (_unknown_launch). A missing name costs only that reading.
_PLAIN = frozenset("""
    [ [[ : . add-apt-repository ag alias apk apropos apt apt-get aptitude ar aws base64 basename bat
    bc brew bun bunx bzip2 cal cargo case cat cd chgrp chmod chown cksum clang clear cmake cmp code column
    comm complete composer conda cp crontab curl cut date dd declare defaults df diff dig dirname disown dnf dpkg
    du echo egrep emacs eval export expr fd fdfind false ffmpeg fgrep file find fold for fmt gcc gem gh git
    glab go gpg gradle grep groups gunzip gzip hash hatch head help hexdump history host hostname
    iconv id info install ip java javac jobs join journalctl jq just kill killall launchctl ld ldd
    less let ln local locate logger look ls lsof make man md5 md5sum mdfind mkdir mkfifo mkfs mktemp more
    mount mv mvn nano ncdu nl nmap notify-send npm npx open od pacman passwd paste patch pbcopy pdm perldoc pnpx pnx pgrep pip
    pip3 pipx pkg pkgutil pkill plutil pnpm poetry popd port printenv printf ps pstree pushd pwd
    rake read readlink readonly realpath reboot return rg rm rmdir rpm rsync rustc rustup say scp sed
    select seq service set sha1sum sha256sum shasum shred shuf shutdown snap sort source split sqlite3
    stat strings stty sw_vers sync sysctl systemctl tac tail tar task tee terraform test tldr touch tox tr
    trash tree true truncate tsc tty twine type typeset umask umount unalias uname uniq unlink unset unzip
    uptime useradd userdel usermod uv vi vim visudo vm_stat wait wc wget whatis whereis which who whoami
    xcode-select xcodebuild xxd yarn yq yum zip zipgrep zcat zgrep zypper
""".split())
_FIND_EXEC = frozenset({"-exec", "-execdir", "-ok", "-okdir"})
_FD_EXEC = frozenset({"-x", "--exec", "-X", "--exec-batch"})
_EXEC_OPTS = {"find": _FIND_EXEC, "gfind": _FIND_EXEC, "fd": _FD_EXEC, "fdfind": _FD_EXEC}
#: the programs of _PLAIN that run another program all the same: after an option or a subcommand
RUN_ANOTHER = frozenset({*_EXEC_OPTS, *_RUN_SUBCOMMAND, *_PACKAGE_RUNNERS, *_JS_PM_SHELL_PROGRAMS, *_JS_PM_VALUE_OPTS})
#: programs whose command line is read on its own: the words of what they run may be one
#: string (``watch 'a | b'``), or stand among words of theirs (``tmux new -d 'a'``)
_LINE_PROGRAMS = frozenset({"tmux", "screen", "hyperfine", "trap"})
#: more places than any real command has. Past it a launcher is listed once per name, so a
#: chain built to be long costs a bounded number of forms and still shows what it runs.
_MAX_FORMS = 40
#: a word an unknown program may have before the command it runs besides options: a number
#: (a priority, a CPU list, seconds) or the word that says "run"
_BEFORE_COMMAND_RE = re.compile(r"\d[\w:.,%-]*|run|exec")
#: a program written as a path: in a bin directory, or a file with no or a script's suffix
_PROGRAM_PATH_RE = re.compile(r".*/s?bin/[^/]+|\.{0,2}/(?:[^/]+/)*[\w-]+(?:\.(?:sh|bash|zsh|py|pl|rb))?")


def _is_known(word: str) -> bool:
    """*word* is a program this reader knows, by name or by path."""
    name = os.path.basename(word)
    return name in _PLAIN or name in _LAUNCHERS or name in SHELLS or name in ELSEWHERE \
        or name.startswith("mkfs.") or bool(_INTERPRETER_RE.fullmatch(name))


def _starts_command(tokens: list[str]) -> bool:
    """*tokens*, found among another program's words, are a command: they start at a program
    this reader knows, and one whose name is also an ordinary word (``sudo`` and the detach
    words: a package, a file, a topic) has an option, a program or a program's path next."""
    if not tokens or not _is_known(tokens[0]):
        return False
    if os.path.basename(tokens[0]) not in ("sudo", "doas", "nohup", "setsid"):
        return True
    return len(tokens) > 1 and (tokens[1].startswith("-") or _is_known(tokens[1])
                                or bool(_PROGRAM_PATH_RE.fullmatch(tokens[1])))


def _unknown_launch(tokens: list[str]) -> list[list[str]]:
    """What *tokens* run when their program is one this reader does not know and it is a
    launcher: the tails that start at a program this reader does know, with only options
    (each with at most one value), numbers and ``run`` / ``exec`` before it, or right after
    ``--``. Any other word before it makes the rest data (``mytool add git push``). ``sudo``
    and the detach words are also ordinary words (a package, a file, a topic), so they need
    an option, a program or a program's path after them; a shell's name is a language too, so
    after an option it needs one of its own. An interpreter's words are its
    script's own, so only what follows ``--`` counts there."""
    name = os.path.basename(tokens[0])
    if name in _PLAIN or name in SHELLS or name in ELSEWHERE or name in _LINE_PROGRAMS:
        return []
    starts: list[int] = []
    if not _INTERPRETER_RE.fullmatch(name):
        i = 1
        value = False                                   # the last word was an option
        while i < len(tokens) and i <= _MAX_FORMS and tokens[i] != "--":
            w = tokens[i]
            if w.startswith("-") and w != "-":
                value = True
            else:
                starts.append(i)
                if not value and not _BEFORE_COMMAND_RE.fullmatch(w):
                    break
                value = False
            i += 1
    if "--" in tokens[1:]:
        starts.append(tokens.index("--", 1) + 1)
    out = []
    for i in dict.fromkeys(starts):
        t = tokens[i:]
        if not _starts_command(t):
            continue
        if os.path.basename(t[0]) in SHELLS and i > 1 and tokens[i - 1] != "--" \
                and not (len(t) > 1 and t[1].startswith("-")):
            continue                                    # a language: `pygmentize -l sh`
        out.append(t)
    return out


def _runs_next(tokens: list[str]) -> "tuple[list[list[str]], bool]":
    """``(the commands *tokens*' program runs, whether they were read as an unknown
    launcher's)``. *tokens* start at a program."""
    end = _runner_end(tokens)
    if end is not None:
        return [tokens[end:]], False
    found = _launch_end(tokens)
    if found is not None:
        i, glued, _chdir = found
        if glued is not None:
            return [_env_split_words(glued, tokens, i)], False
        rest = tokens[i:]
        if os.path.basename(tokens[0]) in ("parallel", "gparallel"):
            rest = rest[:next((k for k, t in enumerate(rest) if t.startswith(":::")), len(rest))]
        return [rest], False
    if _launcher_name(tokens[0]):                       # `command -v git` runs nothing
        return [], False
    name = os.path.basename(tokens[0])
    if name in _EXEC_OPTS:
        opts = _EXEC_OPTS[name]
        out = []
        for i, t in enumerate(tokens):
            if t in opts:
                j = next((k for k in range(i + 1, len(tokens)) if tokens[k] in (";", "\\;", "+")), len(tokens))
                out.append(tokens[i + 1:j])
        return out, False
    inner = _unwrap_runner(tokens)
    if inner is not None:
        return [inner], False
    return _unknown_launch(tokens), True


def program_forms(tokens: list[str]) -> list[list[str]]:
    """*tokens* (one simple command) from every place where a program stands: the command as
    written (past shell keywords), then what each launcher in front of it runs, one at a
    time, down to the program that runs in the end: ``timeout 9 sudo -n ls`` gives itself,
    ``sudo -n ls`` and ``ls``. ``find … -exec A ; -exec B ;`` gives A and B. A rule about
    "what runs here" asks it of each form, so a launcher in front changes nothing: a word
    that is only data (``echo sudo ls``, ``grep sudo f``) starts no form.

    Launchers are _LAUNCHERS, the runners (_runner_end, _unwrap_runner) and, where it cannot
    misread data, a program this reader does not know (_unknown_launch); a command line a
    launcher hands to a shell as text is shell_lines'."""
    out: list[list[str]] = []
    names: set[str] = set()
    todo = [(tokens, False)]
    while todo:
        t, guessed = todo.pop()
        while t and (t[0] in _SHELL_KEYWORDS or t[0] in _PRECOMMAND_MODIFIERS):
            t = _after_exec(t) if t[0] == "exec" else t[1:]
        if not t:
            continue
        name = "=" if _is_assignment(t[0]) else os.path.basename(t[0])
        if len(out) < _MAX_FORMS or name not in names or (name != "=" and name not in _LAUNCHERS):
            out.append(t)
        names.add(name)
        k = next((k for k, w in enumerate(t) if not _is_assignment(w)), len(t))
        if k:
            todo.append((t[k:], guessed))
            continue
        inner, unknown = _runs_next(t)
        if unknown and guessed:
            continue                                    # one unknown program at most
        todo += [(c, guessed or unknown) for c in reversed(inner)]
    return out


def shell_lines(tokens: list[str]) -> list[str]:
    """The command lines a launcher *tokens* start with hands to a shell as text: ``watch
    'a | b'``, ``parallel 'a {}' ::: x``, ``su -c LINE`` / ``runuser`` / ``script`` /
    ``flock FILE -c LINE``, a package manager's shell mode (``npx -c LINE``), ``eval``,
    ``trap LINE SIG``, ``tmux new -d LINE``, ``git submodule foreach LINE``, ``git rebase
    --exec LINE``, ``git bisect run …``. (``sh -c`` needs its positional parameters:
    security_hooks._inner_shell_scripts.)"""
    if not tokens:
        return []
    name = os.path.basename(tokens[0])
    if name == "eval":
        return [" ".join(tokens[1:])]
    if name in ("watch", "parallel", "gparallel"):
        rest = tokens[_launch_end(tokens)[0]:]
        k = next((k for k, t in enumerate(rest) if t.startswith(":::")), len(rest))
        line, args = " ".join(rest[:k]), rest[k + 1:_MAX_FORMS + k]
        return [f"{line} {a}".strip() for a in args] or [line]
    if name in ("su", "runuser", "script", "flock"):
        for i, t in enumerate(tokens[1:], 1):
            m = re.fullmatch(r"-[A-Zabd-z]*c(.*)|--command(?:=(.*))?", t, re.S)
            if m:
                return [m.group(1) or m.group(2)] if m.group(1) or m.group(2) else tokens[i + 1:i + 2]
        return []
    if name in _LINE_PROGRAMS:
        words = tokens[1:_MAX_FORMS]
        tails = [i for i, t in enumerate(words) if name in ("tmux", "screen") and _starts_command(words[i:])]
        return [t for t in words if any(c.isspace() for c in t)] + [
            " ".join(shlex.quote(t) for t in words[i:]) for i in tails]
    if name == "git":
        for i, t in enumerate(tokens[1:_MAX_FORMS], 1):
            if t == "foreach" or (t == "run" and tokens[i - 1] == "bisect"):
                return [" ".join(tokens[i + 1:])]
            if t in ("--exec", "-x") and "rebase" in tokens[1:i]:
                return tokens[i + 1:i + 2]
            if t.startswith("--exec=") and "rebase" in tokens[1:i]:
                return [t.split("=", 1)[1]]
        return []
    line = _js_pm_shell_c_command(tokens)
    return [line] if line else []


# ── commands_in: the commands of a shell line, for readers that start from a string ──

#: a command line is read within its first 4 KB (bounded work on any input)
MAX_LINE_CHARS = 4096
#: the word a command substitution leaves in the command around it
_SUBST_WORD = "$(...)"
_WORD_BREAK = " \t\r\n;&|()<>"


def _line_parts(line: str) -> list[str]:
    """The text of each simple command of *line*, split at ``&& || ; | &`` and newlines,
    at ``(`` / ``)`` of a subshell and at a command substitution (``$(...)``, backticks,
    ``<(...)``), outside quotes. A substitution is a command of its own and stands as
    one ``$(...)`` word in the command around it. A ``#`` that starts a word comments
    out the rest of its line. Reading stops at the first ``<<`` outside quotes: a
    heredoc body or here-string is data, and what follows it on the line is not told
    apart from it here."""
    parts: list[str] = []
    cur: list[str] = []
    #: open groups: (kind, the text of the enclosing command, its quote state)
    stack: "list[tuple[str, list[str], str]]" = []
    quote = ""

    def flush() -> None:
        text = "".join(cur).strip()
        if text:
            parts.append(text)
        cur.clear()

    def open_subst(kind: str) -> None:
        nonlocal cur, quote
        stack.append((kind, cur, quote))
        cur, quote = [], ""

    def close_subst() -> None:
        nonlocal cur, quote
        flush()
        _kind, outer, quote = stack.pop()
        cur = outer
        cur.append(_SUBST_WORD)

    i, n = 0, min(len(line), MAX_LINE_CHARS)
    while i < n:
        c = line[i]
        if quote == "'":
            cur.append(c)
            if c == "'":
                quote = ""
            i += 1
            continue
        if c == "\\" and i + 1 < n:
            if line[i + 1] != "\n":            # a backslash-newline joins the lines
                cur.append(line[i:i + 2])
            i += 2
            continue
        if quote == '"' and c == '"':
            quote = ""
            cur.append(c)
            i += 1
            continue
        if line.startswith("$(", i):
            open_subst("$")
            i += 2
            continue
        if c == "`":
            if stack and stack[-1][0] == "`":
                close_subst()
            else:
                open_subst("`")
            i += 1
            continue
        if quote == '"':
            cur.append(c)
            i += 1
            continue
        # unquoted
        if c in "'\"":
            quote = c
            cur.append(c)
        elif c == "#" and (not cur or cur[-1][-1:] in _WORD_BREAK):
            j = line.find("\n", i, n)
            i = n if j < 0 else j
            continue
        elif line.startswith("<<", i):
            break
        elif c == "(":
            if cur and cur[-1][-1:] in ("<", ">", "="):
                open_subst("$")                 # <(...) >(...) and NAME=(...): a word
            else:
                flush()
                stack.append(("(", [], ""))
        elif c == ")":
            if stack and stack[-1][0] == "(":
                flush()
                stack.pop()
            elif stack and stack[-1][0] == "$":
                close_subst()
            else:
                flush()
        elif line.startswith(("&&", "||"), i):
            flush()
            i += 2
            continue
        elif c in ";|\n" or (c == "&" and line[i + 1:i + 2] != ">"
                             and (not cur or cur[-1][-1:] not in "<>")):
            flush()
        else:
            cur.append(c)
        i += 1
    flush()
    while stack:                                # unclosed groups: their commands still ran
        _kind, outer, _q = stack.pop()
        cur = outer
        flush()
    return parts


def _words(text: str) -> list[str]:
    try:
        return shlex.split(text)
    except ValueError:                          # an unbalanced quote: plain words
        return text.split()


def commands_in(line: str) -> list[list[str]]:
    """The commands a shell *line* runs, each as its words with every wrapper removed
    (_unwrap_program), in order (_line_parts says where a command starts and what is
    not read). ``cd x && "$SWARM_BACKEND_BIN" py -m scripts.capped 100 -- pytest -q``
    gives ``[["cd", "x"], ["pytest", "-q"]]``; ``grep "pytest -q" f`` runs only grep."""
    if not isinstance(line, str):
        return []
    out = []
    for part in _line_parts(line):
        words = _unwrap_program(_words(part))
        if words:
            out.append(words)
    return out
