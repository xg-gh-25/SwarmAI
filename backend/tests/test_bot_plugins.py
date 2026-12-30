"""The Bots that come as plugins (core/bots/plugins.py; docs/design/2026-12-30-bots-as-plugins.md).

What is tested: a made-up plugin, added with one line in the list and no other shared file, is
listed at its place, serves its routes, starts and stops, and its private folder has the five
protections; one that fails while it loads, starts or says how it stands is at its own place, and leaves the backend, the
other Bots and the saving of files working, keeps its folder protected and is listed as failed to
a person who used it; a manifest that cannot be read ends the start; the example of docs/bot-plugins.md
(``fixtures/bot_plugins/weather``) brings an input, work, a source, an action and a choice of its own,
and wakes, works, stops and breaks with no shared file changed; and, for every plugin there is, by its
name in the list: it loads, it says what each of its inputs is, what is broken in it is its own, and
nothing goes out in the person's name that the table here does not name.
Methodology: a copy of ``bot_plugins/`` with more plugins in it stands before the real one on the
path of a real backend, on a data folder of its own; it is asked over HTTP.
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import socket
import subprocess
import sys
import textwrap
import time
import urllib.error
import urllib.request
from pathlib import Path

import pytest

from core import process_group
from core.bots import plugins
from core.bots.contract import Plugin, Row
from core.bots.manifest import Manifest, ManifestError
from core.bots.plugins import Failed

BACKEND = Path(__file__).resolve().parents[1]
#: each fails at one step, "well" at none; "unused" fails too, for a person who never set it up
STEPS = ("well", "load", "start", "list", "unused")
BROKEN = ("load", "start", "list")


def _add(root: Path, name: str, code: str, manifest: str | None = None) -> None:
    """A plugin as a developer adds one: a folder, and one line in the list."""
    names = root / "bot_plugins" / "__init__.py"
    names.write_text(names.read_text().replace("PLUGINS = (\n", f'PLUGINS = (\n    "{name}",\n'))
    folder = root / "bot_plugins" / name
    folder.mkdir()
    (folder / "__init__.py").write_text("")
    (folder / "manifest.py").write_text(manifest or textwrap.dedent(f"""\
        IDS = ("{name}-bot",)
        PLACE = 15
        PRIVATE_DIRS = {{"Services/{name}": ("*/draft",)}}
        """))
    (folder / "plugin.py").write_text(textwrap.dedent(code))


def _code(fails: str) -> str:
    return f"""\
        import os
        from pathlib import Path
        from fastapi import APIRouter
        from core import caller_identity
        from core.bots.contract import Plugin, Row

        FAILS = "{fails}"
        LOG = Path(os.environ["PLUGIN_LOG"])

        def step(name):
            with LOG.open("a") as fh:
                fh.write(f"{{FAILS}} {{name}}\\n")
            if FAILS == name:
                raise RuntimeError("secret words of the person")

        step("load")
        router = APIRouter(prefix="/api/{fails}-bot")

        @router.get("")
        async def get():
            return {{"works": FAILS}}

        async def rows():
            step("list")
            return [Row(id="{fails}-bot", status="online", params={{"ready": 2}}, waiting=2)]

        async def stop():
            step("stop")

        def start():
            LOG.with_name("key").write_text(caller_identity.agent_key("a-chat"))     # for the test to ask with
            step("start")

        PLUGIN = Plugin(router=router, rows=rows, start=start, stop=stop)
        """


@pytest.fixture
def root(tmp_path) -> Path:
    shutil.copytree(BACKEND / "bot_plugins", tmp_path / "bot_plugins", ignore=shutil.ignore_patterns("__pycache__"))
    return tmp_path


def _env(root: Path) -> dict:
    keep = {k: v for k, v in os.environ.items() if not k.startswith(("SWARM", "AWS_"))}
    return {**keep, "HOME": str(root / "home"), "SWARM_DATA_DIR": str(root / "data"), "SWARMAI_MODE": "subprocess",
            "SWARMAI_NO_CLI_SWEEP": "1", "DATABASE_TYPE": "sqlite", "PLUGIN_LOG": str(root / "log"),
            "PYTHONPATH": os.pathsep.join((str(root), str(BACKEND)))}


def _python(root: Path, code: str) -> subprocess.CompletedProcess:
    return process_group.run([sys.executable, "-c", textwrap.dedent(code)], cwd=root, env=_env(root),
                             capture_output=True, text=True, timeout=60)


def _ask(port: int, method: str, path: str, body: dict | None = None, key: str = "") -> tuple[int, dict]:
    req = urllib.request.Request(f"http://127.0.0.1:{port}{path}", method=method,
                                 data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json", **({"X-Swarm-Caller-Key": key} if key else {})})
    try:
        with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=30) as resp:
            return resp.status, json.loads(resp.read() or b"{}")
    except urllib.error.HTTPError as exc:
        return exc.code, {}


@pytest.fixture
def backend(root):
    """A real backend with the made-up plugins; the person used all but "unused"."""
    for step in STEPS:
        _add(root, step, _code("load" if step == "unused" else step))
    (root / "home").mkdir()
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    with (root / "backend.log").open("wb") as log:
        proc = process_group.spawn([sys.executable, "-m", "uvicorn", "main:app", "--host", "127.0.0.1", "--port", str(port)],
                                   cwd=root, env=_env(root), stdout=log, stderr=subprocess.STDOUT)
    try:
        end = time.monotonic() + 50
        while True:
            try:
                if _ask(port, "GET", "/health")[1].get("status") == "healthy":
                    break
            except OSError:
                pass
            assert proc.poll() is None and time.monotonic() < end, (root / "backend.log").read_text()[-3000:]
            time.sleep(0.2)
        # after the start, which makes the workspace and its repository
        for step in STEPS[:-1]:
            (root / "data" / "SwarmWS" / "Services" / step / "a" / "draft").mkdir(parents=True)
        yield port, proc
    finally:
        process_group.kill_group(proc, grace=5)


def test_a_plugin_works_and_a_broken_one_harms_nobody(root, backend):
    port, proc = backend
    got = _ask(port, "GET", "/api/bots/roster")[1]
    rows = {b["id"]: b for b in got["bots"]}
    assert got["channels_readable"] and "unused-bot" not in rows and "xiaohongshu" not in rows
    well = rows["well-bot"]
    assert (well["status_code"], well["status_params"], well["waiting"]) == ("online", {"ready": 2}, 2)
    for step in BROKEN:
        failed = rows[f"{step}-bot"]
        assert (failed["status"], failed["status_code"]) == ("not_started", "failed_to_load")
        assert failed["status_params"] == {"step": step, "error": "RuntimeError"} and failed["status_reason"]
        assert set(failed) == set(well) and "secret" not in json.dumps(failed)
    assert [b["id"] for b in got["bots"]] == ["list-bot", "start-bot", "load-bot", "well-bot", "signals"], "each at its own place"

    assert _ask(port, "GET", "/api/well-bot") == (200, {"works": "well"})
    chat = (root / "key").read_text()       # a chat of the person's: it may change files, never a Bot's folder
    assert _ask(port, "GET", "/api/social/xiaohongshu", key=chat)[1]["here"] is True

    ws = root / "data" / "SwarmWS"
    assert not (ws / "Services" / "social").exists(), "that folder says the person has set it up"
    saved, _ = _ask(port, "PUT", "/api/workspace/file?path=Attachments/n.txt", {"content": "new"}, chat)
    assert saved == 200 and (ws / "Attachments" / "n.txt").read_text() == "new"
    for step in (*STEPS[:-1], "social"):
        assert _ask(port, "PUT", f"/api/workspace/file?path=Services/{step}/a.json", {"content": "{}"}, chat)[0] == 403, step
        assert subprocess.run(["git", "-C", str(ws), "check-ignore", "-q", f"Services/{step}/a.json"]).returncode == 0, step

    os.kill(proc.pid, signal.SIGTERM)
    proc.wait(timeout=30)
    log = (root / "log").read_text().splitlines()
    assert "well start" in log and "well stop" in log
    assert "start stop" in log, "what a failed start left is stopped too"


# ── the example: a plugin that brings everything ──

EXAMPLE = BACKEND / "tests" / "fixtures" / "bot_plugins" / "weather"


def _example(root: Path) -> None:
    """The example as a developer adds a plugin: its folder, and one line in the list."""
    shutil.copytree(EXAMPLE, root / "bot_plugins" / "weather", ignore=shutil.ignore_patterns("__pycache__"))
    names = root / "bot_plugins" / "__init__.py"
    names.write_text(names.read_text().replace("PLUGINS = (\n", 'PLUGINS = (\n    "weather",\n'))


#: a Bot of the person's that reads the forecast, enabled, and the ways to ask about it
_WORLD = """
    import asyncio, json, os
    from pathlib import Path
    ws = Path(os.environ["SWARM_DATA_DIR"]) / "SwarmWS"
    folder = ws / "Services" / "weather"
    (ws / "Bots" / "sky").mkdir(parents=True)
    folder.mkdir(parents=True)
    (ws / "Bots" / "sky" / "bot.yaml").write_text("name: Sky\\nkeeps: no storm is missed\\ninputs: [forecast]\\n"
        "triggers:\\n  - input: forecast\\nplaces: [Oslo]\\nmeasures: [storms_seen]\\n")
    (ws / "Bots" / "sky" / "SOP.md").write_text("Look up.")
    from fastapi import FastAPI
    from starlette.testclient import TestClient
    from core.bots import inputs, plugins, runner, store, triggers
    from core.bots.definition import load_bot
    def storms(*of):
        (folder / "forecast.json").write_text(json.dumps([{"id": i, "place": p} for i, p in of]))
    def app():
        from routers import bots
        made = FastAPI()
        plugins.include_routes(made)
        made.include_router(bots.router)
        return TestClient(made)
    def status():
        got = runner.bot_status(ws, "sky")
        return [got.state, got.code]
    async def checked():
        \"""One check of the runtime, and the wake it asked for.\"""
        woke = await triggers.check(force=True)
        while triggers._running:
            await asyncio.sleep(0.01)
        return woke.get("sky")
    def in_a_loop(go):
        \"""*go* with the database open; its threads would else hold the process.\"""
        async def run():
            from database import initialize_database
            from database.sqlite import close_all_pools
            await initialize_database()
            try:
                await go()
            finally:
                await close_all_pools()
        asyncio.run(run())
    """


def test_the_example_brings_all_of_it_and_no_shared_file_is_changed(root):
    _example(root)
    said = _python(root, textwrap.dedent(_WORLD) + textwrap.dedent("""
        out = {}
        async def go():
            store.accept(ws, "sky", inputs=["forecast"])
            from routers import bots
            out["drawn_by"] = {c["id"]: c["plugin"] for c in await bots._cards()}
            plugins.start_all()
            triggers._state["running"] = True
            out["quiet"] = await checked()
            storms(("s1", "Oslo"), ("s2", "Rome"))
            out["woke"], out["sent"] = await checked(), (folder / "sent.txt").exists()
            out["again"] = await checked()                      # nothing new: no wake
            store.set_choice("sky", "warn", True)
            storms(("s1", "Oslo"), ("s3", "Oslo"))
            out["woke_2"], out["sent_2"] = await checked(), (folder / "sent.txt").read_text()
            store.set_paused("sky", True)
            storms(("s4", "Oslo"))
            out["paused"] = [await checked(), await runner.wake("sky", {"kind": "input", "value": "forecast"}, workspace=ws)]
            store.set_paused("sky", False)
            from core.bots import ledger
            out["rows"] = [[a.get("thread"), a.get("warned")] for w in ledger.read_ledger("sky", kinds=("wake",)) for a in w.get("actions") or []]
            (ws / "Bots" / "sky" / "bot.yaml").write_text((ws / "Bots" / "sky" / "bot.yaml").read_text() + "# mine\\n")
            out["changed"] = status()
            from core.messages.owners import owner_of
            from core.messages import store as messages
            row = {"id": "w", "kind": "station", "backend": "station", "category": "feed", "config": "{}"}
            out["source"] = [type(await messages.open_source(row)).__name__, owner_of("station"), owner_of("slack"), messages.channel_label("station")]
            await plugins.stop_all()
            out["stopped"] = inputs.adapter_for("forecast") is None
        with app() as http:         # before the pools of the loop below end with it
            out["row"] = [b for b in http.get("/api/bots/roster").json()["bots"] if b["id"] == "weather"]
            offered = http.get("/api/bots/inputs").json()
            out["offered"] = [next(i for i in offered["inputs"] if i["kind"] == "forecast"), offered["connected"]]
            storms()
            out["connected"] = http.get("/api/bots/inputs").json()["connected"]
            out["route"] = http.get("/api/weather").json()
        (ws / "Bots" / "odd").mkdir()
        (ws / "Bots" / "odd" / "bot.yaml").write_text("name: O\\nkeeps: k\\ninputs: [forecast]\\ntriggers: [{timer: '08:00'}]\\nplaces: 3\\nwind: 1\\n")
        out["problems"] = load_bot(ws, "odd").problems
        import shutil
        shutil.rmtree(ws / "Bots" / "odd")
        in_a_loop(go)
        print(json.dumps(out))
        """))
    assert said.returncode == 0, said.stderr[-3000:]
    got = json.loads(said.stdout.splitlines()[-1])
    (row,) = got["row"]
    assert (row["plugin"], row["status_code"], row["status_params"], row["group"]) == ("weather", "online", {"rain": 7}, "external")
    offer, connected = got["offered"]
    assert offer["why_not"] == "no forecast is set up on this machine" and connected == [] and got["connected"] == ["forecast"]
    assert offer["reads"].startswith("The weather forecast") and list(offer["keys"]) == ["places"] and offer["measures"][0]["id"] == "storms_seen"
    assert [(a["name"], bool(a["held"])) for a in offer["actions"]] == [("note_storm", False), ("warn_friends", True)]
    assert "unless the person turned it on in the Bot's settings (whether it warns your friends)" in offer["actions"][1]["held"]
    assert got["drawn_by"] == {"sky": "weather"} and got["route"] == {"storms": []}
    assert got["problems"] == ["unknown key wind", "places is a list of names"]
    # it wakes on its own input, once for each storm of its places, and warns only once the person chose that
    assert got["quiet"] is None and got["again"] is None
    assert got["woke"] == {"kind": "input", "value": "forecast"} and got["sent"] is False
    assert got["woke_2"] == got["woke"] and got["sent_2"] == "Storm in Oslo\n"
    assert got["rows"] == [["s1", False], ["s3", True]]
    assert got["paused"][0] is None and got["paused"][1] == "paused" and got["changed"] == ["changed", "changed"]
    assert got["source"] == ["Stations", "weather", "inbox", "Weather stations"] and got["stopped"] is True


def test_the_example_broken_costs_its_own_bots_only(root):
    _example(root)
    (root / "bot_plugins" / "weather" / "plugin.py").write_text("raise RuntimeError('secret words')\n")
    said = _python(root, textwrap.dedent(_WORLD) + textwrap.dedent("""
        out = {}
        async def go():
            plugins.start_all()
            triggers._state["running"] = True
            storms(("s1", "Oslo"))
            out["woke"], out["status"] = await checked(), status()
            try:
                store.set_choice("sky", "warn", True)
            except plugins.NotStarted:
                out["refused"] = True
            from core.bots import actions
            facts = {"threads": {"s1": {"work": "watch"}}}
            out["held"] = actions.decide({"action": "warn_friends", "thread": "s1"}, facts).verdict
            from core.messages.owners import owner_of
            out["owner"] = owner_of("station")
        with app() as http:
            out["rows"] = {b["id"]: b["status_code"] for b in http.get("/api/bots/roster").json()["bots"]}
            out["offered"] = next(i for i in http.get("/api/bots/inputs").json()["inputs"] if i["kind"] == "forecast")
        in_a_loop(go)
        out["failed"] = sorted(plugins._failed)
        print(json.dumps(out))
        """))
    assert said.returncode == 0, said.stderr[-3000:]
    got = json.loads(said.stdout.splitlines()[-1])
    assert got["failed"] == ["weather"] and got["rows"]["weather"] == got["rows"]["sky"] == "failed_to_load"
    assert got["woke"] is None and got["status"] == ["not_started", "failed_to_load"] and got["refused"] is True
    assert got["held"] == "hold" and got["owner"] == "weather", "what may go out, and whose a message is, hold without its code"
    assert got["offered"] == {"kind": "forecast", "why_not": "Its code could not be loaded (RuntimeError). SwarmAI's log has the details."}


def test_the_guide_names_every_entry_of_the_contract():
    from dataclasses import fields
    from core.bots import manifest
    guide = (BACKEND.parent / "docs" / "bot-plugins.md").read_text(encoding="utf-8")
    names = [f.name.upper() for f in fields(Manifest) if f.name != "plugin"] + [f.name for f in fields(Plugin)]
    assert [n for n in names if f"`{n}`" not in guide] == []
    assert str(EXAMPLE.relative_to(BACKEND.parent)) in guide and set(manifest._DECLARED) <= set(names)


# ── every plugin there is, by its name in the list ──

@pytest.fixture(params=plugins.PLUGINS)
def name(request) -> str:
    return request.param


def test_it_loads_and_says_what_each_of_its_inputs_is(name):
    plugin, said = plugins.loaded(name), plugins._manifests()[name]
    assert plugin is not None and set(plugin.about) == set(said.inputs)
    for kind, about in plugin.about.items():
        assert len(about.reads) > 40 and len(about.work) > 40, kind
        assert all(len(words) > 10 for words in (*about.keys.values(), *about.actions.values(), *about.measures.values())), kind
    texts = [words for m in plugin.measures.values() if m.words for words in m.words] + [w for s in said.sources.values() for w in s.label]
    assert all(w.strip() for w in texts), "in English and in Chinese"


def test_an_input_nobody_describes_does_not_load():
    from dataclasses import replace
    said, plugin = plugins._manifests()["review"], plugins.loaded("review")
    about = plugin.about["code_review"]
    plugins._whole(said, plugin)
    for lacks in ({}, {"code_review": replace(about, keys={})}, {"code_review": replace(about, actions={})},
                  {"code_review": replace(about, measures={"misrouted": "another plugin's"})}):
        with pytest.raises(TypeError, match="ABOUT"):
            plugins._whole(said, replace(plugin, about=lacks))
    said, plugin = plugins._manifests()["inbox"], plugins.loaded("inbox")
    odd = replace(plugin.about["calendar"], actions={"nofity_self": "no action there is"})
    with pytest.raises(TypeError, match="ABOUT"):
        plugins._whole(said, replace(plugin, about={**plugin.about, "calendar": odd}))


def test_it_costs_only_itself_when_it_is_broken(root, name):
    (root / "bot_plugins" / name / "plugin.py").write_text("raise RuntimeError('broken')\n")
    said = plugins._manifests()[name]
    got = _python(root, f"""
        import asyncio, json
        from pathlib import Path
        from config import get_swarmws
        ws = Path(get_swarmws())
        folders = {list(said.private_dirs)!r}
        for f in folders:
            (ws / f / "a").mkdir(parents=True)
            (ws / f / "a" / "note.json").write_text("{{}}")
        from fastapi import FastAPI
        from core import protected_paths, store_backup, swarm_workspace_manager
        from core.bots import definition, plugins
        from core.messages.owners import owner_of
        async def go():
            app = FastAPI()
            plugins.include_routes(app)
            plugins.start_all()
            held = [plugins.failure_of("a-bot", [kind]).step for kind in {list(said.inputs)!r}]
            await plugins.stop_all()
            return held
        held = asyncio.run(go())
        rules = protected_paths.job_write_denied_rules()
        print(json.dumps({{
            "failed": sorted(plugins._failed), "loaded": sorted(plugins._loaded), "held": held,
            "owner": [owner_of(k) for k in {list(said.sources)!r}],
            "taken": [definition.valid_bot_id(i) for i in {list(said.ids)!r}],
            "closed": [any(f"/{{f}}/" in r for r in rules) for f in folders],
            "private": [plugins.holds_private(ws / f / "a" / "note.json") for f in folders],
            "backed_up": [f"{{f}}/a/note.json" in store_backup.walk_sources(ws).entries for f in folders],
            "ignored": [f"{{f}}/" in swarm_workspace_manager.BOT_IGNORE_RULES for f in folders],
        }}))
        """)
    assert got.returncode == 0, got.stderr[-3000:]
    out = json.loads(got.stdout.splitlines()[-1])
    assert out["failed"] == [name] and out["loaded"] == sorted(set(plugins.PLUGINS) - {name})
    assert out["held"] == ["load"] * len(said.inputs) and out["owner"] == [said.owner] * len(said.sources)
    assert out["taken"] == [False] * len(said.ids)
    for kept in ("closed", "private", "backed_up", "ignored"):
        assert out[kept] == [True] * len(said.private_dirs), kept


def test_what_goes_out_in_the_persons_name_and_the_choice_that_lets_it_go():
    """Every way there is. A new line here is a decision of the person's: nothing else may be added quietly."""
    from core.bots import actions
    declared = plugins.actions()
    said = {n: declared[n].choice if n in declared else "" for n in actions.OUTWARD}
    said |= {f"auto:{n}": choice for n, (_bot, choice) in plugins.sends().items()}
    assert said == {
        "send_reply": "",               # the person sends it in the app, always
        "resolve_review": "",
        "publish_review": "publish",    # "Sends its comments to the author once a review is done"
        "auto:inbox-reply": "auto_reply",
    }


def test_the_folder_of_a_broken_plugin_is_backed_up_and_closed_to_jobs(root):
    _add(root, "load", _code("load"))
    folder = root / "data" / "SwarmWS" / "Services" / "load" / "a"
    (folder / "draft").mkdir(parents=True)
    (folder / "note.json").write_text("{}")
    (folder / "draft" / "copy.md").write_text("x")
    said = _python(root, """
        import json
        from pathlib import Path
        from config import get_swarmws
        from core import protected_paths, store_backup
        from core.bots.definition import valid_bot_id
        print(json.dumps({
            "walked": [e for e in store_backup.walk_sources(Path(get_swarmws())).entries if e.startswith("Services/")],
            "first": store_backup.FIRST_SOURCES,
            "denied": [r for r in protected_paths.job_write_denied_rules() if "/Services/load/" in r],
            "free": valid_bot_id("load-bot")}))
        """)
    assert said.returncode == 0, said.stderr
    got = json.loads(said.stdout)
    assert got["walked"] == ["Services/load", "Services/load/a", "Services/load/a/note.json"]
    assert "Services/load" in got["first"] and len(got["denied"]) == 1 and got["free"] is False


@pytest.mark.parametrize("manifest", [
    "raise RuntimeError('x')", "IDS = ('a')", "IDS = ('a',)\nACTIONZ = {}", "IDS = ('a',)\nPLACE = '1'",
    "IDS = ('a',)\nPRIVATE_DIRS = {'Services': ()}", "IDS = ('a',)\nPRIVATE_DIRS = {'Services/../x': ()}",
    "IDS = ('a',)\nPRIVATE_DIRS = {'/etc/x': ()}", "IDS = ('a',)\nPRIVATE_DIRS = {'Services/a': 'tmp'}",
    "SCRATCH = ('../x',)", "SCRATCH = ('.a/b',)", "SCRATCH = ('SOP.md',)",
    "IDS = ('xiaohongshu',)", "INPUTS = {'x': {'wrok': 'y'}}", "TEMPLATES = {'a': '/etc/x'}",
    "SOURCES = {'x': {'module': 'a.b', 'label': ('X', 'X')}}", "IDS = ('a', 'b')\nOTHER_SOURCES = True",
    "ACTIONS = {'x': {'work': 'w', 'as_you': True}}", "ACTIONS = {'x': {'work': 'w', 'choice': 'c'}}", "ACTIONS = {'x': {}}",
    "CHOICES = {'x': {'file': 'x.json', 'stops': True}}", "CHOICES = {'x': {'file': '../x.json', 'stops': False}}",
    "CHOICES = {'x': {'file': 'x.json', 'stops': False, 'missing_is_change': True}}",
    "IDS = ('a',)\nSENDS = {'x': ('a', 'none')}"])
def test_a_manifest_that_says_nothing_clear_is_refused(root, monkeypatch, manifest):
    _add(root, "odd", "PLUGIN = None", manifest)
    monkeypatch.syspath_prepend(str(root))
    for name in [m for m in sys.modules if m.split(".")[0] == "bot_plugins"]:
        monkeypatch.delitem(sys.modules, name)
    monkeypatch.setattr(plugins, "PLUGINS", ("odd", "publishing"))
    plugins._manifests.cache_clear()
    try:
        with pytest.raises(ManifestError):
            plugins.ids()
    finally:
        plugins._manifests.cache_clear()


def test_a_manifest_that_cannot_be_read_ends_the_start(root):
    _add(root, "odd", _code("well"), "import nothing_of_that_name")
    for module in ("main", "core.store_backup", "core.swarm_workspace_manager"):
        got = _python(root, f"import {module}")
        assert got.returncode != 0 and "ManifestError" in got.stderr, (module, got.stderr[-800:])


def test_the_check_of_the_build_fails_with_a_plugin_that_cannot_be_loaded(root):
    run = "import runpy, sys; sys.argv[1:] = {}; runpy.run_module('core.bots.plugins', run_name='__main__', alter_sys=True)"
    got = _python(root, run.format(["bot_plugins.publishing.window"]))
    assert got.returncode == 0 and "Bot plugin publishing: loads" in got.stdout and "1 of 1" in got.stdout, got.stderr
    got = _python(root, run.format(["bot_plugins.publishing.window", "bot_plugins.publishing.left_out"]))
    assert got.returncode == 1 and "bot_plugins.publishing.left_out: cannot be loaded" in got.stdout, got.stderr
    _add(root, "load", _code("load"))
    got = _python(root, run.format([]))
    assert got.returncode == 1 and "Bot plugin load: cannot be loaded (RuntimeError)" in got.stdout, got.stderr


@pytest.fixture
def one(tmp_path, monkeypatch):
    """The registry with one plugin of the test's own, loaded; the person used it."""
    (tmp_path / "Services" / "one").mkdir(parents=True)
    monkeypatch.setenv("SWARM_WORKSPACE", str(tmp_path))
    monkeypatch.setattr(plugins, "PLUGINS", ("one",))
    monkeypatch.setattr(plugins, "_manifests", lambda: {"one": Manifest("one", ids=("a", "b"), place=7, private_dirs={"Services/one": ()})})
    for name in ("_failed", "_unlisted"):
        monkeypatch.setattr(plugins, name, {})

    def with_rows(rows):
        monkeypatch.setattr(plugins, "_loaded", {"one": Plugin(rows=rows)})
    return with_rows


@pytest.mark.parametrize("row", [
    Row("other", "online"), Row("a", "online", {"n": float("nan")}), Row("a", "online", {"n": object()}),
    Row("a", "online", None), Row("a", "online", waiting="2"), Row("a", "online", waits=None), Row("a", "failed_to_load"),
    {"id": "a"}])
async def test_a_row_that_would_break_the_whole_list_fails_its_plugin_only(one, row):
    from core.bots import roster

    async def rows():
        return [Row("b", "online"), row]
    one(rows)
    got, readable = await roster.rows(())
    assert readable and [(r["id"], r["status_code"]) for r in got] == [("a", "failed_to_load"), ("b", "failed_to_load")]


async def test_a_list_that_fails_is_logged_once_and_comes_back(one, caplog):
    works = []

    async def rows():
        if not works:
            raise OSError("no disk")
        return [Row("a", "online")]
    one(rows)
    for _ in range(3):
        listed, readable = await plugins.standings(["b"])       # b has a folder, and so a card of its own
        assert readable and [(x.row, x.place) for x in listed] == [(Failed("a", "list", "OSError"), 7)]
    assert len(caplog.records) == 1
    works.append(1)
    assert [x.row for x in (await plugins.standings([]))[0]] == [Row("a", "online")]


def test_the_manifest_names_what_the_publishing_bot_has(tmp_path):
    from bot_plugins.publishing.platforms import PLATFORMS
    from bot_plugins.publishing.store import Store
    said = plugins._manifest("publishing")
    assert set(said.ids) == set(PLATFORMS)
    store = Store(said.ids[0], tmp_path)
    (top,), (temporary,) = plugins.private_dirs(), plugins.temporary_dirs()
    assert store.root.parent == tmp_path / top and store.work_dir == tmp_path / temporary.replace("*", store.root.name)
