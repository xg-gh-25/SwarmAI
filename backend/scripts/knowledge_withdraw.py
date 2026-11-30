"""knowledge_withdraw — withdraw a written entry (MEMORY, EVOLUTION, a Brain's files) when
the person asks for it in this turn's message, with their words as the proof.

    "$SWARM_BACKEND_BIN" py -m scripts.knowledge_withdraw --at <path>:<line> --said "<their words>"
    "$SWARM_BACKEND_BIN" py -m scripts.knowledge_withdraw --anchor "<path>#<section>#<id>" --said "<their words>"

``--at`` is the ``path:line`` that ``cognition find`` prints for the entry; ``--anchor``
its anchor. ``--said`` must be one whole sentence, or several in a row, of the person's
message of this turn in their own desktop chat, copied exactly (the same check as a Brain
rule's, ``core.project_agent_rules``): the sentence in which they ask for the withdrawal.
Never run it on your own initiative, for an entry the person did not ask to withdraw.
The withdrawal is recorded as the person's, carried out by the agent, with their words;
the entry stays restorable from the vault (``core.ingestion.withdraw_on_words``).
The session is ``SWARM_APP_SESSION_ID``: the run owner gate puts this session's id in
front of the call and refuses one that sets the variable itself or comes from a sub-agent.
Output: one JSON object on stdout; exit 0, or 2 when refused (``detail`` says why).
"""
from __future__ import annotations

import argparse
import json
import os
import sys


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="knowledge_withdraw", description=__doc__.split("\n")[0],
                                 allow_abbrev=False)
    which = ap.add_mutually_exclusive_group(required=True)
    which.add_argument("--anchor", help="the entry's anchor <path>#<section>#<id>")
    which.add_argument("--at", help="<path>:<line> of the entry, as cognition find prints it")
    ap.add_argument("--said", required=True, help="the person's words of this turn, whole sentences")
    a = ap.parse_args(argv)

    from core.ingestion.withdraw_on_words import WithdrawError, withdraw_on_words
    try:
        out = withdraw_on_words(a.said, os.environ.get("SWARM_APP_SESSION_ID", "").strip(),
                                anchor=a.anchor, at=a.at)
    except WithdrawError as exc:
        print(json.dumps({"ok": False, "detail": str(exc)}, ensure_ascii=False))
        return 2
    print(json.dumps({"ok": True, **out}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
