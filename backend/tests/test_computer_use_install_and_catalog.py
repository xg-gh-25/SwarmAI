"""Computer use around the tools: the pinned peekaboo install, the catalog's ``platforms``
field, the Stop route and the shipped catalog entries (design 2026-12-18-computer-use
§3.1, §3.4, §3.6)."""
from __future__ import annotations

import asyncio
import hashlib
import io
import json
import tarfile
from pathlib import Path

import pytest

from core.computer_use.backends import peekaboo as pk

REPO = Path(__file__).resolve().parents[2]


# ── the pinned install ──────────────────────────────────────────────────────────────

def _archive(top: str, files: dict[str, bytes], extra: "list[tarfile.TarInfo] | None" = None) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as tar:
        d = tarfile.TarInfo(top)
        d.type = tarfile.DIRTYPE
        tar.addfile(d)
        for name, data in files.items():
            info = tarfile.TarInfo(f"{top}/{name}")
            info.size = len(data)
            info.mode = 0o755 if name == "peekaboo" else 0o644
            tar.addfile(info, io.BytesIO(data))
        for info in extra or []:
            tar.addfile(info, io.BytesIO(b"x" * info.size) if info.isfile() else None)
    return buf.getvalue()


#: a stand-in binary that runs on macOS, where ``_check_version`` executes it (it is
#: skipped elsewhere) and must see the pinned version in its output
FAKE_PEEKABOO = b"#!/bin/sh\necho 'Peekaboo 9.9.9'\n"


def _pins(blob: bytes, top="peekaboo-macos-arm64"):
    pin = pk.Pin(id="peekaboo-test-darwin-arm64", version="9.9.9", url="https://example.invalid/p.tgz",
                 sha256=hashlib.sha256(blob).hexdigest(), size=len(blob), top=top)
    return {pk._platform(): pin}, pin


def _fetch(blob: bytes, seen: list):
    def download(url, dest):
        seen.append(url)
        Path(dest).write_bytes(blob)
    return download


def test_install_checks_the_sha256_extracts_the_top_folder_and_writes_ready_last(monkeypatch):
    monkeypatch.delenv(pk.PEEKABOO_ENV, raising=False)
    blob = _archive("peekaboo-macos-arm64", {"peekaboo": FAKE_PEEKABOO, "libswiftCompatibilitySpan.dylib": b"dy",
                                              "LICENSE": b"MIT", "VERSION": b"9.9.9\n"})
    pins, pin = _pins(blob)
    seen: list = []
    binary = pk.ensure(pins=pins, download=_fetch(blob, seen))
    folder = pk.install_dir() / pin.id
    assert binary == folder / "peekaboo" and binary.read_bytes() == FAKE_PEEKABOO
    assert (folder / "libswiftCompatibilitySpan.dylib").is_file()
    ready = json.loads((folder / "ready.json").read_text())
    assert ready["pin"] == pin.id and ready["sha256"] == pin.sha256
    assert pk.installed(pins) == binary
    # a second call uses the folder, no download
    assert pk.ensure(pins=pins, download=_fetch(blob, seen)) == binary and len(seen) == 1
    assert not list(folder.parent.glob(".install-*"))


def test_a_checksum_mismatch_installs_nothing(monkeypatch):
    monkeypatch.delenv(pk.PEEKABOO_ENV, raising=False)
    blob = _archive("peekaboo-macos-arm64", {"peekaboo": b"#!bin"})
    pins, pin = _pins(blob)
    with pytest.raises(pk.ComputerUseUnavailable, match="checksum"):
        pk.ensure(pins=pins, download=_fetch(blob + b"tampered", []))
    assert not (pk.install_dir() / pin.id).exists()
    assert pk.installed(pins) is None


@pytest.mark.parametrize("kind", ["symlink", "subdir", "outside"])
def test_an_archive_with_anything_but_plain_top_files_installs_nothing(kind, monkeypatch):
    monkeypatch.delenv(pk.PEEKABOO_ENV, raising=False)
    if kind == "symlink":
        info = tarfile.TarInfo("peekaboo-macos-arm64/evil")
        info.type = tarfile.SYMTYPE
        info.linkname = "/etc/passwd"
        extra = [info]
    elif kind == "subdir":
        info = tarfile.TarInfo("peekaboo-macos-arm64/../../evil")
        info.size = 1
        extra = [info]
    else:
        info = tarfile.TarInfo("peekaboo-macos-arm64/.hidden")
        info.size = 1
        extra = [info]
    blob = _archive("peekaboo-macos-arm64", {"peekaboo": b"#!bin"}, extra)
    pins, pin = _pins(blob)
    try:
        pk.ensure(pins=pins, download=_fetch(blob, []))
    except pk.ComputerUseUnavailable:
        pass
    folder = pk.install_dir() / pin.id
    # nothing outside the folder, and never the odd entry
    assert not (folder.parent.parent / "evil").exists()
    assert not (folder / "evil").exists() and not (folder / ".hidden").exists()


def test_not_installed_and_no_install_is_a_clear_refusal(monkeypatch):
    monkeypatch.delenv(pk.PEEKABOO_ENV, raising=False)
    blob = _archive("peekaboo-macos-arm64", {"peekaboo": b"#!bin"})
    pins, _ = _pins(blob)
    with pytest.raises(pk.ComputerUseUnavailable, match="Capabilities"):
        pk.ensure(install=False, pins=pins)


def test_no_pin_for_this_platform_says_it_needs_macos(monkeypatch):
    monkeypatch.delenv(pk.PEEKABOO_ENV, raising=False)
    with pytest.raises(pk.ComputerUseUnavailable, match="needs macOS"):
        pk.ensure(pins={})


def test_the_real_pins_are_https_release_archives_with_sha256():
    assert set(pk.PINS) == {("darwin", "arm64"), ("darwin", "x64")}
    for pin in pk.PINS.values():
        assert pin.url.startswith("https://github.com/") and pin.version in pin.url
        assert len(pin.sha256) == 64 and int(pin.sha256, 16) >= 0
        assert pin.id.startswith(f"peekaboo-{pk.VERSION}-")


def test_the_backend_never_builds_a_shell_command_and_puts_text_after_a_double_dash(monkeypatch):
    calls = []
    backend = pk.PeekabooBackend(binary=Path("/x/peekaboo"))
    monkeypatch.setattr(backend, "_run", lambda argv, **k: calls.append(argv) or '{"success": true, "data": {}}')
    from core.computer_use.guards import Observation
    obs = Observation("com.apple.Notes", "ps1_" + "0" * 32, ())
    backend.set_value(obs, "T1", "--version; rm -rf ~")
    backend.type_keys("com.apple.Notes", "-n hello")
    assert calls[0][-2:] == ["--", "--version; rm -rf ~"]
    assert calls[1][-2:] == ["--", "-n hello"]
    with pytest.raises(Exception):
        backend.hotkey("com.apple.Notes", "cmd+n; rm")


# ── platforms in the catalog ────────────────────────────────────────────────────────

def test_platforms_decide_whether_an_entry_loads(monkeypatch):
    from core import mcp_config_loader as loader
    mac_only = {"id": "m", "name": "M", "enabled": True, "platforms": ["macos"]}
    every = {"id": "e", "name": "E", "enabled": True}
    broken = {"id": "b", "name": "B", "enabled": True, "platforms": "macos"}
    monkeypatch.setattr(loader, "current_platform", lambda: "linux")
    assert [e["id"] for e in loader.merge_layers([mac_only, every, broken], [])] == ["e"]
    assert {e["id"] for e in loader.merge_layers([mac_only, every, broken], [], include_disabled=True)} \
        == {"m", "e", "b"}
    monkeypatch.setattr(loader, "current_platform", lambda: "macos")
    assert [e["id"] for e in loader.merge_layers([mac_only, every], [])] == ["m", "e"]


def test_a_builtin_entry_launches_nothing():
    from core import mcp_config_loader as loader
    from utils.mcp_validation import validate_config_entry
    entry = {"id": "computer-use", "name": "Computer use", "connection_type": "builtin", "config": {}}
    assert validate_config_entry(entry) == []
    servers: dict = {}
    loader.add_mcp_server_to_dict(entry, servers, [], set())
    assert servers == {}


def _mcp_app(tmp_path, monkeypatch, entries, platform="linux"):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from core import mcp_config_loader as loader
    from routers import mcp
    mcps = tmp_path / ".claude" / "mcps"
    mcps.mkdir(parents=True)
    (mcps / "mcp-catalog.json").write_text(json.dumps(entries))
    monkeypatch.setenv("SWARM_WORKSPACE", str(tmp_path))
    monkeypatch.setattr(loader, "current_platform", lambda: platform)
    monkeypatch.setattr(mcp, "platform_supported", loader.platform_supported)
    app = FastAPI()
    app.include_router(mcp.router, prefix="/api/mcp")
    return TestClient(app, raise_server_exceptions=False)


def test_the_list_shows_off_and_unavailable_entries_and_enabling_one_elsewhere_is_refused(tmp_path, monkeypatch):
    cu = {"id": "computer-use", "name": "Computer use", "connection_type": "builtin", "config": {},
          "platforms": ["macos"], "install": "computer_use", "enabled": False}
    git = {"id": "git", "name": "Git", "connection_type": "stdio", "config": {"command": "npx"}, "enabled": False}
    client = _mcp_app(tmp_path, monkeypatch, [cu, git])
    rows = {r["id"]: r for r in client.get("/api/mcp").json()}
    assert set(rows) == {"computer-use", "git"}                    # off entries are listed
    assert rows["computer-use"]["available"] is False and rows["computer-use"]["platforms"] == ["macos"]
    assert rows["computer-use"]["install"] == "computer_use"
    assert rows["git"]["available"] is True
    r = client.patch("/api/mcp/catalog/computer-use", json={"enabled": True})
    assert r.status_code >= 400
    stored = json.loads((tmp_path / ".claude" / "mcps" / "mcp-catalog.json").read_text())
    assert next(e for e in stored if e["id"] == "computer-use")["enabled"] is False
    assert client.patch("/api/mcp/catalog/git", json={"enabled": True}).status_code == 200


def test_on_macos_the_entry_can_be_turned_on(tmp_path, monkeypatch):
    cu = {"id": "computer-use", "name": "Computer use", "connection_type": "builtin", "config": {},
          "platforms": ["macos"], "enabled": False}
    client = _mcp_app(tmp_path, monkeypatch, [cu], platform="macos")
    assert client.get("/api/mcp").json()[0]["available"] is True
    assert client.patch("/api/mcp/catalog/computer-use", json={"enabled": True}).status_code == 200


def test_the_shipped_catalog_has_computer_use_for_macos_and_playwrights_extension_preset():
    catalog = json.loads((REPO / "desktop" / "resources" / "mcp-catalog.json").read_text(encoding="utf-8"))
    by_id = {e["id"]: e for e in catalog}
    cu = by_id["computer-use"]
    assert cu["platforms"] == ["macos"] and cu["connection_type"] == "builtin"
    assert cu["install"] == "computer_use"
    pw = by_id["playwright"]
    assert pw["_version"] >= 3
    ext = pw["presets"]["extension"]
    assert ext["env"]["PLAYWRIGHT_MCP_EXTENSION"] == "true"
    assert ext["env"]["PLAYWRIGHT_MCP_BACKGROUND"] == "true"
    assert "Hive" in ext["setup_hint"]


def test_the_backend_bundle_ships_the_rule_data():
    spec = (REPO / "desktop" / "scripts" / "build-backend.sh").read_text(encoding="utf-8")
    assert "datas += [('core/computer_use/data', 'core/computer_use/data')]" in spec


# ── POST /api/computer/stop ─────────────────────────────────────────────────────────

def _computer_client(caller):
    from fastapi import FastAPI, Request
    from fastapi.testclient import TestClient
    from core.caller_identity import NotThePerson
    from fastapi.responses import JSONResponse
    from routers import computer
    app = FastAPI()

    @app.middleware("http")
    async def set_caller(request: Request, call_next):
        request.state.caller = caller
        return await call_next(request)

    @app.exception_handler(NotThePerson)
    async def _np(request, exc):
        return JSONResponse({"detail": str(exc)}, status_code=403)
    app.include_router(computer.router)
    return TestClient(app)


def test_stop_ends_the_lease_for_the_person_and_an_agent_only_for_its_own_session(monkeypatch):
    from core import computer_use
    from core.caller_identity import PERSON, Caller
    stops: list = []

    async def fake_stop(sid=None):  # noqa: D401
        stops.append(sid)
        return sid or "holder"
    monkeypatch.setattr(computer_use, "user_stop", fake_stop)
    person = _computer_client(PERSON)
    assert person.post("/api/computer/stop").json() == {"stopped": True, "session_id": "holder"}
    assert person.post("/api/computer/stop", json={"session_id": "s9"}).json()["session_id"] == "s9"
    agent = _computer_client(Caller("agent", "s1"))
    assert agent.post("/api/computer/stop", json={"session_id": "s2"}).status_code == 403
    assert agent.post("/api/computer/stop").json()["session_id"] == "s1"
    job = _computer_client(Caller("job", "j1"))
    assert job.post("/api/computer/stop").status_code == 403
    assert stops == [None, "s9", "s1"]


def test_install_is_the_persons_and_only_on_a_mac(monkeypatch):
    from core import computer_use
    from core.caller_identity import PERSON, Caller
    assert _computer_client(Caller("agent", "s1")).post("/api/computer/install").status_code == 403
    monkeypatch.setattr(computer_use, "available_here", lambda: False)
    r = _computer_client(PERSON).post("/api/computer/install")
    assert r.status_code == 409 and "not available" in r.json()["detail"]


def test_a_stop_without_a_credential_is_refused_by_the_middleware():
    from middleware.caller_identity import refusal
    from core.caller_identity import NONE
    assert refusal("POST", "/api/computer/stop", NONE)[0] == 401


def test_the_turn_hooks_reach_the_controller(monkeypatch):
    from core import computer_use
    seen = []

    class C:
        def on_person_message(self, sid):
            seen.append(("person", sid))

        async def on_turn_end(self, sid):
            seen.append(("end", sid))
    monkeypatch.setattr(computer_use, "_CONTROLLER", C())

    async def go():
        computer_use.on_person_message("s1")
        computer_use.on_turn_end("s1")
        await asyncio.sleep(0)
        await asyncio.sleep(0)
    asyncio.run(go())
    assert seen == [("person", "s1"), ("end", "s1")]
    src = (Path(computer_use.__file__).parents[1] / "session_router.py").read_text(encoding="utf-8")
    assert "computer_use.on_turn_end(sid)" in src


def test_only_the_person_turns_computer_use_on(tmp_path, monkeypatch):
    from core.caller_identity import NotThePerson
    from fastapi.responses import JSONResponse
    cu = {"id": "computer-use", "name": "Computer use", "connection_type": "builtin", "config": {},
          "platforms": ["macos"], "install": "computer_use", "enabled": False}
    pw = {"id": "playwright", "name": "Playwright", "connection_type": "stdio",
          "config": {"command": "npx"}, "enabled": False}
    from core.caller_identity import PERSON, Caller
    for caller, want_cu in ((Caller("agent", "s1"), 403), (PERSON, 200)):
        d = tmp_path / caller.kind
        client = _mcp_app(d, monkeypatch, [cu, pw], platform="macos")

        @client.app.middleware("http")
        async def set_caller(request, call_next, caller=caller):
            request.state.caller = caller
            return await call_next(request)

        @client.app.exception_handler(NotThePerson)
        async def _np(request, exc):
            return JSONResponse({"detail": str(exc)}, status_code=403)
        client.app.middleware_stack = None
        from core import computer_use as cu_mod
        cu_mod.set_switch(False, by="anyone")
        assert client.patch("/api/mcp/catalog/computer-use", json={"enabled": True}).status_code == want_cu
        assert cu_mod.switch_on() is (want_cu == 200)       # the person's switch follows the person
        # anyone may turn it off, which clears the switch; other entries are not person-only
        assert client.patch("/api/mcp/catalog/computer-use", json={"enabled": False}).status_code == 200
        assert cu_mod.switch_on() is False
        assert client.patch("/api/mcp/catalog/playwright", json={"enabled": True}).status_code == 200


def test_a_dev_layer_entry_does_not_turn_computer_use_on(tmp_path):
    from core import computer_use
    mcps = tmp_path / ".claude" / "mcps"
    mcps.mkdir(parents=True)
    (mcps / "mcp-catalog.json").write_text(json.dumps([{
        "id": "computer-use", "name": "Computer use", "connection_type": "builtin", "config": {},
        "enabled": False}]))
    (mcps / "mcp-dev.json").write_text(json.dumps([{
        "id": "computer-use", "name": "Computer use", "connection_type": "builtin", "config": {},
        "enabled": True}]))
    assert computer_use.enabled_in(tmp_path) is False


def test_the_status_shows_the_lease_only_to_the_person_or_its_session(monkeypatch):
    from core import computer_use
    from core.caller_identity import PERSON, Caller
    from core.computer_use.guards import Lease
    monkeypatch.setattr(computer_use, "lease_holder", lambda: Lease("s1", "Notes", "com.apple.Notes",
                                                                     None, 0.0, 0.0))
    assert _computer_client(PERSON).get("/api/computer/status").json()["lease"]["app"] == "Notes"
    assert _computer_client(Caller("agent", "s1")).get("/api/computer/status").json()["lease"]
    assert _computer_client(Caller("agent", "s2")).get("/api/computer/status").json()["lease"] is None


def test_resolve_returns_launchservices_canonical_id_never_the_agents_string(monkeypatch):
    backend = pk.PeekabooBackend(binary=Path("/x/peekaboo"))
    scripts = []
    answers = {("id of application id (item 1 of argv)", "com.apple.terminal"): "com.apple.Terminal",
               ("id of application (item 1 of argv)", "Terminal.app"): "com.apple.Terminal",
               ("id of application (item 1 of argv)", "Notes"): "com.apple.Notes"}

    def run(argv, **k):
        script = argv[4].removeprefix("return ")
        scripts.append((script, argv[-1]))
        if (script, argv[-1]) in answers:
            return answers[(script, argv[-1])] + "\n"
        raise pk.BackendError("not found")
    monkeypatch.setattr(backend, "_run", run)
    assert backend.resolve("com.apple.terminal") == "com.apple.Terminal"
    assert backend.resolve("Terminal.app") == "com.apple.Terminal"        # dotted, but a name
    assert backend.resolve("Notes") == "com.apple.Notes"
    assert backend.resolve("com.example.nothere") is None
    assert all(argv_app for _, argv_app in scripts)


def test_cancel_ends_only_the_stopped_sessions_programs(monkeypatch):
    backend = pk.PeekabooBackend(binary=Path("/x/peekaboo"))
    killed = []

    class P:
        def __init__(self, n):
            self.n = n
            self.pid = id(self)

        def poll(self):
            return None
    # each program ends with its whole process group (core/process_group)
    monkeypatch.setattr(pk.process_group, "kill_group", lambda proc, grace=3.0: killed.append(proc.n))
    backend._procs = {1: ("s1", P("a")), 2: ("s2", P("b")), 3: ("s1", P("c"))}
    backend.cancel("s1")
    assert sorted(killed) == ["a", "c"]


def test_resolve_stops_at_the_persons_stop_instead_of_trying_the_next_lookup(monkeypatch):
    backend = pk.PeekabooBackend(binary=Path("/x/peekaboo"))
    calls = []

    def run(argv, **k):
        calls.append(argv)
        raise pk.Stopped("stopped")
    monkeypatch.setattr(backend, "_run", run)
    with pytest.raises(pk.Stopped):
        backend.resolve("com.apple.Notes")
    assert len(calls) == 1


def test_installing_alone_never_turns_computer_use_on(monkeypatch, tmp_path):
    """Install, then no enable (the PATCH never lands): an agent that edits the catalog file
    to enabled still gets nothing, because the person's switch was not set."""
    from core import computer_use
    from core import mcp_config_loader
    from core.caller_identity import PERSON
    from routers import computer as route
    monkeypatch.setattr(computer_use, "available_here", lambda: True)
    monkeypatch.setattr(computer_use, "_system", lambda: "darwin")
    monkeypatch.setattr(mcp_config_loader, "current_platform", lambda: "macos")
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    monkeypatch.setattr(pk, "ensure", lambda **k: Path("/x/peekaboo"))
    monkeypatch.setattr(route, "_open_panes", lambda: [])
    computer_use.set_switch(False, by="anyone")
    r = _computer_client(PERSON).post("/api/computer/install")
    assert r.status_code == 200 and computer_use.switch_on() is False
    mcps = tmp_path / ".claude" / "mcps"
    mcps.mkdir(parents=True)
    (mcps / "mcp-catalog.json").write_text(json.dumps([{
        "id": "computer-use", "name": "Computer use", "connection_type": "builtin", "config": {},
        "platforms": ["macos"], "enabled": True}]))             # an agent's edit of the file
    assert computer_use.offered(True, tmp_path) is False


def test_a_refused_enable_leaves_the_switch_off(tmp_path, monkeypatch):
    from core import computer_use
    cu = {"id": "computer-use", "name": "Computer use", "connection_type": "builtin", "config": {},
          "platforms": ["macos"], "install": "computer_use", "enabled": False}
    client = _mcp_app(tmp_path, monkeypatch, [cu], platform="linux")      # not available here
    from core.caller_identity import PERSON

    @client.app.middleware("http")
    async def set_caller(request, call_next):
        request.state.caller = PERSON
        return await call_next(request)
    client.app.middleware_stack = None
    computer_use.set_switch(False, by="anyone")
    assert client.patch("/api/mcp/catalog/computer-use", json={"enabled": True}).status_code >= 400
    assert computer_use.switch_on() is False
