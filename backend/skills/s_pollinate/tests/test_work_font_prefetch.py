"""The font cache fetches a stylesheet's font files concurrently and keeps each finished one.

A deck linking several web-font families (CJK ones need hundreds of files) must finish its
first render, and a render killed part way (a time cap) must leave what it fetched so the
next one fetches only the rest. These tests serve a stylesheet and its font files from a
real HTTP server on this machine (the address check, which refuses loopback, is switched
off: what is tested is the fetch, not the check), so ``http_get`` runs as in production.

* many slow files finish in a fraction of the time one at a time would take;
* a render killed (SIGKILL) mid-fetch keeps every finished file; the next fetches the rest;
* a download cut off before its Content-Length is never stored or used;
* a file that fails is named in the error, and the files finished before it are kept;
* two renders in separate processes fetching the same stylesheet both succeed;
* a deck's first render with many slow font files finishes within its limit (Chromium).
"""
from __future__ import annotations

import http.server
import json
import os
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from test_work_common import FONT, SCRIPTS, need_browser, work_render  # noqa: E402


def body_of(name: str) -> bytes:
    return (f"font {name} ".encode() * 600)[:6000]


class FontServer:
    """A stylesheet at /css naming ``n`` font files /f/NNN.ttf, each sent after ``delay`` s.

    ``stall``: names whose body stops half way until the server closes (a download in
    flight); ``short``: names sent with a Content-Length larger than the body, then the
    connection closes; ``missing``: names answered 404. ``started`` and ``served`` list the
    font files asked for and the ones sent whole, in order.
    """

    def __init__(self, n: int, delay: float = 0.0, body=body_of):
        self.n, self.delay, self.body = n, delay, body
        self.stall, self.short, self.missing = set(), set(), set()
        self.started, self.served = [], []
        self.lock = threading.Lock()
        self.release = threading.Event()
        server = self

        class Handler(http.server.BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, *args):
                pass

            def do_GET(self):
                if self.path == "/css":
                    css = "".join(
                        f"@font-face{{font-family:'Prefetch Test';src:url(/f/{i:03d}.ttf) format('truetype');"
                        f"unicode-range:U+{0x4E00 + i:04X}}}\n" for i in range(server.n)).encode()
                    self._send(css, "text/css")
                    return
                name = self.path.rsplit("/", 1)[-1]
                with server.lock:
                    server.started.append(name)
                if name in server.missing:
                    self.send_response(404)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                time.sleep(server.delay)
                data = server.body(name)
                if name in server.stall or name in server.short:
                    self.send_response(200)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data[: len(data) // 2])
                    self.wfile.flush()
                    if name in server.stall:
                        server.release.wait(60)
                    self.close_connection = True
                    return
                self._send(data, "font/ttf")
                with server.lock:
                    server.served.append(name)

            def _send(self, data, ctype):
                self.send_response(200)
                self.send_header("Content-Type", ctype)
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

        self.httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.httpd.daemon_threads = True
        self.url = f"http://127.0.0.1:{self.httpd.server_address[1]}"
        self.css_url = self.url + "/css"
        threading.Thread(target=self.httpd.serve_forever, daemon=True).start()

    def file_url(self, i: int) -> str:
        return f"{self.url}/f/{i:03d}.ttf"

    def names(self) -> list:
        return [f"{i:03d}.ttf" for i in range(self.n)]

    def close(self):
        self.release.set()
        self.httpd.shutdown()
        self.httpd.server_close()


@pytest.fixture
def cache(tmp_path, monkeypatch):
    path = tmp_path / "font-cache"
    monkeypatch.setenv("POLLINATE_FONT_CACHE", str(path))
    monkeypatch.setattr(work_render, "validate_url", lambda url: None)
    return path


@pytest.fixture
def servers():
    made = []

    def make(*args, **kw):
        s = FontServer(*args, **kw)
        made.append(s)
        return s

    yield make
    for s in made:
        s.close()


def stored_names(srv: FontServer) -> set:
    """The font files of the server that are in the per-file store under their final name."""
    return {f"{i:03d}.ttf" for i in range(srv.n) if work_render._store_path(srv.file_url(i)).is_file()}


def assert_entry_complete(css_path: Path, srv: FontServer) -> None:
    source = json.loads((css_path.parent / "source.json").read_text())
    assert len(source["files"]) == srv.n
    for i in range(srv.n):
        name = source["files"][srv.file_url(i)]
        assert (css_path.parent / name).read_bytes() == srv.body(f"{i:03d}.ttf")
        assert f'url("{name}")' in css_path.read_text()


# Runs cached_remote_css in its own process (the address check off, as in the fixture).
CHILD = r"""
import sys
sys.path.insert(0, sys.argv[1])
import work_render
work_render.validate_url = lambda url: None
print(work_render.cached_remote_css(sys.argv[2]), flush=True)
"""


def child(srv: FontServer, cache_dir: Path) -> subprocess.Popen:
    env = dict(os.environ, POLLINATE_FONT_CACHE=str(cache_dir))
    return subprocess.Popen([sys.executable, "-c", CHILD, str(SCRIPTS), srv.css_url],
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True, env=env)


def test_many_slow_files_fetch_concurrently(cache, servers, capsys):
    """40 files of 0.25 s each: 10 s one at a time, about 1.3 s eight at a time."""
    srv = servers(40, delay=0.25)
    start = time.monotonic()
    css_path = work_render.cached_remote_css(srv.css_url)
    took = time.monotonic() - start
    assert took < 5, f"fetching 40 slow files took {took:.1f}s"
    assert_entry_complete(css_path, srv)
    assert sorted(srv.started) == srv.names()          # each file asked for once
    err = capsys.readouterr().err
    assert err.count("work_render: fetching 40 font files of") == 1
    assert "(0 already in the cache)" in err
    srv.started.clear()
    assert work_render.cached_remote_css(srv.css_url) == css_path and srv.started == []


def test_killed_run_keeps_finished_files_and_next_run_fetches_the_rest(cache, servers):
    """A render killed (SIGKILL) while one file is half sent keeps every finished file
    under its final name, never the half one; the next run asks only for the others."""
    srv = servers(40, delay=0.2)
    srv.stall.add("039.ttf")
    proc = child(srv, cache)
    try:
        deadline = time.monotonic() + 30
        while len(stored_names(srv)) < 20 and time.monotonic() < deadline:
            time.sleep(0.05)
        assert "039.ttf" in srv.started or len(stored_names(srv)) >= 20
    finally:
        os.kill(proc.pid, signal.SIGKILL)
        proc.wait(10)
    kept = stored_names(srv)
    assert len(kept) >= 20
    assert "039.ttf" not in kept                       # the half-sent file has no final name
    for name in kept:                                  # every kept file is whole
        assert work_render._store_path(f"{srv.url}/f/{name}").read_bytes() == srv.body(name)
    assert not list(cache.glob("*/style.css"))         # no entry without all its files

    srv.stall.clear()
    asked_before = len(srv.started)
    css_path = work_render.cached_remote_css(srv.css_url)
    again = srv.started[asked_before:]
    assert sorted(again) == sorted(set(srv.names()) - kept)
    assert_entry_complete(css_path, srv)


def test_short_body_is_never_stored(cache, servers):
    """A body cut off before its Content-Length is an error naming the file; it is not
    kept, and the stylesheet entry is not made."""
    srv = servers(6)
    srv.short.add("003.ttf")
    with pytest.raises(work_render.FetchError) as exc:
        work_render.cached_remote_css(srv.css_url)
    assert srv.file_url(3) in str(exc.value) and "cut off" in str(exc.value)
    assert not work_render._store_path(srv.file_url(3)).exists()
    assert not list(cache.glob("*/style.css"))
    srv.short.clear()
    assert_entry_complete(work_render.cached_remote_css(srv.css_url), srv)


def test_failed_file_is_named_and_others_kept(cache, servers):
    srv = servers(12)
    srv.missing.add("005.ttf")
    with pytest.raises(work_render.FetchError) as exc:
        work_render.cached_remote_css(srv.css_url)
    msg = str(exc.value)
    assert srv.file_url(5) in msg and srv.css_url in msg and "next render fetches only the rest" in msg
    time.sleep(0.3)                                    # downloads still running end on their own
    kept = stored_names(srv)
    assert kept and kept == set(srv.started) - {"005.ttf"}   # no file was started after the failure
    assert not list(cache.glob("*/style.css"))
    srv.missing.clear()
    asked_before = len(srv.started)
    assert_entry_complete(work_render.cached_remote_css(srv.css_url), srv)
    assert sorted(srv.started[asked_before:]) == sorted(set(srv.names()) - kept)


def test_file_deadline_ends_a_dripping_download(cache, servers, monkeypatch):
    """The socket timeout alone never ends a server that keeps sending a little: the
    per-file wall clock does, and the error names the file."""
    monkeypatch.setattr(work_render, "FONT_FILE_DEADLINE_S", 0.5)
    monkeypatch.setattr(work_render, "_READ_CHUNK", 100)

    def drip(name):
        return b"x" * 4000

    srv = servers(1, body=drip)
    orig = srv.httpd.RequestHandlerClass.do_GET

    def slow_get(handler):
        if handler.path.endswith(".ttf"):
            handler.send_response(200)
            handler.send_header("Content-Length", "4000")
            handler.end_headers()
            for _ in range(40):
                handler.wfile.write(b"x" * 100)
                handler.wfile.flush()
                time.sleep(0.05)
            return
        orig(handler)

    monkeypatch.setattr(srv.httpd.RequestHandlerClass, "do_GET", slow_get)
    start = time.monotonic()
    with pytest.raises(work_render.FetchError) as exc:
        work_render.cached_remote_css(srv.css_url)
    assert time.monotonic() - start < 1.8
    assert srv.file_url(0) in str(exc.value) and "did not finish" in str(exc.value)


def test_two_concurrent_renders_share_the_stylesheet(cache, servers):
    srv = servers(30, delay=0.1)
    procs = [child(srv, cache), child(srv, cache)]
    outs = []
    for p in procs:
        out, err = p.communicate(timeout=60)
        assert p.returncode == 0, err
        outs.append(out.strip())
    assert outs[0] == outs[1]
    assert_entry_complete(Path(outs[0]), srv)
    assert all(srv.started.count(n) <= 2 for n in srv.names())
    assert not list(cache.glob(".tmp-*")) and not list((cache / "files").glob(".tmp-*"))


def test_first_render_with_many_slow_fonts_finishes_within_its_limit(cache, servers, tmp_path):
    """A deck linking a stylesheet of 24 font files that take 1 s each renders in well
    under the 24 s one at a time would take, with the font in use."""
    need_browser()
    srv = servers(24, delay=1.0, body=lambda name: FONT)
    src = tmp_path / "deck"
    src.mkdir()
    (src / "deck.html").write_text(
        f'<html><head><link rel="stylesheet" href="{srv.css_url}">'
        "<style>body{margin:0}section{width:320px;height:180px;background:#fff;"
        "font:40px 'Prefetch Test',sans-serif}</style></head>"
        "<body><section data-slide-id=\"a\">一丁丂</section></body></html>", encoding="utf-8")
    start = time.monotonic()
    res = work_render.render(src, "deck.html", "deck", {"w": 320, "h": 180}, tmp_path / "out", None, ["png"])
    took = time.monotonic() - start
    fails = [f for f in res["findings"] if f["level"] == "fail"]
    assert fails == [], fails
    assert took < 16, f"the first render took {took:.1f}s"
    assert sorted(srv.started) == srv.names()


def test_write_cut_off_leaves_no_file(cache, servers, monkeypatch):
    """A file whose write stops half way (a full disk, a crash) never appears under its
    final name, so no stylesheet entry can use it."""
    srv = servers(1)                # one file: no other download is still running at the end
    real_fdopen = os.fdopen

    class HalfWriter:
        def __init__(self, fh):
            self.fh = fh

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            self.fh.close()
            return False

        def write(self, data):
            self.fh.write(data[: len(data) // 2])
            raise OSError(28, "No space left on device")

    def fdopen(fd, mode="r", *a, **k):
        fh = real_fdopen(fd, mode, *a, **k)
        return HalfWriter(fh) if mode == "wb" else fh

    monkeypatch.setattr(work_render.os, "fdopen", fdopen)
    with pytest.raises(work_render.FetchError):
        work_render.cached_remote_css(srv.css_url)
    monkeypatch.setattr(work_render.os, "fdopen", real_fdopen)
    assert stored_names(srv) == set()
    assert not list(cache.glob("*/style.css"))
    assert not list((cache / "files").glob(".tmp-*"))
    assert_entry_complete(work_render.cached_remote_css(srv.css_url), srv)


def test_total_limit_ends_a_stalled_stylesheet(cache, servers, monkeypatch):
    """All the files of one stylesheet share a wall clock: a file that stalls ends the fetch
    at that limit, naming the file, and the files already done are kept."""
    monkeypatch.setattr(work_render, "FONT_FETCH_TOTAL_S", 1.0)
    srv = servers(5)
    srv.stall.add("002.ttf")
    start = time.monotonic()
    with pytest.raises(work_render.FetchError) as exc:
        work_render.cached_remote_css(srv.css_url)
    assert time.monotonic() - start < 5
    assert "did not finish in" in str(exc.value) and srv.file_url(2) in str(exc.value)
    assert stored_names(srv) == set(srv.names()) - {"002.ttf"}


# Runs cached_remote_css with a 1 s total limit and reports how long the process took to end.
CHILD_LIMIT = r"""
import sys, time
sys.path.insert(0, sys.argv[1])
import work_render
work_render.validate_url = lambda url: None
work_render.FONT_FETCH_TOTAL_S = 1.0
try:
    work_render.cached_remote_css(sys.argv[2])
except work_render.FetchError as exc:
    print("FetchError", exc, flush=True)
"""


def test_process_ends_soon_after_the_limit(cache, servers):
    """A download still hanging when the fetch gives up does not keep the render's process
    alive: it ends right after its error, not when the stalled download times out."""
    srv = servers(3)
    srv.stall.add("001.ttf")
    env = dict(os.environ, POLLINATE_FONT_CACHE=str(cache))
    start = time.monotonic()
    proc = subprocess.run([sys.executable, "-c", CHILD_LIMIT, str(SCRIPTS), srv.css_url],
                          capture_output=True, text=True, env=env, timeout=60)
    took = time.monotonic() - start
    assert "FetchError" in proc.stdout and "did not finish" in proc.stdout, proc.stderr
    assert took < 8, f"the process took {took:.1f}s to end"
