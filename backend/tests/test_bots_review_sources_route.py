"""The code-review sources on the Bots page (routers/bots.py, design
docs/design/2026-12-08-bots-review.md §4).

What is tested:
- ``PUT /api/bots/review-sources/crux`` is the person's: an agent, a job, the system or a
  keyless caller gets 403 and nothing is read or saved;
- a good alias and host are saved after one queue read (normalised, the live source takes
  them at once) and the answer is ``{alias, host, own_changes, configured: true}``; a
  login failure reported earlier is over once that read worked;
- ``own_changes`` (default off; a body without it keeps the saved choice) is saved with them, read on both queue pages before it
  is saved, taken by the live source at once and reported by the list for the crux row;
- a refused value (no read made; an IP address is no review host), a queue the source
  cannot read, an expired login (its fix in the reason) and an unexpected error all answer
  422 with a reason, never 500, and save nothing; a server that cannot start or answers with
  an error is said in fixed words, never its local paths or its answer's text;
- a poll still running on the replaced adapter reports no health over the new options;
- ``GET /api/bots/review-sources`` lists every registered source with whether it is set up
  and its last health report, and never an option such as the alias or host (the crux
  row's ``own_changes`` is the one option it reports).
Methodology: the router on a bare app with the caller middleware (tests.caller_helpers);
the MCP client is the crux tests' fake server (made-up ids, the reserved host
``review.example.test``), the options live in a temporary directory; no network.
"""
from __future__ import annotations

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from core.bots import inputs
from core.bots.review_sources import crux, github
from routers import bots as bots_router
from tests.caller_helpers import NOT_PERSON, with_caller
from tests.test_bots_review_crux import ALIAS, HOST, FakeServer, page

URL = "/api/bots/review-sources/crux"


class Server(FakeServer):
    async def close(self):
        pass


@pytest.fixture
def server(monkeypatch):
    from core import mcp_stdio_client
    made = Server()
    made.queue = page([])
    monkeypatch.setattr(mcp_stdio_client.McpStdioClient, "from_server_id",
                        classmethod(lambda cls, server_id, *a, **k: made))
    return made


@pytest.fixture
def state(tmp_path, monkeypatch):
    monkeypatch.setattr(crux, "_default_state_dir", lambda: tmp_path)
    return tmp_path


@pytest.fixture
def registered(state, monkeypatch):
    """Both sources registered as at startup (crux not set up), removed afterwards."""
    monkeypatch.setattr(inputs, "_HEALTH", {})
    github.install()
    crux.install()
    yield
    inputs.register_review_source(crux.SOURCE, None)
    inputs.register_review_source(github.SOURCE, None)


@pytest.fixture
def client(registered):
    app = FastAPI()
    app.include_router(bots_router.router)
    tc = TestClient(app)
    tc.caller = with_caller(app)          # the person; a test may change it
    return tc


@pytest.mark.parametrize("who", NOT_PERSON, ids=lambda c: c.kind)
def test_only_the_person_sets_up_crux(client, server, state, who):
    client.caller["caller"] = who
    r = client.put(URL, json={"alias": ALIAS, "host": HOST})
    assert r.status_code == 403
    assert "the person's decision" in r.json()["detail"] and who.kind in r.json()["detail"]
    assert server.calls == [] and crux.load_options(state) == {}
    assert inputs.review_sources()[crux.SOURCE].configured() is False


def test_a_good_read_saves_and_the_live_source_takes_it(client, server, state):
    inputs.report_health(inputs.CODE_REVIEW, crux.SOURCE, False, crux.AUTH_FIX, why="login expired")
    r = client.put(URL, json={"alias": " Tester ", "host": "Review.Example.Test"})
    assert r.status_code == 200
    assert r.json() == {"alias": ALIAS, "host": HOST, "own_changes": False, "configured": True}
    assert crux.load_options(state) == {"alias": ALIAS, "host": HOST}       # off: never turned on
    assert len(server.calls) == 1 and server.calls[0][1]["urls"][0].startswith(f"https://{HOST}/reviews/to-user/{ALIAS}?")
    assert inputs.review_sources()[crux.SOURCE].configured() is True
    listed = {s["source"]: s for s in client.get("/api/bots/review-sources").json()}
    assert listed["crux"]["configured"] is True and listed["crux"]["health"]["ok"] is True


@pytest.mark.parametrize("body, reads, words", [
    ({"alias": "../x", "host": HOST}, 0, "alias"),
    ({"alias": ALIAS, "host": "https://x.example.test/"}, 0, "host"),
    ({"alias": ALIAS, "host": ""}, 0, "host"),
])
def test_a_refused_value_is_422_with_no_read(client, server, state, body, reads, words):
    r = client.put(URL, json=body)
    assert r.status_code == 422
    assert r.json()["detail"]["code"] == "not_saved" and words in r.json()["detail"]["message"]
    assert len(server.calls) == reads and crux.load_options(state) == {}


def test_a_failed_read_is_422_with_the_reason(client, server, state):
    server.queue = "not a queue"
    r = client.put(URL, json={"alias": ALIAS, "host": HOST})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "not_saved"
    assert r.json()["detail"]["message"]
    assert crux.load_options(state) == {} and inputs.review_sources()[crux.SOURCE].configured() is False


def test_an_expired_login_says_its_fix(client, server, state):
    server.auth_expired = True
    r = client.put(URL, json={"alias": ALIAS, "host": HOST})
    assert r.status_code == 422
    assert "login expired" in r.json()["detail"]["message"] and crux.AUTH_FIX in r.json()["detail"]["message"]
    assert crux.load_options(state) == {}


def test_an_unexpected_error_is_422_never_500(client, state, monkeypatch):
    async def broken(*a, **k):
        raise KeyError("internal detail")
    monkeypatch.setattr(crux, "set_alias", broken)
    r = client.put(URL, json={"alias": ALIAS, "host": HOST})
    assert r.status_code == 422
    assert "internal detail" not in r.json()["detail"]["message"]


def test_the_list_names_both_sources_with_their_state_and_no_options(client, server, state, monkeypatch):
    monkeypatch.setattr(github.shutil, "which", lambda name: "/usr/bin/gh")
    inputs.report_health(inputs.CODE_REVIEW, github.SOURCE, False, "gh auth login", why="not logged in")
    assert client.put(URL, json={"alias": ALIAS, "host": HOST}).status_code == 200
    r = client.get("/api/bots/review-sources")
    assert r.status_code == 200
    rows = r.json()
    assert [s["source"] for s in rows] == ["crux", "github"]
    gh = rows[1]
    assert gh["configured"] is True
    assert gh["health"] == {"ok": False, "fix": "gh auth login", "why": "not logged in", "at": gh["health"]["at"]}
    assert rows[0]["health"]["ok"] is True    # the save's read worked
    assert ALIAS not in r.text and HOST not in r.text
    assert set(rows[0]) == {"source", "configured", "health", "own_changes"}
    assert rows[0]["own_changes"] is False and "own_changes" not in gh


def test_the_list_says_a_source_not_set_up(client, monkeypatch):
    monkeypatch.setattr(github.shutil, "which", lambda name: None)
    rows = {s["source"]: s for s in client.get("/api/bots/review-sources").json()}
    assert rows["crux"]["configured"] is False and rows["github"]["configured"] is False
    assert rows["crux"]["health"] is None and rows["github"]["health"] is None   # never read: none made up


@pytest.mark.parametrize("host", ["169.254.169.254", "10.0.0.1", "127.0.0.1", "0x7f.0x1", "0177.0.0.1"])
def test_an_ip_address_is_not_a_review_host(client, server, state, host):
    r = client.put(URL, json={"alias": ALIAS, "host": host})
    assert r.status_code == 422 and "host" in r.json()["detail"]["message"]
    assert server.calls == [] and crux.load_options(state) == {}


def test_saved_options_with_an_ip_address_are_not_set_up(state):
    assert crux.CruxReviewSource({"alias": ALIAS, "host": "10.0.0.1"}, state_dir=state).configured() is False
    assert crux.CruxReviewSource({"alias": ALIAS, "host": "0x7f.0x1"}, state_dir=state).configured() is False
    assert crux.CruxReviewSource({"alias": ALIAS, "host": HOST}, state_dir=state).configured() is True


def test_a_server_that_cannot_start_is_said_without_its_local_detail(client, state, monkeypatch):
    from core import mcp_stdio_client

    def unavailable(cls, server_id, *a, **k):
        raise mcp_stdio_client.McpUnavailable("command not found: /home/someone/bin/review-mcp")
    monkeypatch.setattr(mcp_stdio_client.McpStdioClient, "from_server_id", classmethod(unavailable))
    monkeypatch.setattr(crux, "server_named", lambda name, workspace=None: "")
    r = client.put(URL, json={"alias": ALIAS, "host": HOST})
    assert r.status_code == 422
    message = r.json()["detail"]["message"]
    assert "could not be started" in message and "/home/someone" not in message


def test_a_server_error_answer_is_said_in_fixed_words(client, server, state, monkeypatch):
    async def error_answer(self, alias, host, start, end):
        raise crux.ServerError('ReadInternalWebsites: {"status": "error", "content": "trace at /srv/x"}')
    monkeypatch.setattr(crux.CruxReviewSource, "_read_queue", error_answer)
    r = client.put(URL, json={"alias": ALIAS, "host": HOST})
    assert r.status_code == 422
    assert "answered the queue read with an error" in r.json()["detail"]["message"]
    assert "/srv/x" not in r.json()["detail"]["message"]


def test_a_poll_replaced_while_it_ran_reports_nothing(registered, monkeypatch):
    """set_alias re-registers crux while a poll with the old options may still run: that
    poll's failure must not come back over the new options' health."""
    import asyncio
    from core.bots import triggers
    from core.inbox.sources.base import SourceAuthError
    monkeypatch.setattr(triggers, "_polled", {})
    monkeypatch.setattr(triggers, "_inputs_read", lambda: {inputs.CODE_REVIEW})
    monkeypatch.setattr(github.shutil, "which", lambda name: None)

    class New:
        POLL_EVERY_S = 300

        def configured(self):
            return True

    class Old(New):
        async def poll(self):
            inputs.register_review_source(crux.SOURCE, New())     # replaced meanwhile
            raise SourceAuthError("login expired", fix=crux.AUTH_FIX)

    inputs.register_review_source(crux.SOURCE, Old())
    assert asyncio.run(triggers.poll_inputs(0.0)) == []
    assert [h for h in inputs.health() if h["source"] == crux.SOURCE] == []


def test_a_poll_replaced_while_it_ran_still_wakes_on_what_it_found(registered, monkeypatch):
    import asyncio
    from core.bots import triggers
    monkeypatch.setattr(triggers, "_polled", {})
    monkeypatch.setattr(triggers, "_inputs_read", lambda: {inputs.CODE_REVIEW})
    monkeypatch.setattr(github.shutil, "which", lambda name: None)
    woken = []

    async def wake_input(kind):
        woken.append(kind)
    monkeypatch.setattr(triggers, "_wake_input", wake_input)

    class New:
        POLL_EVERY_S = 300

        def configured(self):
            return True

    class Old(New):
        async def poll(self):
            inputs.register_review_source(crux.SOURCE, New())     # replaced meanwhile
            return True                                         # and it found a new revision

    inputs.register_review_source(crux.SOURCE, Old())
    assert asyncio.run(triggers.poll_inputs(0.0)) == [inputs.CODE_REVIEW]
    assert woken == [inputs.CODE_REVIEW]
    assert [h for h in inputs.health() if h["source"] == crux.SOURCE] == []


def test_a_replaced_source_stops_the_server_it_was_still_starting(state, monkeypatch):
    """install() replaces the adapter while its first call is starting the MCP server
    (no client yet to close): that server is stopped once it is up, never left running."""
    import asyncio
    import threading
    from core import mcp_stdio_client
    from core.inbox.sources.common import SourceUnavailable
    started = threading.Event()
    go_on = threading.Event()
    made = []

    def factory(cls, server_id, *a, **k):
        started.set()
        go_on.wait(5)
        c = Server()
        c.closed = 0

        async def close():
            c.closed += 1
        c.close = close
        made.append(c)
        return c
    monkeypatch.setattr(mcp_stdio_client.McpStdioClient, "from_server_id", classmethod(factory))

    async def run():
        old = crux.install({"alias": ALIAS, "host": HOST}, state_dir=state)
        try:
            first = asyncio.create_task(old._get_client())
            await asyncio.to_thread(started.wait, 5)
            crux.install({"alias": "other", "host": HOST}, state_dir=state)   # set_alias meanwhile
            go_on.set()
            with pytest.raises(SourceUnavailable, match="replaced"):
                await first
            assert old._client is None
        finally:
            inputs.register_review_source(crux.SOURCE, None)
    asyncio.run(run())
    assert len(made) == 1 and made[0].closed == 1


def test_a_save_with_no_live_source_reports_no_health(client, server, state):
    """crux not registered (it failed to load at startup): the options are saved, and no
    health entry is made up for a source nobody reads."""
    inputs.register_review_source(crux.SOURCE, None)
    assert client.put(URL, json={"alias": ALIAS, "host": HOST}).status_code == 200
    assert crux.load_options(state) == {"alias": ALIAS, "host": HOST}
    assert [h for h in inputs.health() if h["source"] == crux.SOURCE] == []


def test_own_changes_is_saved_read_on_both_pages_and_listed(client, server, state):
    r = client.put(URL, json={"alias": ALIAS, "host": HOST, "own_changes": True})
    assert r.status_code == 200
    assert r.json() == {"alias": ALIAS, "host": HOST, "own_changes": True, "configured": True}
    assert crux.load_options(state) == {"alias": ALIAS, "host": HOST, "own_changes": True}
    assert [a["urls"][0].split("?")[0] for _, a in server.calls] == [
        f"https://{HOST}/reviews/to-user/{ALIAS}", f"https://{HOST}/reviews/from-user/{ALIAS}"]
    assert inputs.review_sources()[crux.SOURCE].own_changes is True
    rows = {s["source"]: s for s in client.get("/api/bots/review-sources").json()}
    assert rows["crux"]["own_changes"] is True
    # a body without it keeps the saved choice
    assert client.put(URL, json={"alias": ALIAS, "host": HOST}).json()["own_changes"] is True
    assert crux.load_options(state)["own_changes"] is True
    # turned off again: saved and taken at once
    assert client.put(URL, json={"alias": ALIAS, "host": HOST, "own_changes": False}).json()["own_changes"] is False
    assert inputs.review_sources()[crux.SOURCE].own_changes is False


def test_an_own_page_that_cannot_be_read_saves_nothing(client, server, state):
    server.own_queue = "not a queue"
    r = client.put(URL, json={"alias": ALIAS, "host": HOST, "own_changes": True})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "not_saved"
    assert crux.load_options(state) == {}
