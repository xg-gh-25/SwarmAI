"""The page script of the Canvas preview (core/canvas_page, GET /workspace/file/raw?canvas=).

Methodology: the raw route over a TestClient on a tmp workspace. What the script DOES in a page
is checked in real browsers (the Feature Map walk canvas-comments-in-one-message) and, for the
app's side of the messages, in desktop/src/components/file-viewer/__tests__/htmlPage.test.ts.

Questions: are the bytes the file's own without the parameter, and the file untouched with it;
does the script come last whatever the page's text says; do the sandbox headers stay; does a
page that is not HTML stay as it is; does the script name only the App's origins.
"""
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


@pytest.fixture
def client(tmp_path, monkeypatch):
    from routers import workspace_api
    c = _client(tmp_path, monkeypatch)
    monkeypatch.setattr(workspace_api, "MAX_PREVIEW_SIZE", 1000)
    return c


@pytest.mark.parametrize("page", PAGES.values(), ids=PAGES)
def test_the_script_comes_after_the_page_and_only_when_asked_for(client, tmp_path, page):
    f = tmp_path / "a.html"
    f.write_bytes(page)
    plain = client.get(RAW, params={"path": "a.html"})
    assert plain.content == page
    asked = client.get(RAW, params={"path": "a.html", "canvas": "abcdef0123456789"})
    assert asked.status_code == 200
    assert asked.content.startswith(page)                       # nothing before it, nothing inside it
    added = asked.content[len(page):].decode("ascii")
    assert re.fullmatch(r'\n<script data-app="[^"<>]*">.*</script>\n', added, re.S)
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
    assert out.startswith(page)
    assert "<script data-app=" in out[2:].decode(encoding)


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
    listed = re.search(r'data-app="([^"]*)"', canvas_page.with_script(b"").decode()).group(1).split()
    assert listed[0] == "tauri://localhost" and "&quot;" in listed[1]
    assert ("self" in listed) is own and "*" not in listed
    assert "null" not in listed                                 # every sandboxed frame has that one
