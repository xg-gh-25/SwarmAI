"""core/task_files: what a task names of the person's workspace goes to the Hive with it.

Questions: is a path found as people write it (in a Chinese sentence, between quotes with
spaces, from the workspace, the Brain or in full), and is what the Brain already brings, or what
is no path here, left alone? Is what cannot go said with its reason? Does the Hive keep the files
in the task's own directory only, and refuse a package that is not plain files?
"""
from __future__ import annotations

import pytest

from core import brain_sync, task_files as tf
from core import hive_workspace as hw

W1 = "so_0123456789ab"


@pytest.fixture
def ws(tmp_path):
    b = tmp_path / "ws" / "Projects" / "Lib"
    for rel in ("deliverables/mock/index.html", "deliverables/mock/a b.html", "2-understanding/TECH.md",
                "deliverables/mock/.env", "deliverables/keep/x.html"):
        (b / rel).parent.mkdir(parents=True, exist_ok=True)
        (b / rel).write_text(rel)
    (b / ".hive-ignore").write_text("deliverables/keep/*\n")
    (tmp_path / "ws" / "Knowledge" / "Reports").mkdir(parents=True)
    (tmp_path / "ws" / "Knowledge" / "Reports" / "r.md").write_text("r")
    (tmp_path / "ws" / "Knowledge" / "README.md").write_text("k")
    return tmp_path / "ws"


URL_WITH_PASSWORD = b"db: postgres://app:" + b"hunter2secret" + b"@10.0.0.1/x"      # joined here: scanners read this file
MOCK = "Projects/Lib/deliverables/mock"


@pytest.mark.parametrize("text,files", [
    (f"The mockup is `{MOCK}/index.html`.", [f"{MOCK}/index.html"]),
    ("照着deliverables/mock/index.html的样子做（已确认）", [f"{MOCK}/index.html"]),
    ('see "deliverables/mock/a b.html"', [f"{MOCK}/a b.html"]),
    ("see deliverables/mock and its index deliverables/mock/index.html", [f"{MOCK}/a b.html", f"{MOCK}/index.html"]),
    ("read {ws}/Knowledge/Reports/r.md first", ["Knowledge/Reports/r.md"]),
    ("see ./deliverables/mock/index.html", [f"{MOCK}/index.html"]),
    # the Brain brings it; the whole Brain; a repository's (another case, hidden, absent); a URL; out of it
    ("2-understanding/TECH.md of Projects/Lib, knowledge/README.md, .git/config, src/a.py, "
     "https://x.example/deliverables/mock, Projects/../../outside", []),
])
def test_what_a_text_names(ws, text, files):
    got, left = tf.select(text.replace("{ws}", str(ws)), ws, ws / "Projects" / "Lib")
    assert (sorted(got), left) == (files, [])


def test_what_cannot_go_is_said_with_its_reason(ws, monkeypatch):
    root = ws / "Projects" / "Lib"
    (ws / "outside").symlink_to(ws.parent)
    assert tf.select("deliverables/keep/x.html", ws, root) == ([], [
        ("deliverables/keep/x.html", "the .hive-ignore of its Brain keeps it here")])
    assert tf.select("deliverables/mock/.env", ws, root)[1][0][0] == "deliverables/mock/.env"
    monkeypatch.setattr(tf, "MAX_BYTES", 40)
    files, left = tf.select("deliverables/mock/index.html and Knowledge/Reports, then deliverables/mock", ws, root)
    assert files == [f"{MOCK}/index.html", "Knowledge/Reports/r.md"] and left[0][0] == "deliverables/mock"


def test_each_brains_own_rules_hold_for_its_files(ws, monkeypatch):
    from core import internal_toolkit
    monkeypatch.setattr(internal_toolkit, "is_internal_skill", lambda name: name.startswith("s_internal"))
    other = ws / "Projects" / "Other"
    for rel in ("3-gates/private/s.md", "4-capabilities/s_internal-x/SKILL.md", "2-understanding/TECH.md"):
        (other / rel).parent.mkdir(parents=True)
        (other / rel).write_text(rel)
    (other / ".hive-ignore").write_text("3-gates/private/*\n")
    root = ws / "Projects" / "Lib"
    assert tf.select("like Projects/Other does", ws, root)[0] == ["Projects/Other/2-understanding/TECH.md"]
    for named in ("Projects/Other/3-gates/private/s.md", "Projects/Other/4-capabilities/s_internal-x/SKILL.md"):
        files, left = tf.select(named, ws, root)
        assert not files and left[0][0] == named
    assert not tf.accepted("Projects/Other/4-capabilities/s_internal-x/SKILL.md")      # the Hive refuses it too


def test_a_correction_brings_the_brains_document_it_names(ws):
    root, doc = ws / "Projects" / "Lib", "2-understanding/TECH.md"
    assert tf.select(doc, ws, root)[0] == [] and tf.select(doc, ws, root, synced=False)[0] == [f"Projects/Lib/{doc}"]
    assert tf.select("", ws, root, also=["Projects/Lib/gone.html"]) == ([], [("Projects/Lib/gone.html", "it is no longer here")])


def test_a_text_with_a_password_stays_and_a_web_font_is_none():
    font = b'<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500&family=X:ital,wght@0,400">'
    assert not tf._holds_credentials(font)
    assert tf._holds_credentials(URL_WITH_PASSWORD)
    assert not tf._holds_credentials(b"\x89PNG\x00 " + URL_WITH_PASSWORD)


def test_only_the_host_may_send_them(monkeypatch):
    from core import caller_identity as ci, caller_policy as cp
    path = f"/api/hive/work/{W1}/files"
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    cp._decide("PUT", path, ci.HIVE)
    for who in (ci.PERSON, ci.NONE):
        with pytest.raises(cp.CallerRefused):
            cp._decide("PUT", path, who)


def test_the_hive_keeps_them_in_the_tasks_own_directory_until_it_ends(ws, tmp_path, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from core.caller_identity import HIVE
    from routers import hive_brains
    from tests.caller_helpers import with_caller
    hive = tmp_path / "hive"
    hive.mkdir()
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    monkeypatch.setattr(hive_brains, "_workspace", lambda: hive)
    app = FastAPI()
    with_caller(app, HIVE)
    app.include_router(hive_brains.router, prefix="/api/hive")
    client = TestClient(app)

    def put(files, digest=None):
        return client.put(f"/api/hive/work/{W1}/files", content=brain_sync.pack(files),
                          headers={"X-Files-Digest": digest or brain_sync.content_digest(files)}).status_code
    mock = {f"{MOCK}/index.html": b"page"}
    assert put(mock) == 410                                   # no such task here
    assert client.post("/api/hive/work", json={"work_id": W1, "repos": []}).status_code == 200
    assert put(mock) == 200
    at = hw.order_dir(hive, W1) / "files" / MOCK / "index.html"
    assert at.read_bytes() == b"page" and not (hive / "Projects").exists()
    for bad in ("../x", "a/.ssh/id_rsa", ".context/MEMORY.md", "a/.env"):
        assert put({bad: b"x"}) == 400, bad
    assert put(mock, "0" * 64) == 400
    assert client.post(f"/api/hive/work/{W1}/release").json() == {"released": True} and not at.exists()
