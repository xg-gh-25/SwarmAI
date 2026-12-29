"""A save never overwrites a file that changed on disk, and keeps its line ends
(docs/design/2026-12-27-canvas-review-in-place.md §6 "Every save checks its revision").

What is tested, over HTTP against a tmp workspace:
- GET's ``revision`` is of the very text it served.
- PUT with that revision writes and returns the next one, which the next save can use;
  PUT with a stale one (the agent wrote the file meanwhile, or deleted it) answers 409
  and the file keeps the other writer's bytes. The file is one of the kinds that were
  never checked before (HTML, a design document).
- A caller that sends no revision is served as before.
- CRLF and mixed line ends survive an edit byte for byte outside the edited line;
  ``keep_newlines`` alone on the same cases.
"""
import hashlib
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from utils.newlines import keep_newlines

URL = "/api/workspace/file"


@pytest.fixture
def client():
    from core import caller_identity
    from main import app
    with TestClient(app, headers={caller_identity.HEADER: caller_identity.start_person()}) as c:
        yield c


@pytest.fixture
def ws(tmp_path, monkeypatch):
    workspace = tmp_path / "SwarmWS"
    (workspace / "Knowledge/Mockups").mkdir(parents=True)
    monkeypatch.setenv("SWARM_WORKSPACE", str(workspace))

    async def _fake():
        return str(workspace)
    monkeypatch.setattr("routers.workspace_api._get_workspace_path", _fake)
    return workspace


PAGE = "Knowledge/Mockups/a.html"


def _get(client, path=PAGE):
    return client.get(URL, params={"path": path}).json()


def _put(client, content, rev=None, path=PAGE):
    body = {"content": content} | ({} if rev is None else {"expected_revision": rev})
    return client.put(URL, params={"path": path}, json=body)


def test_revision_is_of_the_served_text_and_chains(client: TestClient, ws: Path):
    f = ws / PAGE
    f.write_bytes(b"<p>one</p>\r\n")
    got = _get(client)
    assert got["content"] == "<p>one</p>\n"
    assert got["revision"] == hashlib.sha256(b"<p>one</p>\r\n").hexdigest()
    r1 = _put(client, "<p>two</p>\n", got["revision"])
    assert r1.status_code == 200
    assert r1.json()["revision"] == _get(client)["revision"]
    assert _put(client, "<p>three</p>\n", r1.json()["revision"]).status_code == 200
    assert f.read_bytes() == b"<p>three</p>\r\n"


def test_a_stale_save_writes_nothing(client: TestClient, ws: Path):
    f = ws / PAGE
    f.write_text("mine was read from this")
    rev = _get(client)["revision"]
    f.write_text("the agent wrote this meanwhile")
    r = _put(client, "my edit", rev)
    assert r.status_code == 409
    assert r.json()["detail"] == "changed_on_disk"
    assert f.read_text() == "the agent wrote this meanwhile"
    f.unlink()
    assert _put(client, "my edit", rev).status_code == 409
    assert not f.exists()


def test_a_caller_without_a_revision_is_served_as_before(client: TestClient, ws: Path):
    (ws / PAGE).write_text("old")
    assert _put(client, "new").status_code == 200
    assert (ws / PAGE).read_text() == "new"
    assert _put(client, "fresh", "", "Knowledge/Mockups/new.html").status_code == 200


def test_mixed_line_ends_survive_outside_the_edit(client: TestClient, ws: Path):
    f = ws / PAGE
    f.write_bytes(b"a\r\nb\nc\r\nd")
    got = _get(client)
    assert _put(client, got["content"].replace("b", "B"), got["revision"]).status_code == 200
    assert f.read_bytes() == b"a\r\nB\r\nc\r\nd" or f.read_bytes() == b"a\r\nB\nc\r\nd"
    assert f.read_bytes().startswith(b"a\r\n") and f.read_bytes().endswith(b"c\r\nd")


@pytest.mark.parametrize("old,new,want", [
    ("a\nb\n", "a\nc\n", "a\nc\n"),
    ("a\r\nb\r\n", "a\nx\nb\n", "a\r\nx\r\nb\r\n"),
    ("a\r\nb\nc", "a\nb\nc", "a\r\nb\nc"),
    ("no end", "one\ntwo", "one\ntwo"),
    ("a\rb", "a\nb\nc", "a\rb\rc"),
])
def test_keep_newlines(old, new, want):
    assert keep_newlines(old, new) == want


def test_keep_newlines_matches_only_what_changed(monkeypatch):
    """One line inserted into a long mixed file: matching the whole of it is quadratic on
    repeated lines (4,000 lines took 1.7 s, inside the save lock)."""
    import utils.newlines as m
    seen = []
    real = m.SequenceMatcher
    monkeypatch.setattr(m, "SequenceMatcher", lambda j, a, b, **k: seen.append((len(a), len(b))) or real(j, a, b, **k))
    body = ["}\r\n", "\n"] * 3000
    old = "".join(body)
    new = "".join(x.replace("\r\n", "\n") for x in body[:3000]) + "added\n" + "".join(
        x.replace("\r\n", "\n") for x in body[3000:])
    assert keep_newlines(old, new) == "".join(body[:3000]) + "added\n" + "".join(body[3000:])
    assert max(a * b for a, b in seen) <= 1


def test_keep_newlines_past_the_limit_takes_the_end_before(monkeypatch):
    import utils.newlines as m
    monkeypatch.setattr(m, "_MATCH_CELLS", 1)
    assert keep_newlines("a\r\nb\nc\r\nd\n", "a\nX\nc\nY\nd\n") == "a\r\nX\r\nc\r\nY\r\nd\n"


@pytest.mark.parametrize("page", [
    b"<p>one\n two\n three</p>\r\n<p>x</p>\n", b"\xef\xbb\xbf<p>caf\xc3\xa9 &mdash; one\r\n two</p>\r\n", b"<p>one\r two</p>\n",
])
def test_exact_text_is_written_byte_for_byte_and_back(client: TestClient, ws: Path, page: bytes):
    """Words changed in a page (desktop file-viewer/pageEdit): lines may go with them, and an
    undo has to give back the very bytes, so no line end is worked out on the way."""
    f = ws / PAGE
    f.write_bytes(page)
    got = client.get(URL, params={"path": PAGE, "exact": 1}).json()
    assert got["content"].encode() == page

    def save(content, rev):
        return client.put(URL, params={"path": PAGE}, json={"content": content, "expected_revision": rev, "exact": True})
    first = save(re.sub("one.*?two", "1", got["content"], flags=re.S), got["revision"])
    assert first.status_code == 200
    assert f.read_bytes() == re.sub(b"one.*?two", b"1", page, flags=re.S)
    assert save(got["content"], got["revision"]).status_code == 409
    assert save(got["content"], first.json()["revision"]).status_code == 200
    assert f.read_bytes() == page


# ── rename: the file moves as it is on disk now ──────────────────────────────

def _rename(client, old, new):
    return client.put("/api/workspace/rename", json={"old_path": old, "new_path": new})


def test_a_rename_takes_what_another_writer_put_there_meanwhile(client: TestClient, ws: Path):
    """Why a rename compares no revision: it writes no content of its own, so there is nothing
    of the other writer it could overwrite."""
    (ws / PAGE).write_text("the person saw this")
    _get(client)
    (ws / PAGE).write_text("the agent wrote this meanwhile")
    assert _rename(client, PAGE, "Knowledge/Mockups/b.html").status_code == 200
    assert (ws / "Knowledge/Mockups/b.html").read_text() == "the agent wrote this meanwhile"
    assert not (ws / PAGE).exists()


def test_a_rename_never_replaces_a_file_that_appears_under_the_new_name(client: TestClient, ws: Path, monkeypatch):
    """The name was free when asked, and another writer takes it before the move."""
    import routers.workspace_api as wapi
    new = ws / "Knowledge/Mockups/b.html"
    (ws / PAGE).write_text("mine")
    real = wapi._cdf_is_governed

    def _taken_meanwhile(path):
        new.write_text("another writer's")
        return real(path)
    monkeypatch.setattr(wapi, "_cdf_is_governed", _taken_meanwhile)
    assert _rename(client, PAGE, "Knowledge/Mockups/b.html").status_code == 409
    assert new.read_text() == "another writer's"
    assert (ws / PAGE).read_text() == "mine"
