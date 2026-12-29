"""The Canvas review routes (routers/canvas_review) and the save route's version hooks.

Methodology: the full app over FastAPI's TestClient, a tmp home holding a tmp workspace, the
session lookup patched; governed files run the real journaled edit (cdf_env).

Questions: do the shapes and status codes match the contract; are reads held to GET
/workspace/file's rule and writes to PUT /workspace/file's; is a write without a caller
refused; does the raw route send what /workspace/file/raw sends; does a session's delete
take its comments and leave the versions; does a chat picture become a file of the
workspace once, and is nothing but a picture served by its reference?
"""
from __future__ import annotations

import base64
import os
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from core import canvas_comments as cc
from core import output_versions as ov
from core import session_outputs
from core.saved_copies import sha256_file
from tests.test_cdf_v2_e2e import cdf_env  # noqa: F401


def _history(path):
    return ov.history_now(path)[0]


SID = "11111111-2222-4333-8444-00000000c0de"


@pytest.fixture
def ws(cdf_env, tmp_path, monkeypatch):  # noqa: F811
    monkeypatch.setenv("HOME", str(tmp_path))
    root = cdf_env["workspace"]
    monkeypatch.setattr("routers.workspace_api._get_workspace_path", AsyncMock(return_value=str(root)))
    monkeypatch.setattr(ov, "_CACHE", {})
    monkeypatch.setattr(ov, "_SWEPT", set())
    (root / "Out").mkdir()
    return root


@pytest.fixture
def client(ws, monkeypatch):               # after ws: its database replaces the module's
    from core import caller_identity
    from main import app
    from database import db
    monkeypatch.setattr(db.sessions, "get", AsyncMock(
        side_effect=lambda sid: {"id": sid} if sid == SID else None))
    return TestClient(app, headers={caller_identity.HEADER: caller_identity.start_person()})


def _listed(f, data, kind="content"):
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_bytes(data if isinstance(data, bytes) else data.encode())
    session_outputs.record(SID, [{"path": f.name, "absolutePath": str(f), "kind": kind}])
    ov.save_after_turn(os.path.realpath(f))
    return f


def _versions(client, f, sid=SID):
    return client.get(f"/api/canvas/session/{sid}/versions", params={"path": str(f)})


def _restore(client, vid, rev, **kw):
    return client.post(f"/api/canvas/versions/{vid}/restore", json={"expected_revision": rev}, **kw)


def _agent():
    from core import caller_identity
    return {caller_identity.HEADER: caller_identity.agent_key("sess-x")}


# ── versions ─────────────────────────────────────────────────────────────────
def test_a_workspace_outside_the_home_folder_has_its_versions_too(client, ws, tmp_path, monkeypatch):
    f = _listed(ws / "Out" / "a.md", "one\n")
    f.write_text("two\n")
    ov.save_after_turn(os.path.realpath(f))
    monkeypatch.setenv("HOME", str(tmp_path / "elsewhere"))
    listed = _versions(client, f).json()
    assert listed["restorable"] is True
    first = listed["versions"][-1]["id"]
    assert client.get(f"/api/canvas/versions/{first}/content", params={"session_id": SID}).json()["content"] == "one\n"
    assert _restore(client, first, listed["revision"]).status_code == 200 and f.read_text() == "one\n"
    # a link in the workspace is no way to what is outside it: not for an agent, and the person,
    # who may read any file here, cannot write through it
    secret = tmp_path / "secret.md"
    secret.write_text("s")
    (ws / "Out" / "link.md").symlink_to(secret)
    link = {"path": str(ws / "Out" / "link.md")}
    assert client.get("/api/workspace/file", params=link, headers=_agent()).status_code == 400
    assert client.put("/api/workspace/file", params=link, json={"content": "x"}).status_code == 400


def test_save_list_read_restore(client, ws):
    f = _listed(ws / "Out" / "a.md", "one\n")
    for text in ("two\n", "three\n"):
        r = client.put("/api/workspace/file", params={"path": "Out/a.md", "session_id": SID},
                       json={"content": text})
        assert r.status_code == 200, r.text
    got = _versions(client, f).json()["versions"]
    assert [(v["n"], v["by"], v["why"], v["current"]) for v in got] == [
        (2, "person", {"kind": "edit", "count": 2}, True), (1, "swarm", {"kind": "created"}, False)]
    assert set(got[0]) == {"id", "n", "by", "why", "at", "size", "revision", "current"}
    first = got[1]["id"]
    assert client.get(f"/api/canvas/versions/{first}/content").json() == {
        "content": "one\n", "encoding": "utf-8"}
    read = client.get("/api/workspace/file", params={"path": "Out/a.md"}).json()
    assert read["revision"] == got[0]["revision"]
    out = _restore(client, first, read["revision"])
    assert out.status_code == 200 and f.read_text() == "one\n"
    assert out.json() == {"revision": sha256_file(f), "version": _versions(client, f).json()["versions"][0]}
    assert out.json()["version"]["why"] == {"kind": "restore", "n": 1}
    f.write_text("changed on disk\n")
    assert _restore(client, first, out.json()["revision"]).status_code == 409
    assert f.read_text() == "changed on disk\n"


def test_the_list_says_what_a_restore_is_checked_against(client, ws, tmp_path):
    """The file's revision now, a version's or not, and whether it may be written at all."""
    f = _listed(ws / "Out" / "a.md", "one\n")
    got = _versions(client, f).json()
    assert got["revision"] == sha256_file(f) == got["versions"][0]["revision"] and got["restorable"] is True
    f.write_text("by another program\n")
    got = _versions(client, f).json()
    assert got["revision"] == sha256_file(f) and not any(v["current"] for v in got["versions"])
    assert _restore(client, got["versions"][0]["id"], got["revision"]).status_code == 200
    f.unlink()
    got = _versions(client, f).json()
    assert got["revision"] == "" and got["restorable"] is True      # a deleted file can be put back
    assert _restore(client, got["versions"][0]["id"], "").status_code == 200 and f.is_file()
    for other in (tmp_path / "outside.md", ws / ".context" / "SOUL.md"):
        assert _versions(client, _listed(other, "x\n")).json()["restorable"] is False
    assert _versions(client, ws / "Out" / "none.md").json() == {"versions": [], "revision": "", "restorable": False}


def test_the_list_is_read_without_a_caller_also_of_a_file_only_the_person_writes(client, ws):
    """A read carries no key unless the app adds one: it is answered, only not restorable."""
    from core import caller_identity
    f = _listed(ws / ".context" / "MEMORY.md", "one\n")
    assert _versions(client, f).json()["restorable"] is True
    for headers in ({caller_identity.HEADER: ""}, _agent()):
        got = client.get(f"/api/canvas/session/{SID}/versions", params={"path": str(f)}, headers=headers)
        assert got.status_code == 200 and got.json()["restorable"] is False and len(got.json()["versions"]) == 1


def test_a_restore_can_be_undone(client, ws):
    f = _listed(ws / "Out" / "a.md", "one\n")
    vid, rev = _then(f, "two\n")
    rev = _restore(client, vid, rev).json()["revision"]
    assert f.read_text() == "one\n"
    two = next(v for v in _versions(client, f).json()["versions"] if v["n"] == 2)
    assert _restore(client, two["id"], rev).status_code == 200 and f.read_text() == "two\n"


def test_unknown_session_version_and_ids(client, ws):
    f = _listed(ws / "Out" / "a.md", "one\n")
    assert _versions(client, f, "nope").status_code == 404
    for bad in ("a" * 32 + "-1", "..%2F..%2Fetc", "x"):
        assert client.get(f"/api/canvas/versions/{bad}/raw").status_code == 404
        assert client.get(f"/api/canvas/versions/{bad}/content").status_code == 404
        assert _restore(client, bad, "").status_code in (404, 405)


def test_raw_sends_what_the_file_route_sends(client, ws):
    for name, data in (("a.html", b"<script>1</script>"), ("a.svg", b"<svg/>"), ("a.png", b"PNG\x00")):
        f = _listed(ws / "Out" / name, data)
        vid = _versions(client, f).json()["versions"][0]["id"]
        mine = client.get(f"/api/canvas/versions/{vid}/raw")
        file = client.get("/api/workspace/file/raw", params={"path": str(f)})
        assert mine.content == data and mine.status_code == 200
        for h in ("content-type", "content-security-policy", "x-content-type-options"):
            assert mine.headers.get(h) == file.headers.get(h), (name, h)
        want = None if name == "a.png" else "sandbox allow-scripts allow-popups"
        assert mine.headers.get("content-security-policy") == want
        assert client.get(f"/api/canvas/versions/{vid}/content").status_code == (
            415 if name == "a.png" else 200)


def test_reads_follow_the_file_routes_rule(client, ws, tmp_path, monkeypatch):
    """Outside the home folder only for the session that surfaced the file."""
    f = _listed(tmp_path / "elsewhere" / "r.md", "x\n", kind="external-nodiff")
    vid = _versions(client, f).json()["versions"][0]["id"]
    assert client.get(f"/api/canvas/versions/{vid}/content").status_code == 200
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    for route in ("content", "raw"):
        url = f"/api/canvas/versions/{vid}/{route}"
        assert client.get(url).status_code == 400
        assert client.get(url, params={"session_id": "other"}).status_code == 400
        assert client.get(url, params={"session_id": SID}).status_code == 200
    assert _versions(client, f).status_code == 200
    assert _versions(client, "/etc/hostname").status_code == 400


# ── what a restore may write ─────────────────────────────────────────────────
def _then(f, text):
    """A second version, so that the first can be restored; its id and the revision now."""
    f.write_text(text)
    ov.save_after_turn(os.path.realpath(f))
    return _history(str(f))[-1]["id"], sha256_file(f)


@pytest.mark.parametrize("rel", ["../outside.md", ".context/SOUL.md", ".claude/skills/x/SKILL.md"])
def test_files_that_may_not_be_written_are_not_restored(client, ws, rel):
    f = _listed((ws / rel).resolve(), "one\n")
    vid, rev = _then(f, "two\n")
    assert _restore(client, vid, rev).status_code == 403
    if not rel.startswith(".."):              # the save route refuses the same file
        assert client.put("/api/workspace/file", params={"path": rel},
                          json={"content": "x"}).status_code == 403
    assert f.read_text() == "two\n"


def test_job_control_files_are_not_restored(client, ws, monkeypatch):
    f = _listed(ws / "Out" / "user-jobs.yaml", "one\n")
    vid, rev = _then(f, "two\n")
    monkeypatch.setattr("jobs.paths.is_protected_job_file", lambda p: str(p) == str(f))
    assert _restore(client, vid, rev).status_code == 403 and f.read_text() == "two\n"


def test_a_file_swapped_for_a_link_is_not_written_through(client, ws):
    f = _listed(ws / "Out" / "a.md", "one\n")
    vid, _rev = _then(f, "two\n")
    victim = ws / "Out" / "victim.md"
    victim.write_text("keep\n")
    f.unlink()
    f.symlink_to(victim)
    assert _restore(client, vid, sha256_file(victim)).status_code == 409
    assert victim.read_text() == "keep\n" and f.is_symlink()


def test_a_governed_file_is_restored_by_the_journaled_edit(client, ws):
    from tests.test_cdf_launch_explorer import _plans
    f = _listed(ws / "Knowledge" / "Notes" / "n.md", "# N\n\nfirst text\n")
    r = client.put("/api/workspace/file", params={"path": "Knowledge/Notes/n.md", "session_id": SID},
                   json={"content": "# N\n\nsecond text\n", "expected_revision": sha256_file(f)})
    assert r.status_code == 200, r.text
    versions = _versions(client, f).json()["versions"]
    assert [v["by"] for v in versions] == ["person", "swarm"]
    before = len(_plans())
    assert _restore(client, versions[1]["id"], "0" * 64).status_code == 409
    out = _restore(client, versions[1]["id"], r.json()["revision"])
    assert out.status_code == 200, out.text
    assert f.read_text() == "# N\n\nfirst text\n" and len(_plans()) == before + 1
    assert out.json()["revision"] == sha256_file(f)


def test_who_may_restore(client, ws):
    from core import caller_identity
    f = _listed(ws / "Out" / "a.md", "one\n")
    vid, rev = _then(f, "two\n")
    assert _restore(client, vid, rev, headers={caller_identity.HEADER: ""}).status_code == 401
    out = _restore(client, vid, rev, headers=_agent())
    assert out.status_code == 200 and out.json()["version"]["by"] == "swarm"
    g = _listed(ws / ".context" / "USER.md", "# User\n")
    vid, rev = _then(g, "# User\n\nmore\n")
    assert _restore(client, vid, rev, headers=_agent()).status_code == 403


def test_too_large_to_keep_is_not_overwritten(client, ws, monkeypatch):
    f = _listed(ws / "Out" / "a.md", "one\n")
    vid = _history(str(f))[0]["id"]
    monkeypatch.setattr(ov, "MAX_FILE_BYTES", 5)
    f.write_text("a longer text\n")
    assert _restore(client, vid, sha256_file(f)).status_code == 413
    assert f.read_text() == "a longer text\n"


def test_a_version_that_fails_does_not_fail_the_save(client, ws, monkeypatch):
    f = _listed(ws / "Out" / "a.md", "one\n")
    monkeypatch.setattr(ov, "_user_save", lambda *a: 1 / 0)
    r = client.put("/api/workspace/file", params={"path": "Out/a.md", "session_id": SID},
                   json={"content": "two\n"})
    assert r.status_code == 200 and f.read_text() == "two\n"


# ── comments ─────────────────────────────────────────────────────────────────
BASE = f"/api/canvas/session/{SID}/comments"


def _post(client, f, text="fix", anchor=None, **kw):
    return client.post(BASE, json={"comment": {"path": str(f), "text": text,
                                               "anchor": anchor or {"kind": "text", "line_start": 1}, **kw}})


def test_the_life_of_a_comment(client, ws):
    f = _listed(ws / "Out" / "a.md", "one\n")
    f.write_text("changed since the last version\n")
    r = _post(client, f, id="c1", state="changed", batch={"client_id": "x"}, settled_at="now")
    c = r.json()["comment"]
    assert set(c) == {"id", "path", "text", "state", "created_at", "anchor"}
    assert c["state"] == "pending" and c["anchor"] == {"kind": "text", "line_start": 1}
    assert _post(client, f, "other", id="c1").json()["comment"]["text"] == "other"
    assert client.get(BASE).json() == {"comments": [{**c, "text": "other"}], "root": str(ws)}
    from datetime import datetime
    assert client.post(BASE + "/sent", json={"ids": ["c1"], "client_id": "m1"}).status_code == 409   # no such message
    assert client.get(BASE).json()["comments"] == [{**c, "text": "other"}]
    _message(datetime.now(), "m1", False)
    sent = client.post(BASE + "/sent", json={"ids": ["c1"], "client_id": "m1"}).json()["comments"]
    v = _versions(client, f).json()["versions"][0]
    assert sent[0]["state"] == "sent" and v["n"] == 2 and v["current"]
    assert sent[0]["batch"]["version_id"] == v["id"] and sent[0]["batch"]["client_id"] == "m1"
    assert client.post(BASE + "/sent", json={"ids": ["c1"], "client_id": "m1"}).json()["comments"] == sent
    assert _post(client, f, "late", id="c1").status_code == 409
    assert client.post(BASE + "/clear").json()["comments"] == sent        # not settled yet
    cc.settle(SID, ["m1"], {})
    assert client.post(BASE + "/clear").json() == {"comments": []}
    cid = _post(client, f).json()["comment"]["id"]
    assert client.delete(f"{BASE}/{cid}").status_code == 200
    assert client.delete(f"{BASE}/{cid}").status_code == 404


@pytest.mark.parametrize("change", [
    {"text": ""}, {"text": "x" * 4001}, {"id": "../x"}, {"path": ""},
    {"anchor": {"kind": "nope"}}, {"anchor": {"kind": "text", "quote": "q" * 4001}},
    {"anchor": {"kind": "text", "line_start": 0}}, {"anchor": {"kind": "text", "line_start": 5, "line_end": 4}},
    {"anchor": {"kind": "text", "line_end": 4}}, {"anchor": {"kind": "region", "box": [0, 0, 1]}},
    {"anchor": {"kind": "region", "box": [0, 0, 1, 1.5]}}, {"anchor": {"kind": "cell", "column": "c" * 201}},
])
def test_a_comment_out_of_bounds_is_refused(client, ws, change):
    f = _listed(ws / "Out" / "a.md", "one\n")
    body = {"path": str(f), "text": "x", "anchor": {"kind": "file"}, **change}
    assert client.post(BASE, json={"comment": body}).status_code == 400    # the app's answer to bad input
    assert client.get(BASE).json()["comments"] == []


def test_half_a_character_is_refused_and_the_list_stays_readable(client, ws):
    """JSON can spell half an emoji; it can be neither stored nor sent."""
    _listed(ws / "Out" / "a.md", "one\n")
    body = '{"comment": {"path": "Out/a.md", "text": "%s", "anchor": {"kind": "text", "quote": "%s"}}}'
    for text, quote in (("\\ud83d", "q"), ("t", "\\ud83d")):
        r = client.post(BASE, content=body % (text, quote), headers={"content-type": "application/json"})
        assert r.status_code == 400, r.text
    assert client.get(BASE).json()["comments"] == []


def test_limits_accept_what_is_within_them(client, ws):
    f = _listed(ws / "Out" / "a.md", "one\n")
    r = _post(client, f, "x" * 4000, {"kind": "region", "quote": "q" * 4000, "box": [0, 0.5, 1, 0.25], "page": 1})
    assert r.status_code == 200
    lone = client.post(BASE, content=b'{"comment":{"path":"%s","text":"\\ud800","anchor":{"kind":"file"}}}'
                       % str(f).encode(), headers={"content-type": "application/json"})
    assert lone.status_code == 400             # half a surrogate pair cannot be stored


def test_comments_need_a_session_a_caller_and_a_readable_file(client, ws):
    from core import caller_identity
    f = _listed(ws / "Out" / "a.md", "one\n")
    other = BASE.replace(SID, "nope")
    assert client.get(other).status_code == 404
    assert client.post(other + "/clear").status_code == 404
    assert client.post(other, json={"comment": {"path": str(f), "text": "x", "anchor": {"kind": "file"}}}).status_code == 404
    assert _post(client, "/dev/null").status_code == 400
    none = {caller_identity.HEADER: ""}
    for method, url in (("post", BASE), ("post", BASE + "/sent"), ("post", BASE + "/clear"),
                        ("delete", BASE + "/c1")):
        assert getattr(client, method)(url, headers=none).status_code == 401
    assert not (session_outputs.store_dir() / "nope.comments.json").exists()


def test_only_the_person_changes_comments(client, ws):
    """They leave as the person's words: an agent, also of another chat's session, or a job
    may read them and change nothing."""
    from core import caller_identity
    f = _listed(ws / "Out" / "a.md", "one\n")
    c = _post(client, f, id="c1").json()["comment"]
    guest = {caller_identity.HEADER: caller_identity.agent_key("sess-guest", restricted=True)}
    job = {caller_identity.HEADER: caller_identity.issue_job("j1")}
    body = {"comment": {"id": "c1", "path": str(f), "text": "agent text", "anchor": {"kind": "file"}}}
    for headers in (_agent(), guest, job):
        assert client.post(BASE, json=body, headers=headers).status_code == 403
        assert client.post(BASE + "/sent", json={"ids": ["c1"], "client_id": "m"}, headers=headers).status_code == 403
        assert client.post(BASE + "/clear", headers=headers).status_code == 403
        assert client.delete(BASE + "/c1", headers=headers).status_code == 403
        assert client.get(BASE, headers=headers).json()["comments"] == [c]


def _message(at, client_id, answer="done", sent=1):
    """A message of the person's and the turn that answered it, as the database holds them."""
    import asyncio
    import uuid
    from datetime import timedelta
    from database import db

    async def put():
        await db.messages.put({"id": str(uuid.uuid4()), "session_id": SID, "role": "user", "content": "x",
                               "created_at": at.isoformat(), "metadata": {"client_id": client_id}, "sent": sent})
        await db.messages.put({"id": str(uuid.uuid4()), "session_id": SID, "role": "assistant",
                               "content": [{"type": "text", "text": answer}] if answer
                               else [{"type": "turn_outcome", "outcome": "error"}],
                               "created_at": (at + timedelta(milliseconds=5)).isoformat()})
    asyncio.run(put())


@pytest.mark.parametrize("busy,answer,want", [
    (False, "done", ("changed", True)),       # its turn is over: settled now
    (True, "done", ("sent", False)),          # a turn runs, its own or a later one: at its end
    (False, "", ("sent", False)),             # the model said nothing: not read yet
])
def test_a_batch_heard_of_after_the_agent_edited(client, ws, monkeypatch, busy, answer, want):
    """It is about what the file was when its message was read, whatever runs now."""
    import asyncio
    import time
    import uuid
    from datetime import datetime
    from types import SimpleNamespace
    from core import canvas_turn, session_registry
    monkeypatch.setattr(session_registry, "session_router", SimpleNamespace(is_busy=lambda s: busy))
    f = _listed(ws / "Out" / "a.md", "one\ntwo\n")
    _post(client, f, anchor={"kind": "text", "line_start": 2}, id="c1")
    client_id = f"late-{uuid.uuid4()}"
    _message(datetime.now(), client_id, answer)
    time.sleep(0.02)                          # past the file system's clock tick
    f.write_text("one\nTWO\n")                 # the turn's work
    ov.save_after_turn(os.path.realpath(f))
    r = client.post(BASE + "/sent", json={"ids": ["c1"], "client_id": client_id})
    c = r.json()["comments"][0]
    assert (c["state"], "settled_at" in c) == want
    assert ov.find(c["batch"]["version_id"]).entry["n"] == 1
    asyncio.run(canvas_turn._after_turn(SID, datetime.now(), True, ()))        # the end of a turn
    assert client.get(BASE).json()["comments"][0]["state"] == "changed"


def test_a_batch_whose_message_is_read_while_it_is_recorded(client, ws, monkeypatch):
    """Waiting when the request came; read, and the file edited, before its copy was made."""
    import time
    import uuid
    from datetime import datetime
    f = _listed(ws / "Out" / "a.md", "one\n")
    _post(client, f, id="c1")
    client_id, save = f"mid-{uuid.uuid4()}", ov.save_for_comments

    def late(path):
        time.sleep(0.02)
        read.append(datetime.now())
        time.sleep(0.02)
        f.write_text("by the agent\n")
        return save(path)
    read: list = []
    from core import canvas_turn
    monkeypatch.setattr(ov, "save_for_comments", late)
    monkeypatch.setattr(canvas_turn, "read_at", _later(read))
    _message(datetime.now(), client_id, False)
    got = client.post(BASE + "/sent", json={"ids": ["c1"], "client_id": client_id}).json()["comments"]
    assert ov.find(got[0]["batch"]["version_id"]).content.read_text() == "one\n"


def _later(read):
    async def read_at(_sid, _client):
        return read[-1] if read else None
    return read_at


def test_a_batch_whose_message_was_read_with_the_file_untouched(client, ws):
    """The usual order: read, then recorded, then edited. A change nobody versioned before the
    message is part of what the comments are about."""
    import time
    import uuid
    from datetime import datetime
    f = _listed(ws / "Out" / "a.md", "one\n")
    f.write_text("one, by hand\n")
    _post(client, f, id="c1")
    _post(client, _listed(ws / "Out" / "b.md", "x\n"), id="c2")
    time.sleep(0.02)                          # past the file system's clock tick
    client_id = f"usual-{uuid.uuid4()}"
    _message(datetime.now(), client_id, "")
    (ws / "Out" / "b.md").unlink()            # and one the agent removed at once
    got = client.post(BASE + "/sent", json={"ids": ["c1", "c2"], "client_id": client_id}).json()["comments"]
    assert ov.find(got[0]["batch"]["version_id"]).content.read_text() == "one, by hand\n"
    assert ov.find(got[1]["batch"]["version_id"]).content.read_text() == "x\n"


def test_deleting_the_session_takes_its_comments_and_leaves_the_versions(client, ws, monkeypatch):
    f = _listed(ws / "Out" / "a.md", "one\n")
    _post(client, f)
    from core import look_facts
    look_facts.set_meta(look_facts.session_owner(SID), request="the person's words")
    from core.session_manager import session_manager
    monkeypatch.setattr(session_manager, "delete_session", AsyncMock(return_value=True))
    monkeypatch.setattr(session_manager, "get_session", AsyncMock(return_value=None))
    assert client.delete(f"/api/chat/sessions/{SID}").status_code == 204
    assert cc.read(SID) == [] and session_outputs.read(SID)["rows"] == []
    assert look_facts.meta(look_facts.session_owner(SID)) == {}
    assert len(_history(str(f))) == 1


def test_one_failed_cleanup_of_a_deleted_session_leaves_the_others_done(client, ws, monkeypatch):
    from core import look_facts
    from core.session_manager import session_manager
    look_facts.set_meta(look_facts.session_owner(SID), request="the person's words")

    def broken(session_id):
        raise OSError("disk")
    monkeypatch.setattr(session_outputs, "forget", broken)
    monkeypatch.setattr(session_manager, "delete_session", AsyncMock(return_value=True))
    monkeypatch.setattr(session_manager, "get_session", AsyncMock(return_value=None))
    assert client.delete(f"/api/chat/sessions/{SID}").status_code == 204
    assert look_facts.meta(look_facts.session_owner(SID)) == {}


def test_where_a_message_is(client, ws):
    """What decides whether the comments a message carries were sent (the app asks after a
    queue, or after it was closed)."""
    import uuid
    from datetime import datetime
    gone, waits, left = (f"{k}-{uuid.uuid4()}" for k in ("gone", "waits", "left"))
    _message(datetime.now(), waits, sent=0)
    _message(datetime.now(), left)
    url = f"/api/canvas/session/{SID}/messages/"
    assert [client.get(url + c).json()["state"] for c in (gone, waits, left)] == ["none", "waiting", "left"]
    assert client.get(url.replace(SID, "nope") + left).status_code == 404


def test_a_comment_on_a_diff_line_keeps_its_side(client, ws):
    f = _listed(ws / "Out" / "a.md", "one\n")
    anchor = {"kind": "block", "quote": "gone", "diff": "removed", "old_line": 3, "heading": "Two"}
    assert _post(client, f, anchor=anchor).json()["comment"]["anchor"] == anchor
    assert _post(client, f, anchor={**anchor, "diff": "moved"}).status_code == 400


# ── a box, and pictures of the chat ──────────────────────────────────────────
_PNG = b"\x89PNG\r\n\x1a\n" + bytes(range(64))


def test_a_box_keeps_its_fractions_and_the_pictures_size(client, ws):
    (ws / "Out" / "a.png").write_bytes(_PNG)
    anchor = {"kind": "region", "box": [0.1, 0.2, 0.3, 0.4], "size": [1920, 1080]}
    put = lambda a: client.post(f"/api/canvas/session/{SID}/comments",
                                json={"comment": {"path": "Out/a.png", "text": "bigger", "anchor": a}})
    assert put(anchor).json()["comment"]["anchor"] == anchor
    assert put({**anchor, "size": [0, 5]}).status_code == 400
    assert put({**anchor, "box": [0.1, 0.2, 1.3, 0.4]}).status_code == 400


@pytest.fixture
def sent(tmp_path, monkeypatch):
    """Puts bytes where a sent message's attachments are kept; answers with their reference."""
    from core import message_attachments as ma
    monkeypatch.setattr("core.session_pending._db_path_override", str(tmp_path / "data" / "data.db"))
    return lambda raw: ma._write_blob(tmp_path / "data" / "attachments", raw)


def test_a_sent_picture_is_shown_and_becomes_one_file(client, ws, sent):
    sha = sent(_PNG)
    r = client.get(f"/api/canvas/pictures/{sha}")
    assert (r.status_code, r.content, r.headers["content-type"]) == (200, _PNG, "image/png")
    assert r.headers["x-content-type-options"] == "nosniff"
    keep = lambda **b: client.post("/api/canvas/pictures", json={"name": "shot.png", **b})
    path = keep(sha256=sha).json()["path"]
    assert path.startswith("Attachments/") and (ws / path).read_bytes() == _PNG
    assert keep(sha256=sha).json()["path"] == path                      # opened again
    b64 = base64.b64encode(_PNG).decode()
    assert keep(data=b64, media_type="image/png").json()["path"] == path   # still in the box
    assert client.get("/api/workspace/file/raw", params={"path": path}).content == _PNG


def test_only_a_picture_is_served_or_kept(client, ws, sent):
    doc = sent(b"%PDF-1.7 private")
    assert client.get(f"/api/canvas/pictures/{doc}").status_code == 404
    assert client.get(f"/api/canvas/pictures/{'0' * 64}").status_code == 404
    keep = lambda **b: client.post("/api/canvas/pictures", json=b)
    assert keep(sha256=doc).status_code == 404
    assert keep(data=base64.b64encode(b"#!/bin/sh").decode(), media_type="text/x-sh", name="x.sh").status_code == 415
    assert keep(data=base64.b64encode(b"anything").decode(), media_type="image/x", name="x.svg").status_code == 415
    assert keep(name="x.png").status_code == 400
    got = keep(data=base64.b64encode(_PNG).decode(), media_type="image/png", name="../run.sh").json()["path"]
    assert got.startswith("Attachments/") and got.endswith("/run.sh.png")
    assert TestClient(client.app).post("/api/canvas/pictures", json={"sha256": doc}).status_code == 401
