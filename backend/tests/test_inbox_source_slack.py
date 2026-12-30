"""The Slack Inbox source, both backends, against recorded-shape fakes.

slack-mcp answers are shaped like the Slack Web API objects its tools enrich (``ts``,
``user``, ``text``, ``thread_ts``, ``channel: {id, name}``, ``permalink``) and come back as
text wrapped in ``<untrusted_content>``; the Web API is faked with ``httpx.MockTransport``.
"""
from __future__ import annotations

import json
import time
from datetime import datetime, timezone

import httpx
import pytest

from core.messages.models import ThreadRef
from core.messages.sources.base import SendFailed, SourceAuthError, SourceConfig, create_source
from core.messages.sources.slack import SlackMcpSource, SlackWebSource, create
from core.mcp_stdio_client import McpToolRefused
from tests.inbox_source_fakes import FakeMcp, mcp_error, mcp_timeout

ME = "U0ME"
NOW = time.time()
CURSOR = f"{NOW - 3600:.6f}"


def ts(offset_s: float) -> str:
    return f"{NOW - offset_s:.6f}"


def _config(**options):
    return SourceConfig(id="slack-1", kind="slack", backend="mcp:slack-mcp", options=options)


def _mcp_handlers(**overrides):
    dm_new = ts(600)
    handlers = {
        "search": lambda a: {"messages": {"matches": _search(a["query"])}},
        "list_dms": {"dms": [
            {"id": "D0BOB", "user": "U0BOB", "latest": {"ts": dm_new}},
            {"id": "D0OLD", "user": "U0OLD", "latest": {"ts": ts(86400)}},
        ]},
        "get_messages": lambda a: {"messages": _history(a["channel"])},
        "get_thread": lambda a: {"messages": _thread(a["channel"], a["threadTs"])},
        "post_message": {"ok": True, "ts": "1800000000.000100", "permalink": "https://x.slack.com/archives/C0TEAM/p1"},
    }
    handlers.update(overrides)
    return handlers


def _search(query):
    if query == "from:me":
        return [{"ts": ts(7200), "user": ME, "username": "me.person", "text": "earlier", "channel": {"id": "C0TEAM"}}]
    if query == f"<@{ME}>":
        return [
            {"ts": ts(300), "user": "U0ANA", "username": "ana", "text": f"<@{ME}> can you look?",
             "channel": {"id": "C0TEAM", "name": "team"}, "permalink": "https://x.slack.com/archives/C0TEAM/p300"},
            # the same message the DM leg also returns would be deduplicated; this one is too old
            {"ts": ts(7200 + 700), "user": "U0ANA", "text": f"<@{ME}> old", "channel": {"id": "C0TEAM", "name": "team"}},
        ]
    if query.startswith(f"from:<@{ME}> after:"):
        return [{"ts": ts(5000), "user": ME, "text": "my thread starter", "channel": {"id": "C0TEAM", "name": "team"},
                 "permalink": "https://x.slack.com/archives/C0TEAM/p5000?thread_ts=" + ts(5000)}]
    return []


def _history(channel):
    if channel == "D0BOB":
        return [{"ts": ts(600), "user": "U0BOB", "user_name": "Bob", "text": "ping"},
                {"ts": ts(600), "user": "U0BOB", "user_name": "Bob", "text": "ping"},  # repeated by the server
                {"ts": ts(7300), "user": "U0BOB", "text": "before the cursor"}]
    if channel in ("watched-ops", "C0OPS"):
        return [{"ts": ts(200), "user": "U0OPS", "text": "deploy at 5", "channel": {"id": "C0OPS", "name": "ops"}}]
    return []


def _thread(channel, thread_ts):
    return [
        {"ts": thread_ts, "user": ME, "text": "my thread starter", "channel": {"id": channel, "name": "team"}},
        {"ts": ts(100), "user": "U0CAT", "user_name": "Cat", "text": "a reply to you", "thread_ts": thread_ts,
         "channel": {"id": channel, "name": "team"}},
        {"ts": ts(50), "user": ME, "text": "Sounds *good*, see <https://ex.com|the doc> &amp; thanks", "thread_ts": thread_ts,
         "channel": {"id": channel, "name": "team"}},
    ]


@pytest.fixture
def mcp():
    return FakeMcp(_mcp_handlers())


async def test_whoami_comes_from_the_backend(mcp):
    src = SlackMcpSource(_config(), client=mcp)
    me = await src.whoami()
    assert me.ids == frozenset({ME, "me.person"})
    assert mcp.calls[0] == ("search", {"query": "from:me", "sort": "timestamp", "sort_dir": "desc", "count": 1, "scope": "messages"})


async def test_whoami_without_any_own_message_does_not_guess():
    src = SlackMcpSource(_config(), client=FakeMcp(_mcp_handlers(search={"messages": {"matches": []}})))
    with pytest.raises(Exception, match="cannot tell who you are"):
        await src.whoami()


async def test_pull_collects_dms_mentions_threads_and_watched(mcp):
    src = SlackMcpSource(_config(watched_channels=["watched-ops"]), client=mcp)
    result = await src.pull(CURSOR)
    by_text = {m.text: m for m in result.messages}
    assert set(by_text) == {"ping", f"<@{ME}> can you look?", "a reply to you", "deploy at 5",
                            "Sounds *good*, see <https://ex.com|the doc> &amp; thanks"}
    assert by_text["ping"].is_direct and by_text["ping"].thread.data == {"channel": "D0BOB", "thread_ts": None}
    assert by_text[f"<@{ME}> can you look?"].mentions_me
    assert by_text["deploy at 5"].watched and not by_text["deploy at 5"].is_direct
    reply = by_text["a reply to you"]
    assert reply.thread.data == {"channel": "C0TEAM", "thread_ts": ts(5000)}
    # the old DM was skipped without reading it
    assert ("get_messages", {"channel": "D0OLD"}) not in [(t, {"channel": a.get("channel")}) for t, a in mcp.calls]
    cursor = json.loads(result.cursor)
    assert cursor["ts"] == max(m.extra["ts"] for m in result.messages)
    assert cursor["dm"]["D0BOB"][0] == ts(600)  # the DM's own position
    assert cursor["dm"]["D0OLD"][0] == CURSOR  # not read: it keeps the position it had


async def test_pull_dedups_by_external_id(mcp):
    src = SlackMcpSource(_config(), client=mcp)
    result = await src.pull(CURSOR)
    ids = [m.external_id for m in result.messages]
    assert len(ids) == len(set(ids))
    assert ids.count(f"D0BOB:{ts(600)}") == 1


async def test_reply_goes_to_given_thread_only(mcp):
    src = SlackMcpSource(_config(), client=mcp)
    receipt = await src.reply(ThreadRef("slack", {"channel": "C0TEAM", "thread_ts": "1700000000.000001"}), "on it")
    posts = [a for t, a in mcp.calls if t == "post_message"]
    assert posts == [{"channel": "C0TEAM", "text": "on it", "asUser": True, "replyTo": "1700000000.000001", "reply_broadcast": False}]
    assert receipt.external_msg_id == "C0TEAM:1800000000.000100"


async def test_reply_in_a_dm_without_thread_posts_into_the_dm(mcp):
    src = SlackMcpSource(_config(), client=mcp)
    await src.reply(ThreadRef("slack", {"channel": "D0BOB", "thread_ts": None}), "hi")
    assert [a for t, a in mcp.calls if t == "post_message"] == [{"channel": "D0BOB", "text": "hi", "asUser": True}]


async def test_reply_failure_and_timeout(mcp):
    failing = FakeMcp(_mcp_handlers(post_message=lambda a: mcp_error("channel_not_found")))
    with pytest.raises(SendFailed):
        await SlackMcpSource(_config(), client=failing).reply(ThreadRef("slack", {"channel": "C1", "thread_ts": None}), "x")
    hanging = FakeMcp(_mcp_handlers(post_message=lambda a: mcp_timeout()))
    with pytest.raises(Exception) as info:
        await SlackMcpSource(_config(), client=hanging).reply(ThreadRef("slack", {"channel": "C1", "thread_ts": None}), "x")
    assert not isinstance(info.value, SendFailed)  # unknown outcome, never "surely not sent"


async def test_find_sent_matches_after_removing_formatting(mcp):
    src = SlackMcpSource(_config(), client=mcp)
    ref = ThreadRef("slack", {"channel": "C0TEAM", "thread_ts": ts(5000)})
    after = datetime.fromtimestamp(NOW - 3600, tz=timezone.utc)
    found = await src.find_sent(ref, after, "Sounds good, see the doc & thanks")
    assert found is not None and found.external_msg_id == f"C0TEAM:{ts(50)}"
    assert await src.find_sent(ref, after, "Sounds bad") is None
    later = datetime.fromtimestamp(NOW - 10, tz=timezone.utc)
    assert await src.find_sent(ref, later, "Sounds good, see the doc & thanks") is None


async def test_expired_midway_login_raises_source_auth_error():
    expired = FakeMcp(_mcp_handlers(search=lambda a: mcp_error("Midway session expired; run mwinit")))
    with pytest.raises(SourceAuthError) as info:
        await SlackMcpSource(_config(), client=expired).pull(None)
    assert info.value.fix == "Run mwinit -f; the Inbox then reads it again by itself"


async def test_thread_target_names_the_thread(mcp):
    src = SlackMcpSource(_config(), client=mcp)
    thread = await src.thread(ThreadRef("slack", {"channel": "C0TEAM", "thread_ts": ts(5000)}))
    assert thread.target.label == "#team thread"
    assert thread.target.recipients == (f"C0TEAM:{ts(5000)}",)
    assert [m.author_id for m in thread.messages] == [ME, "U0CAT", ME]


def test_factory_picks_backend_and_family():
    assert isinstance(create(_config()), SlackMcpSource)
    assert isinstance(create(SourceConfig(id="s", kind="slack", backend="mcp:my-slack", options={"tool_family": "slack-mcp"})), SlackMcpSource)
    assert isinstance(create(SourceConfig(id="s", kind="slack", backend="slack-web")), SlackWebSource)
    with pytest.raises(ValueError, match="tool mapping"):
        create(SourceConfig(id="s", kind="slack", backend="mcp:other-slack"))
    from core.messages.store import source_modules
    source_modules()

    assert isinstance(create_source(_config()), SlackMcpSource)


# ---------------------------------------------------------------------------
# slack-web
# ---------------------------------------------------------------------------


class SlackApi:
    def __init__(self, *, auth_ok=True):
        self.calls: list[tuple[str, dict, str]] = []
        self.auth_ok = auth_ok

    def __call__(self, request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        form = dict(httpx.QueryParams(request.content.decode()))
        self.calls.append((method, form, request.headers.get("authorization", "")))
        if not self.auth_ok:
            return httpx.Response(200, json={"ok": False, "error": "invalid_auth"})
        data = {
            "auth.test": {"ok": True, "user_id": ME, "user": "me.person"},
            # ``updated`` is a metadata time (long ago here): it must not stop the DM from being read
            "conversations.list": {"ok": True, "channels": [{"id": "D0BOB", "is_im": True, "updated": 1600000000000}],
                                   "response_metadata": {"next_cursor": ""}},
            "conversations.history": {"ok": True, "messages": [{"ts": ts(600), "user": "U0BOB", "text": "ping"}]},
            "search.messages": {"ok": True, "messages": {"matches": []}},
            "conversations.replies": {"ok": True, "messages": []},
            "chat.postMessage": {"ok": True, "channel": form.get("channel"), "ts": "1800000000.000200"},
            "chat.getPermalink": {"ok": True, "permalink": "https://x.slack.com/archives/C/p2"},
        }.get(method, {"ok": False, "error": "unknown_method"})
        return httpx.Response(200, json=data)


def _web(api, token="xoxp-test-token"):  # pragma: allowlist secret
    cfg = SourceConfig(id="slack-web-1", kind="slack", backend="slack-web", options={"token": "xoxp-IGNORED"})
    return SlackWebSource(cfg, transport=httpx.MockTransport(api), token_reader=lambda: token)


async def test_web_whoami_reply_and_token_from_the_credential_store():
    api = SlackApi()
    src = _web(api)
    try:
        assert (await src.whoami()).ids == frozenset({ME, "me.person"})
        result = await src.pull(CURSOR)
        assert [m.text for m in result.messages] == ["ping"]
        receipt = await src.reply(ThreadRef("slack", {"channel": "C0TEAM", "thread_ts": "1.5"}), "ok")
        assert receipt.url == "https://x.slack.com/archives/C/p2"
    finally:
        await src.close()
    posts = [form for m, form, _ in api.calls if m == "chat.postMessage"]
    assert posts == [{"channel": "C0TEAM", "text": "ok", "thread_ts": "1.5"}]
    # the token used is the stored one, never options["token"]
    assert {auth for _, _, auth in api.calls} == {"Bearer xoxp-test-token"}  # pragma: allowlist secret
    assert {m for m, _, _ in api.calls} - {"chat.postMessage"} <= SlackWebSource.READ_TOOLS


async def test_web_expired_token_and_missing_token():
    src = _web(SlackApi(auth_ok=False))
    with pytest.raises(SourceAuthError) as info:
        await src.whoami()
    assert "token" in info.value.fix
    await src.close()
    with pytest.raises(SourceAuthError):
        await _web(SlackApi(), token=None).whoami()
    with pytest.raises(SourceAuthError, match="bot token"):
        await _web(SlackApi(), token="xoxb-bot").whoami()  # pragma: allowlist secret


async def test_web_reply_refused_by_slack_is_send_failed():
    def api(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        if method == "chat.postMessage":
            return httpx.Response(200, json={"ok": False, "error": "not_in_channel"})
        return httpx.Response(200, json={"ok": True, "user_id": ME, "user": "me"})

    src = SlackWebSource(SourceConfig(id="w", kind="slack", backend="slack-web"),
                         transport=httpx.MockTransport(api), token_reader=lambda: "xoxp-1")  # pragma: allowlist secret
    with pytest.raises(SendFailed, match="not_in_channel"):
        await src.reply(ThreadRef("slack", {"channel": "C1", "thread_ts": None}), "x")
    await src.close()


def test_recorded_shapes_round_trip():
    # the fake wraps every answer like the real server does; parsing must see through it
    from core.mcp_stdio_client import parse_tool_result

    wrapped = {"content": [{"type": "text", "text": '<untrusted_content>{"messages": [1]}</untrusted_content>'}]}
    assert parse_tool_result(wrapped) == {"messages": [1]}
    assert json.loads(json.dumps(_mcp_handlers()["list_dms"]))["dms"][0]["id"] == "D0BOB"


# ---------------------------------------------------------------------------
# review fixes: budget, paging, DM rotation, refused tools, unreadable answers
# ---------------------------------------------------------------------------


async def test_a_call_cut_short_by_the_budget_keeps_what_was_collected():
    timed_out = FakeMcp(_mcp_handlers(get_thread=lambda a: mcp_timeout()))
    src = SlackMcpSource(_config(pull_budget_s=5), client=timed_out)  # the 5 s budget, not the hang guard, sets the timeout
    result = await src.pull(CURSOR)
    texts = {m.text for m in result.messages}
    assert "ping" in texts and f"<@{ME}> can you look?" in texts
    cursor = json.loads(result.cursor)
    assert cursor["ts"] == CURSOR  # the overall position stays where it was
    assert cursor["dm"]["D0BOB"][0] == ts(600)  # the DM that was read keeps its progress


async def test_a_timeout_not_set_by_the_budget_still_fails_the_pull():
    timed_out = FakeMcp(_mcp_handlers(get_thread=lambda a: mcp_timeout()))
    with pytest.raises(Exception) as info:
        await SlackMcpSource(_config(pull_budget_s=600), client=timed_out).pull(CURSOR)
    assert type(info.value).__name__ == "McpTimeout"


async def test_history_is_read_page_by_page():
    stamps = [f"{NOW - 10 * i:.6f}" for i in range(1, 251)]  # 250 messages, newest first

    def page(args):
        until = args.get("until")
        limit = args["limit"]
        newer_than_until = [t for t in stamps if until is None or float(t) < datetime.fromisoformat(until.replace("Z", "+00:00")).timestamp()]
        return {"messages": [{"ts": t, "user": "U0OPS", "text": t} for t in newer_than_until[:limit]]}

    mcp = FakeMcp(_mcp_handlers(get_messages=page, list_dms={"dms": []}))
    result = await SlackMcpSource(_config(watched_channels=["C0OPS"]), client=mcp).pull(f"{NOW - 3000:.6f}")
    assert {m.extra["ts"] for m in result.messages if m.watched} == set(stamps)


async def test_dms_with_unknown_activity_rotate_and_keep_their_own_position():
    reads = []

    def history(args):
        reads.append(args["channel"])
        return {"messages": [{"ts": ts(4000), "user": "U0X", "text": f"in {args['channel']}"}]}

    dms = {"dms": [{"id": "D0A"}, {"id": "D0B"}, {"id": "D0C"}]}  # no activity time
    mcp = FakeMcp(_mcp_handlers(list_dms=dms, get_messages=history))
    src = SlackMcpSource(_config(max_dms=2), client=mcp)
    first = await src.pull(f"{NOW - 5000:.6f}")
    assert reads == ["D0A", "D0B"]
    reads.clear()
    second = await src.pull(first.cursor)
    assert reads[0] == "D0C"  # the one not checked yet goes first
    # its message is older than the first pull's overall position, but newer than its own
    assert "in D0C" in {m.text for m in second.messages}


async def test_refused_post_tool_is_send_failed():
    refused = FakeMcp(_mcp_handlers(post_message=lambda a: McpToolRefused("turned off")))
    with pytest.raises(SendFailed):
        await SlackMcpSource(_config(), client=refused).reply(ThreadRef("slack", {"channel": "C1", "thread_ts": None}), "x")


async def test_an_answer_that_is_not_json_fails_instead_of_reading_as_empty():
    odd = FakeMcp(_mcp_handlers(search=lambda a: "Found 3 messages: ..." if a["query"] != "from:me" else {"messages": [{"ts": ts(9), "user": ME}]}))
    with pytest.raises(Exception, match="not in a shape"):
        await SlackMcpSource(_config(), client=odd).pull(CURSOR)


async def test_web_dm_activity_is_never_taken_from_updated():
    api = SlackApi()
    src = _web(api)
    try:
        dms = await src._list_dms()
    finally:
        await src.close()
    assert dms == [("D0BOB", None)]


async def test_web_call_cut_short_by_the_budget_keeps_the_position():
    import asyncio as aio

    async def api(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        if method == "conversations.history":
            await aio.sleep(5)
        return SlackApi()(request)

    cfg = SourceConfig(id="w", kind="slack", backend="slack-web", options={"pull_budget_s": 0.5})
    src = SlackWebSource(cfg, transport=httpx.MockTransport(api), token_reader=lambda: "xoxp-1")  # pragma: allowlist secret
    try:
        result = await src.pull(CURSOR)
    finally:
        await src.close()
    assert json.loads(result.cursor)["ts"] == CURSOR


async def test_search_overflow_is_logged(caplog):
    full = [{"ts": ts(10 + i), "user": "U0ANA", "text": "x", "channel": {"id": "C0TEAM"}} for i in range(100)]
    mcp = FakeMcp(_mcp_handlers(search=lambda a: {"messages": {"matches": full if a["query"] != "from:me" else full[:1]}}))
    src = SlackMcpSource(_config(max_pages=2), client=mcp)
    with caplog.at_level("WARNING"):
        await src._search("<@U0ME>", NOW - 3600)
    assert "more than 200 results" in caplog.text  # "may have more than ..."


def test_history_rows_with_an_iso_timestamp_keep_the_permalink_ts():
    """slack-mcp's get_messages gives `timestamp` as an ISO time and no numeric `ts`; the
    message's real Slack ts (which a thread reply must name) is in its permalink."""
    from core.messages.sources.slack import _slack_ts, _ts

    row = {"timestamp": "2026-11-20T01:02:03.456Z", "permalink": "https://x.slack.com/archives/D1/p1763600523456789",
           "user": {"id": "U2", "name": "ana"}, "text": "hi"}
    assert _slack_ts(row) == "1763600523.456789"
    assert _slack_ts({"ts": "1763600523.000100", "permalink": "https://x/p1111111111222222"}) == "1763600523.000100"
    no_link = _slack_ts({"timestamp": "2026-11-20T01:02:03Z"})
    assert no_link is not None and abs(float(no_link) - _ts("2026-11-20T01:02:03Z")) < 1e-6
    assert _ts("2026-11-20T01:02:03Z") > 1.7e9 and _ts("nonsense") == 0.0


def _wrapped(author: str, ts_: str, body: str) -> str:
    """Text the way slack-mcp returns it: one tagged block, spaces marked U+E000."""
    return f'<slack-user-content author="{author}" ts="{ts_}">\n{body.replace(" ", chr(0xE000))}\n</slack-user-content>'


async def test_marked_text_from_slack_mcp_reads_as_written_and_the_sent_reply_is_found():
    # Live get_thread shape: user as an object, ISO timestamp, the ts only in the permalink.
    root_ts, reply_ts = ts(60), ts(30)

    def iso(t):
        return datetime.fromtimestamp(float(t), tz=timezone.utc).isoformat()

    def link(t):
        return "https://x.slack.com/archives/D0SELF/p" + t.replace(".", "")

    thread = {"threadTs": root_ts, "messages": [
        {"text": _wrapped(ME, root_ts, "[Inbox test] root"), "user": {"id": ME, "name": "me"},
         "timestamp": iso(root_ts), "threadTs": root_ts, "permalink": link(root_ts), "isThreadParent": True},
        {"text": _wrapped(ME, reply_ts, "[Inbox test] thread reply, ignore"), "user": {"id": ME, "name": "me"},
         "timestamp": iso(reply_ts), "threadTs": root_ts, "permalink": link(reply_ts)},
    ]}
    src = SlackMcpSource(_config(), client=FakeMcp(_mcp_handlers(get_thread=thread)))
    ref = ThreadRef("slack", {"channel": "D0SELF", "thread_ts": root_ts})
    after = datetime.fromtimestamp(NOW - 45, tz=timezone.utc)
    found = await src.find_sent(ref, after, "[Inbox test] thread reply, ignore")
    assert found is not None and found.external_msg_id == f"D0SELF:{reply_ts}"
    msgs = await src._thread_messages(ref, 0)
    assert [m.text for m in msgs] == ["[Inbox test] root", "[Inbox test] thread reply, ignore"]


def test_text_that_is_not_one_marked_block_is_kept_as_is():
    from core.messages.sources.slack import _plain_text

    assert _plain_text("plain <b>text</b>") == "plain <b>text</b>"
    two = _wrapped(ME, "1", "a b") + "\n" + _wrapped(ME, "2", "c")
    assert _plain_text(two) == two

# ---------------------------------------------------------------------------
# The person's own messages to one counterparty (drafting context)
# ---------------------------------------------------------------------------


def _thread_in(channel, thread_ts=None):
    from core.messages.models import Thread
    return Thread(ref=ThreadRef("slack", {"channel": channel, "thread_ts": thread_ts}), messages=(), target=None)


async def test_own_messages_to_are_the_persons_messages_in_that_dm_only():
    def history(a):
        if a["channel"] == "D0BOB":
            return {"messages": [{"ts": ts(900), "user": "U0BOB", "text": "can you send the doc?"},
                                 {"ts": ts(800), "user": ME, "text": "sure, here it is"},
                                 {"ts": ts(700), "user": ME, "text": "anything else?"}]}
        return {"messages": [{"ts": ts(600), "user": ME, "text": "a message in a channel"}]}

    mcp = FakeMcp(_mcp_handlers(get_messages=history))
    src = SlackMcpSource(_config(), client=mcp)
    own = await src.own_messages_to(_thread_in("D0BOB", ts(900)), 10)
    assert [m.text for m in own] == ["sure, here it is", "anything else?"]
    assert all(m.author_id == ME for m in own)
    assert [a["channel"] for t, a in mcp.calls if t == "get_messages"] == ["D0BOB"]
    assert await src.own_messages_to(_thread_in("D0BOB"), 1) == own[-1:]
    # a reply in a channel thread or a group DM reaches others: no history from elsewhere
    assert await src.own_messages_to(_thread_in("C0TEAM", ts(900)), 10) == []
    assert await src.own_messages_to(_thread_in("G0GROUP"), 10) == []


async def test_web_own_messages_to_and_a_revoked_token_on_post():
    def api(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        data = {
            "auth.test": {"ok": True, "user_id": ME, "user": "me.person"},
            "conversations.list": {"ok": True, "channels": [{"id": "D0ANA", "is_im": True, "user": "U0ANA"}],
                                   "response_metadata": {"next_cursor": ""}},
            "conversations.history": {"ok": True, "messages": [{"ts": ts(500), "user": "U0ANA", "text": "hi"},
                                                               {"ts": ts(400), "user": ME, "text": "hello Ana"}]},
            "chat.postMessage": {"ok": False, "error": "token_revoked"},
        }.get(method, {"ok": False, "error": "unknown_method"})
        return httpx.Response(200, json=data)

    src = SlackWebSource(SourceConfig(id="w", kind="slack", backend="slack-web"),
                         transport=httpx.MockTransport(api), token_reader=lambda: "xoxp-1")  # pragma: allowlist secret
    try:
        assert [m.text for m in await src.own_messages_to(_thread_in("D0ANA"), 10)] == ["hello Ana"]
        with pytest.raises(SendFailed) as info:
            await src.reply(ThreadRef("slack", {"channel": "D0ANA", "thread_ts": None}), "x")
        assert "token" in info.value.fix, "a refused token keeps the fix, so the source is marked signed out"
    finally:
        await src.close()
    assert SlackWebSource.SECRET_NAMES == frozenset({"user_token"})


def test_an_app_users_name_comes_from_slack_mcps_realname():
    src = SlackMcpSource(_config(), client=FakeMcp(_mcp_handlers()))
    m = src._to_message({"ts": ts(10), "text": "Signal Digest", "user": {
        "id": "U0APP", "name": "", "realName": "Swarm", "isBot": True}}, "D0APP", is_dm=True)
    assert m.author_name == "Swarm" and m.author_id == "U0APP" and m.is_bot


async def test_a_dm_of_only_my_messages_names_its_member():
    """The person's own DM reads "DM · yourself"; a DM where only the person wrote names the
    member the backend lists, never the channel id."""
    dms = {"dms": [{"channelId": "D0SELF", "userId": ME, "name": "me.person"},
                   {"channelId": "D0DAN", "userId": "U0DAN", "name": "Dan"}]}
    mine = lambda a: {"messages": [{"ts": ts(60), "user": ME, "text": "note to self"}]}  # noqa: E731
    src = SlackMcpSource(_config(), client=FakeMcp(_mcp_handlers(list_dms=dms, get_messages=mine)))
    assert (await src.thread(ThreadRef("slack", {"channel": "D0SELF"}))).target.label == "DM · yourself"
    assert (await src.thread(ThreadRef("slack", {"channel": "D0DAN"}))).target.label == "DM · Dan"
    unknown = await src.thread(ThreadRef("slack", {"channel": "D0GONE"}))
    assert unknown.target.label == "DM · D0GONE"


async def test_web_dm_of_only_my_messages_names_its_member():
    def api(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        data = {
            "auth.test": {"ok": True, "user_id": ME, "user": "me.person"},
            "conversations.list": {"ok": True, "channels": [{"id": "D0SELF", "is_im": True, "user": ME}],
                                   "response_metadata": {"next_cursor": ""}},
            "conversations.history": {"ok": True, "messages": [{"ts": ts(60), "user": ME, "text": "note"}]},
        }.get(method, {"ok": False, "error": "unknown_method"})
        return httpx.Response(200, json=data)

    src = SlackWebSource(SourceConfig(id="w", kind="slack", backend="slack-web"),
                         transport=httpx.MockTransport(api), token_reader=lambda: "xoxp-1")  # pragma: allowlist secret
    try:
        assert (await src.thread(ThreadRef("slack", {"channel": "D0SELF"}))).target.label == "DM · yourself"
    finally:
        await src.close()


# ---------------------------------------------------------------------------
# time: a call waits for what is left of the pull's budget, never a tighter cap
# (latencies are simulated; 45 s is past the 30 s cap these calls once had)
# ---------------------------------------------------------------------------


async def test_a_slow_mcp_read_inside_the_budget_is_an_answer():
    slow = FakeMcp(_mcp_handlers(), latency={"search": 45, "get_thread": 45})
    result = await SlackMcpSource(_config(), client=slow).pull(CURSOR)  # the default 120 s budget
    texts = {m.text for m in result.messages}
    assert "ping" in texts and f"<@{ME}> can you look?" in texts
    assert json.loads(result.cursor)["ts"] != CURSOR  # a whole pull: the position moved on


async def test_an_mcp_read_still_running_when_the_budget_ends_keeps_what_was_collected():
    slow = FakeMcp(_mcp_handlers(), latency={"get_thread": 200})
    src = SlackMcpSource(_config(), client=slow)
    result = await src.pull(CURSOR)
    assert src.budget_cut  # the runner notes it
    assert "ping" in {m.text for m in result.messages}
    assert json.loads(result.cursor)["ts"] == CURSOR  # cut by the budget: the position is kept


async def test_a_slow_mcp_post_is_sent():
    slow = FakeMcp(_mcp_handlers(), latency={"post_message": 45})
    receipt = await SlackMcpSource(_config(), client=slow).reply(
        ThreadRef("slack", {"channel": "C0TEAM", "thread_ts": "1.5"}), "ok")
    assert receipt.external_msg_id == "C0TEAM:1800000000.000100"


async def test_slow_web_reads_and_post_are_answers(monkeypatch):
    from core.messages.sources import slack as slack_mod
    from tests.inbox_source_fakes import SlowAsyncio

    monkeypatch.setattr(slack_mod, "asyncio", SlowAsyncio(45))
    src = _web(SlackApi())
    try:
        result = await src.pull(CURSOR)
        assert [m.text for m in result.messages] == ["ping"]
        receipt = await src.reply(ThreadRef("slack", {"channel": "C0TEAM", "thread_ts": "1.5"}), "ok")
        assert receipt.url == "https://x.slack.com/archives/C/p2"
    finally:
        await src.close()


async def test_a_web_read_still_running_when_the_budget_ends_keeps_the_position(monkeypatch):
    from core.messages.sources import slack as slack_mod
    from tests.inbox_source_fakes import SlowAsyncio

    monkeypatch.setattr(slack_mod, "asyncio", SlowAsyncio(200))
    src = _web(SlackApi())
    try:
        result = await src.pull(CURSOR)
    finally:
        await src.close()
    assert result.messages == () and json.loads(result.cursor)["ts"] == CURSOR


async def test_whoami_inside_an_operation_budget_ends_with_it():
    """A call before the pull's own budget starts (the runner's whoami) still ends at the
    operation's budget, never after the hang guard."""
    from core.messages.sources.common import BudgetExhausted, operation_budget
    slow = FakeMcp(_mcp_handlers(), latency={"search": 200})
    with operation_budget(120):
        with pytest.raises(BudgetExhausted):
            await SlackMcpSource(_config(), client=slow).whoami()


async def test_a_post_with_no_time_left_is_not_sent():
    from core.messages.sources.common import operation_budget
    mcp = FakeMcp(_mcp_handlers())
    with operation_budget(0):
        with pytest.raises(SendFailed):
            await SlackMcpSource(_config(), client=mcp).reply(
                ThreadRef("slack", {"channel": "C0TEAM", "thread_ts": "1.5"}), "ok")
    assert "post_message" not in mcp.tool_names()


async def test_a_post_the_client_never_sent_is_send_failed():
    from core.mcp_stdio_client import McpNotSent
    mcp = FakeMcp(_mcp_handlers(post_message=lambda a: McpNotSent("no time left for tools/call")))
    with pytest.raises(SendFailed):
        await SlackMcpSource(_config(), client=mcp).reply(
            ThreadRef("slack", {"channel": "C0TEAM", "thread_ts": "1.5"}), "ok")


async def test_web_look_reads_the_thread_from_the_message_on_and_the_persons_reactions():
    asked = ts(600)

    def api(request: httpx.Request) -> httpx.Response:
        method = request.url.path.rsplit("/", 1)[-1]
        form = dict(httpx.QueryParams(request.content.decode()))
        calls.append((method, form))
        parent = {"ts": ts(5000), "user": "U0CAT", "text": "root", "reply_count": 2}
        message = {"ts": asked, "user": "U0ANA", "text": f"<@{ME}> ok?", "thread_ts": ts(5000),
                   "reactions": [{"name": "eyes", "users": ["U0CAT"]}, {"name": "+1", "users": ["U0CAT", ME]}]}
        data = {"auth.test": {"ok": True, "user_id": ME, "user": "me", "url": "https://acme.slack.com/"},
                "conversations.replies": {"ok": True, "messages": [parent, message, {"ts": ts(60), "user": ME, "text": "yes"}]}}
        return httpx.Response(200, json=data[method])
    calls: list = []
    src = _web(api)
    try:
        look = await src.look(ThreadRef("slack", {"channel": "C0TEAM", "thread_ts": ts(5000)}), f"C0TEAM:{asked}")
        gone = await src.look(ThreadRef("slack", {"channel": "C0TEAM", "thread_ts": ts(5000)}), f"C0TEAM:{ts(700)}")
    finally:
        await src.close()
    assert look.reactions == ("+1",) and [m.text for m in look.messages] == [f"<@{ME}> ok?", "yes"]
    assert look.messages[1].url == f"https://acme.slack.com/archives/C0TEAM/p{ts(60).replace('.', '')}"
    assert calls[1][1]["oldest"] == asked
    assert gone.reactions is None, "a message that was not there: unknown, never none"


# ── what was written to the person, found by a search of its own ─────────────

def _written_to_me(*hits, **more):
    return _mcp_handlers(search=lambda a: {"messages": {"matches": list(hits) if a["query"].startswith("to:me ") else _search(a["query"])}}, **more)


def _hit(offset: float, channel: dict, text: str, *, under: str = "", **more) -> dict:
    """A search hit as slack-mcp gives it: a thread reply is told by its link only."""
    link = f"https://x.slack.com/archives/{channel['id']}/p{ts(offset).replace('.', '')}"
    return {"ts": ts(offset), "user": {"id": "U0BOB", "name": "bob", "realName": "Bob"}, "text": text, "channel": channel,
            "permalink": link + (f"?thread_ts={under}" if under else ""), **more}


BOBS = {"id": "D0BOB", "is_im": True, "name": "U0BOB"}


async def test_a_reply_in_a_thread_of_a_dm_the_person_never_wrote_in_is_found():
    mcp = FakeMcp(_written_to_me(_hit(500, BOBS, "and which port?", under=ts(9000)), _hit(600, BOBS, "ping")))
    src = SlackMcpSource(_config(), client=mcp)
    result = await src.pull(CURSOR)
    found = {m.external_id: m for m in result.messages if m.thread.data["channel"] == "D0BOB"}
    assert [m.external_id for m in result.messages].count(f"D0BOB:{ts(600)}") == 1, "found by both reads, there once"
    reply = found[f"D0BOB:{ts(500)}"]
    assert reply.is_direct and not reply.is_group
    assert reply.thread.data == {"channel": "D0BOB", "thread_ts": ts(9000)}
    assert found[f"D0BOB:{ts(600)}"].thread.data["thread_ts"] is None
    asked = [a for t, a in mcp.calls if t == "search" and a["query"].startswith("to:me")]
    day = datetime.fromtimestamp(NOW - 3600 - 600 - 86400, tz=timezone.utc).date().isoformat()
    assert [(a["query"], a["page"]) for a in asked] == [(f"to:me after:{day}", 1)]


async def test_what_was_written_to_the_person_is_one_search_however_much_it_is():
    mcp = FakeMcp(_written_to_me(*[_hit(500 + n, BOBS, f"m{n}") for n in range(100)]))
    await SlackMcpSource(_config(), client=mcp).pull(CURSOR)
    assert sum(t == "search" and a["query"].startswith("to:me") for t, a in mcp.calls) == 1


async def test_a_group_dm_an_app_and_an_old_message_stay_what_they_are():
    mcp = FakeMcp(_written_to_me(
        _hit(500, {"id": "C0GROUP", "is_mpim": True, "name": "mpdm-me--bob--cat-1"}, "lunch?", under=ts(9000)),
        _hit(510, {"id": "D0APP", "is_im": True, "name": "U0APP"}, "Build done", user={"id": "U0APP", "name": "", "isBot": True}),
        _hit(3600 + 700, BOBS, "from before", under=ts(9000))))
    by_text = {m.text: m for m in (await SlackMcpSource(_config(), client=mcp).pull(CURSOR)).messages}
    assert by_text["lunch?"].is_group and not by_text["lunch?"].is_direct and by_text["lunch?"].extra["group_dm"]
    assert by_text["Build done"].is_bot
    assert "from before" not in by_text


async def test_the_web_api_finds_them_the_same_way():
    calls = []

    def handle(request: httpx.Request) -> httpx.Response:
        method, form = request.url.path.rsplit("/", 1)[1], dict(httpx.QueryParams(request.content.decode()))
        calls.append((method, form))
        hits = [_hit(500, BOBS, "and which port?", under=ts(9000), user="U0BOB", username="bob")] if form.get("query", "").startswith("to:me ") else []
        return httpx.Response(200, json={"auth.test": {"ok": True, "user_id": ME, "user": "me", "team_id": "T1"},
                                         "conversations.list": {"ok": True, "channels": []},
                                         "search.messages": {"ok": True, "messages": {"matches": hits}}}[method])
    src = SlackWebSource(SourceConfig("s1", "slack", "slack-web"), transport=httpx.MockTransport(handle), token_reader=lambda: "xoxp-1")
    (reply,) = (await src.pull(CURSOR)).messages
    assert reply.thread.data == {"channel": "D0BOB", "thread_ts": ts(9000)} and reply.extra["handle"] == "bob"


# ── who is outside the company ───────────────────────────────────────────────

def _mine(**own) -> SlackMcpSource:
    return SlackMcpSource(_config(), client=FakeMcp({"search": {"messages": {"matches": [
        {"ts": ts(7200), "user": ME, "text": "x", "channel": {"id": "C0TEAM"}, **own}]}}}))


@pytest.mark.parametrize("mine", ["E0ACME", "T0ACME", ""])
@pytest.mark.parametrize("theirs", ["E0ACME", "T0ACME", "T0SISTER", ""])
async def test_the_team_of_a_conversation_makes_no_colleague_an_outsider(mine, theirs):
    src = _mine(**({"team": mine} if mine else {}))
    await src.whoami()
    m = src._to_message({"ts": ts(5), "user": "U0BOB", "text": "x", "channel": "C0PRIV", "team": theirs}, None)
    assert (m.extra["external"], m.extra["maybe_external"]) == (False, False)


@pytest.mark.parametrize("says, external", [
    ({"is_shared": True, "is_org_shared": True, "is_ext_shared": False}, False), ({"is_ext_shared": True}, True),
    ({"is_ext_shared": False, "is_pending_ext_shared": True}, True), ({"is_shared": True}, False)])
async def test_a_hits_channel_says_who_reads_along(says, external):
    src = _mine()
    await src.whoami()
    raw = {"ts": ts(5), "user": "U0BOB", "text": "x", "channel": {"id": "C0ORG", "name": "all", **says}}
    assert src._to_message(raw, None).extra["external"] is external
    # and so for a reply read from the thread, whose answer says nothing of the channel
    assert src._to_message({"ts": ts(4), "user": "U0CAT", "text": "y"}, "C0ORG").extra["external"] is external


async def test_an_authors_own_workspace_still_says_it():
    src = _mine(user_team="T0ACME")
    await src.whoami()
    raw = {"ts": ts(5), "user": "U0BOB", "text": "x", "channel": "C0X", "team": "E0ACME"}

    def said(**more):
        extra = src._to_message({**raw, **more}, None).extra
        return extra["external"], extra["maybe_external"]
    assert said() == said(team="T0SISTER") == (False, False), "the conversation's, whatever the person's own is"
    assert said(user_team="T0OTHER") == (True, False)
    assert said(source_team="T0ACME") == (False, False)
    assert said(user_team="E0ACME") == (False, True), "an organisation beside a workspace: not known, never inside"


@pytest.mark.parametrize("org, team, external, maybe", [
    ("", "T0OTHER", True, False), ("", "T0ACME", False, False), ("", "E0OTHER", True, False),
    ("E0ACME", "T0SISTER", False, True), ("E0ACME", "E0ACME", False, False), ("E0ACME", "E0OTHER", True, False)])
async def test_the_web_api_knows_the_persons_organisation(org, team, external, maybe):
    def handle(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"ok": True, "user_id": ME, "user": "me", "team_id": "T0ACME", **({"enterprise_id": org} if org else {})})
    src = SlackWebSource(SourceConfig("s1", "slack", "slack-web"), transport=httpx.MockTransport(handle), token_reader=lambda: "xoxp-1")
    await src.whoami()
    for raw in ({"team": team}, {"team": "T0ACME", "user_team": team}):
        extra = src._to_message({"ts": ts(5), "user": "U0BOB", "text": "x", **raw}, "C0X").extra
        assert (extra["external"], extra["maybe_external"]) == (external, maybe)


@pytest.mark.parametrize("late", [False, True])
async def test_a_message_read_before_its_channel_is_known_is_marked_all_the_same(late):
    """The history of a DM says nothing of who is in it; the search's hit of the same message does,
    in this pull or, since a search lags, in the next."""
    from core.messages import store
    from core.messages.models import Lane
    from database import db
    from tests import inbox_fakes as fx
    says = {"on": not late}
    outside = {**BOBS, "is_ext_shared": True}
    mcp = FakeMcp(_mcp_handlers(search=lambda a: {"messages": {"matches": (
        [_hit(600, outside, "ping")] if says["on"] else []) if a["query"].startswith("to:me ") else _search(a["query"])}}))
    await fx.clear()
    await fx.add_source("slack-1", "slack")

    async def stored() -> bool:
        found = (await SlackMcpSource(_config(), client=mcp).pull(CURSOR)).messages
        ping = next(m for m in found if m.text == "ping")
        await db.inbox_insert_items([store.message_to_item_row("slack-1", ping, Lane.REPLY, None)])
        row = await fx.item_by_external("slack-1", ping.external_id)
        return json.loads(row["meta"]).get("external", False)
    assert await stored() is not late
    says["on"] = True
    assert await stored() is True


@pytest.mark.parametrize("also_sent_to_the_channel", [False, True])
async def test_the_web_api_reads_the_threads_of_a_dm_somebody_just_wrote_in(also_sent_to_the_channel):
    read = []

    def handle(request: httpx.Request) -> httpx.Response:
        method, form = request.url.path.rsplit("/", 1)[1], dict(httpx.QueryParams(request.content.decode()))
        parents = [{"ts": ts(9000), "user": "U0BOB", "text": "a", "thread_ts": ts(9000), "reply_count": 1, "latest_reply": ts(60)},
                   {"ts": ts(9e5), "user": "U0BOB", "text": "b", "thread_ts": ts(9e5), "reply_count": 1, "latest_reply": ts(8e5)}]
        if also_sent_to_the_channel:        # the history brings such a reply, and none of the others
            parents.append({"ts": ts(300), "user": "U0BOB", "text": "c", "thread_ts": ts(9000), "subtype": "thread_broadcast"})
        if method == "conversations.replies":
            read.append(form["ts"])
            return httpx.Response(200, json={"ok": True, "messages": [parents[0], {"ts": ts(60), "user": ME, "text": "here", "thread_ts": ts(9000)}]})
        return httpx.Response(200, json={"auth.test": {"ok": True, "user_id": ME, "user": "me", "team_id": "T1"},
                                         "conversations.history": {"ok": True, "messages": parents}}[method])
    src = SlackWebSource(SourceConfig("s1", "slack", "slack-web"), transport=httpx.MockTransport(handle), token_reader=lambda: "xoxp-1")
    found = await src.since(ThreadRef("slack", {"channel": "D0BOB"}), datetime.fromtimestamp(NOW - 30 * 86400, tz=timezone.utc))
    assert [m.text for m in found] == ["b", "a", *(["c"] if also_sent_to_the_channel else []), "here"] and read == [ts(9000)]


@pytest.mark.parametrize("hit", [
    _hit(500, {**BOBS, "is_ext_shared": True}, "another one", under=ts(9000)),      # said of the channel by another message
    _hit(600, BOBS, "ping", user_team="T0OTHER")])                                  # of the author, by the hit of the same one
async def test_what_a_hit_says_reaches_the_message_the_history_brought(hit):
    own = [{"ts": ts(7200), "user": ME, "user_team": "T0ACME", "text": "x", "channel": {"id": "C0TEAM"}}]
    mcp = FakeMcp(_mcp_handlers(search=lambda a: {"messages": {"matches": [hit] if a["query"].startswith("to:me ") else own if a["query"] == "from:me" else []}}))
    found = {m.text: m.extra["external"] for m in (await SlackMcpSource(_config(), client=mcp).pull(CURSOR)).messages}
    assert found["ping"] is True
