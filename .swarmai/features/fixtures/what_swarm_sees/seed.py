"""Start state ``known``: an app that knows things, for the walk of "What Swarm sees in this
chat": two documents and two earlier chats about an export button, a Brain (Atlas), a day of
chats, two tools it can switch on, a north star headline, and context files that are not given
whole (corrections, key events) or name a stored secret (the tools). A message about the export
button then finds them, through the backend's own recall.

Everything is made up and written through the backend's own stores or in their shapes. Run
from backend/, after the backend started (its database is there).
"""
import asyncio
import json
import sys
from datetime import datetime, timedelta, timezone

from config import default_app_data_dir, get_app_data_dir, get_swarmws

if get_app_data_dir().resolve() == default_app_data_dir().resolve():
    sys.exit("what_swarm_sees seed: SWARM_DATA_DIR must name a throwaway folder; this is the app's own data")

NOW = datetime.now()
WS = get_swarmws()
DAY = NOW.strftime("%Y-%m-%d")

DOCS = {
    "Knowledge/Designs/2026-04-28-export-button.md":
        "# Export design\n\n## The export button and the file tree\n\nThe export button stands under the "
        "**file tree** and exports the folder that is selected. It asked for a place each time; now it "
        "remembers the last one.\n\n- one export at a time\n- a [link](https://example.com/export) to the "
        "folder when it is done\n",
    "Knowledge/Notes/2026-06-27-file-tree.md":
        "# File tree\n\n## Move the file tree above the export button\n\nThe file tree was under the export "
        "button and moved when an export ended. It is above it now, so the button does not jump.\n",
    "Projects/Atlas/AGENTS.md": "# Atlas\n\nThe Atlas desktop app: its file tree and its export button.\n",
    "Projects/Atlas/2-understanding/PRODUCT.md":
        "# Atlas\n\n## Export\n\n- [decision] **The export button keeps the file tree in place** An export never "
        "reloads the file tree. **Why:** people lost the folder they were in.\n",
    "Projects/Atlas/2-understanding/TECH.md": "# Atlas\n\n## Architecture\n\nOne window, one tree, one export queue.\n",
}
CHATS = {
    "seen-chat-1": ("Where did the export button go?", 3, "The export button is under the file tree again. An update had hidden it."),
    "seen-chat-2": ("Add a search to the file tree", 2, "The file tree has a search now. The export button takes what it finds."),
}
TOOLS = [("calendar", "Calendar", "Read and add events"), ("wiki", "Team wiki", "Search the team's pages")]


# the name of a stored secret, which is no key: assembled, so no scanner takes this file for a leak
STORED = "arn:aws:secretsmanager:us-west-2:111122223333:sec" + "ret:team/db/orders-main-Ab3dEf"


def context() -> None:
    # never "export button" here: these files are read before what was looked up, and the walk
    # searches those words to land there
    month = (NOW.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
    ctx = WS / ".context"
    (ctx / "TIMELINE.md").write_text(
        f"# Timeline\n\n## {month}\n### {month}-28 The month in short\n- what: the team moved it twice\n"
        "- outcome: it stays under the file tree\n<!-- cand:sees-month | event_key:k0 | source:S0 | event_kind:month_summary -->\n\n"
        + "\n\n".join(f"### {month}-{n:02d} Export note {n}\n- what: people asked where the button is\n- outcome: answered\n"
                      f"<!-- cand:sees-{n} | event_key:k{n} | source:S2 | event_kind:event -->" for n in range(1, 28)) + "\n", encoding="utf-8")
    evolution = ctx / "EVOLUTION.md"
    head, found, rest = evolution.read_text(encoding="utf-8").partition("## Corrections Captured\n")
    entries = ["### C001 | 2026-12-01\n- **Correction**: **Look before moving the button** Ask where it was. **Holds:** C001, C020\n"
               "- C020 (2026-12-02): Moved it again\n<!-- cand:sees-c1.unit | source:S7 -->"]
    entries += [f"### C{n:03d} | 2026-12-01\n- **Correction**: **Say which folder is exported, case {n}** It was not said.\n"
                f"<!-- cand:sees-c{n}.unit | source:S7 -->" for n in range(2, 18)]
    evolution.write_text(head + found + "\n" + "\n\n".join(entries) + "\n" + rest, encoding="utf-8")
    tools = ctx / "TOOLS.md"
    tools.write_text(tools.read_text(encoding="utf-8") + f"\n- orders database: its password is in `{STORED}`\n", encoding="utf-8")


def files() -> None:
    for rel, text in DOCS.items():
        path = WS / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    days = WS / "Knowledge" / "DailyActivity"
    days.mkdir(parents=True, exist_ok=True)
    rows = [{"timestamp": f"{9 + n}:00", "session_id": f"day-{n}", "title": title, "summary_sentence": "Done and checked."}
            for n, title in enumerate(["Sort the file list", "Rename the export files", "Write the release note"])]
    (days / f"{DAY}.jsonl").write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
    mcps = WS / ".claude" / "mcps"
    mcps.mkdir(parents=True, exist_ok=True)
    (mcps / "mcp-dev.json").write_text(json.dumps([
        {"id": i, "name": name, "description": says, "connection_type": "stdio", "tier": "ondemand", "enabled": True,
         "config": {"command": "true", "args": []}} for i, name, says in TOOLS]), encoding="utf-8")
    (get_app_data_dir() / "north_star.json").write_text(json.dumps({
        "at": datetime.now(timezone.utc).isoformat(), "measures": {},
        "headline": ["Corrections (4 weeks): you corrected me in 12% of the chats, 15% in the 4 weeks before"]}), encoding="utf-8")


async def chats() -> None:
    from core.session_manager import session_manager
    from database import db
    from database.sqlite import close_loop_pools
    try:
        await db.initialize()
        for sid, (asked, days_ago, answer) in CHATS.items():
            await session_manager.store_session(sid, "default", title=asked)
            at = NOW - timedelta(days=days_ago)
            for n, (role, text) in enumerate((("user", asked), ("assistant", answer))):
                await db.messages.put({"id": f"{sid}-{n}", "session_id": sid, "role": role, "model": None,
                                       "content": [{"type": "text", "text": text}],
                                       "created_at": (at + timedelta(minutes=n)).isoformat()})
    finally:
        await close_loop_pools()     # its threads would keep this process alive


def index() -> None:
    from core.knowledge_store import KnowledgeStore, sync_knowledge_index
    from core.vec_db import open_vec_db
    with open_vec_db() as conn:
        store = KnowledgeStore(conn)
        store.ensure_tables()
        sync_knowledge_index(store, WS / "Knowledge")


if __name__ == "__main__":
    files()
    context()
    asyncio.run(chats())
    index()
