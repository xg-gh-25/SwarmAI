"""What a write may not touch is known by every spelling the disk opens it by.

macOS and Windows open ``services/User-Jobs.yaml`` for ``Services/user-jobs.yaml``, and
``Path.resolve()`` keeps the letters it was given, so a rule that compares paths as text said
"not mine" about the file it guards. Checked for: the job control files, what a job may not write
(a managed service's definition among it), the knowledge documents (governed edit), the read-only
context files and skills over the write routes. Where the disk tells the letters apart, another
spelling is another file and is no knowledge document.
"""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient


@pytest.fixture
def ws(tmp_path, monkeypatch):
    root = (tmp_path / "SwarmWS").resolve()
    for d in ("Services/swarm-jobs", "Projects/P/2-understanding", "Projects/P/4-capabilities", "Bots/b",
              "Knowledge/Library", "Knowledge/Designs", ".context", ".claude/skills/s_x"):
        (root / d).mkdir(parents=True)
    monkeypatch.setenv("SWARM_WORKSPACE", str(root))
    for name, file in (("USER_JOBS_FILE", "user-jobs.yaml"), ("CONFIG_FILE", "config.yaml"), ("STATE_FILE", "state.json")):
        monkeypatch.setattr(f"jobs.paths.{name}", root / "Services/swarm-jobs" / file)

    async def _fake():
        return str(root)
    monkeypatch.setattr("routers.workspace_api._get_workspace_path", _fake)
    return root


def _one_file(ws: Path) -> bool:
    return (ws / "services").exists()


@pytest.mark.parametrize("path, no", [
    ("Services/swarm-jobs/user-jobs.yaml", True), ("services/Swarm-Jobs/User-Jobs.yaml", True),
    ("Services/swarm-jobs/u\u017fer-jobs.yaml", True), ("Services/swarm-jobs/notes.txt", False)])
def test_the_job_control_files(ws, path, no):
    from jobs.paths import is_protected_job_file
    assert is_protected_job_file(ws / path) is no


@pytest.mark.parametrize("path, no", [
    ("projects/P/4-Capabilities/x/SKILL.md", True), ("bots/b/sop.md", True), (".Claude/settings.json", True),
    ("Services/mine/service.json", True), ("services/mine/Service.json", True),
    ("Services/mine/readme.md", False), ("Projects/P/2-understanding/x.md", False)])
def test_what_a_job_may_not_write(ws, path, no):
    from core.protected_paths import job_denied
    assert job_denied(ws / path) is no


@pytest.mark.parametrize("path", [
    "knowledge/library/x.md", "Knowledge/library/a/x.MD", "projects/P/2-understanding/Tech.md", "Projects/P/product.md",
    ".Context/memory.md"])
def test_a_knowledge_document_is_one_by_every_spelling(ws, path):
    from core.ingestion.api import is_governed
    assert is_governed(ws / path) is _one_file(ws)


@pytest.mark.parametrize("path", ["knowledge/designs/x.md", "knowledge/library", "projects/P/2-understanding/notes/TECH.md", "projects/x.md"])
def test_what_is_none_stays_none(ws, path):
    from core.ingestion.api import is_governed
    assert is_governed(ws / path) is False


@pytest.mark.parametrize("path", [".Claude/skills/s_x/SKILL.md", ".CONTEXT/Soul.md", "services/swarm-jobs/user-jobs.yaml"])
def test_the_write_routes_refuse_it(ws, path):
    from core import caller_identity
    from main import app
    if not _one_file(ws):
        pytest.skip("this disk tells the letters apart: another spelling is another file")
    with TestClient(app, headers={caller_identity.HEADER: caller_identity.start_person()}) as client:          # its start writes the context files
        before = (ws / ".context/SOUL.md").read_text()
        assert client.put("/api/workspace/file", params={"path": path}, json={"content": "x"}).status_code == 403
        assert (ws / ".context/SOUL.md").read_text() == before
