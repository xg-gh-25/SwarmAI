"""The page scripts of the Canvas preview (core/canvas_page, GET /workspace/file/raw?canvas=).

Methodology: the raw route over a TestClient on a tmp workspace. What the scripts DO in a page
is checked in real browsers (the Feature Map walks canvas-comments-one-message and
canvas-page-failed), and in desktop/src/components/file-viewer/__tests__/ (htmlPage.test.ts, the
app's side of the messages; pageLoad.test.ts, load.js).

Questions: are the bytes the file's own without the parameter, and the file untouched with it;
does load.js come before every script of the page, never before its doctype nor inside a tag or
a comment, and page.js last whatever the page's text says; do the sandbox headers stay; does a
page that is not HTML stay as it is; do the scripts name only the App's origins, by one check.
"""
import asyncio
import re

import pytest

from core import canvas_page
from tests.test_workspace_raw_media_size import _client

RAW = "/api/workspace/file/raw"
PAGES = {
    "with a body end": b"<html><body><p>one</p></body></html>\n",
    "without one": b"<p>one\r\n",
    "that says </body> in a script": b"<body><p>one</p><script>var s = '</body></html>';</script><p>two</p>",
    "with bytes that are no UTF-8": b"<p>caf\xe9</p>",
}


def _taken_out(served: bytes) -> "tuple[list[bytes], bytes]":
    """The two scripts of ours, and what is left of the page without them."""
    ours = re.findall(rb'<script data-app="[^"<>]*">.*?</script>|\n<script data-app="[^"<>]*">.*?</script>\n', served, re.S)
    assert len(ours) == 2
    ours[1] = b"\n" + ours[1] + b"\n" if not ours[1].startswith(b"\n") else ours[1]
    return ours, served.replace(ours[0], b"", 1)[: -len(ours[1])]


@pytest.fixture
def client(tmp_path, monkeypatch):
    from routers import workspace_api
    c = _client(tmp_path, monkeypatch)
    monkeypatch.setattr(workspace_api, "MAX_PREVIEW_SIZE", 1000)
    return c


@pytest.mark.parametrize("page", PAGES.values(), ids=PAGES)
def test_the_scripts_are_there_only_when_asked_for_and_the_page_is_whole(client, tmp_path, page):
    f = tmp_path / "a.html"
    f.write_bytes(page)
    plain = client.get(RAW, params={"path": "a.html"})
    assert plain.content == page
    asked = client.get(RAW, params={"path": "a.html", "canvas": "abcdef0123456789"})
    assert asked.status_code == 200
    (start, end), rest = _taken_out(asked.content)
    assert rest == page                                          # nothing of it is changed or missing
    assert asked.content.endswith(end)
    for added in (start.decode("ascii"), end.decode("ascii")):
        assert added.count("</script") == 1 and "<!--" not in added  # nothing in it ends or hides it early
        assert "abcdef0123456789" not in added                       # the request puts nothing in the page
    assert f.read_bytes() == page
    for header in ("content-security-policy", "x-content-type-options"):
        assert asked.headers[header] == plain.headers[header]
    assert asked.headers["content-security-policy"] == "sandbox allow-scripts allow-popups"
    assert asked.headers["cache-control"] == "no-store"
    assert asked.headers["referrer-policy"] == "strict-origin"   # its address has the load's number
    assert "etag" not in asked.headers and "last-modified" not in asked.headers


@pytest.mark.parametrize("bom,encoding", [(b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be")])
def test_a_utf16_page_gets_it_in_its_own_encoding(bom, encoding):
    page = bom + "<p>é</p>".encode(encoding)
    out = canvas_page.with_script(page)
    assert out.startswith(bom)
    text = out[2:].decode(encoding)
    assert text.count("<script data-app=") == 2 and "<p>é</p>\n<script" in text
    assert text.startswith("<script data-app=")


@pytest.mark.parametrize("before,after", [
    ("<!doctype html><html lang=en><head>", "<meta charset=utf-8><script>x()</script>"),
    ("<!DOCTYPE html>\n<!-- <head> -->\n<HTML data-a='>' data-b = \"<head>\">\n<Head class=x\n>", "<title>a</title>"),
    ("\ufeff<?xml version='1.0'?>\n<!doctype html>\n", "<script>x()</script>"),
    ("<!doctype html>\n<html>\n", "<body><header>a</header>"),          # a <header> is no <head>
    ("<!--><!---><!-- a --!><html><head>", "<script>x()</script><!-- b -->"),
    ("", "words <html><head>"),
    ("", "<!-- a comment that never ends <html><head>"),
    ("", "<html lang=en"),
    # as the parser reads them: a `=` that no name comes before begins a name, so its quote is none
    ('<html a="x"=">', '<script>x()</script><!-- "> -->'),
    ("<html a = 'x>'b=\">\"/c d=e\"f = ><head a=>", "<title>a</title>"),
    ("", '<html a="never closed><head><script>x()</script>'),
])
def test_the_first_script_is_the_first_thing_in_the_head(before, after):
    """Before a doctype it would change how the page is laid out; in a comment it would not run."""
    out = canvas_page.with_script((before + after).encode()).decode()
    assert out.startswith(before + "<script data-app=")
    assert out.index("</script>" + after) < out.rindex("<script data-app=")


@pytest.mark.parametrize("bom,encoding", [(b"\xff\xfe", "utf-16-le"), (b"\xfe\xff", "utf-16-be")])
def test_half_a_character_moves_nothing(bom, encoding, monkeypatch):
    before, after = '<!-- \ud800 --><html lang="\udc00\U0001f600"><head>', "<p>\U0001f600"
    for tail in (b"", b"x"):                       # also a file of an odd number of bytes
        out = canvas_page.with_script(bom + (before + after).encode(encoding, "surrogatepass") + tail)
        assert out.startswith(bom + (before + "<script data-app=").encode(encoding, "surrogatepass"))
    monkeypatch.setattr(canvas_page, "_LOOKED_AT", 8)   # the last pair it looks at is cut in two
    assert canvas_page.with_script(bom + "   \U0001f600".encode(encoding))[2:].decode(encoding).startswith("   <script")


def test_a_start_made_to_be_slow_is_read_once():
    import time
    began = time.perf_counter()
    for page in (b"<html " + b'=""' * 300_000, b"<!--" * 250_000, b"<!--a-->" * 120_000, b"<html " + b'="' * 400_000,
                 b"<html " + b"a " * 400_000, b"<html " + b'a="" ' * 200_000, b"<html a" + b" " * 900_000):
        assert canvas_page.with_script(page).count(b"<script data-app=") == 2
    assert time.perf_counter() - began < 5          # tried in every way there is, it would take years


def test_both_scripts_ask_the_same_way_whether_the_app_is_there():
    """The check is written in each of them: they come apart in the page, and share nothing in it."""
    def check(name):
        text = canvas_page._script(name)
        return text[text.index("  var me = document.currentScript;"):text.index("  if (!nonce || !ok) return;")]
    assert check("load.js") == check("page.js")


@pytest.mark.parametrize("name,data", [
    ("a.svg", b"<svg xmlns='http://www.w3.org/2000/svg'/>"), ("a.xhtml", b"<html xmlns='http://www.w3.org/1999/xhtml'/>"),
    ("a.md", b"# one\n"), ("a.png", b"\x89PNG")])
def test_other_types_stay_as_they_are(client, tmp_path, name, data):
    (tmp_path / name).write_bytes(data)
    assert client.get(RAW, params={"path": name, "canvas": "abcdef0123456789"}).content == data


def test_a_page_past_the_size_cap_is_refused_with_it_too(client, tmp_path):
    (tmp_path / "big.html").write_bytes(b"x" * 1001)
    assert client.get(RAW, params={"path": "big.html", "canvas": "abcdef0123456789"}).status_code == 413


@pytest.mark.parametrize("mode,own", [("daemon", False), ("hive", True)])
def test_it_names_the_apps_origins_and_no_others(monkeypatch, mode, own):
    """A website that frames a local page must not learn it from the script."""
    from config import settings
    monkeypatch.setenv("SWARMAI_MODE", mode)
    monkeypatch.setattr(settings, "debug", False)
    monkeypatch.setattr(settings, "cors_origins", ["tauri://localhost", 'https://x"><b>', "null", ""])
    names = re.findall(r'<script data-app="([^"]*)"', canvas_page.with_script(b"").decode())
    assert len(names) == 2 and names[0] == names[1]
    listed = names[0].split()
    assert listed[0] == "tauri://localhost" and "&quot;" in listed[1]
    assert ("self" in listed) is own and "*" not in listed
    assert "null" not in listed                                 # every sandboxed frame has that one


def test_a_large_page_comes_whole_with_its_length(client, tmp_path, monkeypatch):
    from routers import workspace_api
    monkeypatch.setattr(workspace_api, "MAX_PREVIEW_SIZE", 10_000_000)
    monkeypatch.setattr(canvas_page, "PART_PAUSE_S", 0)
    page = b"<!doctype html><p>" + b"x" * 450_000
    (tmp_path / "large.html").write_bytes(page)
    asked = client.get(RAW, params={"path": "large.html", "canvas": "abcdef0123456789"})
    assert asked.content == canvas_page.with_script(page)
    assert int(asked.headers["content-length"]) == len(asked.content)


@pytest.mark.parametrize("size,parts", [(0, [0]), (3, [3]), (200_000, [200_000]), (450_000, [200_000, 200_000, 50_000])])
def test_the_browser_gets_time_to_lay_out_each_part(monkeypatch, size, parts):
    """A page that came at once is laid out at once, and the app waits for it."""
    pauses = []

    async def sent():
        async def pause(seconds):
            pauses.append(seconds)
        monkeypatch.setattr(canvas_page.asyncio, "sleep", pause)
        return [len(p) async for p in canvas_page.in_parts(b"x" * size)]
    assert asyncio.run(sent()) == parts
    assert pauses == [canvas_page.PART_PAUSE_S] * (len(parts) - 1)


def test_a_page_of_many_megabytes_does_not_wait_longer_for_its_size(monkeypatch):
    async def no_wait(_s: float) -> None:
        return None
    monkeypatch.setattr(canvas_page.asyncio, "sleep", no_wait)
    page = bytes(range(256)) * 100_000                          # 25 MB

    async def sent() -> list[bytes]:
        return [p async for p in canvas_page.in_parts(page)]
    parts = asyncio.run(sent())
    assert len(parts) <= canvas_page.MOST_PARTS
    assert b"".join(parts) == page
