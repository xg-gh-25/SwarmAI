"""What must hold for the Bots that review code changes now that all of it is a plugin
(bot_plugins/review; docs/design/2026-12-30-all-bots-as-plugins.md §4).

What is tested, each on the Bots an older version wrote (``fixtures/bots_before_plugins``): comments
go out exactly when the person's recorded choice says so, also the one kept in ``policy.json``; a change
reviewed before is not reviewed again and the Bot goes on; while the plugin does not load, none of its
Bots wakes, sends or is marked changed, and their files and hashes stay; a Bot that reads two inputs of
which one cannot load runs on neither.
Methodology: real wakes with the review source and the session faked (``test_bots_review``); a plugin
"does not load" by the registry's own word, or for real in a process of its own.
"""
from __future__ import annotations

import asyncio

import pytest

from bot_plugins.review import sources as review_inputs
from core.bots import plugins, record_hashes, runner, store, triggers
from tests import bots_fixtures as bf
from tests.test_bots_review import _clean, block, change, finding, recall, session  # noqa: F401
from tests.test_bots_review_publish import PublishingReview
from tests.test_bots_through_plugins import READER, _files, _python, _write_around, root, ws  # noqa: F401

#: chose in ``publish.json``, and in an older version's ``policy.json``
BOTS = (READER, "old-reader")


class Source(PublishingReview):
    """The person's queue on GitHub, which starts with the revision reviewed before."""

    async def pending(self, bot_id, cursor, *, every_since=None):
        return await super().pending(bot_id, cursor)

    async def outstanding(self, bot_id, cursor, *, follow=None, stable_after_s=None, every_since=None):
        return await super().outstanding(bot_id, cursor)


def _change(cid: str, rev: int):
    t = change(cid, rev)
    return type(t)(**{**t.__dict__, "id": f"github:{cid}@{rev}", "ref": {**t.ref, "source": "github"}})


@pytest.fixture
def src(ws, monkeypatch, session, recall):  # noqa: F811
    monkeypatch.setitem(triggers._state, "running", True)
    session.answer = lambda m: block(finding(confidence=9), cid="octo/tools#8" if "octo/tools#8" in m else "octo/tools#7",
                                     rev=1 if "octo/tools#8" in m else 4)
    source = Source(threads=[_change("octo/tools#7", 3)])
    review_inputs.register_review_source("github", source)
    return source


def _wake(ws, bot: str) -> str:  # noqa: F811
    return asyncio.run(runner.wake(bot, {"kind": "input", "value": "code_review"}, workspace=ws))


def _hash_rows() -> list:
    conn = record_hashes._connect()
    try:
        return conn.execute("SELECT * FROM bot_record_hashes ORDER BY bot_id, kind, version").fetchall()
    finally:
        conn.close()


@pytest.mark.parametrize("bot", BOTS)
def test_the_choice_made_before_decides_and_nothing_old_is_reviewed_again(ws, src, bot):  # noqa: F811
    assert _wake(ws, bot) in ("quiet", "done") and src.fetched == [], "reviewed by the version before"
    assert src.cursors == [{"github:octo/tools#7": 3}], "the source is not even asked for it"
    src.threads.append(_change("octo/tools#7", 4))
    assert _wake(ws, bot) == "done"
    refs = src.drafts["github:octo/tools#7@4"]
    assert src.posted and src.published == src.sent == [("github:octo/tools#7@4", refs)], "the person chose that they go out"
    assert _wake(ws, bot) in ("quiet", "done") and len(src.fetched) == 1
    store.set_choice(bot, "publish", False)
    src.threads.append(_change("octo/tools#8", 1))
    assert _wake(ws, bot) == "done"
    assert [t for t, _ in src.posted] == ["github:octo/tools#7@4", "github:octo/tools#8@1"] and len(src.published) == 1
    assert runner.bot_status(ws, bot).state in runner.RUNNABLE


@pytest.mark.parametrize("bot, kind", [(READER, "publish"), ("old-reader", "policy")])
def test_a_yes_the_person_did_not_write_sends_nothing(ws, src, bot, kind):  # noqa: F811
    store.set_choice(bot, "publish", False) if kind == "publish" else None
    said = {"publish": True} if kind == "publish" else {"policy": {"act": {"publish_review": "auto"}}, "at": "2026-12-30"}
    _write_around(bot, kind, said)
    src.threads.append(_change("octo/tools#7", 4))
    _wake(ws, bot)
    assert src.published == []


@pytest.mark.parametrize("bot", BOTS)
def test_while_the_plugin_does_not_load_its_bots_do_nothing_and_stay_as_they_were(ws, src, monkeypatch, bot):  # noqa: F811
    src.threads.append(_change("octo/tools#7", 4))
    before, rows = _files(ws), _hash_rows()
    monkeypatch.setitem(plugins._failed, "review", ("load", "ImportError"))
    status = runner.bot_status(ws, bot)
    assert (status.state, status.code) == ("not_started", "failed_to_load") and "ImportError" in status.reason
    assert _wake(ws, bot) == "not_started"
    assert asyncio.run(triggers.check(force=True, bots=set(BOTS))) == {}
    assert (src.cursors, src.polls, src.fetched, src.posted, src.published) == ([], [], [], [], [])
    assert _files(ws) == before and _hash_rows() == rows and record_hashes.changed(bot) == []
    monkeypatch.delitem(plugins._failed, "review")
    assert runner.bot_status(ws, bot).code != "changed" and _wake(ws, bot) == "done" and len(src.sent) == 1


@pytest.mark.parametrize("broken", ["inbox", "review"])
def test_a_bot_that_reads_two_things_never_runs_on_one_of_them(ws, src, monkeypatch, broken):  # noqa: F811
    inbox = bf.install_adapter(monkeypatch, bf.FakeAdapter(threads=[bf.thread()]))
    store.add_input(ws, READER, "inbox")
    assert runner.bot_status(ws, READER).state in runner.RUNNABLE
    src.threads.append(_change("octo/tools#7", 4))
    before = _files(ws)
    monkeypatch.setitem(plugins._failed, broken, ("load", "ImportError"))
    assert _wake(ws, READER) == "not_started" and runner.bot_status(ws, READER).code == "failed_to_load"
    assert asyncio.run(triggers.check(force=True, bots={READER})) == {}
    assert inbox.pending_calls == 0 and src.cursors == src.posted == [] and _files(ws) == before
    if broken == "inbox":
        assert runner.bot_status(ws, "old-reader").code != "failed_to_load", "a Bot that does not read it goes on"


def test_every_bot_that_reads_code_changes_is_drawn_by_it_whoever_made_it():
    assert [plugins.drawn_by(b, k) for b, k in (("cr", ["code_review"]), ("mine", ["calendar", "code_review"]),
                                                ("mail", ["inbox"]))] == ["review", "review", ""]


def test_what_it_may_send_holds_without_its_code(root):  # noqa: F811
    """Its code broken for real, in the module that reviews."""
    (root / "bot_plugins" / "review" / "review.py").write_text("raise RuntimeError('broken')\n")
    said = _python(root, """
        import json
        from core.bots import actions, inputs, plugins, record_hashes
        facts = {"threads": {"t": {"work": "review"}}}
        ask = lambda name, **f: actions.decide({"action": name, "thread": "t"}, {**facts, **f}).verdict
        print(json.dumps({"loaded": [n for n in plugins.PLUGINS if plugins.loaded(n)], "why": plugins.failure_of("mine", ["code_review"]).error,
                          "held": [ask("publish_review"), ask("resolve_review")], "unknown": ask("publish_all", publish=True),
                          "kept": "publish" in record_hashes.STORE_KINDS, "input": "code_review" in inputs.INPUT_KINDS,
                          "opening": any("review one revision" in o for o in plugins.openings())}))
        """)
    assert said == {"loaded": [n for n in plugins.PLUGINS if n != "review"], "why": "RuntimeError",
                    "held": ["hold", "hold"], "unknown": "refuse", "kept": True, "input": True, "opening": True}
