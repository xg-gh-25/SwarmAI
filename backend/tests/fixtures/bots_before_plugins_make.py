"""Writes ``bots_before_plugins/``: the records of three Bots as SwarmAI wrote them before the
review Bot and the Inbox were read through ``bot_plugins`` (docs/design/2026-12-30-all-bots-as-plugins.md
§4), and what it answered about them. Run once, on the commit before that change
(``0735776c6``), from ``backend/``: it cannot be run on later code, which is what makes it a record.
(The automatic replies' settings are named where they stand now; on that commit they were still in ``core/``.)

``data/`` is what lies on a person's disk (the workspace's ``Bots/``, the protected store),
``rows.json`` the rows of ``bot_record_hashes``, ``said.json`` the answers. Each sha256 was then replaced
by words that say of what it is (a scan for secrets takes one for a key); the test puts it back. The Bots: ``inbox``
(made from the template, answers by itself), ``careful-reader`` (reviews every change of one
source, publishes), ``old-reader`` (its publish choice made in an older version's ``policy.json``).
"""
import json
import os
import shutil
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
OUT = HERE / "bots_before_plugins"
METHOD = "s_example-review/references/bot-mode.md"
YAML = """name: {name}
keeps: every change you are asked to review is read before you open it
inputs: [code_review]   # a comment of the person's
triggers:
  - input: code_review
method: {method}
review:
  min_confidence: 8
  when_clean: silent
  every_change_from: [github]
measures: [reviewed_share]
"""


def main() -> None:
    root = Path(tempfile.mkdtemp(dir=os.environ.get("TMPDIR")))
    os.environ.update(SWARM_DATA_DIR=str(root / "app"), SWARM_WORKSPACE=str(root / "ws"), HOME=str(root / "home"))
    (root / "ws").mkdir()
    (root / "app").mkdir()
    sys.path.insert(0, str(HERE.parents[1]))
    import asyncio

    from core.bots import inputs, ledger, method, record_hashes, runner, store, templates
    from core.bots.definition import load_bot
    from core.bots.inputs import BotView
    from bot_plugins.inbox.auto_reply import settings
    from database import db

    async def tables():
        from database import initialize_database
        await initialize_database()
    asyncio.run(tables())
    ws = root / "ws"
    method.read_method = lambda name: {"name": name, "text": "# How to review\nRead it all.\n", "sha": "a" * 64}
    method.review_scope = lambda _ws: ["octo/tools"]

    templates.seed_inbox_bot(ws, calendar=True)
    store.set_goal("inbox", "Nobody who needs my reply is missed.")
    store.set_watch("inbox", {"people": ["Priya"], "projects": []})
    settings.save(mode="on", only_some=True, only_for=["priya"], sign=False)
    ledger.append_record("inbox", "started", wake="w1", trigger={"kind": "timer", "value": "08:30"})
    ledger.append_record("inbox", "wake", wake="w1", trigger={"kind": "timer", "value": "08:30"}, outcome="done",
                         reason="1 thread(s)", cursors={"inbox": {"at": "2026-12-29T08:00:00.000000+00:00", "id": "it_1"}},
                         measures={"misrouted": 1, "stored_p90_s": 40})

    for bot, name in (("careful-reader", "Careful Reader"), ("old-reader", "Old Reader")):
        folder = ws / "Bots" / bot
        folder.mkdir(parents=True)
        (folder / "bot.yaml").write_text(YAML.format(name=name, method=METHOD), encoding="utf-8")
        (folder / "SOP.md").write_text("Read the change whole. Comment only what you can show.\n", encoding="utf-8")
        store.accept(ws, bot, inputs=["code_review"], method_sha="a" * 64)
        key = {"source": "github", "change": "octo/tools#7", "url": "https://github.com/octo/tools/pull/7"}
        ledger.append_record(bot, "review", stage="done", outcome="done", thread="github:octo/tools#7@3", key="github:octo/tools#7",
                             revision=3, refs=["c1"], findings=1, **key)
        ledger.append_record(bot, "follow", stage="stopped", key="github:octo/tools#5", revision=2, change="octo/tools#5",
                             source="github", why="merged", wake="r1")
        ledger.append_record(bot, "wake", wake="r1", trigger={"kind": "input", "value": "code_review"}, outcome="done",
                             reason="1 change(s) reviewed", actions=[{"kind": "review", "outcome": "done"}], cursors={},
                             measures={"reviewed_share": 1.0})
    store.set_publish("careful-reader", True)
    (store.bot_store_dir("old-reader") / "policy.json").write_text(json.dumps(
        {"policy": {"act": {"draft_review": "auto", "publish_review": "auto"}}, "at": "2026-12-09T08:00:00+00:00"}), encoding="utf-8")
    record_hashes.note("old-reader", "policy")

    said = {}
    for bot in ("inbox", "careful-reader", "old-reader"):
        defn, accepted = load_bot(ws, bot), store.get_accepted(bot)
        records, summary = ledger.snapshot(bot)
        view = BotView(bot, defn, records, summary, None, accepted)
        status = runner.bot_status(ws, bot, defn, summary)
        said[bot] = {"status": [status.state, status.code, status.params], "changed": record_hashes.changed(bot),
                     "problems": defn.problems, "inputs": defn.inputs, "method": defn.method, "review": defn.review.to_dict(),
                     "measures": defn.measures, "publishes": store.publishes(bot), "goal": (store.get_goal(bot) or {}).get("said"),
                     "watch": store.get_watch(bot), "paused": store.is_paused(bot),
                     "cursor": inputs.cursor_for("inbox", object(), view) if bot == "inbox" else inputs.REVIEW_SOURCES.cursor_of(view)}
    said["auto_reply"] = {**settings.load().out(), "mode_now": settings.mode_now()}

    shutil.rmtree(OUT, ignore_errors=True)
    (OUT / "data").mkdir(parents=True)
    shutil.copytree(ws / "Bots", OUT / "data" / "Bots")
    shutil.copytree(store.bots_root(), OUT / "data" / "store")
    conn = record_hashes._connect()
    rows = conn.execute("SELECT bot_id, kind, version, sha256, at FROM bot_record_hashes ORDER BY bot_id, kind, version").fetchall()
    conn.close()
    said = json.loads(json.dumps(said))
    (OUT / "rows.json").write_text(json.dumps(rows, indent=1) + "\n", encoding="utf-8")
    (OUT / "said.json").write_text(json.dumps(said, indent=1, sort_keys=True) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
