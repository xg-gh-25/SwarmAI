"""The publishing Bot's window (bot_plugins/publishing/window.py, bot_plugins/publishing/driver/).

What is tested: on a page that stands in for the platform, the real driver on the pinned
Chromium fills in everything, presses neither publish nor a copy that is not meant to be seen,
leaves what is not one visible control to the person, keeps the window open until the person
closes it at whatever step, and leaves no process behind however it ended; the note's state
follows; a read hands over only the platform's JSON.

Method: a local web server plays the platform and the person (their clicks are the page's own
``click()``, so every trusted click is the driver's); the person closes the window through the
browser's debugging port. Headless here only. The store and the service are small fakes.
Needs the pinned runtime (``THUMBS_TEST_BROWSER`` names a folder of it), else those tests are
skipped. The real platform is never opened.
"""
from __future__ import annotations

import asyncio
import json
import os
import signal
import sys
import threading
import time
import types
import urllib.request
from collections import defaultdict
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import psutil
import pytest

from core.feature_map import runtime
from bot_plugins.publishing import read
from bot_plugins.publishing import window as win

FORM = """
<button data-name="film-tab">上传视频</button>
<button data-name="picture-tab" onclick="field.accept='.jpg,.jpeg,.png,.webp'">上传图文</button>
<button data-name="copy" data-hp-kind="1" style="position:absolute;left:0;opacity:0">上传图文</button>
<input id="field" class="upload-input" type="file" multiple accept=".mp4,.mov" style="opacity:0">
<div id="form" style="display:none">
  <div class="d-input"><input id="title" data-name="title"></div>
  <div class="d-input" style="display:none"><input data-name="copy" id="title-copy"></div>
  <div class="tiptap" id="text" contenteditable="true" data-name="text" style="white-space:pre-wrap"></div>
  <div id="creator-editor-topic-container"></div>
  <div data-name="declare" onclick="drop.style.display='block'">添加内容类型声明</div>
  <div data-name="copy" style="display:none">添加内容类型声明</div>
  <div class="declaration-drop-down" id="drop" style="display:none">
    <div class="d-option-content" data-name="other-option">内容为虚构演绎</div>
    <div class="d-option-content" data-name="ai-option" onclick="declared=true;drop.style.display='none'">笔记含AI合成内容</div>
  </div>
  <button data-name="publish" onclick="history.pushState({},'','/publish/success?source=x')">发布</button>
  <button data-name="copy" style="position:absolute;left:0;opacity:0">发布</button>
  EXTRA
</div>
<script>
  let declared = false, files = [];
  field.onchange = () => { files = [...field.files].map((f) => f.name); if (!NOFORM) form.style.display = 'block'; };
  const offers = document.querySelector('#creator-editor-topic-container');
  const offer = (names) => {
    offers.replaceChildren();
    for (const name of names) {
      const item = Object.assign(document.createElement('div'), { className: 'item', textContent: `#${name}1.2万次浏览` });
      item.dataset.name = 'topic:' + name;
      item.onmousedown = (e) => e.preventDefault();
      item.onclick = () => { document.execCommand('insertText', false, '[ok] '); offers.replaceChildren(); };
      offers.append(item);
    }
  };
  text.addEventListener('input', () => {      // at `#` what is popular, and only later what fits
    const word = /#([^\\s#]*)$/.exec(text.innerText);
    if (!word) return offer([]);
    if (!word[1]) offer(['热门', '组织架构']);
    if (['组织', '管理'].includes(word[1])) setTimeout(() => offer([word[1] + '学', word[1], word[1] + '2']), 100);
  });
  const filled = () => ({ files, title: title.value, copy: document.querySelector('#title-copy').value,
                          text: text.innerText, declared });
</script>
"""
EVERY_PAGE = """<!doctype html><meta charset="utf-8"><script>
  const say = (what) => fetch('/saw', { method: 'POST', body: JSON.stringify(what) });
  document.addEventListener('click', (e) => say({ click: e.target.dataset?.name ?? '', trusted: e.isTrusted }), true);
  const name = (n) => document.querySelector(`[data-name="${n}"]`);
  setInterval(async () => { const act = await (await fetch('/person?' + location.pathname)).text();
                            if (act) (0, eval)(act); }, 40);
</script>"""
LIST = "/api/galaxy/creator/datacenter/note/analyze/list"
NUMBERS = {"data": {"note_infos": [{"id": "p1", "title": "One claim", "read_count": 640, "like_count": 31}]}}
ACCOUNT = {"data": {"phone": "13800000000", "real_name": "Somebody"}}
FIELDS = ["data", "id", "like_count", "note_infos", "read_count", "title"]
READ = read.only_known(None, {"url": "u", "body": NUMBERS})["body"]      # what of it is kept
A_READ = [{"event": "payload", "job": 1, "url": "u", "body": NUMBERS}, {"event": "read", "job": 1}]


class Platform:
    """The stand-in platform, with the person's hands on it."""

    def __init__(self) -> None:
        self.signed_in, self.extra, self.no_form, self.lists = True, "", False, True
        self.numbers, self.data_script = NUMBERS, ""
        self.saw: list[dict] = []
        self.visits: list[str] = []
        self._acts: dict[str, list[str]] = defaultdict(list)
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _send(self, body, kind="text/html; charset=utf-8", status=200, **headers):
                data = body.encode()
                self.send_response(status)
                self.send_header("Content-Type", kind)
                if len(data) < 2_000_000:       # a large answer does not say so beforehand
                    self.send_header("Content-Length", str(len(data)))
                for key, value in headers.items():
                    self.send_header(key.replace("_", "-"), value)
                self.end_headers()
                self.wfile.write(data)

            def do_POST(self):
                said = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.saw.append(said)
                self._send("")

            def do_GET(self):
                path, _, query = self.path.partition("?")
                if path == "/person":
                    acts = outer._acts[query]
                    return self._send(acts.pop(0) if acts else "", "text/plain")
                if path == LIST:
                    return self._send(json.dumps(outer.numbers), "application/json", Set_Cookie="session=secret")
                if path == "/api/galaxy/user/info":
                    return self._send(json.dumps(ACCOUNT), "application/json")
                if path == "/api/login":
                    return self._send('{"code": "secret-of-the-sign-in"}', "application/json")
                outer.visits.append(path)
                if path != "/login" and not outer.signed_in:
                    return self._send(EVERY_PAGE + "<script>location = '/login'</script>")
                body = {"/login": "<script>fetch('/api/login')</script>sign in",
                        "/publish/publish": FORM.replace("EXTRA", outer.extra)
                        .replace("NOFORM", str(outer.no_form).lower()),
                        "/statistics/data-analysis":
                            (f"<script>fetch('/api/galaxy/user/info'); fetch('{LIST}?token=secret')</script>" if outer.lists else "") + outer.data_script}
                return self._send(EVERY_PAGE + body.get(path, "home"))

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.port = self.server.server_address[1]
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def person(self, act: str, at: str = "/publish/publish") -> None:
        self._acts[at].append(act)

    def sign_in(self) -> None:
        self.signed_in = True
        self.person("location = '/new/home'", "/login")

    def driver_clicks(self) -> list[str]:
        return [one["click"] for one in self.saw if one.get("trusted")]


class Store:
    """What bot_plugins/publishing/store.py promises, in memory."""

    def __init__(self, folder: Path, port: int, **notes) -> None:
        at = f"http://127.0.0.1:{port}"
        self.platform = types.SimpleNamespace(
            id="standin", profile="standin-chrome", hosts=("127.0.0.1",), driver="xiaohongshu",
            home_url=f"{at}/new/home", publish_url=f"{at}/publish/publish?source=official",
            data_url=f"{at}/statistics/data-analysis")
        self.folder, self._notes = folder, notes

    def notes(self):
        return [dict(note) for note in self._notes.values()]

    def note(self, note_id):
        return dict(self._notes[note_id])

    def note_dir(self, note_id):
        return self.folder / note_id

    def update_note(self, note_id, *, expect_state=None, **changes):
        note = self._notes[note_id]
        if expect_state is not None and note["state"] != expect_state:
            raise ValueError("wrong_state")
        note.update(changes)
        return dict(note)


def _note(id_, kind="pages", state="ready", **more):
    return {"id": id_, "kind": kind, "state": state, "title": "One claim & <b>more</b>",
            "body": "First line.\n\nSecond line.", "tags": ["组织", "no-body+1", "管理"], **more}


@pytest.fixture(scope="module")
def installed_browser() -> str:     # module scope: before conftest pins the app data folder
    if os.environ.get("THUMBS_TEST_BROWSER"):
        return os.environ["THUMBS_TEST_BROWSER"]
    try:
        return str(runtime.ensure(install=False).folder)
    except runtime.RuntimeUnavailable as exc:
        pytest.skip(f"no headless browser on this machine: {exc.reason}")


@pytest.fixture()
def data(tmp_path, monkeypatch) -> Path:
    folder = tmp_path / "data"
    folder.mkdir()
    monkeypatch.setenv("SWARM_DATA_DIR", str(folder))
    return folder


@pytest.fixture()
def taken(monkeypatch) -> list:
    """What the service was handed."""
    got: list = []

    async def on_payloads(store, payloads):
        got.append(payloads)
        return {"notes": 1}
    fake = types.ModuleType("bot_plugins.publishing.service")
    fake.on_payloads = on_payloads
    monkeypatch.setitem(sys.modules, "bot_plugins.publishing.service", fake)
    monkeypatch.setattr("bot_plugins.publishing.service", fake, raising=False)
    return got


@pytest.fixture()
def scene(tmp_path, data, taken, installed_browser, monkeypatch):
    monkeypatch.setenv("SWARM_FEATURE_MAP_RUNTIME", installed_browser)
    monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "not-for-a-browser")
    shell = runtime.headless_shell(runtime.ensure(install=False))
    monkeypatch.setattr(win, "_launch", lambda: {
        "executable": str(shell), "headless": True, "args": ["--remote-debugging-port=0"], "tempo": 0.05})
    platform = Platform()
    store = Store(tmp_path / "notes", platform.port, a=_note("a"), b=_note("b", title="Another"),
                  film=_note("film", "film"))
    for note_id in ("a", "b"):
        pages = store.note_dir(note_id) / "pages"
        pages.mkdir(parents=True)
        for n in ("02", "01"):
            (pages / f"{n}.png").write_bytes(b"png")
        (pages / "cover.svg").write_text("not a page")
    store.note_dir("film").mkdir()
    (store.note_dir("film") / "film.mp4").write_bytes(b"mp4")
    window = win.Window(store)
    yield types.SimpleNamespace(platform=platform, store=store, window=window, data=data, taken=taken,
                                profile=data / "standin-chrome")
    if window._proc is not None:
        window._proc.kill()
    window._thread and window._thread.join(20)
    platform.server.shutdown()


async def until(there, what: str, limit: float = 25):
    end = time.monotonic() + limit
    while not (got := there()):
        assert time.monotonic() < end, f"never came: {what}"
        await asyncio.sleep(0.03)
    return got


def step(scene, id_):
    return next((s["state"] for s in scene.window.state()["steps"] if s["id"] == id_), None)


async def at(scene, id_, state="now"):
    await until(lambda: step(scene, id_) == state, f"{id_} {state}, is {scene.window.state()}")


def tabs(scene) -> list[dict]:
    port = (scene.profile / "DevToolsActivePort").read_text().split()[0]
    with urllib.request.urlopen(f"http://127.0.0.1:{port}/json/list", timeout=5) as answer:
        return [one for one in json.load(answer) if one["type"] == "page"]


def person_closes(scene) -> None:
    port = (scene.profile / "DevToolsActivePort").read_text().split()[0]
    for tab in tabs(scene):
        urllib.request.urlopen(f"http://127.0.0.1:{port}/json/close/{tab['id']}", timeout=5).close()


def running(scene) -> list[str]:
    """Every process that has the profile in its command line: the driver and the browser."""
    out = []
    for proc in psutil.process_iter(["cmdline", "status"]):
        line = " ".join(proc.info["cmdline"] or [])
        if str(scene.profile) in line and proc.info["status"] != psutil.STATUS_ZOMBIE:
            out.append(line[:120])
    return out


def commands(scene) -> list[str]:
    return [" ".join(p.cmdline()) for p in psutil.Process(scene.window._proc.pid).children(recursive=True)]


async def form(scene) -> dict:
    scene.platform.person("say({ filled: filled() })")
    return (await until(lambda: next((s for s in scene.platform.saw if "filled" in s), None), "the form"))["filled"]


async def filled_upload(scene, note="a"):
    await scene.window.open("upload", note)
    await at(scene, "choose")
    scene.platform.person("name('picture-tab').click()")
    await until(lambda: scene.window.state()["filled"], f"a filled form: {scene.window.state()}")


async def closed(scene):
    await until(lambda: not scene.window.state()["open"], "the end of the window")


class TestUpload:
    async def test_all_is_filled_and_the_person_signs_in_chooses_publishes_and_closes(self, scene):
        scene.platform.signed_in = False
        state = await scene.window.open("upload", "a")
        assert state["open"] and state["for"] == "upload" and state["note_id"] == "a"
        assert scene.store.note("a")["state"] == "uploading"
        await at(scene, "sign_in")
        assert all("--no-sandbox" not in line for line in commands(scene))
        assert "not-for-a-browser" not in str(psutil.Process(scene.window._proc.pid).environ())
        scene.platform.sign_in()
        await at(scene, "choose")
        await asyncio.sleep(0.5)
        assert step(scene, "choose") == "now", "it went on before the person chose the picture tab"
        scene.platform.person("name('picture-tab').click()")
        await until(lambda: scene.window.state()["filled"], "a filled form")

        got = await form(scene)
        assert got["files"] == ["01.png", "02.png"]
        assert got["title"] == "One claim & <b>more</b>" and got["copy"] == ""
        written = [line.split() for line in got["text"].split("\n") if line.strip()]
        assert written == [["First", "line."], ["Second", "line."], ["#组织[ok]", "#no-body+1", "#管理[ok]"]]
        assert got["declared"] is True
        clicks = scene.platform.driver_clicks()
        assert "publish" not in clicks and "copy" not in clicks and "picture-tab" not in clicks
        assert [c for c in clicks if c.startswith("topic:")] == ["topic:组织", "topic:管理"]
        assert [s["state"] for s in scene.window.state()["steps"]] == ["done"] * 4 + ["now"]

        await asyncio.sleep(1)
        assert scene.window.state()["open"] and tabs(scene), "a finished job must not close the window"
        assert scene.store.note("a")["state"] == "uploading"
        scene.platform.person("name('publish').click()")
        await until(lambda: scene.store.note("a")["state"] == "published", "published")
        assert scene.store.note("a")["published_by"] == "seen" and scene.store.note("a")["published_at"]
        await asyncio.sleep(0.5)
        assert scene.window.state()["open"] and step(scene, "publish") == "done"
        person_closes(scene)
        await closed(scene)
        assert scene.window.state()["error"] is None
        assert scene.store.note("a")["state"] == "published"
        assert running(scene) == []
        assert (scene.profile / "Default").is_dir(), "the sign-in stays"

    @pytest.mark.parametrize("extra,left", [
        # there for a program only: not one match any more, so none is touched
        ('<div data-name="copy" style="position:absolute;opacity:0">添加内容类型声明</div>', "添加内容类型声明"),
        ('<div class="d-input" style="position:absolute;opacity:0"><input data-name="copy"></div>', "标题"),
        ("<script>addEventListener('load', () => document.querySelector('#text').remove())</script>", "正文、话题")])
    async def test_what_is_not_one_visible_control_is_left_to_the_person(self, scene, extra, left):
        scene.platform.extra = extra
        await filled_upload(scene)
        fill = next(s for s in scene.window.state()["steps"] if s["id"] == "fill")
        assert fill == {"id": "fill", "state": "person", "what": left}
        clicks = scene.platform.driver_clicks()
        assert "copy" not in clicks and "publish" not in clicks
        if "正文" not in left:
            got = await form(scene)
            assert (got["declared"], bool(got["title"])) == (left == "标题", left != "标题")

    async def test_a_second_upload_field_is_left_to_the_person_and_the_rest_is_filled(self, scene):
        scene.platform.extra = "</div><input class='upload-input' type='file' accept='.png'><div>"
        await scene.window.open("upload", "a")
        await at(scene, "upload", "person")
        scene.platform.person("document.querySelector('#form').style.display = 'block'")
        await until(lambda: scene.window.state()["filled"], "a filled form")
        assert (await form(scene))["files"] == []
        assert step(scene, "fill") == "done"

    async def test_a_sign_in_after_the_files_starts_the_page_over(self, scene):
        scene.platform.no_form = True
        await scene.window.open("upload", "a")
        await at(scene, "choose")
        scene.platform.person("name('picture-tab').click()")
        await at(scene, "upload")
        await asyncio.sleep(0.2)
        scene.platform.no_form = scene.platform.signed_in = False
        scene.platform.person("location = '/login'")
        await at(scene, "sign_in")
        scene.platform.sign_in()
        await at(scene, "choose")
        assert step(scene, "upload") == "todo"
        scene.platform.person("name('picture-tab').click()")
        await until(lambda: scene.window.state()["filled"], "a filled form")
        assert (await form(scene))["files"] == ["01.png", "02.png"]

    async def test_a_reload_after_the_files_starts_the_page_over(self, scene):
        scene.platform.no_form = True
        await scene.window.open("upload", "a")
        await at(scene, "choose")
        scene.platform.person("name('picture-tab').click()")
        await at(scene, "upload")
        await asyncio.sleep(0.2)
        scene.platform.no_form = False
        scene.platform.person("location.reload()")
        await at(scene, "choose")
        scene.platform.person("name('picture-tab').click()")
        await until(lambda: scene.window.state()["filled"], "a filled form")
        assert (await form(scene))["files"] == ["01.png", "02.png"]

    async def test_not_now_while_it_fills_stops_the_filling(self, scene):
        # the field takes its title only when the person lets it: the driver waits inside that step
        scene.platform.extra = "<script>title.disabled = true</script>"
        scene.store._notes["a"]["tags"] = []
        await scene.window.open("upload", "a")
        await at(scene, "choose")
        scene.platform.person("name('picture-tab').click()")
        await at(scene, "fill")
        await asyncio.sleep(0.3)
        scene.store.update_note("a", state="ready")
        await scene.window.leave("a")
        scene.platform.person("title.disabled = false")
        await asyncio.sleep(1.5)
        got = await form(scene)
        assert (got["title"], got["text"].strip(), got["declared"]) == ("", "", False)

    async def test_a_film_needs_no_choice(self, scene):
        await scene.window.open("upload", "film")
        assert step(scene, "choose") is None
        await until(lambda: scene.window.state()["filled"], "a filled form")
        assert (await form(scene))["files"] == ["film.mp4"]

    @pytest.mark.parametrize("where", ["sign_in", "choose", "upload", "fill", "publish"])
    async def test_closed_at_any_step_the_note_is_ready_again(self, scene, where):
        scene.platform.signed_in = where != "sign_in"
        scene.platform.no_form = where == "upload"
        if where == "fill":
            scene.store._notes["a"]["tags"] = ["no-body+1"] * 40       # each is typed and waits for an offer
        await scene.window.open("upload", "a")
        if where not in ("sign_in", "choose"):      # clicked too early, that step is over before it is seen
            scene.platform.person("name('picture-tab').click()")
        if where == "publish":
            await until(lambda: scene.window.state()["filled"], "a filled form")
        await at(scene, where)
        await asyncio.sleep(0.3)
        person_closes(scene)
        await closed(scene)
        assert scene.store.note("a")["state"] == "ready"
        assert scene.window.state()["error"] == {"code": "closed_early", "params": {}}
        assert running(scene) == []

    async def test_the_closed_window_opens_again_on_the_same_profile(self, scene):
        await scene.window.open("home")
        await at(scene, "sign_in", "done")
        scene.platform.person("document.cookie = 'signed=in; max-age=9999'; say({ set: 1 })", "/new/home")
        await until(lambda: {"set": 1} in scene.platform.saw, "the sign-in")
        person_closes(scene)
        await closed(scene)
        await scene.window.open("home")
        await at(scene, "sign_in", "done")
        scene.platform.person("say({ cookie: document.cookie })", "/new/home")
        await until(lambda: {"cookie": "signed=in"} in scene.platform.saw, "the kept sign-in")


class TestOneWindow:
    async def test_busy_while_a_step_runs_and_free_after_not_now(self, scene):
        await scene.window.open("upload", "a")
        await at(scene, "choose")
        for ask in (("upload", "b"), ("read", None), ("home", None)):
            with pytest.raises(win.Busy):
                await scene.window.open(*ask)
        assert scene.store.note("b")["state"] == "ready"
        scene.store.update_note("a", state="ready")
        await scene.window.leave("a")
        scene.platform.person("name('picture-tab').click(); say({ own: 1 })")
        await until(lambda: {"own": 1} in scene.platform.saw, "the person's own click")
        await asyncio.sleep(0.6)
        assert (await form(scene))["files"] == [], "it went on filling after the person's not now"

        pid = scene.window._proc.pid
        await filled_upload(scene, "b")
        assert scene.window._proc.pid == pid and len(tabs(scene)) == 1
        with pytest.raises(win.Busy):               # b waits for its publish
            await scene.window.open("upload", "a")
        scene.store.update_note("b", state="published")
        await scene.window.open("upload", "a")      # the person said so on the page, not here
        assert scene.window.state()["note_id"] == "a"

    async def test_a_read_beside_a_filled_form_keeps_the_form(self, scene):
        await filled_upload(scene)
        await scene.window.open("read")
        await until(lambda: scene.taken, "the numbers")
        await until(lambda: not scene.window._busy, "the end of the read")
        state = scene.window.state()
        assert state["for"] == "upload" and state["filled"] and len(tabs(scene)) == 1
        assert (await form(scene))["title"]
        scene.platform.person("name('publish').click()")
        await until(lambda: scene.store.note("a")["state"] == "published", "published")

    async def test_i_published_it_lets_a_read_beside_the_form_go_on(self, scene):
        await filled_upload(scene)
        scene.platform.signed_in = False
        await scene.window.open("read")
        await at(scene, "sign_in")                  # shown, though the form is what the window is for
        assert scene.window.state()["filled"]
        scene.store.update_note("a", state="published")
        await scene.window.leave("a")
        with pytest.raises(win.Busy):
            await scene.window.open("upload", "b")
        scene.platform.sign_in()
        await until(lambda: scene.window.state()["last_read_at"], "the numbers")
        await until(lambda: not scene.window._busy, "the end of the read")
        assert len(tabs(scene)) == 1

    async def test_the_window_stays_when_the_form_beside_a_read_is_closed(self, scene):
        await filled_upload(scene)
        await scene.window.open("read")
        await until(lambda: len(tabs(scene)) == 2, "the tab of the read")
        port = (scene.profile / "DevToolsActivePort").read_text().split()[0]
        tab = next(t for t in tabs(scene) if "/publish/" in t["url"])
        urllib.request.urlopen(f"http://127.0.0.1:{port}/json/close/{tab['id']}", timeout=5).close()
        await until(lambda: scene.store.note("a")["state"] == "ready", "the note is ready again")
        await until(lambda: not scene.window._busy, "the end of the read")
        await asyncio.sleep(1)
        assert scene.window.state()["open"] and len(tabs(scene)) == 1

    @pytest.mark.parametrize("end", ["driver killed", "driver killed, browser hangs", "backend gone", "browser killed"])
    async def test_nothing_is_left_running_however_it_ends(self, scene, end):
        await filled_upload(scene)
        proc = scene.window._proc
        assert len(running(scene)) > 1
        if end.startswith("driver killed"):
            if "hangs" in end:                      # it cannot see that its driver is gone
                for child in psutil.Process(proc.pid).children(recursive=True):
                    child.suspend()
            os.kill(proc.pid, signal.SIGKILL)
        elif end == "backend gone":
            proc.stdin.close()
        else:
            for child in psutil.Process(proc.pid).children():
                child.kill()
        await closed(scene)
        assert running(scene) == []
        assert scene.store.note("a")["state"] == "ready"
        assert scene.window.state()["error"]["code"] == ("crashed" if "driver" in end else "closed_early")
        assert (scene.profile / "Default").is_dir()

    async def test_a_profile_another_chrome_holds_is_said(self, scene, tmp_path, monkeypatch):
        chrome = tmp_path / "chrome"                # what Chrome does when its profile is open elsewhere
        chrome.write_text("#!/bin/sh\necho 'Opening in existing browser session.' >&2\n")
        chrome.chmod(0o755)
        monkeypatch.setattr(win, "_launch", lambda: {"executable": str(chrome), "headless": False,
                                                     "args": [], "tempo": 1})
        await scene.window.open("upload", "a")
        await closed(scene)
        assert scene.window.state()["error"] == {"code": "profile_in_use", "params": {}}
        assert scene.store.note("a")["state"] == "ready"

    async def test_front_brings_no_error(self, scene):
        await scene.window.front()                  # none open
        await scene.window.open("home")
        await at(scene, "sign_in", "done")
        await scene.window.front()
        await asyncio.sleep(0.3)
        assert scene.window.state()["open"]


class TestBeside:
    async def test_a_sign_in_in_a_tab_beside_the_form_comes_forward_and_leaves_no_step_behind(self, scene):
        await filled_upload(scene)
        scene.platform.signed_in = False
        await scene.window.open("home")
        await at(scene, "sign_in")
        assert scene.window.state()["busy"] and scene.window.state()["filled"]
        port = (scene.profile / "DevToolsActivePort").read_text().split()[0]
        beside = next(tab for tab in tabs(scene) if tab["url"].endswith("/login"))
        urllib.request.urlopen(f"http://127.0.0.1:{port}/json/close/{beside['id']}", timeout=5).close()
        await at(scene, "sign_in", "done")
        await until(lambda: not scene.window.state()["busy"], "the end of the tab")
        assert step(scene, "publish") == "now" and scene.store.note("a")["state"] == "uploading"


class TestRead:
    async def test_the_json_of_the_page_is_handed_over_without_secrets(self, scene):
        scene.platform.signed_in = False
        await scene.window.open("read")
        await at(scene, "sign_in")
        await asyncio.sleep(0.3)
        scene.platform.sign_in()
        await until(lambda: scene.window.state()["last_read_at"], "the numbers")
        assert scene.taken == [[{"url": f"http://127.0.0.1:{scene.platform.port}{LIST}", "fields": FIELDS, "body": READ}]]
        kept = scene.data / "state/social/standin/last-read.json"
        # what the page loads about the account itself is handed to nobody and kept nowhere
        account, *known = sorted(json.loads(kept.read_text())["payloads"], key=lambda one: "body" in one)
        assert known == scene.taken[0]
        assert account == {"url": f"http://127.0.0.1:{scene.platform.port}/api/galaxy/user/info",
                           "fields": ["data", "phone", "real_name"]}
        assert not [s for s in ("secret", "13800000000", "Somebody") if s in kept.read_text()]
        assert [oct(p.stat().st_mode & 0o777) for p in (scene.profile, kept, kept.with_name("driver.log"))] == [
            "0o700", "0o600", "0o600"]
        assert scene.window.state()["error"] is None and scene.window.state()["open"]

        await until(lambda: not scene.window._busy, "the end of the read")
        visits = scene.platform.visits.count("/statistics/data-analysis")
        await scene.window.open("read")             # again within ten minutes: the page is left alone
        await asyncio.sleep(0.5)
        assert scene.platform.visits.count("/statistics/data-analysis") == visits
        assert win.Window(scene.store).state()["last_read_at"] == scene.window.state()["last_read_at"]

    async def test_a_page_without_data_is_page_changed_and_no_number(self, scene):
        scene.platform.lists = False
        await scene.window.open("read")
        await until(lambda: scene.window.state()["error"], "the error")
        assert scene.window.state()["error"] == {"code": "page_changed", "params": {}}
        assert scene.window.state()["last_read_at"] is None and scene.taken == []

    async def test_a_sign_in_that_comes_late_is_waited_for_and_not_kept(self, scene):
        scene.platform.lists = False
        scene.platform.data_script = "<script>setTimeout(() => { location = '/login' }, 600)</script>"
        await scene.window.open("read")
        await at(scene, "sign_in", "done")
        await at(scene, "sign_in")
        await asyncio.sleep(0.3)
        scene.platform.lists, scene.platform.data_script = True, ""
        scene.platform.sign_in()
        await until(lambda: scene.window.state()["last_read_at"], "the numbers")
        assert [[one["body"] for one in got] for got in scene.taken] == [[READ]]

    async def test_half_a_character_does_not_lose_the_numbers(self, scene):
        scene.platform.numbers = [{"title": "cut \ud83d \U0001f600", "read_count": 1, "like_count": 1}]
        await scene.window.open("read")
        await until(lambda: scene.window.state()["last_read_at"], "the numbers")
        (row,) = scene.taken[0][0]["body"]["note_infos"]
        assert row["title"] == "cut ? \U0001f600"

    async def test_a_body_too_large_is_left_out(self, scene):
        scene.platform.numbers = "x" * 2_100_000
        await scene.window.open("read")
        await until(lambda: scene.window.state()["error"], "the error")
        assert scene.taken == []

    @pytest.mark.parametrize("host", ["creator.example", "7.0.0.1"])     # the second is only its ending
    async def test_other_hosts_are_not_heard(self, scene, host):
        scene.store.platform.hosts = (host,)
        await scene.window.open("read")
        await until(lambda: scene.window.state()["error"], "the error")
        assert scene.taken == []

    async def test_an_upload_reads_first_once_something_is_published(self, scene):
        scene.store._notes["b"]["state"] = "published"
        await filled_upload(scene)
        await until(lambda: scene.taken, "the numbers")
        assert scene.platform.visits.index("/statistics/data-analysis") < scene.platform.visits.index("/publish/publish")


# ── without a browser ─────────────────────────────────────────────────────

class TestNotStarted:
    @pytest.fixture()
    def window(self, tmp_path, data):
        store = Store(tmp_path / "notes", 9, a=_note("a"))
        (store.note_dir("a") / "pages").mkdir(parents=True)
        (store.note_dir("a") / "pages/01.png").write_bytes(b"png")
        return win.Window(store)

    async def test_without_chrome(self, window, monkeypatch):
        monkeypatch.setattr(win, "find_chrome", lambda: None)
        await window.open("upload", "a")
        await until(lambda: not window.state()["open"], "the end")
        assert window.state()["error"] == {"code": "no_chrome", "params": {}}
        assert window._store.note("a")["state"] == "ready"

    async def test_asked_while_a_failed_start_still_ends_the_next_one_starts(self, window, monkeypatch):
        """The old thread has said its error and still runs for a moment."""
        monkeypatch.setattr(win, "find_chrome", lambda: None)
        ended, hold, first = window._ended, threading.Event(), []

        def slow(failed):
            ended(failed)
            if not first:
                first.append(1)
                window._lock.release()          # what the end of the `with` does, a moment earlier
                hold.wait(5)
                window._lock.acquire()
        monkeypatch.setattr(window, "_ended", slow)
        await window.open("home")
        await until(lambda: first, "the first end")
        await window.open("home")
        await until(lambda: not window.state()["open"], "the end of the second")
        hold.set()
        assert window._busy is False

    async def test_a_second_ask_while_the_numbers_are_taken_is_no_error(self, window, taken, monkeypatch):
        go = asyncio.Event()
        answers = [{"notes": 1}, {"error": "page_changed"}]

        async def slow(store, payloads):
            await go.wait()
            return answers.pop(0)
        sys.modules["bot_plugins.publishing.service"].on_payloads = slow
        window._loop = asyncio.get_running_loop()
        window._job = window._asked_read = 1
        for event in A_READ:
            window._on(event)
        assert (await window.open("read"))["error"] is None
        go.set()
        await until(lambda: window.state()["last_read_at"], "the numbers")
        assert window.state()["error"] is None

        go.clear()
        for event in A_READ:
            window._on(event)
        window._job = 2                         # an upload began meanwhile: the error is not its
        go.set()
        await until(lambda: window._reads["failed"], "the failed read")
        assert window.state()["error"] is None
        assert (await window.open("read"))["error"] == {"code": "page_changed", "params": {}}

    async def test_numbers_go_on_when_the_folder_cannot_be_written(self, window, taken, monkeypatch):
        def full(*_):
            raise OSError("no space")
        monkeypatch.setattr(win, "_write", full)
        window._loop, window._job, window._asked_read = asyncio.get_running_loop(), 1, 1
        for event in A_READ:
            window._on(event)
        await until(lambda: window.state()["last_read_at"], "the numbers")
        assert taken == [[{"url": "u", "fields": FIELDS, "body": READ}]]
        window._set(error={"code": "closed_early", "params": {}})      # an upload's, from before
        assert (await window.open("read"))["error"] is None

    async def test_a_late_not_now_leaves_a_newer_upload_alone(self, window):
        window._store._notes["a"]["state"] = "uploading"
        window._set(open=True, note_id="a", **{"for": "upload"})
        window._busy = True
        await window.leave("a")
        assert window._busy and window.state()["note_id"] == "a"

    async def test_without_the_runtime(self, window, monkeypatch):
        def none(**_):
            raise runtime.RuntimeUnavailable("no network")
        monkeypatch.setattr(win, "find_chrome", lambda: Path("/chrome"))
        monkeypatch.setattr(runtime, "ensure", none)
        await window.open("upload", "a")
        await until(lambda: not window.state()["open"], "the end")
        assert window.state()["error"] == {"code": "runtime_missing", "params": {"detail": "no network"}}
        assert window._store.note("a")["state"] == "ready"

    async def test_a_note_without_files_or_not_ready_starts_nothing(self, window):
        window._store._notes["a"]["state"] = "published"
        with pytest.raises(ValueError):
            await window.open("upload", "a")
        (window._store.note_dir("a") / "pages/01.png").unlink()
        window._store._notes["a"]["state"] = "ready"
        with pytest.raises(FileNotFoundError):
            await window.open("upload", "a")
        assert window.state()["open"] is False and window._thread is None
        assert window._store.note("a")["state"] == "ready"

    def test_the_installed_chrome_is_the_person_s_own_and_in_sight(self, monkeypatch, tmp_path):
        monkeypatch.setattr(win, "find_chrome", lambda: Path("/chrome"))
        assert win._launch() == {"executable": "/chrome", "headless": False, "args": [], "tempo": 1}

    @pytest.mark.parametrize("system,where", [
        ("darwin", "Applications/Google Chrome.app/Contents/MacOS/Google Chrome"),
        ("win32", "local/Google/Chrome/Application/chrome.exe"),
        ("linux", "bin/google-chrome")])
    def test_chrome_is_found_on_each_system(self, monkeypatch, tmp_path, system, where):
        real = Path.is_file         # an installed Chrome of this machine does not count
        monkeypatch.setattr(Path, "is_file", lambda self: self.is_relative_to(tmp_path) and real(self))
        monkeypatch.setattr(win.sys, "platform", system)
        monkeypatch.setattr(Path, "home", lambda: tmp_path)
        for name in ("PROGRAMFILES", "PROGRAMFILES(X86)"):
            monkeypatch.delenv(name, raising=False)
        monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
        monkeypatch.setenv("PATH", str(tmp_path / "bin"))
        assert win.find_chrome() is None
        chrome = tmp_path / where
        chrome.parent.mkdir(parents=True)
        chrome.write_text("#!/bin/sh\n")
        chrome.chmod(0o755)
        assert win.find_chrome() == chrome

    def test_one_window_per_platform(self, window, monkeypatch):
        monkeypatch.setattr(win, "_windows", {})
        assert win.of(window._store) is win.of(window._store)
