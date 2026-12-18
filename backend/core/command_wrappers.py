"""command_wrappers — the one definition of "this shell command runs CMD under a wrapper".

A wrapper is a word (and its own options and values) in front of a command that runs the
command instead of being it: an env assignment, ``env`` / ``sudo`` / ``nice`` / ``time`` /
``nohup`` / ``command`` with their own options (``env -u X``, ``env -i``, ``nice -n N``),
a wall-clock cap (``timeout`` / ``gtimeout`` DUR, the perl ``@ARGV`` cap, the backend's
``<python> -m scripts.capped <seconds> [--] CMD``), ``<python> -m scripts.mutation_check
<spec> [options] -- CMD``, shell keywords and ``exec``, ``xargs``, ``uv|poetry|pdm run`` and
the package-manager runners (``npx``, ``npm exec``, ``pnpm|yarn dlx``, ``bunx``, ...).
``<python>`` is an interpreter by name or path, or the backend program
(``"$SWARM_BACKEND_BIN" [py]``, or a path to it).

Every reader that needs the command behind its wrappers asks here: the gates
(``core.security_hooks`` re-exports these names, so its callers and tests import them from
there as before), ``core.shell_segments.command_tokens``, and the readers that start from a
command string (``commands_in``: Swarm Out run results and ``core.declared_checks``, the
rerun nudge). The chat display has the same definition in
``desktop/src/pages/chat/commandWrappers.ts`` for the wrappers it strips; one case list
(``desktop/src/pages/chat/__fixtures__/command-wrapper-cases.json``) is read by the tests of
both, so a wrapper one side does not know turns that side red. A new wrapper is one change
here, one there, and its cases in that list.

Token readers (each works on one simple command's words):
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


#: the short options of the command wrappers that take a value: in a cluster
#: (`env -iu NAME`, `doas -nu root`) the value is the rest of the cluster or the next word
_WRAPPER_VALUE_LETTERS = {"env": "uCSaP", "nice": "n", "time": "of", "command": "",
                          "nohup": "", "sudo": "ugCDhprtUTRac", "doas": "uCa"}
#: the long options of the command wrappers that take a value (the next word)
_WRAPPER_VALUE_OPTS = {
    "env": frozenset({"-u", "--unset", "-C", "--chdir"}),
    "nice": frozenset({"-n", "--adjustment"}),
    "time": frozenset({"-o", "--output", "-f", "--format"}),
    "command": frozenset(),
    "nohup": frozenset(),
    "sudo": frozenset({"-u", "--user", "-g", "--group", "-C", "--close-from", "-D",
                       "--chdir", "-h", "--host", "-p", "--prompt", "-r", "--role", "-t",
                       "--type", "-U", "--other-user", "-T", "--command-timeout", "-R",
                       "--chroot"}),
    "doas": frozenset({"-u", "-C"}),
}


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
    values = _WRAPPER_VALUE_OPTS.get(name, frozenset())
    letters_with_value = _WRAPPER_VALUE_LETTERS.get(name, "")
    cd_letter, cd_long = _CHDIR_OPTS.get(name, ("", ""))
    chdir = None
    while i < len(tokens) and tokens[i].startswith("-") and tokens[i] != "-":
        o = tokens[i]
        if o == "--":
            return i + 1, None, chdir
        if o.startswith("--"):
            if name == "env" and (o == "--split-string" or o.startswith("--split-string=")):
                return i, (o.split("=", 1)[1] if "=" in o else ""), chdir
            if cd_long and o == cd_long:
                chdir = tokens[i + 1] if i + 1 < len(tokens) else ""
            elif cd_long and o.startswith(cd_long + "="):
                chdir = o.split("=", 1)[1]
            i += 2 if o in values else 1
            continue
        # a short cluster: the first value-taking letter takes the rest or the next word
        letters = o[1:]
        k = next((j for j, ch in enumerate(letters) if ch in letters_with_value), -1)
        if k < 0:
            i += 1
            continue
        if name == "env" and letters[k] == "S":
            return i, letters[k + 1:], chdir
        if letters[k] == cd_letter:
            chdir = letters[k + 1:] or (tokens[i + 1] if i + 1 < len(tokens) else "")
        i += 1 if letters[k + 1:] else 2
    return i, None, chdir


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
        t = tokens[0]
        if "/" in t and os.path.basename(t) in _WRAPPER_VALUE_OPTS.keys() | _WRAPPERS_DURATION:
            t = os.path.basename(t)          # a wrapper by its path: `/usr/bin/env git …`
            tokens = [t, *tokens[1:]]
        if "=" in t and t.split("=", 1)[0].replace("_", "").isalnum() and not t.startswith("-"):
            tokens = tokens[1:]
            continue
        if t in _WRAPPERS_DURATION:
            i = 1
            while i < len(tokens) and tokens[i].startswith("-"):
                i += 2 if tokens[i] in _TIMEOUT_VALUE_OPTS and i + 1 < len(tokens) else 1
            if i < len(tokens) and tokens[i] not in _WRAPPER_VALUE_OPTS \
                    and tokens[i] not in _WRAPPERS_DURATION:
                i += 1          # the duration
            tokens = tokens[i:]
            continue
        if t not in _WRAPPER_VALUE_OPTS:
            return tokens, chdir
        i, glued, d = _wrapper_opts_end(t, tokens, 1)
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


def _env_split_string(glued: str, tokens: list[str], i: int) -> list[str]:
    """``env … -S STRING rest``: env runs STRING split into words (its own options
    first, so they are read as env's), then *rest*."""
    return _strip_wrappers(_env_split_words(glued, tokens, i))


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


# Wrappers that take NO positional argument of their own before the wrapped command.
_WRAPPERS_NOARG = {"sudo", "env", "command", "nice", "nohup", "time"}
# Wrappers that REQUIRE a positional argument (a duration) before the wrapped command:
# `timeout 600 git commit`. Adding only the wrapper NAME to the no-arg set would leave
# the duration (`600`) as tokens[0] != "git" → the commit goes UNRECOGNIZED → fail-OPEN
# (run_68245424 / Gate-1 catch). So these must also skip their following non-flag arg.
_WRAPPERS_DURATION = {"timeout", "gtimeout"}
#: the no-arg wrappers whose own options _skip_leading_wrappers skips too (``env -u X``,
#: ``env -i``, ``nice -n 5``, ``time -p``). ``sudo`` / ``command`` / ``nohup`` keep their
#: options in front of the command there, as before: what reads the suffix judges a
#: ``sudo -u x …`` as the person's whatever it runs (_command_words reads through it).
_SUFFIX_OPTION_WRAPPERS = frozenset({"env", "nice", "time"})


# GNU `timeout` options that CONSUME a following value token (space form). The =form
# is self-contained. Missing one here is a FAIL-OPEN: its value would be mis-read as the
# duration positional, the real duration shifts to tokens[0] != "git", and the wrapped
# `git commit` goes UNRECOGNIZED → gate skipped (run_68245424 Gate-2 security finding:
# `-k`/`--kill-after` was missing → `timeout -k 5 600 git commit` bypassed the gate).
_TIMEOUT_VALUE_OPTS = {"-s", "--signal", "-k", "--kill-after"}


def _skip_leading_wrappers(tokens: list[str]) -> list[str]:
    """Strip env-assignments and command wrappers from the FRONT of a segment, returning
    the tokens starting at the real command word. Handles both no-arg wrappers
    (`sudo`/`env`/…) and duration-arg wrappers (`timeout <dur>`/`gtimeout <dur>`), the
    latter also skipping any leading options (`--foreground`, `-s SIG`, `-k DUR`, their
    =forms) AND the mandatory DURATION positional, so `timeout -s KILL -k 5 600 git
    commit` resolves to `git commit`.

    FAIL-CLOSED duration handling: the duration positional is consumed ONLY if, after the
    options, the next token is NOT already the wrapped command. If a malformed/novel
    option layout leaves `git` as the next token, we do NOT swallow it as a duration —
    the wrapped command stays visible (recognizing the commit = the safe direction for a
    gate). Over-recognition (treating a non-commit as a commit) only adds a redundant
    coverage check; under-recognition would fail-OPEN.

    The own options of ``env`` / ``nice`` / ``time`` are skipped with them (``env -u X``,
    ``env -i``, ``nice -n 5``: _SUFFIX_OPTION_WRAPPERS, _wrapper_opts_end); at ``env -S STRING`` the suffix
    starts at that option (STRING holds the command, and a suffix cannot split it: the
    caller sees the option, as before). The command runners (``_runner_end``:
    ``scripts.capped``, ``scripts.mutation_check``, the perl cap) are skipped too."""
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
        t = tokens[i]
        runner = _runner_end(tokens[i:])
        if runner is not None:
            i += runner
        elif "=" in t and t.split("=", 1)[0].replace("_", "").isalnum() and not t.startswith("-"):
            assigns.append(t)
            i += 1
        elif os.path.basename(t) in _SUFFIX_OPTION_WRAPPERS:
            i, glued, _chdir = _wrapper_opts_end(os.path.basename(t), tokens, i + 1)
            if glued is not None:
                break
        elif os.path.basename(t) in _WRAPPERS_NOARG:      # `/usr/bin/env` too
            i += 1
        elif os.path.basename(t) in _WRAPPERS_DURATION:
            # Skip the wrapper + its own options (value-taking opts consume their value),
            # then the DURATION positional — but never swallow the wrapped command itself.
            i += 1
            while i < len(tokens) and tokens[i].startswith("-"):
                if tokens[i] in _TIMEOUT_VALUE_OPTS and i + 1 < len(tokens):
                    i += 2  # option + its separate value token
                else:
                    i += 1  # =form / value-less option
            # Consume the duration positional ONLY if it is not already the command.
            # (A bare `timeout git commit` with no duration is malformed, but keeping
            # `git` visible is the fail-CLOSED choice — recognize the commit.)
            if i < len(tokens) and tokens[i] not in ("git",) and tokens[i] not in _WRAPPERS_NOARG and tokens[i] not in _WRAPPERS_DURATION:
                i += 1  # the duration positional (e.g. 600, 5s, 1m)
        else:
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
        if base in _WRAPPERS_DURATION:
            j = i + 1
            while j < len(tokens) and tokens[j].startswith("-"):
                j += 2 if tokens[j] in _TIMEOUT_VALUE_OPTS and j + 1 < len(tokens) else 1
            if j < len(tokens) and tokens[j] not in ("git",) and tokens[j] not in _WRAPPERS_NOARG \
                    and tokens[j] not in _WRAPPERS_DURATION:
                j += 1
            i = j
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


_XARGS_VALUE_OPTS = frozenset({"-n", "-I", "-P", "-L", "-d", "-E", "-s", "-a"})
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

    Handles env assignments and timeout/sudo-style wrappers (_skip_leading_wrappers),
    the command runners (``scripts.capped``, ``scripts.mutation_check``: _runner_end),
    shell keywords (`do`, `then`, `{`, `!`, `exec`), `xargs [opts]`, the perl-alarm cap
    (`perl -e '...@ARGV...' CMD`), `uv|poetry|pdm run`, and
    `npx` / `npm exec` / `bunx` / `pnpx` / `pnpm|yarn [opts] exec|dlx` /
    `bun [opts] x` (whose package token becomes the program), and a `function NAME`
    prefix. A package-manager shell mode (`pnpm [opts] exec|dlx -c STRING`, `pnpx -c`,
    `npx -c`, `npm exec -c|--call`; see _js_pm_shell_c_command) is returned unchanged
    from the package-manager token on; _js_pm_shell_c_command extracts its STRING."""
    for _ in range(10):  # bounded: each pass strips at least one token
        tokens = _skip_leading_wrappers(tokens)
        if not tokens:
            return tokens
        if tokens[0] == "exec":
            tokens = _after_exec(tokens)  # `exec -ca NAME git …` runs git
            continue
        if tokens[0] in _SHELL_KEYWORDS or tokens[0] in _PRECOMMAND_MODIFIERS:
            tokens = tokens[1:]
            continue
        if tokens[0] == "function":
            tokens = tokens[2:]  # `function NAME { body` — the body starts after NAME
            continue
        w = os.path.basename(tokens[0])
        if w == "xargs":
            tokens = tokens[_skip_dash_opts(tokens, 1, _XARGS_VALUE_OPTS):]
            continue
        if w == "perl":
            i, script = 1, None
            while i < len(tokens) and tokens[i].startswith("-"):
                t = tokens[i]
                if not t.startswith("--") and t.endswith(("e", "E")) and i + 1 < len(tokens):
                    script = tokens[i + 1]
                    i += 2
                    continue
                i += 1
            if script is not None and "@ARGV" in script and i < len(tokens):
                tokens = tokens[i:]
                continue
            return tokens
        if w in ("uv", "poetry", "pdm") and len(tokens) > 1 and tokens[1] == "run":
            tokens = tokens[_skip_dash_opts(tokens, 2, frozenset()):]
            continue
        if w in _JS_PM_SHELL_PROGRAMS and _js_pm_shell_c_command(tokens) is not None:
            return tokens  # shell mode: the caller classifies the string
        start = -1
        if w in ("npx", "bunx", "pnpx", "pnx"):
            start = 1
        elif w == "npm" and len(tokens) > 1 and tokens[1] in ("exec", "x"):
            start = 2
        elif w in _JS_PM_VALUE_OPTS:
            j = _skip_dash_opts(tokens, 1, _JS_PM_VALUE_OPTS[w])
            if j < len(tokens) and tokens[j] in _JS_PM_EXEC_SUBCOMMANDS[w]:
                start = j + 1
        if start >= 0:
            i = _skip_dash_opts(tokens, start, _JS_EXEC_VALUE_OPTS)
            if i >= len(tokens):
                return []
            pkg = tokens[i]
            if not pkg.startswith("@"):
                pkg = pkg.split("@", 1)[0]  # vitest@1.2 → vitest
            tokens = [pkg] + tokens[i + 1:]
            continue
        return tokens
    return tokens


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
