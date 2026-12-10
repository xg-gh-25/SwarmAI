"""Brain gate: this Brain's repositories are not pushed with git.

For a repository whose remote takes changes another way (a code-review command, a
merge service that owns the remote), a ``git push`` from an agent is never right. Enable
it for a Brain by copying it into the Brain's ``3-gates/``
(``python -m core.gate_templates add <Brain> no_git_push``) and naming it in the Project
Agent definition's ``gates.enforce``.

Protocol (a Brain gate, ``core.project_agent_session.run_gates``): the tool call arrives as
JSON on stdin (``tool_name``, ``tool_input``); exit 0 lets it through, exit 2 refuses it
with the reason on stderr. Only shell commands are read.

What it refuses: every simple command of the line (after ``;``, ``&&``, ``||``, ``|``,
``&``, a newline, ``( )``; past variable assignments, the words that open a compound
command such as ``if``, ``do``, ``{`` or ``!``, and a wrapper with its own options such as
``sudo -u x``, ``timeout 10``, ``xargs -n1`` or ``env -i``) that is ``git`` running
``push``, ``send-pack``, ``http-push``, ``subtree push`` or ``lfs push`` (or one of git's
own programs run by its file name: ``git-push``, ``/usr/lib/git-core/git-send-pack``), or a git command line another git
command runs (``for-each-repo``, ``submodule foreach``, ``rebase -x``, ``bisect run``,
``difftool`` / ``mergetool -x`` / ``--extcmd``); a git alias defined on the line (``-c
alias.*``, ``GIT_CONFIG_*`` variables wherever they are set, ``git config alias.*``), since
an alias can hide a push; a subcommand built when the line runs (``git $SUB``, ``git
$(...)``); ``xargs git`` with no subcommand (it comes from stdin). A program not known to
only print or search text (``echo``, ``grep``, ...) is taken to run what follows it: a bare
``git`` among its words (``flock x git push``, ``find -exec git push``) and a quoted command
line (``script -c '...'``, ``ssh host '...'``) are judged too. It reads the command lines
nested in this one: ``sh -c`` / ``bash -c`` and ``eval`` strings, ``env -S`` strings,
``$( )`` and backtick substitutions (double-quoted ones included, single-quoted ones not),
a heredoc a shell or ``ssh`` reads (a ``<<TAG`` inside quotes opens none), and the value of
any ``key=<command line>`` word (``-c core.fsmonitor=...``, ``GIT_EXTERNAL_DIFF=...``,
``--extcmd=...``; one the shell expands later, ``git${IFS}push``, too). On a line that says
push it also refuses a command or git subcommand whose name the shell rewrites before
running it (``$G``, ``g$()it``, ``git${IFS}push``, ``gi?``, ``gi[t]``, ``{git,push}``,
``git {push,x}``), wrapped or not, a shell alias for git (``alias g=git``),
a line nested too deep and a line that cannot be split into words. A commit message or a
file body that only talks about ``git push`` is not a command and passes.

What it is not: a security boundary. Like the product's own check of a reserved push
(``core.security_hooks._is_reserved_action``), it keeps a session from pushing by habit or
by mistake. It does not see an alias already in a git config file, a command git runs from
a config file, or a program that pushes by itself (``python -c``, a script written first):
the credentials a session gets are the control behind it. Standard library only.
"""
from __future__ import annotations

import json
import re
import shlex
import sys

#: git's global options that take their value as the next word
_GIT_VALUE_OPTS = {"-C", "-c", "--git-dir", "--work-tree", "--namespace", "--super-prefix",
                   "--config-env", "--exec-path", "--list-cmds", "--attr-source"}
#: a wrapper that runs the rest of its line as a command, after its own options
_WRAPPERS = {"env", "command", "builtin", "exec", "nohup", "time", "timeout", "sudo", "doas",
             "xargs", "nice", "ionice", "chrt", "stdbuf", "setsid", "watch", "caffeinate"}
#: words that open a compound command or negate one: the command follows them
_KEYWORDS = {"if", "then", "else", "elif", "fi", "do", "done", "while", "until", "for",
             "select", "case", "esac", "{", "}", "!", "function", "coproc"}
#: programs that run a heredoc or a ``-c`` string as a command line
_SHELLS = {"sh", "bash", "zsh", "dash", "ksh", "ssh"}
#: programs that only print or search text: a ``git`` among their arguments is text
_INERT = {"echo", "printf", "grep", "egrep", "fgrep", "rg", "ag", "ack", "which", "type",
          "whereis", "man", "apropos", "whatis", "tldr", "true", ":"}
#: git subcommands that run a command line given as an argument (submodule foreach,
#: rebase -x, bisect run, difftool/mergetool -x / --extcmd)
_GIT_RUNNERS = {"submodule", "rebase", "bisect", "difftool", "mergetool", "filter-branch"}
_GIT_CONFIG_ALIAS = re.compile(r"(?:^|\s)GIT_CONFIG_(?:KEY_\d+|PARAMETERS)=\S*alias\.", re.IGNORECASE)
_OPERATORS = {";", "&&", "||", "|", "&", "(", ")", "|&", ";;"}
_ASSIGNMENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_PUSH = re.compile(r"\bpush\b|\bsend-pack\b")
#: a command word the shell rewrites before it runs (g$()it, git${IFS}push, gi?, gi[t],
#: {git,push}, g\\it); the test commands ``[`` and ``[[`` are names, not patterns
_REWRITTEN = re.compile(r"[$`*?\[{\\]")
_TEST_COMMANDS = {"[", "[["}
_HEREDOC = re.compile(r"(?<!<)<<-?[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
_MAX_DEPTH = 6

REASON = ("this repository is not pushed with git: deliver the change the way the Brain's "
          "delivery says (for example its code-review command)")


def _unquoted(command: str) -> str:
    """*command* with what single and double quotes enclose blanked out (same length, its
    newlines kept), so an operator is looked for only where the shell sees one."""
    out, single, double, i = [], False, False, 0
    while i < len(command):
        c = command[i]
        if c == "\\" and not single and i + 1 < len(command):
            out.append("__" if command[i + 1] != "\n" else "_\n")
            i += 2
            continue
        if c == "'" and not double:
            single = not single
            out.append(c)
        elif c == '"' and not single:
            double = not double
            out.append(c)
        else:
            out.append(c if c == "\n" or not (single or double) else "_")
        i += 1
    return "".join(out)


def _heredocs(command: str) -> tuple[str, list[tuple[str, str]]]:
    """(*command* without its heredoc bodies, [(the line that opens a heredoc, its body)]).
    A ``<<TAG`` inside quotes opens nothing (the shell runs the lines after it)."""
    lines = command.split("\n")
    masked = _unquoted(command).split("\n")
    kept: list[str] = []
    bodies: list[tuple[str, str]] = []
    i = 0
    while i < len(lines):
        line, seen = lines[i], masked[i]
        kept.append(line)
        i += 1
        for m in _HEREDOC.finditer(seen):
            tag, body = m.group(2), []
            while i < len(lines) and lines[i].strip() != tag:
                body.append(lines[i])
                i += 1
            i += 1                                      # the terminator
            bodies.append((line, "\n".join(body)))
    return "\n".join(kept), bodies


def _substitutions(command: str) -> list[str]:
    """The text of each ``$( )``, ``<( )``, ``>( )`` and backtick substitution, double-quoted
    ones included (the shell runs those), single-quoted ones not (it does not)."""
    out: list[str] = []
    i, n, single, double = 0, len(command), False, False
    while i < n:
        c = command[i]
        if c == "\\" and not single:
            i += 2
            continue
        if c == "'" and not double:
            single = not single
        elif c == '"' and not single:
            double = not double
        elif not single and c == "`":
            j = command.find("`", i + 1)
            j = n if j < 0 else j
            out.append(command[i + 1:j])
            i = j
        elif not single and command.startswith(("$(", "<(", ">("), i):
            depth, j = 1, i + 2
            while j < n and depth:
                depth += {"(": 1, ")": -1}.get(command[j], 0)
                j += 1
            out.append(command[i + 2:j - 1] if depth == 0 else command[i + 2:])
            i = j - 1
        i += 1
    return out


def _words(command: str) -> list[str]:
    text = command.replace("\n", " ; ").replace("`", " ; ")
    lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()")
    lexer.whitespace_split = True
    lexer.commenters = ""
    return list(lexer)


def _segments(words: list[str]) -> list[list[str]]:
    out: list[list[str]] = [[]]
    for w in words:
        if w in _OPERATORS or (w and set(w) <= set(";&|()")):
            out.append([])
        else:
            out[-1].append(w)
    return [s for s in out if s]


def _base(word: str) -> str:
    return word.rsplit("/", 1)[-1]


def _git_word(word: str) -> "str | None":
    """For ``git`` "", for one of git's own programs run by its file name (``git-push``,
    ``/usr/lib/git-core/git-send-pack``) the subcommand it is; else None."""
    base = _base(word)
    if base == "git":
        return ""
    return base[4:] if base.startswith("git-") and len(base) > 4 else None


def _rewritten(word: str) -> bool:
    """True for a word the shell rewrites before it is a command name or subcommand."""
    return word not in _TEST_COMMANDS and bool(_REWRITTEN.search(word))


def _git_pushes(args: list[str], via_xargs: bool, command: str) -> bool:
    """True when ``git <args>`` pushes or may (an alias defined on the line)."""
    i, sub = 0, ""
    while i < len(args):
        a = args[i]
        if a in ("-c", "--config-env") and i + 1 < len(args):
            if "alias." in args[i + 1].lower():
                return True
            i += 2
            continue
        if a.startswith(("-c", "--config-env=")) and "alias." in a.lower():
            return True
        if a in _GIT_VALUE_OPTS:
            i += 2
            continue
        if a.startswith("-"):
            i += 1
            continue
        sub = a
        break
    rest = args[i + 1:]
    if sub in ("push", "send-pack", "http-push"):
        return True
    if sub == "config":
        return any(t.lower().startswith("alias.") for t in rest)
    if sub in ("subtree", "lfs"):
        return "push" in rest or "send-pack" in rest
    if sub == "for-each-repo":                      # the rest is a git command line it runs
        line, k = [], 0
        while k < len(rest):
            if rest[k] == "--config":               # --config <key>
                k += 2
                continue
            if not rest[k].startswith("--config="):
                line.append(rest[k])
            k += 1
        return _git_pushes(line, False, command)
    if sub in _GIT_RUNNERS:                         # a command line it runs, as an argument
        joined = " ".join(t.split("=", 1)[-1] if t.startswith("--") else t for t in rest)
        return any(_pushes(t, 1) for t in rest if any(ch.isspace() for ch in t)) or _pushes(joined, 1)
    if sub.startswith("$"):
        return True                                 # a subcommand built when it runs
    if _rewritten(sub):
        return True                                 # git {push,x}, git pu?h: known only once expanded
    return not sub and via_xargs                    # xargs git: the subcommand comes from stdin


def _segment_pushes(seg: list[str], command: str, depth: int) -> bool:
    # a git alias set from the environment, wherever it is set (FOO=, env FOO=, export FOO=)
    if any(_GIT_CONFIG_ALIAS.search(w) for w in seg):
        return True
    i, via_xargs = 0, False
    while i < len(seg):
        w = seg[i]
        if _ASSIGNMENT.match(w):
            i += 1
        elif w in _KEYWORDS:
            i += 1
        elif _base(w) in _WRAPPERS:
            via_xargs = via_xargs or _base(w) == "xargs"
            if _base(w) == "env" and "-S" in seg[i + 1:]:
                j = seg.index("-S", i + 1)
                if j + 1 < len(seg) and _pushes(seg[j + 1], depth + 1):
                    return True
            # a wrapper's own options and values (sudo -u x, timeout 10, xargs -n1): the
            # command it runs is the next git, shell, eval or $-word
            j = next((k for k in range(i + 1, len(seg))
                      if _base(seg[k]) in ("eval", *_SHELLS) or _git_word(seg[k]) is not None
                      or _rewritten(seg[k])), None)
            if j is None:
                return False
            i = j
        else:
            break
    if i >= len(seg):
        return False
    head, rest = _base(seg[i]), seg[i + 1:]
    if _rewritten(seg[i]) and _PUSH.search(command):
        return True            # the command's name is only known once the shell rewrites it
    if head == "alias" and any(re.search(r"\bgit\b", a) for a in rest) and _PUSH.search(command):
        return True            # a shell alias for git, used on the same line
    if _git_word(seg[i]) is not None:
        sub = _git_word(seg[i])
        return _git_pushes([sub, *rest] if sub else rest, via_xargs, command)
    if head not in _INERT:
        # a program not known to only print text may run what follows it: a bare git
        # among its words (flock x git push, find -exec git push, strace git push) and a
        # quoted command line (script -c '...', ssh host '...')
        for k, w in enumerate(rest):
            sub = _git_word(w)
            if sub is not None and _git_pushes([sub, *rest[k + 1:]] if sub else rest[k + 1:],
                                               via_xargs or head == "xargs", command):
                return True
            if any(ch.isspace() for ch in w) and _pushes(w, depth + 1):
                return True
    if head.startswith("$"):
        return bool(_PUSH.search(command))           # the command's name is a variable
    if head == "eval":
        return _pushes(" ".join(rest), depth + 1)
    if head in _SHELLS:
        for j, a in enumerate(rest):
            if a.startswith("-") and not a.startswith("--") and "c" in a[1:] and j + 1 < len(rest):
                return _pushes(rest[j + 1], depth + 1)
        if head == "ssh":                            # ssh host <command line>
            return _pushes(" ".join(a for a in rest[1:] if not a.startswith("-")), depth + 1)
    return False


def _pushes(command: str, depth: int = 0) -> bool:
    if depth > _MAX_DEPTH:
        return bool(_PUSH.search(command))
    command, bodies = _heredocs(command)
    for line, body in bodies:
        try:
            runs_it = any(_base(w) in _SHELLS for w in _words(line))
        except ValueError:
            runs_it = True
        if runs_it and _pushes(body, depth + 1):
            return True
    if any(_pushes(inner, depth + 1) for inner in _substitutions(command)):
        return True
    try:
        words = _words(command)
    except ValueError:
        return bool(re.search(r"\bgit\b", command) and _PUSH.search(command))
    for w in words:                                  # key=<command line> (fsmonitor, ext diff, ...)
        value = w.split("=", 1)[1] if "=" in w else ""
        if any(ch.isspace() for ch in value) and _pushes(value, depth + 1):
            return True
        if ("$" in value or "\\" in value) and re.search(r"\bgit\b", value) and _PUSH.search(value):
            return True        # a command line the shell builds later (git${IFS}push)
    return any(_segment_pushes(seg, command, depth) for seg in _segments(words))


def main() -> int:
    try:
        event = json.loads(sys.stdin.read() or "{}")
    except ValueError:
        print("the tool call could not be read", file=sys.stderr)
        return 2
    if not isinstance(event, dict) or event.get("tool_name") != "Bash":
        return 0
    tool_input = event.get("tool_input")
    command = tool_input.get("command") if isinstance(tool_input, dict) else None
    if isinstance(command, str) and _pushes(command):
        print(REASON, file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
