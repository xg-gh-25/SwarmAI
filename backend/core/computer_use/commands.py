"""Which peekaboo commands a Bash command may run (design 2026-12-18-computer-use §3.2).

Input to the person's apps goes through ``swarm_computer`` and its checks. Run from Bash,
peekaboo sends keys and clicks to whatever app has the keyboard focus, even with
``--app X`` (that is how the test before this design typed into the person's chat box), so
``dangerous_command_gate`` refuses every peekaboo command but the read-only ones below,
judged on the command in its plain form (``security_hooks._ui_input``, which also refuses System
Events keystroke / click scripts and Quartz event posting), never on what the model says
it does. It catches the mistake, it is not a boundary: a program name built from
fragments, or a link the same command creates, passes. An allowlist, not a denylist: a
peekaboo release that adds an input command (``set-value``, ``action`` and ``mcp`` came
that way) is refused until it is listed here.

Public: ``READ_ONLY``, ``INPUT``, ``is_peekaboo``, ``input_subcommand``.
"""
from __future__ import annotations

import os
import re
from typing import Optional

#: subcommands that only read the screen or peekaboo's own state
READ_ONLY = frozenset({"see", "image", "list", "permissions", "capture", "screen", "verify",
                       "tools", "learn", "help", "version"})
#: subcommands that send input or drive an app (named in the design; any other
#: subcommand outside READ_ONLY is refused the same way)
INPUT = frozenset({"click", "type", "press", "hotkey", "paste", "drag", "scroll", "swipe",
                   "move", "menu", "dialog", "dock", "space", "app", "window", "run", "agent",
                   "set-value", "action", "select-text", "clipboard", "menubar", "mcp",
                   "daemon", "browser", "visualizer", "bridge", "config", "clean"})

_NAME = re.compile(r"peekaboo(?:[-_.][\w.]+)?", re.IGNORECASE)


def is_peekaboo(program: str) -> bool:
    """*program* (a command word, any path spelling) runs peekaboo: ``peekaboo``,
    ``/opt/homebrew/bin/peekaboo``, SwarmAI's own pinned copy, ``peekaboo-4.9``."""
    base = os.path.basename(program.strip().strip("'\""))
    return bool(_NAME.fullmatch(base))


def input_subcommand(args: list[str]) -> Optional[str]:
    """The subcommand of ``peekaboo ARGS`` when it is not read-only, else None. Options
    before the subcommand are skipped; when there are any, a value one of them takes could
    hide the real subcommand, so any input word after them counts. No subcommand at all
    (``peekaboo``, ``peekaboo --version``) only prints."""
    i = 0
    while i < len(args) and args[i].startswith("-"):
        if args[i] == "--":
            i += 1
            break
        i += 1
    if i >= len(args):
        return None
    sub = args[i].lower()
    if sub not in READ_ONLY:
        return sub
    if i > 0:
        for w in args[i:]:
            if w.lower() in INPUT:
                return w.lower()
    return None
