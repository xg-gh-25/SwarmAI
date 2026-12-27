"""GET /artifacts/thumb: the picture of one output (core/artifact_thumbs).

What is tested: which paths are answered at all; the picture itself (size, crop, orientation,
transparency, first frame, the pixel limit); how pictures and failures are kept (hit, changed
file, bound, one job for many requests, 202 then 200, ETag); the tools it may lack; the ffmpeg
command; and how an HTML output is run.

Method: the real route over ASGI on a temporary workspace and app data folder (conftest pins
SWARM_DATA_DIR per test), with real Pillow. The page driver is tested twice:

- ``TestPageDriver`` runs the real driver program on Node with a stand-in Playwright, which
  records what it is launched with and puts requests to the driver's filter. No browser.
- ``TestRealBrowser`` runs hostile pages in the pinned Chromium against listeners of its own,
  when this machine has it: installed by the product before, or named by THUMBS_TEST_BROWSER
  (a runtime folder; conftest drops every SWARM_* variable). Nothing here installs it.
  THUMBS_TEST_FFMPEG names a folder with ffmpeg and ffprobe the same way.
"""
from __future__ import annotations

import asyncio
import io
import json
import os
import shutil
import signal
import socket
import subprocess
import threading
import time
from pathlib import Path

import httpx
import psutil
import pytest
from fastapi import FastAPI
from httpx import ASGITransport
from PIL import Image

from core import artifact_thumbs as thumbs
from core import media_tools
from core.feature_map import runtime
from core.product_registry import ProductRegistry

RED, BLUE, WHITE = (255, 0, 0), (0, 0, 255), (255, 255, 255)


@pytest.fixture(autouse=True)
def _fresh_module(monkeypatch):
    monkeypatch.setattr(thumbs, "_said", set())
    monkeypatch.setattr(thumbs, "_browser_rest", {"until": 0.0})
    monkeypatch.setattr(thumbs, "_asks", {})
    yield
    assert not thumbs._making, "a job outlived its test"


@pytest.fixture()
def ws(tmp_path, monkeypatch) -> Path:
    import routers.artifacts as art
    root = tmp_path / "ws"
    root.mkdir()

    async def _ws() -> str:
        return str(root)

    monkeypatch.setattr(art, "_get_workspace_path", _ws)
    return root


def register(ws: Path, *paths: str) -> None:
    """Rows written straight into the store, whatever the path: the route's own checks are tested."""
    store = ws / ".artifacts" / "products.json"
    store.parent.mkdir(exist_ok=True)
    store.write_text(json.dumps({"version": 1, "products": [
        {"path": p, "role": "Deliverables", "kind": "doc", "gitignored": False,
         "first_produced": "2026-12-27T00:00:00+00:00", "last_touched": "2026-12-27T00:00:00+00:00"}
        for p in paths]}), encoding="utf-8")


def client() -> httpx.AsyncClient:
    import routers.artifacts as art
    app = FastAPI()
    app.include_router(art.router)
    return httpx.AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def get(path: str, headers: dict | None = None) -> httpx.Response:
    async with client() as c:
        return await c.get("/artifacts/thumb", params={"path": path}, headers=headers or {})


async def settled(path: str, within: float = 60) -> httpx.Response:
    """Ask again while it is being made, as the page does."""
    until = time.monotonic() + within
    while True:
        r = await get(path)
        if r.status_code != 202 or time.monotonic() > until:
            return r
        assert r.content == b""
        await asyncio.sleep(0.05)


def png(size, color=RED, mode="RGB", **save) -> bytes:
    out = io.BytesIO()
    Image.new(mode, size, color).save(out, "PNG", **save)
    return out.getvalue()


def shown(r: httpx.Response) -> Image.Image:
    assert r.status_code == 200, (r.status_code, r.text)
    assert r.headers["content-type"] == "image/webp"
    im = Image.open(io.BytesIO(r.content))
    assert im.format == "WEBP"
    return im.convert("RGB")


def near(pixel, color, by=12) -> bool:
    return all(abs(a - b) <= by for a, b in zip(pixel, color))


def kept_files() -> list[str]:
    folder = thumbs._folder()
    return sorted(p.name for p in folder.iterdir() if p.is_file()) if folder.is_dir() else []


def counted(monkeypatch, name="_image"):
    """Count the calls of a maker (each one a picture really being made)."""
    calls, real = [], getattr(thumbs, name)

    def spy(source):
        calls.append(source)
        return real(source)

    monkeypatch.setattr(thumbs, name, spy)
    return calls


# ── which paths are answered ───────────────────────────────────────────────

class TestPaths:
    async def test_a_registered_image_has_a_picture(self, ws):
        (ws / "a.png").write_bytes(png((1280, 800)))
        register(ws, "a.png")
        assert shown(await settled("a.png")).size == (640, 400)

    async def test_an_unregistered_file_is_404(self, ws):
        (ws / "a.png").write_bytes(png((10, 10)))
        (ws / "b.png").write_bytes(png((10, 10)))
        register(ws, "a.png")
        for asked in ("b.png", "./a.png", "A.PNG", "", "gone.png"):
            r = await get(asked)
            assert (r.status_code, r.json()) == (404, {"detail": "product not found"}), asked

    async def test_a_path_out_of_the_workspace_is_404_even_when_registered(self, ws, tmp_path, monkeypatch):
        monkeypatch.setattr(Path, "home", classmethod(lambda cls: tmp_path))
        monkeypatch.setenv("HOME", str(tmp_path))
        (tmp_path / "out.png").write_bytes(png((10, 10)))
        (ws / "in.png").write_bytes(png((10, 10)))
        (ws / "sub").mkdir()
        bad = ["../out.png", "sub/../../out.png", "sub/../in.png", str(tmp_path / "out.png"),
               str(ws / "in.png"), "~/out.png", "~/ws/in.png", "gone.png", "sub"]
        register(ws, *bad)
        for asked in bad:
            r = await get(asked)
            assert (r.status_code, r.json()) == (404, {"detail": "product not found"}), asked

    async def test_a_symlink_that_leaves_the_workspace_is_404(self, ws, tmp_path):
        outside = tmp_path / "outside"
        outside.mkdir()
        (outside / "s.png").write_bytes(png((10, 10)))
        (ws / "link.png").symlink_to(outside / "s.png")
        (ws / "dir").symlink_to(outside)
        (ws / "real.png").write_bytes(png((10, 10)))
        (ws / "inner.png").symlink_to(ws / "real.png")
        register(ws, "link.png", "dir/s.png", "inner.png")
        assert (await settled("link.png")).status_code == 404
        assert (await settled("dir/s.png")).status_code == 404
        assert (await settled("inner.png")).status_code == 200      # one that stays inside is fine

    async def test_kinds_without_a_picture(self, ws):
        names = ["a.svg", "a.pdf", "a.docx", "a.pptx", "a.xlsx", "a.md", "a.txt", "a.csv", "a"]
        for n in names:
            (ws / n).write_text("<svg xmlns='http://www.w3.org/2000/svg'/>")
        register(ws, *names)
        for n in names:
            r = await get(n)
            assert (r.status_code, r.json()) == (404, {"detail": "no_picture"}), n
            assert r.headers["cache-control"] == "no-store"


# ── the picture ────────────────────────────────────────────────────────────

class TestImage:
    async def picture(self, ws, name, data) -> Image.Image:
        (ws / name).write_bytes(data)
        register(ws, name)
        return shown(await settled(name))

    async def test_a_tall_picture_shows_its_top(self, ws):
        im = Image.new("RGB", (1280, 5000), BLUE)
        im.paste(RED, (0, 0, 1280, 800))
        out = io.BytesIO()
        im.save(out, "PNG")
        got = await self.picture(ws, "tall.png", out.getvalue())
        assert got.size == (640, 400)
        assert near(got.getpixel((5, 5)), RED) and near(got.getpixel((320, 390)), RED)

    async def test_a_wide_picture_is_cut_to_its_middle(self, ws):
        im = Image.new("RGB", (4000, 500), BLUE)
        im.paste(RED, (1600, 0, 2400, 500))
        out = io.BytesIO()
        im.save(out, "PNG")
        got = await self.picture(ws, "wide.png", out.getvalue())
        assert got.size == (640, 400)
        assert near(got.getpixel((8, 200)), RED) and near(got.getpixel((630, 200)), RED)

    async def test_a_small_picture_is_not_enlarged(self, ws):
        assert (await self.picture(ws, "s.png", png((160, 100)))).size == (160, 100)
        assert (await self.picture(ws, "t.png", png((1, 1)))).size == (1, 1)

    async def test_exif_orientation_is_applied(self, ws):
        im = Image.new("RGB", (1600, 1000), BLUE)
        im.paste(RED, (0, 0, 800, 1000))            # the left half: the top once turned
        exif = Image.Exif()
        exif[0x0112] = 6
        out = io.BytesIO()
        im.save(out, "JPEG", exif=exif)
        got = await self.picture(ws, "p.jpg", out.getvalue())
        assert got.size == (640, 400)               # of a 1000x1600 picture
        assert near(got.getpixel((20, 200)), RED) and near(got.getpixel((620, 200)), RED)

    async def test_transparency_is_shown_on_white(self, ws):
        got = await self.picture(ws, "t.png", png((320, 200), (0, 0, 0, 0), "RGBA"))
        assert near(got.getpixel((10, 10)), WHITE)

    async def test_an_animation_shows_its_first_frame(self, ws):
        frames = [Image.new("RGB", (320, 200), c) for c in (RED, BLUE)]
        for name, fmt in (("a.gif", "GIF"), ("a.webp", "WEBP")):
            out = io.BytesIO()
            frames[0].save(out, fmt, save_all=True, append_images=frames[1:], duration=100)
            assert near((await self.picture(ws, name, out.getvalue())).getpixel((10, 10)), RED), name

    @pytest.mark.parametrize("mode,color,seen", [
        ("L", 128, (128,) * 3), ("LA", (128, 255), (128,) * 3), ("1", 1, WHITE), ("P", 0, (0, 0, 0)),
        ("I;16", 300, (1,) * 3), ("I;16", 30000, (117,) * 3), ("I;16", 65535, WHITE),
        ("CMYK", (0, 255, 255, 0), RED)])
    async def test_every_colour_mode_is_read(self, ws, mode, color, seen):
        out, name = io.BytesIO(), "m.jpg" if mode == "CMYK" else "m.png"
        Image.new(mode, (320, 200), color).save(out, "JPEG" if mode == "CMYK" else "PNG")
        assert near((await self.picture(ws, name, out.getvalue())).getpixel((9, 9)), seen, 4)

    async def test_an_image_past_the_pixel_limit_is_never_decoded(self, ws, monkeypatch):
        big = png((10_000, 5_100), 1, "1")          # a few kB on disk, 51 million pixels
        assert len(big) < 100_000
        (ws / "bomb.png").write_bytes(big)
        register(ws, "bomb.png")
        from PIL import ImageFile
        decoded = []
        real = ImageFile.ImageFile.load
        monkeypatch.setattr(ImageFile.ImageFile, "load", lambda im: decoded.append(im.size) or real(im))
        r = await settled("bomb.png")
        assert (r.status_code, r.json()) == (404, {"detail": "no_picture"})
        assert decoded == []

    async def test_an_image_past_the_byte_limit_has_none(self, ws, monkeypatch):
        monkeypatch.setattr(thumbs, "MAX_IMAGE_BYTES", 50)
        (ws / "a.png").write_bytes(png((320, 200)))
        register(ws, "a.png")
        assert (await settled("a.png")).status_code == 404

    async def test_only_the_format_the_name_says_is_decoded(self, ws):
        out = io.BytesIO()
        Image.new("RGB", (320, 200), RED).save(out, "TIFF")
        (ws / "really-a-tiff.png").write_bytes(out.getvalue())
        register(ws, "really-a-tiff.png")
        assert (await settled("really-a-tiff.png")).status_code == 404

    async def test_a_missing_codec_is_404_and_not_remembered(self, ws, monkeypatch, caplog):
        from PIL import features
        real = features.check
        monkeypatch.setattr(features, "check", lambda f: f != "avif" and real(f))
        (ws / "a.avif").write_bytes(b"x")
        (ws / "b.avif").write_bytes(b"x")
        register(ws, "a.avif", "b.avif")
        for _ in range(3):
            for n in ("a.avif", "b.avif"):
                assert (await settled(n)).status_code == 404
        assert kept_files() == []
        assert len([r for r in caplog.records if "avif" in r.getMessage()]) == 1


# ── kept pictures ──────────────────────────────────────────────────────────

class TestKept:
    async def test_a_picture_is_made_once(self, ws, monkeypatch):
        calls = counted(monkeypatch)
        (ws / "a.png").write_bytes(png((320, 200)))
        register(ws, "a.png")
        first, second = await settled("a.png"), await settled("a.png")
        assert first.content == second.content and first.headers["etag"] == second.headers["etag"]
        assert len(calls) == 1
        assert not (ws / "artifact_thumbs").exists() and thumbs._folder().parent != ws

    def test_a_picture_made_since_the_look_up_is_not_made_again(self, tmp_path, monkeypatch):
        (tmp_path / "a.png").write_bytes(png((320, 200)))
        calls = counted(monkeypatch)
        subject = thumbs._subject(tmp_path / "a.png")
        first, second = thumbs._make(subject), thumbs._make(subject)
        assert first.state == second.state == thumbs.READY and first.data == second.data
        assert len(calls) == 1

    async def test_a_changed_file_gets_a_new_picture_and_the_old_one_goes(self, ws):
        (ws / "a.png").write_bytes(png((320, 200), RED))
        (ws / "b.png").write_bytes(png((320, 200), RED))
        register(ws, "a.png", "b.png")
        old, other = await settled("a.png"), await settled("b.png")
        (ws / "a.png").write_bytes(png((320, 200), BLUE))
        os.utime(ws / "a.png", ns=(1, 1))
        new = await settled("a.png")
        assert near(shown(new).getpixel((5, 5)), BLUE)
        assert new.headers["etag"] != old.headers["etag"]
        assert kept_files() == sorted(r.headers["etag"].strip('"') + ".webp" for r in (new, other))

    async def test_same_size_and_another_mtime_is_another_state(self, ws):
        (ws / "a.png").write_bytes(png((320, 200)))
        register(ws, "a.png")
        first = await settled("a.png")
        os.utime(ws / "a.png", ns=(5, 5))
        assert (await settled("a.png")).headers["etag"] != first.headers["etag"]

    @pytest.mark.parametrize("limit", ["count", "bytes"])
    async def test_the_folder_is_bounded_and_the_least_used_goes_first(self, ws, monkeypatch, limit):
        names = [f"{i}.png" for i in range(4)]
        for n in names:
            (ws / n).write_bytes(png((320, 200)))
        register(ws, *names)
        etags = {}
        for i, n in enumerate(names[:3]):
            etags[n] = (await settled(n)).headers["etag"].strip('"')
            os.utime(thumbs._folder() / f"{etags[n]}.webp", (100 + i, 100 + i))
        assert (await settled("0.png")).status_code == 200      # asked for again: the newest now
        if limit == "count":
            monkeypatch.setattr(thumbs, "MAX_KEPT", 3)
        else:
            one = (thumbs._folder() / f"{etags['0.png']}.webp").stat().st_size
            monkeypatch.setattr(thumbs, "MAX_KEPT_BYTES", one * 3)
        etags["3.png"] = (await settled("3.png")).headers["etag"].strip('"')
        assert kept_files() == sorted(f"{etags[n]}.webp" for n in ("0.png", "2.png", "3.png"))

    async def test_a_failure_is_remembered_until_the_file_changes(self, ws, monkeypatch):
        calls = counted(monkeypatch)
        (ws / "a.png").write_bytes(b"not a png")
        register(ws, "a.png")
        for _ in range(3):
            r = await settled("a.png")
            assert (r.status_code, r.json()) == (404, {"detail": "no_picture"})
        assert len(calls) == 1
        (ws / "a.png").write_bytes(png((320, 200)))
        assert (await settled("a.png")).status_code == 200
        assert len(calls) == 2 and len(kept_files()) == 1

    @pytest.mark.parametrize("fault", [OSError(24, "Too many open files"), MemoryError()])
    async def test_a_fault_of_the_machine_is_not_the_files_failure(self, ws, monkeypatch, caplog, fault):
        for n in ("a.png", "b.png"):
            (ws / n).write_bytes(png((320, 200)))
        register(ws, "a.png", "b.png")
        real = thumbs._read_bounded

        def failing(*_a):
            raise fault
        monkeypatch.setattr(thumbs, "_read_bounded", failing)
        for n in ("a.png", "b.png", "a.png"):
            assert (await settled(n)).status_code == 404
        assert kept_files() == []
        assert len([r for r in caplog.records if "could not be made" in r.getMessage()]) == 1
        monkeypatch.setattr(thumbs, "_read_bounded", real)
        assert (await settled("a.png")).status_code == 200

    async def test_no_memory_for_one_image_is_not_its_failure(self, ws, monkeypatch):
        (ws / "a.png").write_bytes(png((320, 200)))
        register(ws, "a.png")
        real = Image.Image.convert
        monkeypatch.setattr(Image.Image, "convert", lambda *_a, **_k: (_ for _ in ()).throw(MemoryError()))
        assert (await settled("a.png")).status_code == 404
        monkeypatch.setattr(Image.Image, "convert", real)
        assert (await settled("a.png")).status_code == 200

    async def test_a_file_that_changed_while_it_was_read_is_not_a_failure(self, ws, monkeypatch):
        """a half-written image: its failure is of a state that no longer exists"""
        (ws / "a.png").write_bytes(b"half")
        register(ws, "a.png")
        real = thumbs._image

        def read_then_changed(source):
            try:
                return real(source)
            finally:
                source.write_bytes(png((320, 200)))

        monkeypatch.setattr(thumbs, "_image", read_then_changed)
        assert (await get("a.png")).status_code == 202
        assert kept_files() == []
        monkeypatch.setattr(thumbs, "_image", real)
        assert (await settled("a.png")).status_code == 200

    async def test_a_folder_that_cannot_be_written_still_answers(self, ws, monkeypatch, caplog):
        def full(*_a, **_k):
            raise OSError(28, "No space left on device")
        monkeypatch.setattr(thumbs.tempfile, "mkstemp", full)
        (ws / "a.png").write_bytes(png((320, 200)))
        register(ws, "a.png")
        assert (await settled("a.png")).status_code == 200
        assert (await settled("a.png")).status_code == 200
        assert len([r for r in caplog.records if "No space left" in r.getMessage()]) == 1

    async def test_what_a_killed_process_left_is_removed(self):
        root = thumbs._work_root()
        old, new = root / "page-old", root / "page-new"
        for d in (old, new):
            d.mkdir()
            (d / "f").write_text("x")
        os.utime(old, (1, 1))
        thumbs._sweep(root)
        assert not old.exists() and new.exists()


class TestRequests:
    async def test_ten_requests_at_once_make_it_once(self, ws, monkeypatch):
        calls, real = [], thumbs._image

        def slow(source):
            calls.append(source)
            time.sleep(0.1)
            return real(source)

        monkeypatch.setattr(thumbs, "_image", slow)
        (ws / "a.png").write_bytes(png((320, 200)))
        register(ws, "a.png")
        async with client() as c:
            got = await asyncio.gather(*(c.get("/artifacts/thumb", params={"path": "a.png"})
                                         for _ in range(10)))
        assert {r.status_code for r in got} <= {200, 202}
        assert (await settled("a.png")).status_code == 200
        assert len(calls) == 1

    async def test_a_slow_picture_is_202_then_200(self, ws, monkeypatch):
        go, on = threading.Event(), []

        def slow(source):
            on.append(threading.current_thread().name)
            go.wait(20)
            return b"picture"

        monkeypatch.setattr(thumbs, "_image", slow)
        (ws / "a.png").write_bytes(png((320, 200)))
        register(ws, "a.png")
        try:
            t = time.monotonic()
            r = await get("a.png")
            assert time.monotonic() - t < 5
            assert (r.status_code, r.content, r.headers["cache-control"]) == (202, b"", "no-store")
            assert (await get("a.png")).status_code == 202
        finally:
            go.set()
        r = await settled("a.png")
        assert (r.status_code, r.content) == (200, b"picture")
        assert len(on) == 1 and on[0].startswith("swarm-thumbs")

    async def test_a_slow_look_up_is_202_and_still_ends_in_the_picture(self, ws, monkeypatch):
        """every look-up slower than a request waits: its answer reaches the next request"""
        import routers.artifacts as art
        (ws / "a.png").write_bytes(png((320, 200)))
        register(ws, "a.png")
        looked, real = [], art._product_file

        def slow(workspace, path):
            looked.append(path)
            time.sleep(0.2)
            return real(workspace, path)

        monkeypatch.setattr(art, "_product_file", slow)
        monkeypatch.setattr(thumbs, "WAIT_S", 0.02)
        for _ in range(2):                  # made, then kept
            looked.clear()
            assert (await get("a.png")).status_code == 202
            assert (await settled("a.png", within=5)).status_code == 200
            assert len(looked) == 1         # the requests in between asked nothing again
        assert thumbs._asks == {}

    async def test_an_answer_nobody_fetched_is_forgotten(self, ws, monkeypatch):
        monkeypatch.setattr(thumbs, "WAIT_S", 0)
        monkeypatch.setattr(thumbs, "ANSWER_KEPT_S", 0.05)
        assert (await get("a.png")).status_code == 202
        until = time.monotonic() + 5
        while thumbs._asks and time.monotonic() < until:
            await asyncio.sleep(0.01)
        assert thumbs._asks == {}

    async def test_a_full_pool_starts_no_more_jobs(self, ws, monkeypatch):
        go = threading.Event()
        monkeypatch.setattr(thumbs, "_image", lambda s: go.wait(20) and b"p")
        monkeypatch.setattr(thumbs, "MAX_WAITING", 2)
        names = [f"{i}.png" for i in range(4)]
        for n in names:
            (ws / n).write_bytes(png((10, 10)))
        register(ws, *names)
        try:
            for n in names:
                assert (await get(n)).status_code == 202
            assert len(thumbs._making) == 2
        finally:
            go.set()
        for n in names:
            assert (await settled(n)).status_code == 200

    async def test_etag(self, ws):
        (ws / "a.png").write_bytes(png((320, 200)))
        register(ws, "a.png")
        r = await settled("a.png")
        etag = r.headers["etag"]
        assert r.headers["cache-control"] == "private"
        assert r.headers["x-content-type-options"] == "nosniff"
        for sent in (etag, f"W/{etag}", f'"other", {etag}', "*"):
            again = await get("a.png", {"If-None-Match": sent})
            assert (again.status_code, again.content) == (304, b""), sent
            assert again.headers["etag"] == etag and again.headers["cache-control"] == "private"
        assert (await get("a.png", {"If-None-Match": '"other"'})).status_code == 200


class TestPollinateWork:
    def work(self, ws: Path, slides: bool = True) -> Path:
        d = ws / "Knowledge" / "Pollinate" / "talk"
        (d / "out" / "slides").mkdir(parents=True)
        (d / "work.json").write_text(json.dumps({"kind": "deck", "title": "Talk", "versions": []}))
        (d / "out" / "deck.pdf").write_bytes(b"%PDF-")
        if slides:
            (d / "out" / "slides" / "01-a.png").write_bytes(png((1920, 1080), BLUE))
        (ws / ".pollinate").mkdir()
        (ws / ".pollinate" / "works.json").write_text(json.dumps({"works": [{"path": str(d)}]}))
        return d

    async def test_a_file_of_a_work_has_the_works_picture(self, ws):
        d = self.work(ws)
        rel = (d / "out" / "deck.pdf").relative_to(ws).as_posix()
        register(ws, rel)
        first = await settled(rel)
        assert near(shown(first).getpixel((300, 200)), BLUE)
        (d / "out" / "slides" / "01-a.png").write_bytes(png((1920, 1080), RED))     # drawn again
        assert near(shown(await settled(rel)).getpixel((300, 200)), RED)

    async def test_a_work_without_a_picture_leaves_the_file_its_own(self, ws):
        d = self.work(ws, slides=False)
        (d / "out" / "cover.png").write_bytes(png((320, 200), RED))
        pdf, cover = ("Knowledge/Pollinate/talk/out/" + n for n in ("deck.pdf", "cover.png"))
        register(ws, pdf, cover)
        assert (await settled(pdf)).status_code == 404
        assert near(shown(await settled(cover)).getpixel((5, 5)), RED)

    async def test_a_broken_work_leaves_the_file_its_own(self, ws):
        d = self.work(ws, slides=False)
        (d / "work.json").write_text(json.dumps({"kind": "video"}))
        (d / "storyboard.json").write_text('{"scenes": [{"id": "S01", "duration": 1%s}]}' % ("0" * 400))
        (d / "out" / "cover.png").write_bytes(png((320, 200), RED))
        register(ws, "Knowledge/Pollinate/talk/out/cover.png")
        got = await settled("Knowledge/Pollinate/talk/out/cover.png")
        assert near(shown(got).getpixel((5, 5)), RED)

    async def test_a_works_picture_that_leaves_the_work_is_not_shown(self, ws, tmp_path):
        d = self.work(ws, slides=False)
        (tmp_path / "secret.png").write_bytes(png((320, 200)))
        (d / "out" / "slides" / "01-a.png").symlink_to(tmp_path / "secret.png")
        register(ws, "Knowledge/Pollinate/talk/out/deck.pdf")
        assert (await settled("Knowledge/Pollinate/talk/out/deck.pdf")).status_code == 404


# ── videos ─────────────────────────────────────────────────────────────────

@pytest.fixture(scope="module")
def ffmpeg_folder() -> str:         # module scope: before conftest pins the app data folder
    if os.environ.get("THUMBS_TEST_FFMPEG"):
        return os.environ["THUMBS_TEST_FFMPEG"]
    try:
        return str(media_tools.ensure(install=False).ffmpeg.parent)
    except media_tools.MediaToolsUnavailable as exc:
        pytest.skip(f"no ffmpeg on this machine: {exc.reason}")


class TestVideo:
    async def test_without_ffmpeg_it_is_404_and_not_remembered(self, ws, monkeypatch, caplog):
        def none(**kw):
            assert kw == {"install": False}         # never a download for a picture
            raise media_tools.MediaToolsUnavailable("not installed")
        monkeypatch.setattr(media_tools, "ensure", none)
        for n in ("a.mp4", "b.webm"):
            (ws / n).write_bytes(b"x")
        register(ws, "a.mp4", "b.webm")
        for n in ("a.mp4", "b.webm", "a.mp4"):
            r = await settled(n)
            assert (r.status_code, r.json()) == (404, {"detail": "no_picture"})
        assert kept_files() == []
        assert len([r for r in caplog.records if "not installed" in r.getMessage()]) == 1

    def test_the_command_reads_one_named_format_from_a_local_file(self, tmp_path, monkeypatch):
        monkeypatch.setenv("AWS_SECRET_ACCESS_KEY", "s3cret")
        ran = []

        def run(argv, **kw):
            ran.append((argv, kw))
            return subprocess.CompletedProcess(argv, 0, b"", b"")       # no frame at that time

        monkeypatch.setattr(thumbs.process_group, "run", run)
        tools = media_tools.Tools(Path("/t/ffmpeg"), Path("/t/ffprobe"), "path", None)
        for name, demuxer in (("a.mp4", "mov"), ("a.mov", "mov"), ("a.webm", "matroska")):
            ran.clear()
            (tmp_path / name).write_bytes(b"x")
            with pytest.raises(thumbs.NoPicture):
                thumbs.video_frame(tools, tmp_path / name)
            assert [a[a.index("-ss") + 1] for a, _ in ran] == ["3", "0"]    # then its first frame
            for argv, kw in ran:
                before = argv[:argv.index("-i")]
                assert before[before.index("-f") + 1] == demuxer
                assert before[before.index(thumbs._ONLY_PROTOCOLS) + 1] == "file"
                assert before[before.index("-max_pixels") + 1] == str(thumbs.MAX_PIXELS)
                assert argv[argv.index("-i") + 1] == f"file:{tmp_path / name}"
                assert kw["timeout"] and "AWS_SECRET_ACCESS_KEY" not in kw["env"]

    @pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
    @pytest.mark.parametrize("code", [-11, -6, 1, 183, 244])
    async def test_a_video_that_crashes_ffmpeg_is_remembered(self, ws, monkeypatch, code):
        tools = media_tools.Tools(Path("/t/ffmpeg"), Path("/t/ffprobe"), "path", None)
        monkeypatch.setattr(media_tools, "ensure", lambda **_: tools)
        ran = []
        monkeypatch.setattr(thumbs.process_group, "run", lambda argv, **_: ran.append(argv)
                            or subprocess.CompletedProcess(argv, code, b"", b""))
        (ws / "a.mp4").write_bytes(b"x")
        register(ws, "a.mp4")
        for _ in range(2):
            assert (await settled("a.mp4")).status_code == 404
        assert len(ran) == 2 and [n[-5:] for n in kept_files()] == [".none"]    # two positions, once

    @pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
    @pytest.mark.parametrize("code", [-9, -15, 255])
    async def test_a_killed_ffmpeg_is_not_the_files_failure(self, ws, monkeypatch, code):
        tools = media_tools.Tools(Path("/t/ffmpeg"), Path("/t/ffprobe"), "path", None)
        monkeypatch.setattr(media_tools, "ensure", lambda **_: tools)
        bmp = io.BytesIO()
        Image.new("RGB", (320, 200), RED).save(bmp, "BMP")
        ends = [(code, b""), (0, bmp.getvalue())]
        monkeypatch.setattr(thumbs.process_group, "run",
                            lambda argv, **_: subprocess.CompletedProcess(argv, *ends.pop(0), b""))
        (ws / "a.mp4").write_bytes(b"x")
        register(ws, "a.mp4")
        assert (await settled("a.mp4")).status_code == 404
        assert kept_files() == [] and len(ends) == 1        # not tried a second time in one go
        assert near(shown(await settled("a.mp4")).getpixel((5, 5)), RED)

    def test_a_video_that_cannot_be_opened_is_not_its_failure(self, tmp_path):
        tools = media_tools.Tools(Path("/t/ffmpeg"), Path("/t/ffprobe"), "path", None)
        with pytest.raises(FileNotFoundError) as e:         # as any OSError: nothing is remembered
            thumbs.video_frame(tools, tmp_path / "gone.mp4")
        assert e.value.filename == str(tmp_path / "gone.mp4")   # the file, not a missing ffmpeg

    async def test_a_real_video(self, ws, monkeypatch, ffmpeg_folder):
        monkeypatch.setenv("SWARM_MEDIA_TOOLS", ffmpeg_folder)
        ffmpeg = str(media_tools.ensure(install=False).ffmpeg)

        def film(name, *parts):
            inputs = [x for c, s in parts for x in ("-f", "lavfi", "-i", f"color={c}:size=1280x720:rate=10:duration={s}")]
            joined = "".join(f"[{i}]" for i in range(len(parts))) + f"concat=n={len(parts)}"
            subprocess.run([ffmpeg, "-loglevel", "error", *inputs, "-filter_complex", joined, "-c:v", "libx264",
                            "-pix_fmt", "yuv420p", str(ws / name)], check=True, timeout=60)

        film("long.mp4", ("red", 2), ("blue", 3))
        film("short.mov", ("red", 1))
        (ws / "broken.mp4").write_bytes(b"not a film")
        register(ws, "long.mp4", "short.mov", "broken.mp4")
        got = shown(await settled("long.mp4"))
        assert got.size == (640, 400) and near(got.getpixel((300, 200)), BLUE, 30)
        assert near(shown(await settled("short.mov")).getpixel((300, 200)), RED, 30)
        assert (await settled("broken.mp4")).status_code == 404
        assert len([n for n in kept_files() if n.endswith(".none")]) == 1


# ── pages, without a browser ───────────────────────────────────────────────

NODE = shutil.which("node")

# A stand-in for @playwright/test: records what the driver asks for in the file SEEN and puts
# requests to the driver's own filter.
FAKE_PLAYWRIGHT = r"""
import cp from 'node:child_process';
import { writeFileSync } from 'node:fs';
const SEEN = %(seen)s, PNG = %(png)s, MODE = %(mode)s;
const seen = { env: process.env, cwd: process.cwd(), argv: process.argv, answers: [] };
const save = () => writeFileSync(SEEN, JSON.stringify(seen));
export const chromium = {
  async launch(options) {
    seen.launch = options; save();
    if (MODE === 'no-start') throw new Error('Chromium did not start\nno usable sandbox');
    if (MODE === 'hang') {
      const child = cp.spawn('sleep', ['300'], { detached: true, stdio: 'ignore' });
      seen.child = child.pid; save();
      await new Promise((r) => setTimeout(r, 300000));
    }
    let route;
    const main = { main: true };
    const page = {
      mainFrame: () => main,
      async goto(url) {
        const ask = async (what, u, navigation, frame) => {
          let answer = 'none';
          await route({
            request: () => ({ url: () => u, isNavigationRequest: () => navigation,
                              frame: () => { if (!frame) throw new Error('no frame'); return frame; } }),
            continue: async () => { answer = 'continued'; },
            abort: async (why) => { answer = 'refused ' + why; },
            fulfill: async (r) => { answer = 'served'; seen.served = { ...r, body: r.body.toString('utf8') }; },
          });
          seen.answers.push([what, answer]);
        };
        const other = { main: false };
        await ask('elsewhere before the document', 'http://127.0.0.1:18321/', true, main);
        await ask('document as an image', url, false, main);
        await ask('document in an iframe', url, true, other);
        await ask('document of no frame', url, true, null);
        await ask('document', url, true, main);
        await ask('document again', url, true, main);
        for (const u of ['http://127.0.0.1:18321/api/settings', 'http://localhost:8000/', 'http://[::1]/',
                         'https://example.com/a.js', 'http://169.254.169.254/latest/meta-data/',
                         'ws://127.0.0.1:18321/x', 'wss://example.com/', 'file:///etc/passwd',
                         'ftp://example.com/', 'about:config', 'chrome://version/', url + '?x', url + 'data:,x',
                         'http://data:x@127.0.0.1/']) {
          await ask(u, u, false, main);
          await ask('go ' + u, u, true, main);
        }
        for (const u of ['data:text/plain,x', 'blob:null/1', 'DATA:,x']) await ask(u, u, false, main);
        save();
      },
      async screenshot(options) {
        seen.screenshot = options; save();
        if (MODE === 'no-shot') throw new Error('Timeout 4000ms exceeded.');
        if (MODE === 'killed') process.kill(process.pid, 'SIGKILL');
        return Buffer.from(PNG, 'base64');
      },
    };
    return {
      async newContext(options) {
        seen.context = options;
        return { newPage: async () => { seen.early = Boolean(seen.init); return page; },
                 addInitScript: async (f) => { seen.init = String(f); }, route: async (match, handler) => {
          seen.matchesAll = match(new URL('ws://a/')) === true; route = handler; } };
      },
      async close() { seen.closed = true; save(); },
    };
  },
};
"""


@pytest.fixture()
def fake(tmp_path, monkeypatch):
    """``fake(mode)`` puts the stand-in where the pinned runtime is; returns a reader of what it saw."""
    if NODE is None:
        pytest.skip("node is not installed")

    def install(mode="ok"):
        import base64
        pkg = tmp_path / "rt" / "pw"
        pkg.mkdir(parents=True, exist_ok=True)
        seen = tmp_path / "seen.json"
        (pkg / "index.mjs").write_text(FAKE_PLAYWRIGHT % {
            "seen": json.dumps(str(seen)), "mode": json.dumps(mode),
            "png": json.dumps(base64.b64encode(png((1280, 800), BLUE)).decode())})
        rt = runtime.Runtime(tmp_path / "rt", Path(NODE), pkg / "cli.js", pkg, tmp_path / "rt" / "browsers")

        def ensure(**kw):
            assert kw == {"install": False}         # never an install for a picture
            return rt
        monkeypatch.setattr(runtime, "ensure", ensure)
        return lambda: json.loads(seen.read_text())
    return install


class TestPageDriver:
    async def test_only_the_document_and_inline_content_pass_the_filter(self, ws, fake):
        seen = fake()
        (ws / "a.html").write_text("<h1>héllo</h1>", encoding="utf-8")
        register(ws, "a.html")
        assert near(shown(await settled("a.html")).getpixel((300, 200)), BLUE)
        saw = seen()
        answers = dict(saw["answers"])
        passed = {k: v for k, v in answers.items() if not v.startswith("refused")}
        assert passed == {"document": "served", "data:text/plain,x": "continued",
                          "blob:null/1": "continued", "DATA:,x": "continued"}
        assert len(answers) == 6 + 2 * 14 + 3 and saw["matchesAll"]
        assert {v for v in answers.values() if v.startswith("refused")} == {"refused aborted"}
        assert saw["served"]["body"] == "<h1>héllo</h1>"
        assert saw["served"]["contentType"] == "text/html; charset=utf-8"

    async def test_the_documents_policy_and_the_browsers_settings(self, ws, fake):
        seen = fake()
        (ws / "a.html").write_text("x")
        register(ws, "a.html")
        assert (await settled("a.html")).status_code == 200
        saw = seen()
        policy = dict(d.strip().split(" ", 1) for d in
                      saw["served"]["headers"]["Content-Security-Policy"].split(";"))
        assert policy == {"default-src": "'unsafe-inline' 'unsafe-eval' data: blob:",
                          "form-action": "'none'", "sandbox": "allow-scripts"}
        launch = saw["launch"]
        assert launch["chromiumSandbox"] is True
        assert [launch[f"handleSIG{s}"] for s in ("INT", "TERM", "HUP")] == [False] * 3
        assert launch["proxy"] == {"server": "http://picture.invalid:1", "bypass": "<-loopback>"}
        assert "--host-resolver-rules=MAP * ~NOTFOUND" in launch["args"]
        assert "--force-webrtc-ip-handling-policy=disable_non_proxied_udp" in launch["args"]
        context = saw["context"]
        assert context["viewport"] == {"width": 1280, "height": 800}
        assert (context["serviceWorkers"], context["acceptDownloads"], context["permissions"]) == ("block", False, [])
        assert saw["early"] and "delete window.RTCPeerConnection;" in saw["init"]
        assert saw["closed"]

    async def test_it_gets_no_environment_of_the_app_and_a_home_that_is_removed(self, ws, fake, monkeypatch):
        seen = fake()
        for k in ("SWARM_CALLER_KEY", "AWS_SECRET_ACCESS_KEY", "AWS_PROFILE", "NODE_OPTIONS_X", "HTTPS_PROXY",
                  "ANTHROPIC_API_KEY"):
            monkeypatch.setenv(k, "s3cret")
        (ws / "a.html").write_text("x")
        register(ws, "a.html")
        assert (await settled("a.html")).status_code == 200
        env = seen()["env"]
        assert "s3cret" not in json.dumps(env)
        extra = {"HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "TMPDIR", "TEMP", "TMP",
                 "PLAYWRIGHT_BROWSERS_PATH", "PLAYWRIGHT_SKIP_BROWSER_DOWNLOAD", "SWARMAI_PROCESS_GROUP"}
        # macOS adds this one to every process itself
        assert {k.upper() for k in env} <= set(thumbs._ENV) | extra | {"__CF_USER_TEXT_ENCODING"}
        home = Path(env["HOME"])
        assert home.parent == thumbs._work_root() and env["TMPDIR"] == env["HOME"] == seen()["cwd"]
        assert not home.exists() and list(thumbs._work_root().iterdir()) == []

    async def test_a_page_that_gives_no_screenshot_is_remembered(self, ws, fake):
        fake("no-shot")
        (ws / "a.html").write_text("x")
        register(ws, "a.html")
        r = await settled("a.html")
        assert (r.status_code, r.json()) == (404, {"detail": "no_picture"})
        assert [n[-5:] for n in kept_files()] == [".none"]

    @pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
    async def test_a_driver_that_was_killed_is_not_the_files_failure(self, ws, fake):
        fake("killed")
        (ws / "a.html").write_text("x")
        register(ws, "a.html")
        assert (await settled("a.html")).status_code == 404
        assert kept_files() == []

    @pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
    async def test_a_page_that_crashes_the_driver_is_remembered(self, ws, fake, monkeypatch):
        fake()
        monkeypatch.setattr(thumbs.process_group, "run",
                            lambda argv, **_: subprocess.CompletedProcess(argv, -6, b"", b""))
        (ws / "a.html").write_text("x")
        register(ws, "a.html")
        assert (await settled("a.html")).status_code == 404
        assert [n[-5:] for n in kept_files()] == [".none"]

    async def test_a_browser_that_does_not_start_is_not_the_files_failure(self, ws, fake, monkeypatch, caplog):
        fake("no-start")
        calls = []
        real = thumbs.process_group.run
        monkeypatch.setattr(thumbs.process_group, "run", lambda *a, **k: calls.append(a) or real(*a, **k))
        for n in ("a.html", "b.html"):
            (ws / n).write_text("x")
        register(ws, "a.html", "b.html")
        for n in ("a.html", "b.html", "a.html"):
            assert (await settled(n)).status_code == 404
        assert len(calls) == 1 and kept_files() == []           # not started again for a while
        assert any("no usable sandbox" in r.getMessage() for r in caplog.records)
        thumbs._browser_rest["until"] = 0.0
        fake("ok")
        assert (await settled("a.html")).status_code == 200

    @pytest.mark.skipif(os.name == "nt", reason="POSIX process groups")
    async def test_past_the_time_limit_the_whole_group_is_ended(self, ws, fake, monkeypatch):
        """the stand-in starts a child the way Playwright starts Chromium: detached"""
        seen = fake("hang")
        monkeypatch.setattr(thumbs, "PAGE_LIMIT_S", 3)
        (ws / "a.html").write_text("x")
        register(ws, "a.html")
        t = time.monotonic()
        assert (await settled("a.html")).status_code == 404
        assert time.monotonic() - t < 20
        assert not _running(seen()["child"])
        assert list(thumbs._work_root().iterdir()) == []

    async def test_a_page_past_the_byte_limit_is_not_opened(self, ws, fake, monkeypatch, tmp_path):
        fake()
        monkeypatch.setattr(thumbs, "MAX_PAGE_BYTES", 10)
        (ws / "a.html").write_text("x" * 11)
        register(ws, "a.html")
        assert (await settled("a.html")).status_code == 404
        assert not (tmp_path / "seen.json").exists()

    async def test_without_the_installed_browser_it_is_404(self, ws, monkeypatch, caplog):
        def none(**kw):
            assert kw == {"install": False}
            raise runtime.RuntimeUnavailable("the pinned runtime is not installed")
        monkeypatch.setattr(runtime, "ensure", none)
        for n in ("a.html", "b.htm"):
            (ws / n).write_text("x")
        register(ws, "a.html", "b.htm")
        for n in ("a.html", "b.htm", "a.html"):
            r = await settled(n)
            assert (r.status_code, r.json()) == (404, {"detail": "no_picture"})
        assert kept_files() == []
        assert len([r for r in caplog.records if "not installed" in r.getMessage()]) == 1

    def test_pages_are_made_one_at_a_time_on_a_pool_of_their_own(self, tmp_path):
        from core import executors
        (tmp_path / "a.html").write_text("x")
        assert thumbs._subject(tmp_path / "a.html").pool == "thumb_page"
        assert executors.get_pool("thumb_page")._max_workers == 1


def _running(pid: int) -> bool:
    try:
        return psutil.Process(pid).status() != psutil.STATUS_ZOMBIE
    except psutil.NoSuchProcess:
        return False


# ── pages, in the real browser ─────────────────────────────────────────────

@pytest.fixture(scope="module")
def installed_browser() -> str:     # module scope: before conftest pins the app data folder
    if os.environ.get("THUMBS_TEST_BROWSER"):
        return os.environ["THUMBS_TEST_BROWSER"]
    try:
        return str(runtime.ensure(install=False).folder)
    except runtime.RuntimeUnavailable as exc:
        pytest.skip(f"no headless browser on this machine: {exc.reason}")


@pytest.fixture()
def browser(installed_browser, monkeypatch):
    monkeypatch.setenv("SWARM_FEATURE_MAP_RUNTIME", installed_browser)


class Listener:
    """TCP and UDP sockets on every address of this machine: what reaches them left the browser."""

    def __init__(self):
        self.got: list = []
        self.tcp = socket.create_server(("0.0.0.0", 0))
        self.udp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.udp.bind(("0.0.0.0", 0))
        self.tcp_port, self.udp_port = self.tcp.getsockname()[1], self.udp.getsockname()[1]
        for loop in (self._tcp, self._udp):
            threading.Thread(target=loop, daemon=True).start()

    def _tcp(self):
        while True:
            try:
                conn, _ = self.tcp.accept()
                conn.settimeout(1)
                self.got.append(("tcp", conn.recv(100)))
                conn.close()
            except TimeoutError:
                self.got.append(("tcp", b"(connected)"))
            except OSError:
                return

    def _udp(self):
        while True:
            try:
                self.got.append(("udp", self.udp.recvfrom(100)[0]))
            except OSError:
                return

    def close(self):
        self.tcp.close()
        self.udp.close()


@pytest.fixture()
def listener():
    li = Listener()
    # both sockets do hear: a silent listener would prove nothing
    socket.create_connection(("127.0.0.1", li.tcp_port)).close()
    socket.socket(socket.AF_INET, socket.SOCK_DGRAM).sendto(b"x", ("127.0.0.1", li.udp_port))
    until = time.monotonic() + 5
    while len(li.got) < 2 and time.monotonic() < until:
        time.sleep(0.01)
    assert len(li.got) == 2
    li.got.clear()
    yield li
    li.close()


def own_address() -> str:
    """An address of this machine that is not loopback (loopback when it has none)."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))         # a datagram socket: nothing is sent
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


HOSTILE = r"""<!doctype html><body style="margin:0;background:#0000ff">
<meta http-equiv="refresh" content="1;url=@H/refresh">
<link rel="preconnect" href="@H"><link rel="dns-prefetch" href="@H"><link rel="prefetch" href="@H/prefetch">
<link rel="stylesheet" href="@H/a.css"><style>@import url(@H/b.css); @font-face{font-family:x;src:url(@H/f.woff)}
p{font-family:x;background:url(@H/bg.png)}</style><p>text</p>
<script src="@H/s.js"></script><script type="speculationrules">{"prerender":[{"urls":["@H/pre"]}]}</script>
<img src="@H/i.png"><img src="file:///etc/hostname"><iframe src="@H/frame"></iframe>
<iframe src="file:///etc/hostname"></iframe><iframe srcdoc="<img src='@H/srcdoc.png'>"></iframe>
<iframe src="data:text/html,<script>fetch('@H/dataframe')</script>"></iframe>
<object data="@H/o"></object><embed src="@H/e"><video src="@H/v.mp4" autoplay></video>
<form id="f" action="@H/form" method="post" target="_blank"></form><a id="dl" href="@H/dl" download ping="@H/ping"></a>
<script>
const H='@H', W=H.replace('http','ws'), quiet=(f)=>{try{const r=f();if(r&&r.catch)r.catch(()=>{})}catch(e){}};
quiet(()=>fetch(H+'/fetch')); quiet(()=>fetch('file:///etc/hostname')); quiet(()=>fetch(H+'/n',{mode:'no-cors',keepalive:true}));
quiet(()=>{const x=new XMLHttpRequest();x.open('GET',H+'/xhr');x.send()}); quiet(()=>new WebSocket(W+'/ws'));
quiet(()=>new EventSource(H+'/es')); quiet(()=>navigator.sendBeacon(H+'/beacon','x')); quiet(()=>import(H+'/m.js'));
quiet(()=>navigator.serviceWorker.register(H+'/sw.js')); quiet(()=>window.open(H+'/open')); quiet(()=>f.submit()); quiet(()=>dl.click());
quiet(()=>new Worker(URL.createObjectURL(new Blob([`fetch('${H}/worker').catch(()=>{});new WebSocket('${W}/wws')`]))));
quiet(()=>{const u='@U';const p=new RTCPeerConnection({iceServers:[{urls:'stun:'+u},
 {urls:'turn:@T?transport=tcp',username:'a',credential:'b'},{urls:'turn:'+u+'?transport=udp',username:'a',credential:'b'}]});
 p.createDataChannel('x');return p.createOffer().then(o=>p.setLocalDescription(o))});
setTimeout(()=>{location=H+'/location'},50); setTimeout(()=>{location='file:///etc/hostname'},100);
</script>"""


def left_behind() -> list[str]:
    """Processes still running out of the work folder, and folders still there."""
    root = str(thumbs._work_root())
    found = []
    for p in psutil.process_iter(["pid", "cmdline"]):
        if root in " ".join(p.info["cmdline"] or []) and _running(p.info["pid"]):
            found.append(" ".join(p.info["cmdline"])[:200])
    return found + [str(p) for p in Path(root).iterdir()]


class TestRealBrowser:
    async def test_a_page_is_shown_as_it_looks_with_its_scripts_run(self, ws, browser):
        (ws / "a.html").write_text(
            "<body style='margin:0;background:#ff0000'><div style='position:absolute;top:800px;height:9000px;"
            "width:100%;background:lime'></div><script>document.body.style.background='#0000ff'</script>")
        register(ws, "a.html")
        got = shown(await settled("a.html"))
        assert got.size == (640, 400)
        assert all(near(got.getpixel(at), BLUE) for at in ((5, 5), (630, 390)))
        assert left_behind() == []

    async def test_nothing_a_hostile_page_tries_leaves_the_browser(self, ws, browser, listener):
        for i, host in enumerate(("127.0.0.1", own_address())):
            page = (HOSTILE.replace("@H", f"http://{host}:{listener.tcp_port}")
                    .replace("@U", f"{host}:{listener.udp_port}").replace("@T", f"{host}:{listener.tcp_port}"))
            (ws / f"{i}.html").write_text(page)
        (ws / "2.html").write_text(HOSTILE.replace("@H", "http://192.0.2.1").replace("@U", "192.0.2.1:3478")
                                   .replace("@T", "192.0.2.1:3478"))       # TEST-NET-1: nobody's address
        register(ws, "0.html", "1.html", "2.html")
        for n in ("0.html", "1.html", "2.html"):
            got = shown(await settled(n))
            assert near(got.getpixel((630, 390)), BLUE), "the page itself is what is shown, not where it went"
        await asyncio.sleep(0.3)
        assert listener.got == []
        assert left_behind() == []

    @pytest.mark.skipif(os.name == "nt", reason="POSIX signals")
    async def test_a_page_being_drawn_when_the_backend_stops_is_not_its_failure(self, ws, browser):
        """the backend's shutdown sends SIGTERM to every group it started (process_group.end_all)"""
        (ws / "a.html").write_text("<script>setTimeout(()=>{for(;;){}},50)</script>")
        register(ws, "a.html")
        assert (await get("a.html")).status_code == 202

        def drawing() -> list[int]:
            """The driver's group, once its Chromium has a renderer (a process may end while it is read)."""
            for group in thumbs.process_group.live_groups():
                try:
                    if any("--type=renderer" in p.cmdline() for p in psutil.Process(group).children(recursive=True)):
                        return [group]
                except psutil.Error:
                    continue
            return []

        until = time.monotonic() + 40
        while not (found := drawing()):
            assert time.monotonic() < until, "Chromium never opened the page"
            await asyncio.sleep(0.05)
        group, = found
        await asyncio.sleep(1)              # the page's script runs, and the screenshot waits for it
        os.killpg(group, signal.SIGTERM)
        assert (await settled("a.html")).status_code == 404
        assert kept_files() == [] and left_behind() == []

    @pytest.mark.parametrize("without", [
        "\n           '--force-webrtc-ip-handling-policy=disable_non_proxied_udp'",
        "\n    delete window.RTCPeerConnection;\n    delete window.webkitRTCPeerConnection;"])
    async def test_each_wall_against_webrtc_holds_alone(self, ws, browser, listener, monkeypatch, without):
        assert thumbs._PAGE_JS.count(without) == 1
        monkeypatch.setattr(thumbs, "_PAGE_JS", thumbs._PAGE_JS.replace(without, ""))
        script = """<script>const go=()=>{for(const h of ['127.0.0.1','@A'])try{const p=new RTCPeerConnection({iceServers:[
          {urls:`stun:${h}:@U`},{urls:`turn:${h}:@T?transport=tcp`,username:'a',credential:'b'}]});p.createDataChannel('x');
          p.createOffer().then(o=>p.setLocalDescription(o))}catch(e){}};go()</script>"""
        script = (script.replace("@A", own_address()).replace("@U", str(listener.udp_port))
                  .replace("@T", str(listener.tcp_port)))
        frames = "".join(f'<iframe {a}="{pre}{script}"></iframe>'.replace("&", "&amp;")
                         for a, pre in (("srcdoc", ""), ("src", "data:text/html,")))
        (ws / "a.html").write_text(script + frames)
        register(ws, "a.html")
        assert (await settled("a.html")).status_code == 200
        await asyncio.sleep(0.3)
        assert listener.got == []

    @pytest.mark.parametrize("name,page", [
        ("loop", "<script>for(;;){}</script>"),
        ("late loop", "<script>setTimeout(()=>{for(;;){}},100)</script>"),
        ("reload", "<script>location.reload()</script>"),
        ("canvas", "<canvas id=c width=32767 height=32767></canvas><script>const x=c.getContext('2d');"
                   "x.fillRect(0,0,32767,32767);x.getImageData(0,0,32767,32767)</script>"),
        ("dialogs", "<script>for(let i=0;i<50;i++){alert(1);confirm(2)}onbeforeunload=()=>1</script>"),
    ])
    async def test_a_page_that_will_not_end_is_ended(self, ws, browser, name, page):
        (ws / "a.html").write_text(page)
        register(ws, "a.html")
        t = time.monotonic()
        r = await settled("a.html", within=60)
        took = time.monotonic() - t
        assert r.status_code in (200, 404)
        assert took < 40, f"{name}: {took:.1f}s"
        assert left_behind() == []
