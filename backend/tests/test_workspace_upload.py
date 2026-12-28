"""Putting a file from the person's computer into a folder of the workspace
(``POST /api/workspace/upload``), over HTTP against a tmp workspace.

- the bytes arrive as they were sent, in the folder that was named, and the tree shows it;
- a taken name gets a number and what was there keeps its bytes;
- a name never decides where the file goes, and is one a file can have on every system;
- no folder that steers the app or is run by it, by whatever spelling, none outside the workspace;
- only the person, never an agent or a job;
- a knowledge document goes through the governed edit, whatever is taken there too;
- a copy that fails half way leaves nothing behind.
"""
import shutil

import pytest
from fastapi.testclient import TestClient

URL = "/api/workspace/upload"
PDF = b"%PDF-1.7\r\n\x00\xff\r\nend"


@pytest.fixture
def client():
    from core import caller_identity
    from main import app
    with TestClient(app, headers={caller_identity.HEADER: caller_identity.start_person()}) as c:
        yield c


@pytest.fixture
def ws(tmp_path, monkeypatch):
    workspace = tmp_path / "SwarmWS"
    for d in ("Knowledge/Designs", "Knowledge/Library", "Attachments", ".context", ".claude/skills", "Projects/X/.git/hooks"):
        (workspace / d).mkdir(parents=True)
    monkeypatch.setenv("SWARM_WORKSPACE", str(workspace))

    async def _fake():
        return str(workspace)
    monkeypatch.setattr("routers.workspace_api._get_workspace_path", _fake)
    return workspace


def _send(client, folder, name="a.pdf", data=PDF, **kw):
    return client.post(URL, params={"folder": folder, "name": name}, files={"file": ("sent", data)}, **kw)


def _all(ws):
    return sorted(p.relative_to(ws).as_posix() for p in ws.rglob("*") if p.is_file())


def test_the_file_arrives_whole_and_a_taken_name_gets_a_number(client, ws):
    first = _send(client, "Knowledge/Designs")
    assert (first.status_code, first.json()) == (201, {"path": "Knowledge/Designs/a.pdf", "renamed": None, "cleaned": False})
    second = _send(client, "Knowledge/Designs", data=b"other")
    assert second.json() == {"path": "Knowledge/Designs/a-1.pdf", "renamed": "taken", "cleaned": False}
    assert _send(client, "Knowledge/Designs", data=b"").json()["path"] == "Knowledge/Designs/a-2.pdf"
    d = ws / "Knowledge/Designs"
    assert [(d / n).read_bytes() for n in ("a.pdf", "a-1.pdf", "a-2.pdf")] == [PDF, b"other", b""]


@pytest.mark.parametrize("sent, kept, renamed", [
    ("C:\\Users\\me.docx", "C__Users_me.docx", "unfit"), ('a "b"?.txt', "a _b__.txt", "unfit"),
    ("a.txt:evil", "a.txt_evil", "unfit"), ("user.yaml. ", "user.yaml", "unfit"), ("NUL.txt", "_NUL.txt", "unfit"),
    ("x/../../evil.txt", "x_.._.._evil.txt", "unfit"), ("nulls.txt", "nulls.txt", None),
    ("re\u0301sume\u0301 100%22.docx", "r\u00e9sum\u00e9 100%22.docx", None), ("\u5468\u62a5 v2.md", "\u5468\u62a5 v2.md", None)])
def test_a_name_is_one_a_file_can_have_everywhere(client, ws, sent, kept, renamed):
    r = _send(client, "Attachments", sent)
    assert (r.json()["path"], r.json()["renamed"]) == (f"Attachments/{kept}", renamed)
    assert _all(ws) == [f"Attachments/{kept}"]


@pytest.mark.parametrize("name", ["", "..", "../../evil.txt", ".gitignore", " .mcp.json", "..."])
def test_a_hidden_or_empty_name_is_refused(client, ws, name):
    assert _send(client, "Attachments", name).status_code == 400
    assert _all(ws) == []


@pytest.mark.parametrize("folder, status", [
    (".context", 403), (".claude/skills", 403), ("Projects/X/.git/hooks", 403), ("Knowledge/../.context", 403),
    ("Services/swarm-jobs", 403), ("../outside", 400), ("", 400), (".", 400), ("Knowledge/..", 400), ("Knowledge/Nowhere", 404)])
def test_where_no_file_can_be_added(client, ws, folder, status):
    (ws.parent / "outside").mkdir()
    (ws / "Services/swarm-jobs").mkdir(parents=True)
    assert _send(client, folder, "service.json").status_code == status
    assert _all(ws) == [] and not list((ws.parent / "outside").iterdir())


def test_a_folder_by_another_spelling_is_the_same_folder(client, ws):
    """Where the disk takes ``services`` for ``Services`` (macOS, Windows)."""
    (ws / "Services/swarm-jobs").mkdir(parents=True)
    if not (ws / "services").exists():
        pytest.skip("this disk tells the letters apart: another spelling is another folder")
    assert _send(client, "services/Swarm-Jobs", "user-jobs.yaml").status_code == 403
    assert _send(client, "knowledge/library", "n.md", b"# A\n").json()["path"] == "Knowledge/Library/n.md"
    assert [p for p in _all(ws) if not p.endswith(".lock")] == ["Knowledge/Library/n.md"]


def test_only_the_person_adds_files(client, ws):
    from core import caller_identity
    for key in (caller_identity.agent_key("s1"), caller_identity.agent_key("s2", restricted=True), caller_identity.issue_job("j"), "unknown"):
        assert _send(client, "Attachments", headers={caller_identity.HEADER: key}).status_code in (401, 403)
    assert _all(ws) == []


def test_a_link_out_of_the_workspace_is_not_followed(client, ws):
    out = ws.parent / "outside"
    out.mkdir()
    (ws / "Projects/L").symlink_to(out)
    assert _send(client, "Projects/L").status_code == 400
    assert not list(out.iterdir())


def test_a_link_with_the_name_is_not_written_through(client, ws):
    victim = ws.parent / "victim.txt"
    (ws / "Attachments/a.pdf").symlink_to(victim)          # it points at nothing yet
    assert _send(client, "Attachments").json()["path"] == "Attachments/a-1.pdf"
    assert not victim.exists()


def test_no_file_is_said_so(client, ws):
    assert client.post(URL, params={"folder": "Attachments", "name": "a"}, data={"file": "text"}).status_code in (400, 422)
    assert client.post(URL, params={"folder": "Attachments", "name": "a"}).status_code == 400


def test_a_knowledge_document_is_a_governed_edit(client, ws, monkeypatch):
    seen = []

    def apply(target, data, *, expected_revision, actor):
        seen.append((target.name, data, expected_revision, actor))
        target.write_bytes(data)
    monkeypatch.setattr("routers.workspace_api._cdf_is_governed", lambda p: p.suffix == ".md")
    monkeypatch.setattr("core.ingestion.api.apply_user_edit", apply)
    (ws / "Knowledge/Library/x.md").write_text("mine")
    assert _send(client, "Knowledge/Library", "x.md", b"# New\n").json()["renamed"] == "taken"
    assert seen == [("x-1.md", b"# New\n", "", "user")]
    assert (ws / "Knowledge/Library/x.md").read_text() == "mine"


def test_a_real_library_document_lands_and_what_is_no_text_is_refused(client, ws):
    ok = _send(client, "Knowledge/Library", "note.md", "# \u7b14\u8bb0\n\nA line.\n".encode())
    assert ok.status_code == 201, ok.text
    assert ok.json()["cleaned"] is False
    looks_real = "AKIA" + "Z7Q2" * 4
    told = _send(client, "Knowledge/Library", "keys.md", f"# K\n\naws_access_key_id = {looks_real}\n".encode())
    assert told.json()["cleaned"] is (looks_real not in (ws / "Knowledge/Library/keys.md").read_text(encoding="utf-8"))
    assert (ws / "Knowledge/Library/note.md").read_text(encoding="utf-8").startswith("# \u7b14\u8bb0")
    bad = _send(client, "Knowledge/Library", "bin.md", b"\xff\xfe\x00bad")
    assert (bad.status_code, bad.json()["detail"]) == (422, "A knowledge document must be UTF-8 text")
    assert not (ws / "Knowledge/Library/bin.md").exists()


def test_a_copy_that_fails_leaves_nothing(client, ws, monkeypatch):
    def full(src, dst, length=0):
        dst.write(b"half")
        raise OSError(28, "No space left on device")
    monkeypatch.setattr(shutil, "copyfileobj", full)
    r = _send(client, "Attachments")
    assert r.status_code == 500 and "No space left" in r.json()["detail"]
    assert str(ws) not in r.text
    assert _all(ws) == []
