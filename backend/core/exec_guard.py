"""What the exec-time wrappers (core/exec_shims) ask before a call that may be listed or may
discard work runs (designs 2026-12-16-approval-model-redesign §3.2,
2026-12-29-asked-list-at-exec-time §2).

``python -m core.exec_guard run <program> -- <its arguments>`` runs in the agent's shell, in
the directory and environment of the call, so every argument is already what the program will
see (a ``$`` in one is plain text). Exit 0: run it; ``REFUSED``: it does not run, stderr says
why. In order:

1. **The approval list.** What the call does on a remote (``security_hooks``:
   ``_segment_remote_effect``), whether it publishes (``_segment_reserved``), or that it runs
   as administrator. A git alias is what it expands to; a push whose every push URL is a
   local path or ``file://`` changes no remote and is not listed. A listed call that the
   person approved (the approvals file) runs. Otherwise it is refused with a record (id,
   effect, program, arguments, directory, time) in ``<shim root>/asked/`` and the one way to
   ask: ``core.exec_guard ask <id>``, which dangerous_command_gate recognises (``asked_by``),
   shows as a card and, approved, writes to the approvals file (``approve``): the program, its
   exact arguments and the directory, for ``exec_shims.APPROVAL_TTL_S``; for publishing the
   program alone, so a script with several uploads finishes.
   Where nobody can be asked (``exec_shims.NOBODY_VAR`` in the environment) it is refused
   with no record, and so is an action that variable reserves (``push``, ``open_pr``,
   ``publish_release``).
   Before that, a ``gh`` call that sends a text (``core.public_posts``): one the exposure
   rules hold back, bound for a repository that is not known to be private, is refused the
   same way, naming the rule and the line. Its approval holds for that exact text too, and
   covers the publishing of that call.
2. **A git discard.** Not a discard after all (the wrapper over-matches) → runs. Else git's own
   ``rev-parse --show-toplevel`` gives the real repository: refused when another live session
   has uncommitted files there (asked of the daemon: ``GET
   /api/system/foreign-uncommitted``), when the save cannot cover what is discarded (``clean
   -x`` / ``-X`` / ``-ff``, ``--recurse-submodules``) or when the save fails; otherwise saved
   under ``refs/swarm-preserved/`` (``core.preserve``) with the restore command on stderr. When
   the daemon cannot be asked, the other sessions' files are in the save too.

A shell alias (``!…``) is refused, as is a chain of more than ``_ALIAS_DEPTH`` aliases: git
runs its script with git's own directory first on PATH, so no wrapper sees the calls in it.

``rm-refused <path> <why>`` writes the rm wrapper's refusal row; ``rm-store <path>`` is its
refusal of a whole Brain or store root, a listed act. Every refusal and save writes one
``gate_decisions.jsonl`` row (``prompted: false``). The wrappers' directories are taken off
``PATH`` first, so this module's own git calls run the real git.

Public: ``main``, ``asked_by``, ``approve``.
"""
from __future__ import annotations

import contextlib
import hashlib
import json
import os
import re
import secrets
import shlex
import subprocess
import sys
import time
from typing import Any, Optional

#: exit code of a refusal (the shim prints nothing more, this module said why)
REFUSED = 3
_GATE_LIST = "exec_list_shim"
_GATE_GIT = "exec_git_shim"
_GATE_RM = "exec_rm_shim"
_DAEMON_TIMEOUT_S = 4.0
_GIT_TIMEOUT_S = 10.0


def _strip_shim_path() -> None:
    from core.exec_shims import bin_dir, sh_path
    ours = sh_path(bin_dir()).rstrip("/")
    os.environ["PATH"] = os.pathsep.join(
        p for p in os.environ.get("PATH", "").split(os.pathsep)
        if p and p.rstrip("/") != ours and not sh_path(p).startswith(ours + "/"))


def _say(text: str) -> None:
    sys.stderr.write(text.rstrip("\n") + "\n")
    sys.stderr.flush()


def _log(gate: str, decision: str, command: str, reason: str, rule: str, match: str) -> None:
    from core import gate_decision_log
    from core.tool_summarizer import redact_tool_text
    command, match = redact_tool_text(command), redact_tool_text(match)     # the arguments are expanded here
    gate_decision_log.enable_production_log()
    gate_decision_log.record_decision(
        gate, decision,
        {"tool_name": "Bash", "tool_input": {"command": command},
         "session_id": os.environ.get("SWARM_APP_SESSION_ID")},
        reason, {"rule": rule, "match": match[:160], "prompted": False,
                 "source": "gate", "decided_by": "gate"})


# ── the approval list ────────────────────────────────────────────────────────────────

_ASK_RE = re.compile(r'"?\$\{?SWARM_BACKEND_BIN\}?"? py -m core\.exec_guard ask ([0-9a-f]{12})')
#: a record nobody asked about, or answered, is dropped after a day
_RECORD_KEEP_S = 24 * 3600
#: what the refusal says the call does ("it ..."), by effect
_DOES = {"rewrite": "rewrites a branch's history on the remote",
         "mirror": "makes the remote match this repository, deleting what is only there",
         "delete": "deletes something on the remote or the code host",
         "visibility": "changes who can see the repository",
         "transfer": "moves the repository to another owner",
         "collaborators": "changes who has access to the repository",
         "unknown": "changes the remote with a request read from a file",
         "publish": "publishes outside this machine",
         "exposure": "sends a text the exposure rules hold back to a repository that is public, or "
                     "that GitHub did not call private",
         "administrator": "runs a command as administrator",
         "delete_store": "deletes a whole Brain or store root"}
#: how many matches of the exposure rules a refusal names
_SHOWN = 10
#: the rule id of an effect in the gate log and for core/approval_class
_RULES = {"publish": "publish", "exposure": "publish", "administrator": "pattern:sudo *", "delete_store": "store_root"}


def _asked_dir():
    from core.exec_shims import shim_root
    return shim_root() / "asked"


def asked_by(command: str) -> "dict[str, Any] | None":
    """The record of the refused call that exactly *command* asks the person about, or None:
    another command, or no such record (the command then says so itself)."""
    m = _ASK_RE.fullmatch(command.strip())
    return _record(m.group(1)) if m else None


def _record(ask_id: str) -> "dict[str, Any] | None":
    try:
        got = json.loads((_asked_dir() / f"{ask_id}.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    texts = ("effect", "rule", "program", "cwd")
    ok = isinstance(got, dict) and all(isinstance(got.get(k), str) for k in texts) \
        and isinstance(got.get("args"), list) and all(isinstance(a, str) for a in got["args"])
    return got if ok else None


def approve(record: "dict[str, Any]") -> None:
    """The person approved the call of *record*: its wrapper lets it run for a while."""
    from core import exec_shims
    exec_shims.add_approval(*_approval(record))


def _approval(record: "dict[str, Any]") -> tuple[str, str]:
    """The approvals file's line for *record*: its kind and what it approves (module doc, 1)."""
    from core.exec_shims import _real, sh_path
    if record["effect"] == "delete_store":
        return "rm", sh_path(_real(record["args"][0]))
    keys = ("program", "effect") if record["effect"] == "publish" else ("program", "args", "cwd", "text")
    return "run", json.dumps({k: record[k] for k in keys if k in record})


def _approved(record: "dict[str, Any]") -> bool:
    from core import exec_shims
    kind, what = _approval(record)
    # an older release wrote a delete with the session's id for its kind
    return any(w == what and (k == kind or kind == "rm" and k != "run") for k, w in exec_shims.approvals())


def _refuse_listed(effect: str, program: str, args: list[str], cwd: str, **more: Any) -> int:
    """0 when the person approved this listed call; else ``REFUSED``, said and recorded (with
    *more*: ``found``, what the exposure rules matched, and ``text``, the text's digest)."""
    from core.exec_shims import NOBODY_VAR, _write_if_changed
    record = {"effect": effect, "rule": _RULES.get(effect, "irreversible_external"),
              "program": program, "args": args, "cwd": cwd, "time": int(time.time()), **more}
    does = _DOES[effect] + (f" ({'; '.join(more['found'])}: rewrite it)" if more else "")
    if os.environ.get(NOBODY_VAR):
        return _refuse_unasked(program, args, f"it {does}, which the person approves first", record["rule"])
    if _approved(record):
        return 0
    folder, ask_id = _asked_dir(), secrets.token_hex(6)
    for old in folder.glob("*.json"):
        with contextlib.suppress(OSError):          # another refused call may be clearing it too
            if time.time() - old.stat().st_mtime > _RECORD_KEEP_S:
                old.unlink()
    _write_if_changed(folder / f"{ask_id}.json", json.dumps(record), 0o600)
    from core.approved_change import SAY
    _say(f"{program}: Not run: it {does}, which the person approves first. Ask them with "
         f"`\"$SWARM_BACKEND_BIN\" py -m core.exec_guard ask {ask_id}` as a Bash command of its "
         f"own, then run your command again. {SAY}")
    _log(_GATE_LIST, "deny", shlex.join([program, *args]), f"it {does}: the person is asked first",
         record["rule"], shlex.join([program, *args]))
    return REFUSED


def _refuse_unasked(program: str, args: list[str], why: str, rule: str) -> int:
    _say(f"{program}: Not run: {why}, and nobody is asked here: do it another way, or say in "
         "your result why it could not be done.")
    line = shlex.join([program, *args])
    _log(_GATE_LIST, "deny", line, why, rule, line)
    return REFUSED


def _ask(ask_id: str) -> int:
    """What ``ask <id>`` prints once it runs: the gate asked before it did, or nobody did."""
    record = _record(ask_id)
    if record is None:
        _say(f"exec_guard: no refused call {ask_id}. Run your command again and use the id it prints.")
        return 1
    if not _approved(record):
        _say("exec_guard: not approved. Run exactly this command, alone, with the Bash tool, so "
             "SwarmAI can ask the person.")
        return 1
    from core.exec_shims import APPROVAL_TTL_S
    print(f"Approved for {APPROVAL_TTL_S // 60} minutes. Run your command again.")
    return 0


def _out(argv: list[str], cwd: str) -> Optional[str]:
    try:
        cp = subprocess.run(argv, cwd=cwd, stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=_GIT_TIMEOUT_S)  # lifetime: a short git or gh command; starts no long-lived children
    except (OSError, subprocess.SubprocessError):
        return None
    return cp.stdout.strip() or None if cp.returncode == 0 else None


def _pushes_locally(call: list[str], rest: list[str], cwd: str) -> bool:
    """Every URL the ``git push`` *call* (*rest*: its arguments) writes to is a local path or
    ``file://``: it changes no remote."""
    from core import security_hooks as sh
    git = ["git", *_global_opts(call)]

    def ask(*args: str) -> Optional[str]:
        return _out([*git, *args], cwd)
    remote = sh._push_args(rest)[0] or sh._default_push_remote(
        ask, ask("symbolic-ref", "--short", "-q", "HEAD"))
    urls = (ask("remote", "get-url", "--push", "--all", remote)
            or ask("ls-remote", "--get-url", remote) or remote).splitlines()
    # git reads `host:path` as ssh when no slash stands before the colon (`C:/x` is a drive)
    return all(u.startswith("file://") or sys.platform == "win32" and re.match(r"[A-Za-z]:[\\/]", u)
               or not re.match(r"[^/]*:", u) for u in urls)


def _judge_text(args: list[str], cwd: str) -> Optional[int]:
    """What ``gh <args>`` sends, read by the exposure rules (core/public_posts): None when
    nothing holds it back, else what ``_refuse_listed`` says."""
    from core import public_posts
    texts, unread = public_posts.sent_by_gh(args)
    if unread:
        _say(f"gh: SwarmAI could not read {', '.join(unread)}, so that text was not checked for internal names.")
    found = public_posts.findings(texts)
    if not found or not public_posts.goes_public(args, texts, lambda call: _out(call, cwd)):
        return None
    shown = found[:_SHOWN] + ([f"{len(found) - _SHOWN} more"] if len(found) > _SHOWN else [])
    digest = hashlib.sha256(repr(texts).encode("utf-8", "backslashreplace")).hexdigest()
    return _refuse_listed("exposure", "gh", args, cwd, found=shown, text=digest)


def _judge_list(program: str, args: list[str], cwd: str,
                calls: "list[tuple[list[str], str, list[str], str]]") -> int:
    """Step 1 of the module doc. *calls*: the git calls a git call makes."""
    from core import security_hooks as sh
    from core.exec_shims import NOBODY_VAR
    reserved = os.environ.get(NOBODY_VAR, "").split()
    if program in ("sudo", "doas"):
        return _refuse_listed("administrator", program, args, cwd)
    text = _judge_text(args, cwd) if program == "gh" else None
    if text:
        return text
    for tokens, sub, rest, base in calls if program == "git" else [([program, *args], "", args, cwd)]:
        does = sh._segment_reserved(tokens)
        effect = sh._segment_remote_effect(tokens) or ("publish" if "publish_release" in does else None)
        if effect == "publish" and text == 0:
            effect = None                    # the person approved this very call just now
        held = sorted(does.intersection(reserved))
        if not effect and not held or (sub == "push" and _pushes_locally(tokens, rest, base)):
            continue
        refused = _refuse_listed(effect, program, args, cwd) if effect else _refuse_unasked(
            program, args, f"'{held[0]}' is reserved for the person", "reserved_action")
        if refused:
            return refused
    return 0


# ── git ──────────────────────────────────────────────────────────────────────────────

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
    top = _out(["git", *global_opts, "rev-parse", "--show-toplevel"], cwd)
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


#: the git commands the wrapper sends here: git never reads an alias of a command's own name
_LOOKED_AT = frozenset({"reset", "restore", "switch", "clean", "stash", "worktree", "checkout",
                        "push", "send-pack", "subtree"})
#: how deep an alias that calls another alias is followed; a deeper chain is refused
_ALIAS_DEPTH = 4


def _git_calls(tokens: list[str], cwd: str, depth: int = 0
               ) -> "list[tuple[list[str], str, list[str], str]]":
    """The git calls *tokens* (run in *cwd*) makes: ``(tokens, subcommand, its arguments, the
    directory it runs in)`` each. An alias counts as what it expands to (with the call's
    own ``-c`` options). Raises ``_Unreadable`` (refused) for a chain of aliases deeper
    than ``_ALIAS_DEPTH`` and for a shell alias (module doc)."""
    from core import security_hooks as sh
    sub_rest = sh._segment_git_subcommand(tokens)
    if sub_rest is None:
        return []
    sub, rest = sub_rest
    value = "" if sub in _LOOKED_AT else _alias(tokens, sub, cwd)
    if not value:
        return [(tokens, sub, rest, cwd)]
    if depth >= _ALIAS_DEPTH:
        raise _Unreadable(f"alias `{sub}` is a chain of more than {_ALIAS_DEPTH} aliases")
    if value.startswith("!"):
        raise _Unreadable(f"`{sub}` is a shell alias, whose script git runs with its own "
                          "directory first on PATH, past SwarmAI's check of git")
    try:
        words = shlex.split(value)
    except ValueError:
        return []                         # git cannot run it either
    return _git_calls(["git", *_global_opts(tokens), *words, *rest], cwd, depth + 1)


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


def _run(program: str, args: list[str]) -> int:
    _strip_shim_path()
    from core import security_hooks as sh
    tokens = [program, *args]
    command = shlex.join(tokens)
    cwd = os.getcwd()
    try:
        calls = _git_calls(tokens, cwd) if program == "git" else []
    except _Unreadable as exc:
        why = str(exc)
        _say(f"git: SwarmAI refused this call: {why}, so it cannot check it first. Run the "
             "commands the alias stands for directly.")
        _log(_GATE_GIT, "deny", command, why, "discard_unchecked", command)
        return REFUSED
    refused = _judge_list(program, args, cwd, calls)
    if refused:
        return refused
    by_top: "dict[str, list[tuple[str, list[str], bool, bool]]]" = {}
    for call, sub, rest, base in calls:
        d = sh._git_dir_of(call, base)
        discards, drops = sh._segment_discards(call, d or None), sh._segment_drops_stash(call)
        if not discards and not drops:
            continue
        if sub == "worktree":
            ops = [a for a in rest[1:] if not a.startswith("-")]
            target = sh._resolve_dir(d or base, ops[0]) if ops else ""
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
        _say("usage: python -m core.exec_guard run <program> -- <args> | ask <id> | "
             "rm-store <path> | rm-refused <path> <why>")
        return 64
    if argv[0] == "run" and len(argv) >= 3 and argv[2] == "--":
        return _run(argv[1], argv[3:])
    if argv[0] == "ask" and len(argv) == 2:
        return _ask(argv[1])
    if argv[0] == "rm-store" and len(argv) == 2:
        return _refuse_listed("delete_store", "rm", [argv[1]], os.getcwd())
    if argv[0] == "rm-refused" and len(argv) >= 3:
        _log(_GATE_RM, "deny", f"rm {argv[1]}", argv[2], "rm_protected_root", argv[1])
        return 0
    _say(f"exec_guard: unknown command {argv[0]!r}")
    return 64


if __name__ == "__main__":
    sys.exit(main())
