"""command_wrappers — the one definition of "this shell command runs CMD under a wrapper".

A wrapper is a word (and its own options and values) in front of a command that runs the
command instead of being it: an env assignment, ``env`` / ``sudo`` / ``nice`` / ``time`` /
``nohup`` / ``command``, a wall-clock cap (``timeout`` / ``gtimeout`` DUR, the perl
``@ARGV`` cap), shell keywords and ``exec``, ``xargs``, ``uv|poetry|pdm run`` and the
package-manager runners (``npx``, ``npm exec``, ``pnpm|yarn dlx``, ``bunx``, ...).

Every reader that needs the command behind its wrappers asks here: the gates
(``core.security_hooks`` re-exports these names, so its callers and tests import them from
there as before), and the readers that start from a command string.

Token readers (each works on one simple command's words):
- ``_skip_leading_wrappers(tokens)`` — a suffix of *tokens*: env assignments and wrapper
  words stripped from the front (callers rely on it being a suffix).
- ``_unwrap_program(tokens)`` — *tokens* from the program that really runs.
- ``_strip_wrappers(tokens)`` / ``_command_words(tokens)`` — the same with each wrapper's
  own options skipped (``env -iu NAME``, ``sudo -u root``, ``env -S STRING`` split).

Fail closed: a shape that does not parse leaves the tokens as they are (the wrapper
program is judged); a token that could be the command is never dropped.
"""
from __future__ import annotations

import os
import re
import shlex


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


def _strip_wrappers(tokens: list[str]) -> list[str]:
    """*tokens* without leading env assignments and command wrappers, each with its own
    options (``env -i``, ``env -iu NAME``, ``nice -n 5``, ``command -p``, ``time -p``,
    ``sudo -u root``, ``doas -nu root``, ``timeout -k 5 60``); ``env -S STRING`` gives
    STRING's words as env's own. _skip_leading_wrappers skips a wrapper word but leaves its
    options in front of the command."""
    while tokens:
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
            return tokens
        values = _WRAPPER_VALUE_OPTS[t]
        i = 1
        while i < len(tokens) and tokens[i].startswith("-") and tokens[i] != "-":
            o = tokens[i]
            if o == "--":
                i += 1
                break
            if o.startswith("--"):
                if t == "env" and (o == "--split-string" or o.startswith("--split-string=")):
                    glued = o.split("=", 1)[1] if "=" in o else ""
                    return _env_split_string(glued, tokens, i)
                i += 2 if o in values else 1
                continue
            # a short cluster: the first value-taking letter takes the rest or the next word
            letters = o[1:]
            k = next((j for j, ch in enumerate(letters) if ch in _WRAPPER_VALUE_LETTERS[t]), -1)
            if k < 0:
                i += 1
                continue
            if t == "env" and letters[k] == "S":
                return _env_split_string(letters[k + 1:], tokens, i)
            i += 1 if letters[k + 1:] else 2
        tokens = tokens[i:]
    return tokens


def _env_split_string(glued: str, tokens: list[str], i: int) -> list[str]:
    """``env … -S STRING rest``: env runs STRING split into words (its own options
    first, so they are read as env's), then *rest*."""
    line = glued if glued else (tokens[i + 1] if i + 1 < len(tokens) else "")
    rest = tokens[i + 1:] if glued else tokens[i + 2:]
    try:
        words = shlex.split(line)
    except ValueError:
        words = [line]
    return _strip_wrappers(["env"] + words + rest)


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
    coverage check; under-recognition would fail-OPEN."""
    i = 0
    while i < len(tokens):
        t = tokens[i]
        if "=" in t and t.split("=", 1)[0].replace("_", "").isalnum() and not t.startswith("-"):
            i += 1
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
    return tokens[i:]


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
    shell keywords (`do`, `then`, `{`, `!`, `exec`), `xargs [opts]`, the sanctioned
    perl-alarm cap (`perl -e '...@ARGV...' CMD`), `uv|poetry|pdm run`, and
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
