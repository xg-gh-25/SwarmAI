"""What the exec-time ``git`` shim asks before a possible discard runs (design
docs/design/2026-12-16-approval-model-redesign.md §3.2; the shim is core/exec_shims).

``python -m core.exec_guard git -- <the git arguments>`` runs in the agent's shell, in the
directory and environment the git call has, so ``-C``, ``GIT_DIR=`` and ``$W`` are already
what git will see. Nobody is asked; in order:

1. the call does not discard uncommitted work after all (the shim over-matches) → exit 0.
   A git alias is judged as what it expands to (with the call's own ``-c`` options). A
   shell alias (``!…``) runs its script with git's own directory first on PATH, so the
   shim never sees the git calls in it: a shell alias is refused
   (exit 3), as is a chain of more than ``_ALIAS_DEPTH`` aliases;
2. git's own ``rev-parse --show-toplevel`` gives the real repository (the worktree
   ``worktree remove`` removes, for that one); no work tree → exit 0 (git refuses itself);
3. another live session has uncommitted files there (``shared_checkout``'s facts, asked of
   the daemon: ``GET /api/system/foreign-uncommitted``) → refused (exit 3), naming the
   session and its files, with the way through: tell that session, or work in a worktree
   of your own;
4. the save cannot cover what is discarded (``clean -x`` / ``-X`` / ``-ff``,
   ``--recurse-submodules``) → refused (exit 3): delete by path, or commit first;
5. the repository's uncommitted state (or its stash entries) is saved under
   ``refs/swarm-preserved/`` (``core.preserve``); saved or nothing to save → exit 0 with
   the restore command on stderr; the save failed → refused (exit 3) with git's reason.

When the daemon cannot be asked (3), the other sessions' files are in the save of (5)
too, so the discard is saved and allowed. Every refusal and save writes one
``gate_decisions.jsonl`` row (``gate: exec_git_shim``, ``prompted: false``).

``python -m core.exec_guard rm-refused <path> <why>`` writes the rm shim's refusal row.

The shim directory is taken off ``PATH`` first, so this module's own git calls run the
real git.

Public: ``main``.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
from typing import Optional

#: exit code of a refusal (the shim prints nothing more, this module said why)
REFUSED = 3
_GATE_GIT = "exec_git_shim"
_GATE_RM = "exec_rm_shim"
_DAEMON_TIMEOUT_S = 4.0
_GIT_TIMEOUT_S = 10.0


def _strip_shim_path() -> None:
    shim = os.environ.get("SWARM_SHIM_DIR", "")
    if not shim:
        try:
            from core.exec_shims import bin_dir, sh_path
            shim = sh_path(bin_dir())
        except (ImportError, OSError):
            return
    parts = [p for p in os.environ.get("PATH", "").split(os.pathsep)
             if p and p.rstrip("/") != shim.rstrip("/")]
    os.environ["PATH"] = os.pathsep.join(parts)


def _say(text: str) -> None:
    sys.stderr.write(text.rstrip("\n") + "\n")
    sys.stderr.flush()


def _log(gate: str, decision: str, command: str, reason: str, rule: str, match: str) -> None:
    from core import gate_decision_log
    gate_decision_log.enable_production_log()
    gate_decision_log.record_decision(
        gate, decision,
        {"tool_name": "Bash", "tool_input": {"command": command},
         "session_id": os.environ.get("SWARM_APP_SESSION_ID")},
        reason, {"rule": rule, "match": match[:160], "prompted": False,
                 "source": "gate", "decided_by": "gate"})


def _global_opts(tokens: list[str]) -> list[str]:
    """The git options before the subcommand (``-C x``, ``-c k=v``, ``--git-dir=…``)."""
    k = 1
    while k < len(tokens):
        t = tokens[k]
        if t in ("-C", "-c", "--git-dir", "--work-tree", "--namespace", "--config-env",
                 "--super-prefix"):
            k += 2
        elif t.startswith("-"):
            k += 1
        else:
            break
    return tokens[1:k]


def _toplevel(global_opts: list[str], cwd: str) -> Optional[str]:
    try:
        cp = subprocess.run(["git", *global_opts, "rev-parse", "--show-toplevel"], cwd=cwd,  # lifetime: a short local git command; starts no long-lived children
                            capture_output=True, text=True, timeout=_GIT_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError):
        return None
    top = cp.stdout.strip() if cp.returncode == 0 else ""
    return os.path.realpath(top) if top else None


def _alias(tokens: list[str], sub: str, cwd: str) -> str:
    """What git alias *sub* stands for (``git <the call's global options> config --get
    alias.<sub>``, so ``-c alias.u=…`` counts), or "" when it is not one. Raises
    ``_Unreadable`` when git could not be asked (the shim sends a call here because it may
    be an alias: an unanswered question is not "no alias")."""
    try:
        cp = subprocess.run(["git", *_global_opts(tokens), "config", "--get", f"alias.{sub}"],  # lifetime: a short local git command; starts no long-lived children
                            cwd=cwd, capture_output=True, text=True, timeout=_GIT_TIMEOUT_S)
    except (OSError, subprocess.SubprocessError) as exc:
        raise _Unreadable(f"SwarmAI could not read whether `{sub}` is an alias "
                          f"({type(exc).__name__})") from exc
    return cp.stdout.strip() if cp.returncode == 0 else ""


class _Unreadable(Exception):
    """A shell alias whose script SwarmAI cannot judge (the reason is the message)."""


#: how deep an alias that calls another alias is followed; a deeper chain is refused
_ALIAS_DEPTH = 4


def _discard_calls(tokens: list[str], cwd: str, d: str, depth: int = 0
                   ) -> "list[tuple[list[str], str, list[str], bool, bool, str]]":
    """The git calls *tokens* (run in *cwd*) makes that discard uncommitted work or drop
    stash entries: ``(tokens, subcommand, its arguments, discards, drops stash, the
    directory it runs in)`` each. An alias counts as what it expands to (with the call's
    own ``-c`` options). Raises ``_Unreadable`` (refused) for a chain of aliases deeper
    than ``_ALIAS_DEPTH`` and for a shell alias (``!…``): git runs its script with git's own
    directory first on PATH, so no git call in it reaches the shim, and what a script may
    start (a shell, xargs, a pager, a script file) is open-ended: the commands it stands
    for are run directly instead."""
    from core import security_hooks as sh
    sub_rest = sh._segment_git_subcommand(tokens)
    if sub_rest is None:
        return []
    sub, rest = sub_rest
    discards = sh._segment_discards(tokens, d or None)
    drops = sh._segment_drops_stash(tokens)
    if discards or drops:
        return [(tokens, sub, rest, discards, drops, cwd)]
    value = _alias(tokens, sub, cwd)
    if not value:
        return []
    if depth >= _ALIAS_DEPTH:
        raise _Unreadable(f"alias `{sub}` is a chain of more than {_ALIAS_DEPTH} aliases")
    if not value.startswith("!"):
        import shlex
        try:
            words = shlex.split(value)
        except ValueError:
            return []                     # git cannot run it either
        return _discard_calls(["git", *_global_opts(tokens), *words, *rest], cwd, d,
                              depth + 1)
    raise _Unreadable(f"`{sub}` is a shell alias, whose script git runs with its own "
                      "directory first on PATH, past SwarmAI's check of git")


def _foreign(top: str) -> "list[tuple[str, list[str]]] | None":
    """[(session, its uncommitted files)] another live session has in *top*, from the
    daemon; None when the daemon could not tell."""
    import urllib.error
    import urllib.parse
    import urllib.request
    from core.caller_identity import client_headers
    from core.daemon_api import _NoRedirect, resolve_port
    url = (f"http://127.0.0.1:{resolve_port()}/api/system/foreign-uncommitted?"
           + urllib.parse.urlencode({"repo": top}))
    req = urllib.request.Request(url, headers=dict(client_headers()), method="GET")
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())
    try:
        with opener.open(req, timeout=_DAEMON_TIMEOUT_S) as resp:
            data = json.loads(resp.read() or b"{}")
    except (urllib.error.URLError, OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("known") is not True:
        return None
    out = []
    for row in data.get("found") or []:
        if isinstance(row, dict) and isinstance(row.get("files"), list):
            out.append((str(row.get("session") or "?"), [str(f) for f in row["files"]]))
    return out


def _uncovered(sub: str, rest: list[str]) -> Optional[str]:
    """Why the save cannot keep what this discard deletes, or None."""
    if any(a == "--recurse-submodules" or a.startswith("--recurse-submodules=")
           for a in rest) and sub != "worktree":
        return "it also resets the work inside submodules, which the save does not keep"
    if sub == "clean":
        flags = "".join(a[1:] for a in rest if a.startswith("-") and not a.startswith("--"))
        if "x" in flags or "X" in flags:
            return "git clean -x / -X also deletes ignored files, which the save does not keep"
        if flags.count("f") + sum(a == "--force" for a in rest) >= 2:
            return ("git clean -ff also deletes untracked nested repositories, which the "
                    "save does not keep")
    return None


def _git(args: list[str]) -> int:
    _strip_shim_path()
    from core import security_hooks as sh
    tokens = ["git", *args]
    command = " ".join(tokens)
    cwd = os.getcwd()
    sub_rest = sh._segment_git_subcommand(tokens)
    if sub_rest is None:
        return 0
    d = sh._git_dir_of(tokens, cwd)
    try:
        calls = _discard_calls(tokens, cwd, d)
    except _Unreadable as exc:
        why = str(exc)
        _say(f"git: SwarmAI refused this call: {why}, so it cannot check it first. Run the "
             "commands the alias stands for directly.")
        _log(_GATE_GIT, "deny", command, why, "discard_unchecked", command)
        return REFUSED
    if not calls:
        return 0
    by_top: "dict[str, list[tuple[str, list[str], bool, bool]]]" = {}
    for call, sub, rest, discards, drops, base in calls:
        if sub == "worktree":
            ops = [a for a in rest[1:] if not a.startswith("-")]
            target = sh._resolve_dir(sh._git_dir_of(call, base) or base, ops[0]) if ops else ""
            top = _toplevel([], target) if target and os.path.isdir(target) else None
        else:
            top = _toplevel(_global_opts(call), base)
        if top is not None:
            by_top.setdefault(top, []).append((sub, rest, discards, drops))
    for top, items in by_top.items():
        refused = _check_and_save(top, items, command)
        if refused:
            return refused
    return 0


def _check_and_save(top: str, items: "list[tuple[str, list[str], bool, bool]]",
                    command: str) -> int:
    """Steps 3-5 for the discards *items* (``(subcommand, its arguments, discards, drops
    stash)``) make in repository *top*, saved once: 0 (saved, or nothing to save), or
    ``REFUSED``."""
    from core import security_hooks as sh
    discards = any(i[2] for i in items)
    drops = any(i[3] for i in items)
    found = _foreign(top) if discards else []
    if found:
        listed = "; ".join(f"session {sid[:8]}: " + ", ".join(files[:5])
                           + (f" (+{len(files) - 5} more)" if len(files) > 5 else "")
                           for sid, files in found)
        why = f"another live session has uncommitted changes in {top} ({listed})"
        _say(f"git: SwarmAI refused this discard: {why}.")
        _say("git: Tell that session (or the person) what you need, or make your change in "
             "your own worktree: \"$SWARM_BACKEND_BIN\" py -m scripts.session_worktree "
             f"create \"{top}\".")
        _log(_GATE_GIT, "deny", command, why, "discard_foreign_uncommitted", command)
        return REFUSED

    gap = next((g for sub, rest, disc, _ in items if disc
                for g in [_uncovered(sub, rest)] if g), None)
    if gap:
        _say(f"git: SwarmAI refused this discard in {top}: {gap}.")
        _say("git: Delete what you mean by its path, or commit the work first.")
        _log(_GATE_GIT, "deny", command, gap, "discard_uncovered", command)
        return REFUSED

    from core.preserve import PreserveError
    try:
        entries = sh._preserve_before_discard(top, discards, drops, command)
    except PreserveError as exc:
        why = str(exc) or "the save failed"
        _say(f"git: SwarmAI refused this discard: it could not save {top}'s uncommitted "
             f"state first ({why[:200]}).")
        _say("git: Commit or stash what you want to keep, then run it again.")
        _log(_GATE_GIT, "deny", command, why, "discard_not_preserved", command)
        return REFUSED
    if entries:
        note = sh._preserved_note(entries)
        if found is None:
            note += (" (SwarmAI could not ask whether another session has uncommitted work "
                     "here; the save holds it too.)")
        _say(note)
        _log(_GATE_GIT, "preserved", command, note, "discard_preserved", command)
    return 0


def main(argv: "Optional[list[str]]" = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    if not argv:
        _say("usage: python -m core.exec_guard git -- <args> | rm-refused <path> <why>")
        return 64
    if argv[0] == "git":
        rest = argv[1:]
        if rest[:1] == ["--"]:
            rest = rest[1:]
        return _git(rest)
    if argv[0] == "rm-refused" and len(argv) >= 3:
        _log(_GATE_RM, "deny", f"rm {argv[1]}", argv[2], "rm_protected_root", argv[1])
        return 0
    _say(f"exec_guard: unknown command {argv[0]!r}")
    return 64


if __name__ == "__main__":
    sys.exit(main())
