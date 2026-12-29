"""core/live_build: which build runs, and whether a commit is in it.

Questions: (1) is a commit judged by the parts it changes, each against that part's own build
(the backend and the window can be two builds); (2) does a commit that was rebased before it
landed count, and is what git or a part cannot say never called live; (3) does a deployed
build that waits for a restart show, and in the answer of a commit only it has; (4) what do
the status route, the chat request, the session line and a landing say; (5) the CLI: an older
backend, and no checkout with the running commit.
"""
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from core import build_identity, live_build  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="no git")


class Repo:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir()
        self.git("init", "-q", "-b", "main")
        self.base = self.commit("base", {"backend/a.py": "0\n", "desktop/src/a.ts": "0\n", "VERSION": "1\n"})

    def git(self, *args: str) -> str:
        return subprocess.run(["git", "-C", str(self.root), "-c", "user.name=t", "-c", "user.email=t@t", *args],
                              check=True, capture_output=True, text=True).stdout.strip()

    def commit(self, title: str, files: dict[str, str]) -> str:
        for rel, text in files.items():
            p = self.root / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(text)
        self.git("add", "-A")
        self.git("commit", "-q", "-m", title)
        return self.git("rev-parse", "HEAD")


@pytest.fixture
def repo(tmp_path):
    return Repo(tmp_path / "app")


def _build(backend, window=None, waiting=None):
    return {"version": "1", "backend": backend, "window": window, "waiting": waiting}


def _live(repo, commit, build):
    got = live_build.check(repo.root, commit, build)
    return got["live"], got["why"]


def test_each_part_is_judged_by_its_own_build(repo):
    back = repo.commit("back", {"backend/a.py": "1\n"})
    ui = repo.commit("ui", {"desktop/src/a.ts": "1\n"})
    both = repo.commit("both", {"backend/a.py": "2\n", "desktop/src/a.ts": "2\n"})
    # the backend was rebuilt, the app was not
    build = _build(backend=both, window=back)
    assert _live(repo, back, build)[0] is True
    assert _live(repo, ui, build)[0] is False
    live, why = _live(repo, both, build)
    assert live is False and "running backend has it" in why and "window does not have it" in why
    assert _live(repo, both, _build(both, both))[0] is True


def test_a_commit_the_app_does_not_run_needs_no_build(repo):
    docs = repo.commit("docs", {"docs/x.md": "x\n", "backend/tests/test_x.py": "x\n"})
    assert _live(repo, docs, _build(repo.base))[0] is True


def test_a_merge_is_judged_by_what_it_brought_in(repo):
    repo.git("checkout", "-q", "-b", "side")
    repo.commit("side", {"desktop/src/a.ts": "side\n"})
    repo.git("checkout", "-q", "main")
    repo.git("merge", "-q", "--no-ff", "-m", "m", "side")
    merge = repo.git("rev-parse", "HEAD")
    live, why = _live(repo, merge, _build(repo.base, repo.base))
    assert live is False and "window" in why and "backend" not in why


def test_a_commit_rebased_before_it_landed_counts(repo):
    repo.git("checkout", "-q", "-b", "side")
    mine = repo.commit("mine", {"backend/b.py": "b\n"})
    repo.git("checkout", "-q", "main")
    repo.commit("other", {"backend/a.py": "9\n"})
    repo.git("cherry-pick", mine)
    landed = repo.git("rev-parse", "HEAD")
    assert landed != mine
    assert _live(repo, mine, _build(landed))[0] is True
    assert _live(repo, mine, _build(repo.git("rev-parse", "HEAD^")))[0] is False


def test_what_is_not_known_is_never_called_live(repo):
    ui = repo.commit("ui", {"desktop/src/a.ts": "1\n"})
    back = repo.commit("back", {"backend/a.py": "1\n"})
    assert _live(repo, ui, _build(back, window=None))[0] is None       # the window never said
    assert _live(repo, ui, _build(back, window="f" * 40))[0] is None   # its commit is not here
    assert _live(repo, back, _build(None))[0] is None
    assert _live(repo, "nope", _build(back))[0] is None
    assert _live(repo, "--all", _build(back))[0] is None               # no option reaches git


def test_a_deployed_build_that_waits_for_a_restart(repo, monkeypatch):
    back = repo.commit("back", {"backend/a.py": "1\n"})
    live, why = _live(repo, back, _build(repo.base, waiting=back))
    assert live is False and "restart" in why and "deployed build does" in why
    monkeypatch.setattr(live_build, "_window", None)
    running = {"id": "1" * 16, "commit": repo.base, "version": "1"}
    monkeypatch.setattr(build_identity, "current", lambda: running)
    for on_disk, waiting in ((None, None), (running, None), ({"id": "2" * 16, "commit": back}, back)):
        monkeypatch.setattr(build_identity, "on_disk", lambda on_disk=on_disk: on_disk)
        assert live_build.status() == {"version": "1", "backend": repo.base, "window": None, "waiting": waiting}


def test_the_window_says_its_build_and_nothing_else_is_taken(monkeypatch):
    monkeypatch.setattr(live_build, "_window", None)
    for junk in (None, "", "abc", "g" * 40, 7, "a" * 40 + "\n"):
        live_build.note_window(junk)
        assert live_build._window is None
    live_build.note_window("a" * 40)
    live_build.note_window(None)           # a later message from a client that is no window
    assert live_build._window == "a" * 40


@pytest.mark.asyncio
async def test_a_message_from_the_window_shows_in_the_status(async_client, monkeypatch):
    """The two real routes: the window's build comes in with a message, the status gives it
    out, and an unknown identity still has the version."""
    from core import caller_identity
    from routers import chat as chat_router

    class Router:
        def get_unit(self, sid):
            return None

        def is_busy(self, sid):
            return False

        async def run_conversation(self, **_):
            yield {"type": "result", "sessionId": "s1"}

    monkeypatch.setattr(chat_router, "_get_router", lambda: Router())
    monkeypatch.setattr(live_build, "_window", None)
    monkeypatch.setattr(build_identity, "_CACHE", [True, None])
    async_client.headers[caller_identity.HEADER] = caller_identity.start_person()
    sent = await async_client.post("/api/chat/stream", json={"agent_id": "default", "message": "hi", "app_build": "a" * 40})
    assert sent.status_code == 200
    build = (await async_client.get("/api/system/status")).json()["build"]
    assert build["window"] == "a" * 40 and build["backend"] is None and build["version"]


def test_the_session_line_names_the_build_only_when_it_is_known(monkeypatch):
    from core.system_prompt import SystemPromptBuilder
    builder = SystemPromptBuilder.__new__(SystemPromptBuilder)
    builder.agent_config, builder.channel_context = {"name": "A", "model": "m"}, None
    monkeypatch.setattr(build_identity, "_CACHE", [True, {"version": "1.2.3", "commit": "a" * 40}])
    assert "swarmai=1.2.3 built from aaaaaaaaa" in builder._section_runtime()
    monkeypatch.setattr(build_identity, "_CACHE", [False, None])
    assert "swarmai=" not in builder._section_runtime()


def test_a_landing_says_not_live_only_in_the_apps_own_repository(repo, tmp_path, monkeypatch):
    head = repo.commit("back", {"backend/a.py": "1\n"})
    monkeypatch.setattr(build_identity, "current", lambda: {"commit": repo.base})
    note = live_build.landing_note(repo.root, head)["live"]
    assert repo.base[:9] in note and f"live {head[:12]}" in note
    other = Repo(tmp_path / "other")
    other.commit("x", {"x": "x\n"})
    assert live_build.landing_note(other.root, "HEAD") == {}
    monkeypatch.setattr(build_identity, "current", lambda: None)
    assert live_build.landing_note(repo.root, head) == {}


def test_the_command(repo, tmp_path, monkeypatch, capsys):
    import desktop_main
    head = repo.commit("back", {"backend/a.py": "1\n"})
    monkeypatch.setattr(live_build, "_ask", lambda: _build(repo.base))
    monkeypatch.setattr(build_identity, "source_root", lambda: None)
    assert desktop_main.main(["live", head, "--repo", str(repo.root)]) == 0
    assert "NOT live" in capsys.readouterr().out
    assert live_build.main([repo.base, "--repo", str(repo.root), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["commits"][0]["live"] is not False
    other = Repo(tmp_path / "other")
    other.commit("x", {"x": "x\n"})
    assert live_build.main([head, "--repo", str(other.root)]) == 2      # no checkout has it
    assert repo.base[:9] in capsys.readouterr().err
    assert live_build.main(["--nope"]) == 64

    def older():
        raise KeyError("build")
    monkeypatch.setattr(live_build, "_ask", older)
    assert live_build.main([]) == 2
    assert "older than this command" in capsys.readouterr().err
