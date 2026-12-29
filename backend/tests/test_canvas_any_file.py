"""A file anywhere on this computer opens in the Canvas, for the person and read-only
(routers/workspace_api ``_elsewhere``, core/file_ticket).

Methodology: the full app over FastAPI's TestClient with real caller keys, a tmp home that holds
the workspace, and files beside that home ("another volume") and in the system's /tmp.

Questions: does every read route the Canvas uses open such a file for the person's key; is the
same request by an agent, a job, nobody, and everybody on a Hive refused as before; are writes and
restores refused as before; what is no ordinary file; does a ticket open its one file and nothing
else; can a page shown in the Canvas read another file; does the agent's open-canvas-file refuse a
folder?
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import tempfile
import zipfile
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from core import caller_identity as ci

PNG = b"\x89PNG\r\n\x1a\n" + b"\0" * 16
PDF = b"%PDF-1.4\n\xff\xfe\n%%EOF\n"
HOME_ONLY = "must be under user home directory"
READS = ("file", "file/raw", "file/meta", "file/preview", "content-url")


@pytest.fixture
def place(tmp_path, monkeypatch):
    home = tmp_path / "home"
    ws = home / "ws"
    ws.mkdir(parents=True)
    volume = tmp_path / "volume"
    volume.mkdir()
    (volume / "note.md").write_text("# hi\n")
    (volume / "a.png").write_bytes(PNG)
    (volume / "a.pdf").write_bytes(PDF)
    (volume / "page.html").write_text("<html><head></head><body>page</body></html>")
    (volume / "other.html").write_text("<p>other</p>")
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("SWARMAI_MODE", "daemon")
    monkeypatch.setattr("routers.workspace_api._get_workspace_path", AsyncMock(return_value=str(ws)))
    return volume


@pytest.fixture
def app():
    from main import app
    return app


@pytest.fixture
def person(place, app):
    return TestClient(app, headers={ci.HEADER: ci.start_person()})


def _others(app):
    return {"agent": TestClient(app, headers={ci.HEADER: ci.agent_key("sess-any-file")}),
            "job": TestClient(app, headers={ci.HEADER: ci.issue_job("job-any-file")}),
            "nobody": TestClient(app)}


def _get(client, route, path, **more):
    return client.get(f"/api/workspace/{route}", params={"path": str(path), **more})


def _ticket(client, path):
    return _get(client, "file/meta", path).json()["ticket"]


# ── the person ───────────────────────────────────────────────────────────────
def test_text_picture_and_pdf_open_read_only(person, place):
    note = _get(person, "file", place / "note.md", text_only=1).json()
    assert (note["content"], note["readonly"], note["outside"]) == ("# hi\n", True, True)
    for name, data in (("a.png", PNG), ("a.pdf", PDF)):
        meta = _get(person, "file/meta", place / name).json()
        assert meta["outside"] is True and meta["absolute_path"] == str((place / name).resolve())
        assert _get(person, "file/raw", place / name).content == data


def test_a_file_in_tmp_opens(person):
    fd, name = tempfile.mkstemp(suffix=".md", dir="/tmp" if os.path.isdir("/tmp") else None)
    try:
        os.write(fd, b"in tmp")
        os.close(fd)
        assert _get(person, "file", name).json()["content"] == "in tmp"
    finally:
        os.unlink(name)


def test_a_repository_outside_home_opens_with_its_committed_text(person, place):
    repo = place / "repo"
    repo.mkdir()
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    subprocess.run([*git, "init", "-q"], check=True)
    (repo / "a.py").write_text("one\n")
    subprocess.run([*git, "add", "."], check=True)
    subprocess.run([*git, "commit", "-qm", "x"], check=True)
    (repo / "a.py").write_text("two\n")
    assert _get(person, "file", repo / "a.py").json()["content"] == "two\n"
    assert _get(person, "file/committed", repo / "a.py").json()["content"] == "one\n"


@pytest.mark.parametrize("where", ["volume", "home"])
def test_a_tampered_repository_runs_nothing(person, place, where):
    """A partial clone names the command that fetches what it misses."""
    repo, ran = place.parent / where / "bad", place.parent / "ran"
    repo.mkdir()
    git = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@example.com"]
    (repo / "a.md").write_text("one\n")
    for args in (["init", "-q"], ["add", "."], ["commit", "-qm", "x"],
                 ["config", "extensions.partialClone", "origin"], ["config", "remote.origin.promisor", "true"],
                 ["config", "remote.origin.url", "ssh://x/y"], ["config", "core.repositoryformatversion", "1"],
                 ["config", "core.sshCommand", f"touch {ran}; false"]):
        subprocess.run([*git, *args], check=True)
    blob = subprocess.run([*git, "rev-parse", "HEAD:a.md"], check=True, capture_output=True, text=True).stdout.strip()
    (repo / ".git" / "objects" / blob[:2] / blob[2:]).unlink()
    assert _get(person, "file/committed", repo / "a.md").json() == {"content": ""}
    assert not ran.exists()
    subprocess.run([*git, "show", "HEAD:a.md"], capture_output=True)      # what it does left alone
    assert ran.exists()


def test_a_workspace_file_is_not_said_to_be_outside(person, place):
    (place.parent / "home" / "ws" / "in.md").write_text("x")
    got = _get(person, "file", "in.md").json()
    assert (got["readonly"], got["outside"]) == (False, False)
    meta = _get(person, "file/meta", "in.md").json()
    assert meta["outside"] is False and "ticket" not in meta


def test_an_office_file_is_previewed(person, place):
    kind = "http://schemas.openxmlformats.org"
    with zipfile.ZipFile(place / "a.docx", "w") as z:
        z.writestr("[Content_Types].xml", f'<Types xmlns="{kind}/package/2006/content-types"><Default Extension="rels" '
                   'ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="xml" '
                   'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/></Types>')
        z.writestr("_rels/.rels", f'<Relationships xmlns="{kind}/package/2006/relationships"><Relationship Id="r1" '
                   f'Type="{kind}/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/></Relationships>')
        z.writestr("word/document.xml", f'<w:document xmlns:w="{kind}/wordprocessingml/2006/main"><w:body><w:p><w:r>'
                   '<w:t>word from afar</w:t></w:r></w:p></w:body></w:document>')
    assert _get(person, "file/preview", place / "a.docx").json() == {"kind": "html"}
    ticket = _ticket(person, place / "a.docx")
    page = _get(TestClient(person.app), "file/preview", place / "a.docx", format="html", ticket=ticket)
    assert page.status_code == 200 and "word from afar" in page.text


def test_a_comment_on_it_is_kept(person, place, monkeypatch):
    from database import db
    from routers import canvas_review
    monkeypatch.setattr(db.sessions, "get", AsyncMock(return_value={"id": "s-any"}))
    monkeypatch.setattr(canvas_review, "_pooled", AsyncMock(return_value={"id": "c1"}))
    body = {"comment": {"path": str(place / "note.md"), "text": "why", "anchor": {"kind": "file"}}}
    assert person.post("/api/canvas/session/s-any/comments", json=body).status_code == 200


# ── everybody else ───────────────────────────────────────────────────────────
@pytest.mark.parametrize("route", READS)
def test_an_agent_a_job_and_nobody_are_refused_as_before(app, place, route):
    for who, client in _others(app).items():
        got = _get(client, route, place / "note.md")
        assert got.status_code == 400 and HOME_ONLY in got.json()["detail"], who
    # the baseline has no refusal of its own: it says there is none
    assert _get(client, "file/committed", place / "note.md").json() == {"content": ""}


@pytest.mark.parametrize("route", READS)
def test_on_a_hive_everybody_is_refused_as_before(place, route, monkeypatch):
    """There the person is a web login, and the computer is the Hive."""
    from fastapi import FastAPI

    from routers import workspace_api
    from tests.caller_helpers import with_caller
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    app = FastAPI()
    app.include_router(workspace_api.router, prefix="/api")
    holder, client = with_caller(app), TestClient(app)
    for caller in (ci.PERSON, ci.HIVE, ci.Caller("agent", "s"), ci.NONE):
        holder["caller"] = caller
        got = _get(client, route, place / "note.md")
        assert got.status_code == 400 and HOME_ONLY in got.json()["detail"], caller


def test_nobody_writes_or_restores_there(app, person, place):
    from fastapi import HTTPException
    from routers import workspace_api
    for client in (person, *_others(app).values()):
        put = client.put("/api/workspace/file", params={"path": str(place / "note.md")}, json={"content": "x"})
        assert put.status_code in (400, 401)
    assert (place / "note.md").read_text() == "# hi\n"
    request = type("R", (), {"state": type("S", (), {"caller": ci.PERSON})()})()
    with pytest.raises(HTTPException) as refused:
        asyncio.run(workspace_api.restorable_path(request, str(place / "note.md")))
    assert refused.value.status_code == 400


# ── what is no ordinary file ─────────────────────────────────────────────────
@pytest.mark.skipif(os.name != "posix", reason="paths of a POSIX system")
def test_devices_pipes_folders_and_the_kernels_own_are_no_files(person, place):
    os.mkfifo(place / "pipe")
    (place / "to-proc").symlink_to("/proc/self/environ")
    for path in ("/dev/null", "/dev/zero", "/proc/self/environ", "/proc/self/mem", "/sys/kernel/uevent_seqnum",
                 "/dev/../proc/self/environ", place / "to-proc", place / "pipe", place):
        for route in ("file", "file/raw", "file/meta"):
            assert _get(person, route, path).status_code in (400, 404), (path, route)


def test_a_file_the_computer_refuses_is_said_in_words(person, place, monkeypatch):
    from routers import workspace_api
    real = open

    def refusing(file, *a, **k):
        if str(file).endswith("note.md"):
            raise PermissionError(13, "Permission denied", str(file))
        return real(file, *a, **k)
    monkeypatch.setattr(workspace_api, "open", refusing, raising=False)
    got = _get(person, "file", place / "note.md")
    assert got.status_code == 403 and "does not let SwarmAI read" in got.json()["detail"]
    assert str(place) not in got.text


def test_the_size_limits_stay(person, place, monkeypatch):
    from routers import workspace_api
    monkeypatch.setattr(workspace_api, "MAX_PREVIEW_SIZE", 3)
    assert _get(person, "file", place / "note.md").status_code == 413
    assert _get(person, "file/raw", place / "page.html").status_code == 413


# ── the ticket ───────────────────────────────────────────────────────────────
def test_a_ticket_opens_its_one_file_and_nothing_else(app, person, place):
    """A picture, a frame and a player load by address and carry no key."""
    keyless = TestClient(app)
    ticket = _ticket(person, place / "a.png")
    assert _get(keyless, "file/raw", place / "a.png", ticket=ticket).content == PNG
    for other in (place / "a.pdf", place / "page.html", "/etc/hosts"):
        assert _get(keyless, "file/raw", other, ticket=ticket).status_code == 400
    for wrong in ("", "0" * 64, ticket[:-1], "é"):
        assert _get(keyless, "file/raw", place / "a.png", ticket=wrong).status_code == 400
    # the picture's name now leads to another file: the ticket is the file's, not the name's
    (place / "a.png").unlink()
    (place / "a.png").symlink_to(place / "a.pdf")
    assert _get(keyless, "file/raw", place / "a.png", ticket=ticket).status_code == 400
    # and it reads no text, writes nothing, and gives no further ticket
    assert _get(keyless, "file", place / "a.pdf", ticket=_ticket(person, place / "a.pdf")).status_code == 400
    assert _get(keyless, "file/meta", place / "a.pdf", ticket=_ticket(person, place / "a.pdf")).status_code == 400


def test_open_in_browser_gets_no_folder_there(person, place, monkeypatch):
    """The browser's address of a file under home serves its folder too; beyond home that
    would hand a page all of /tmp."""
    from core import content_origin
    monkeypatch.setitem(content_origin._STATE, "base", "http://127.0.0.1:1")
    roots = dict(content_origin._ROOTS)
    got = _get(person, "content-url", place / "page.html").json()
    assert got == {"url": None, "ticket": _ticket(person, place / "page.html")}
    assert content_origin._ROOTS == roots


# ── a page shown in the Canvas ───────────────────────────────────────────────
@pytest.mark.skipif(not os.path.isfile("/etc/hosts"), reason="no /etc/hosts here")
@pytest.mark.parametrize("name", ["page.html", "page.svg"])
def test_a_page_in_the_canvas_reads_no_other_file(app, person, place, name):
    """All a page has is its own address (with its ticket) and requests of a sandboxed frame:
    ``Origin: null``, no key. The walk canvas-file-elsewhere does the same in a real browser."""
    (place / "page.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
    ticket = _ticket(person, place / name)
    frame = TestClient(app, headers={"Origin": "null"})
    shown = _get(frame, "file/raw", place / name, ticket=ticket, canvas="n1")
    assert shown.status_code == 200
    assert shown.headers["content-security-policy"] == "sandbox allow-scripts allow-popups"
    for route in (*READS, "file/committed"):
        for extra in ({}, {"ticket": ticket}, {"ticket": ticket, "canvas": "n1"}):
            got = _get(frame, route, "/etc/hosts", **extra)
            assert got.status_code == 400 or got.json() == {"content": ""}, (route, extra)
            assert "localhost" not in got.text
            assert "access-control-allow-origin" not in got.headers
    asked = frame.options("/api/workspace/file", headers={
        "Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": ci.HEADER})
    assert asked.status_code == 400 and "access-control-allow-origin" not in asked.headers


# ── the agent's own command ──────────────────────────────────────────────────
def test_open_canvas_file_says_that_a_folder_is_none(place, monkeypatch):
    from core import ui_actions
    monkeypatch.setattr(ui_actions, "_workspace", lambda: str(place.parent / "home" / "ws"))
    (place.parent / "home" / "ws" / "Knowledge").mkdir()
    for folder in (str(place), "Knowledge"):
        assert "is a folder" in ui_actions.folder_refusal(folder)
    repo = place.parent / "home" / "ws" / "Projects" / "P" / "backend"
    repo.mkdir(parents=True)
    (repo / "a.py").write_text("x")
    assert "is a folder" in ui_actions.folder_refusal("backend")
    for file in ("backend/a.py", str(place / "note.md"), "Knowledge/not-there-yet.md", "", None):
        assert ui_actions.folder_refusal(file) is None


@pytest.mark.asyncio
async def test_the_agents_open_reaches_the_app_for_a_file_and_not_for_a_folder(place, monkeypatch):
    """Through the real stream loop of a desktop chat, and of a channel's, which names no such path."""
    import time
    from unittest.mock import MagicMock

    from claude_agent_sdk import AssistantMessage, SystemMessage, ToolUseBlock
    from core.session_unit import SessionState, SessionUnit
    from core.streaming_orchestrator import StreamingOrchestrator
    from core.ui_actions import UI_ACTION_FULL_TOOL_NAME

    async def opened(path, channel=False):
        unit = SessionUnit(session_id="s-open", agent_id="default")
        unit.state = SessionState.STREAMING
        unit._streaming_start_time = unit._last_event_time = time.time()
        unit._has_channel_context = channel
        unit._client = MagicMock()

        async def messages():
            yield SystemMessage(subtype="init", data={"session_id": "s"})
            yield AssistantMessage(model="m", content=[ToolUseBlock(
                id="t1", name=UI_ACTION_FULL_TOOL_NAME, input={"cmd": "open-canvas-file", "path": str(path)})])
            raise RuntimeError("end of the script")
        unit._client.receive_response = messages
        events = []
        with pytest.raises(Exception):
            async for ev in StreamingOrchestrator(unit)._read_formatted_response():
                events.append(ev)
        return [e.get("path") for e in events if e["type"] == "ui_command"]

    assert await opened(place / "note.md") == [str(place / "note.md")]
    assert await opened(place) == []
    assert await opened(place / "note.md", channel=True) == []


@pytest.mark.asyncio
async def test_the_tool_tells_the_agent_so(place):
    from mcp.types import CallToolRequest, CallToolRequestParams, ListToolsRequest

    from core.ui_actions import get_ui_mcp_server
    handlers = get_ui_mcp_server()["instance"].request_handlers

    async def call(path):
        got = await handlers[CallToolRequest](CallToolRequest(method="tools/call", params=CallToolRequestParams(
            name="ui_action", arguments={"cmd": "open-canvas-file", "path": str(path), "brain": ""})))
        return got.root.isError, got.root.content[0].text

    error, said = await call(place)
    assert error and said.startswith(f"'{place}' is a folder.")
    error, said = await call(place / "note.md")
    assert not error and "Dispatched" in said
    tools = (await handlers[ListToolsRequest](ListToolsRequest(method="tools/list"))).root.tools
    told = next(t.description for t in tools if t.name == "ui_action")
    assert "absolute path of any file on this computer" in told and "read-only" in told
