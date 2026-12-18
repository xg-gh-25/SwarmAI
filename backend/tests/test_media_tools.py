"""core.media_tools: the pinned ffmpeg/ffprobe every SwarmAI feature uses.

The install tests serve a fixture archive (fake ffmpeg/ffprobe shell scripts) from a local HTTP server and run
the real downloader, checksum check, extraction, verification and ready.json flow; PATH holds no ffmpeg
(an empty folder), SWARM_DATA_DIR is the per-test folder conftest sets. The fake tools are POSIX shell
scripts, so those tests do not run on Windows.

One opt-in test downloads every real pin from each of its sources, and its fallback pin's
(MEDIA_TOOLS_REAL_DOWNLOAD=1; minutes and ~1.2 GB), and one installs and encodes with the one for this machine.
Another installs a build of scripts/media-tools/build_ffmpeg.py through the real install path from a local
server and encodes with it (MEDIA_TOOLS_BUILT_ARCHIVE=<archive>, its manifest line beside it).
"""
from __future__ import annotations

import dataclasses
import functools
import hashlib
import http.client
import http.server
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import threading
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import pytest

from core import media_tools as M

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
DESIGN_NOTE = REPO / "docs" / "design" / "2026-11-30-media-tools.md"
SHIPPED = {("darwin", "arm64"), ("darwin", "x64"), ("win32", "x64"), ("linux", "x64"), ("linux", "arm64")}
APPLE_SILICON = ("darwin", "arm64")      # no redistributable publisher build: SwarmAI's build only

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="the fixture tools are POSIX shell scripts")

FAKE = """#!/bin/sh
case "$*" in
  *-version*) echo "{name} version 9.9-fixture Copyright (c) the fixture"; exit 0 ;;
  *-encoders*) printf ' V....D {encoder}              fixture encoder\\n'; exit 0 ;;
esac
exit 0
"""


def _fake(name: str, encoder: str = "libx264") -> bytes:
    return FAKE.format(name=name, encoder=encoder).encode()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _tar_xz(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:xz") as tf:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode = len(data), 0o755
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


@pytest.fixture
def server(tmp_path):
    """a local HTTP server over tmp_path/www; yields (folder, base_url, request log). A file
    ``<name>.redirect`` answers ``<name>`` with a 302 to the URL it holds; ``<name>.short`` sends its
    bytes under a Content-Length 1000 bytes longer, then closes the connection."""
    www = tmp_path / "www"
    www.mkdir()
    hits: list[str] = []

    class Handler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            hits.append(self.path)

        def do_GET(self):
            rel = self.path.split("?")[0].lstrip("/")
            if rel and (www / (rel + ".redirect")).is_file():
                self.send_response(302)
                self.send_header("Location", (www / (rel + ".redirect")).read_text().strip())
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            if rel and (www / (rel + ".short")).is_file():
                data = (www / (rel + ".short")).read_bytes()
                self.send_response(200)
                self.send_header("Content-Length", str(len(data) + 1000))
                self.end_headers()
                self.wfile.write(data)
                self.close_connection = True
                return
            super().do_GET()

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(www)))
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    try:
        yield www, f"http://127.0.0.1:{httpd.server_address[1]}/", hits
    finally:
        httpd.shutdown()
        httpd.server_close()


@pytest.fixture
def clean_env(tmp_path, monkeypatch):
    """no override, and a PATH with no ffmpeg on it"""
    monkeypatch.delenv(M.MEDIA_TOOLS_ENV, raising=False)
    empty = tmp_path / "empty-path"
    empty.mkdir()
    monkeypatch.setenv("PATH", str(empty))
    M._VERSIONS.clear()
    return empty


def _tar_pin(www: Path, base: str, *, encoder="libx264", sha=None, pin_id="ffmpeg-9.9-fixture") -> M.Pin:
    top = "ffmpeg-9.9-fixture"
    data = _tar_xz({f"{top}/bin/ffmpeg": _fake("ffmpeg", encoder), f"{top}/bin/ffprobe": _fake("ffprobe"),
                    f"{top}/bin/ffplay": b"not wanted", f"{top}/LICENSE.txt": b"GPL fixture"})
    (www / "fixture.tar.xz").write_bytes(data)
    return M.Pin(id=pin_id, version="9.9", publisher="fixture", licence="GPL-3.0-or-later", source="fixture",
                 archives=(M.Archive(base + "fixture.tar.xz", sha or _sha(data), len(data),
                                     {"ffmpeg": f"{top}/bin/ffmpeg", "ffprobe": f"{top}/bin/ffprobe",
                                      "LICENSE.txt": f"{top}/LICENSE.txt"}),))


def _zip_pair_pin(www: Path, base: str) -> M.Pin:
    archives = []
    for tool in M.TOOLS:
        data = _zip({tool: _fake(tool), f"__MACOSX/._{tool}": b"resource fork"})
        (www / f"{tool}.zip").write_bytes(data)
        archives.append(M.Archive(base + f"{tool}.zip", _sha(data), len(data), {tool: tool}))
    return M.Pin(id="ffmpeg-9.9-zip-fixture", version="9.9", publisher="fixture", licence="GPL-3.0-or-later",
                 source="fixture", archives=tuple(archives))


def _two_source_pin(www: Path, base: str, *, mirror: bytes | None = None) -> M.Pin:
    """the fixture tar.xz pin with SwarmAI's release (``mirror/`` on the server, holding *mirror* when
    given) first and the publisher second, as every shipped pin has"""
    pin = _tar_pin(www, base, pin_id="ffmpeg-9.9-two-sources")
    (www / "mirror").mkdir(exist_ok=True)
    if mirror is not None:
        (www / "mirror" / "fixture.tar.xz").write_bytes(mirror)
    return dataclasses.replace(pin, sources=(M.Source("swarmai-release", base + "mirror/"), M.PUBLISHER))


def _requests(hits: list[str]) -> list[str]:
    """the request log with a 404's second line (log_error, then log_request) folded"""
    return [h for i, h in enumerate(hits) if i == 0 or hits[i - 1] != h]


def _pins(pin: M.Pin) -> dict:
    return {M._platform(): pin}


def _folder(pin: M.Pin) -> Path:
    return M.media_tools_dir() / pin.id


def _run(path: Path) -> str:
    return subprocess.run([str(path), "-version"], capture_output=True, text=True, check=True).stdout


# ---------------------------------------------------------------- install from a served archive

@posix_only
@pytest.mark.parametrize("kind", ["tar.xz", "zip pair"])
def test_ensure_installs_pinned_from_served_archive(server, clean_env, kind):
    www, base, hits = server
    pin = _tar_pin(www, base) if kind == "tar.xz" else _zip_pair_pin(www, base)
    notices = []
    tools = M.ensure(pins=_pins(pin), notice=notices.append)
    folder = _folder(pin)
    assert tools.source == "pinned" and tools.pin == pin.id and tools.folder == folder
    assert tools.ffmpeg == folder / "ffmpeg" and tools.ffprobe == folder / "ffprobe"
    assert "ffmpeg version 9.9-fixture" in _run(tools.ffmpeg) and "ffprobe version 9.9-fixture" in _run(tools.ffprobe)
    assert tools.version.startswith("ffmpeg version 9.9-fixture")
    ready = json.loads((folder / "ready.json").read_text())
    assert ready["pin"] == pin.id and ready["archives"] == {a.url: a.sha256 for a in pin.archives}
    assert ready["ffprobe_version"].startswith("ffprobe version 9.9-fixture")
    assert not (folder / "ffplay").exists() and not (folder / "__MACOSX").exists()   # only the named members
    assert (folder / "LICENSE.txt").is_file() == (kind == "tar.xz")
    assert len(notices) == 1 and "one-time download" in notices[0]
    assert not list(folder.parent.glob(".install-*")) and not list(folder.parent.glob("*.lock"))
    n = len(hits)
    again = M.ensure(pins=_pins(pin), notice=notices.append)        # ready: no second download
    assert again.ffmpeg == tools.ffmpeg and len(hits) == n and len(notices) == 1


@posix_only
def test_checksum_mismatch_installs_nothing(server, clean_env):
    www, base, _ = server
    pin = _tar_pin(www, base, sha="0" * 64)
    with pytest.raises(M.MediaToolsUnavailable) as e:
        M.ensure(pins=_pins(pin))
    assert "checksum does not match" in e.value.reason and "nothing installed" in e.value.reason
    assert "not on PATH" in e.value.reason
    folder = _folder(pin)
    assert not folder.exists()                                       # no ready.json, no binaries
    assert not list(folder.parent.glob(".install-*")) and not list(folder.parent.glob("*.lock"))


@posix_only
def test_interrupted_install_is_never_used(server, clean_env, monkeypatch):
    www, base, _ = server
    pin = _tar_pin(www, base)
    folder = _folder(pin)
    # a folder an earlier install left without ready.json, binaries in place
    folder.mkdir(parents=True)
    for tool in M.TOOLS:
        (folder / tool).write_bytes(_fake(tool))
        (folder / tool).chmod(0o755)
    with pytest.raises(M.MediaToolsUnavailable, match="not installed yet"):
        M.ensure(pins=_pins(pin), install=False)
    # killed after extraction and before ready.json: the staged folder never becomes the pinned one
    real_verify = M._verify

    def killed(stage):
        real_verify(stage)
        raise KeyboardInterrupt
    monkeypatch.setattr(M, "_verify", killed)
    with pytest.raises(KeyboardInterrupt):
        M.ensure(pins=_pins(pin))
    assert not (folder / "ready.json").exists()
    assert not list(folder.parent.glob(".install-*"))
    with pytest.raises(M.MediaToolsUnavailable, match="not installed yet"):
        M.ensure(pins=_pins(pin), install=False)
    # the next install replaces the half-written folder
    monkeypatch.setattr(M, "_verify", real_verify)
    tools = M.ensure(pins=_pins(pin))
    assert tools.source == "pinned" and (folder / "ready.json").is_file()


@posix_only
def test_install_refuses_ffmpeg_without_libx264(server, clean_env):
    www, base, _ = server
    pin = _tar_pin(www, base, encoder="mpeg4")
    with pytest.raises(M.MediaToolsUnavailable, match="no libx264 encoder"):
        M.ensure(pins=_pins(pin))
    assert not _folder(pin).exists()


@posix_only
def test_a_binary_that_does_not_run_is_refused(server, clean_env):
    www, base, _ = server
    top = "x"
    data = _tar_xz({f"{top}/ffmpeg": b"\x7fELF not really", f"{top}/ffprobe": _fake("ffprobe")})
    (www / "bad.tar.xz").write_bytes(data)
    pin = M.Pin("ffmpeg-bad", "9.9", "fixture", "GPL", "fixture",
                (M.Archive(base + "bad.tar.xz", _sha(data), len(data), {"ffmpeg": f"{top}/ffmpeg", "ffprobe": f"{top}/ffprobe"}),))
    with pytest.raises(M.MediaToolsUnavailable, match="does not run on this machine"):
        M.ensure(pins=_pins(pin))
    assert not _folder(pin).exists()


def test_downloader_refuses_plain_http_off_this_machine(tmp_path):
    with pytest.raises(OSError, match="non-https"):
        M._download("http://example.com/ffmpeg.zip", tmp_path / "x")
    assert M._allowed_url("https://example.com/a.zip") and M._allowed_url("http://127.0.0.1:8000/a")
    assert not M._allowed_url("ftp://example.com/a") and not M._allowed_url("http://10.0.0.1/a")


# ---------------------------------------------------------------- the resolution order

@posix_only
def test_override_folder_and_system(tmp_path, clean_env, monkeypatch):
    def no_download(url, dest):
        raise AssertionError("an override never downloads")
    folder = tmp_path / "provisioned"
    (folder / "bin").mkdir(parents=True)
    for tool in M.TOOLS:
        (folder / "bin" / tool).write_bytes(_fake(tool))
        (folder / "bin" / tool).chmod(0o755)
    monkeypatch.setenv(M.MEDIA_TOOLS_ENV, str(folder))
    tools = M.ensure(download=no_download)
    assert (tools.source, tools.ffmpeg, tools.folder) == ("override", folder / "bin" / "ffmpeg", folder)
    assert tools.version.startswith("ffmpeg version 9.9-fixture")
    # an override that does not hold the tools is reported, never replaced by PATH or a download
    (clean_env / "ffmpeg").write_bytes(_fake("ffmpeg"))
    (clean_env / "ffprobe").write_bytes(_fake("ffprobe"))
    for tool in M.TOOLS:
        (clean_env / tool).chmod(0o755)
    monkeypatch.setenv(M.MEDIA_TOOLS_ENV, str(tmp_path / "missing"))
    with pytest.raises(M.MediaToolsUnavailable, match="SWARM_MEDIA_TOOLS=.*holds no ffmpeg"):
        M.ensure(download=no_download)
    monkeypatch.setenv(M.MEDIA_TOOLS_ENV, "system")
    tools = M.ensure(download=no_download)
    assert (tools.source, tools.ffmpeg) == ("override", clean_env / "ffmpeg")
    (clean_env / "ffprobe").unlink()
    with pytest.raises(M.MediaToolsUnavailable, match="SWARM_MEDIA_TOOLS=system"):
        M.ensure(download=no_download)


@posix_only
def test_path_fallback_reports_pinned_reason(server, clean_env):
    www, base, _ = server
    for tool in M.TOOLS:
        (clean_env / tool).write_bytes(_fake(tool))
        (clean_env / tool).chmod(0o755)
    tools = M.ensure(pins=_pins(_tar_pin(www, base, sha="0" * 64)))
    assert (tools.source, tools.ffmpeg) == ("path", clean_env / "ffmpeg")
    assert "checksum does not match" in tools.pinned_reason and tools.version.startswith("ffmpeg version")
    tools = M.ensure(pins={})
    assert tools.source == "path" and "no pinned ffmpeg" in tools.pinned_reason
    # a ready pinned folder wins over PATH
    pinned = M.ensure(pins=_pins(_tar_pin(www, base)))
    assert pinned.source == "pinned"


def test_unavailable_reason_is_one_line(clean_env):
    with pytest.raises(M.MediaToolsUnavailable) as e:
        M.ensure(pins={})
    assert "\n" not in e.value.reason
    assert "no pinned ffmpeg for" in e.value.reason and "not on PATH" in e.value.reason
    assert M.MediaToolsUnavailable("first\n  second\n").reason == "first | second"


# ---------------------------------------------------------------- the pins and their record

def test_pins_cover_every_shipped_platform():
    assert set(M.PLATFORMS) == set(M.PINS) == SHIPPED
    assert set(M.PUBLISHER_PINS) == SHIPPED - {APPLE_SILICON}
    ids = [p.id for p in M.PINS.values()] + [p.fallback.id for p in M.PINS.values() if p.fallback]
    assert len(set(ids)) == len(ids)
    for (system, _arch), pin in [*M.PINS.items(), *M.PUBLISHER_PINS.items()]:
        assert pin.version and pin.publisher and pin.source and "GPL" in pin.licence
        exe = ".exe" if system == "win32" else ""
        outputs = {name for a in pin.archives for name in a.members}
        assert {f"ffmpeg{exe}", f"ffprobe{exe}"} <= outputs, pin.id
        for a in pin.archives:
            assert a.url.startswith("https://") and re.fullmatch(r"[0-9a-f]{64}", a.sha256) and a.size > 1_000_000
            assert a.url.endswith((".zip", ".tar.xz")), a.url


def test_design_note_lists_every_pin():
    """the design note records option A (SwarmAI's own build, its scripts and files) and every publisher pin,
    the dead-source fallback, URL and checksum"""
    note = DESIGN_NOTE.read_text(encoding="utf-8")
    for pin in M.PUBLISHER_PINS.values():
        assert pin.id in note
        for a in pin.archives:
            assert a.url in note and a.sha256 in note, a.url
    for words in ("scripts/media-tools/build_ffmpeg.py", "scripts/media-tools/release_ffmpeg.py",
                  "scripts/media-tools/selftest.py", "backend/core/media_tools_data/pins.json",
                  "backend/core/media_tools_data/manifest.json", "media-tools-ffmpeg-<release>",
                  "--disable-autodetect", "Rejected", "Via LA"):
        assert words in note, words
    assert "--enable-nonfree" in note and "libx264" in note


def test_publisher_pins_download_from_their_publisher_only():
    """option A never republishes a third-party build: a publisher pin has no SwarmAI release source"""
    for pin in M.PUBLISHER_PINS.values():
        assert pin.sources == (M.PUBLISHER,) and pin.build == "publisher" and pin.fallback is None, pin.id


def _entry(key, sha="ab" * 32, release="9.1"):
    ext = ".zip" if key[0] in ("win32", "darwin") else ".tar.xz"
    return {"release": release, "file": f"ffmpeg-{release}-{key[0]}-{key[1]}{ext}", "sha256": sha, "size": 9_000_000,
            "ffmpeg_version": "9.1",
            "x264_commit": "0480cb05fa188d37ae87e8f4fd8f1aea3711f7ee"}  # pragma: allowlist secret  (public git commit)


def test_pins_fall_back_to_publisher_while_manifest_lacks_target():
    assert M.pins_from_manifest({"schema": 1, "targets": {}}) == M.PUBLISHER_PINS
    assert M.pins_from_manifest({}) == M.PUBLISHER_PINS
    # an entry that cannot be read leaves that platform on its publisher build, never without a pin
    bad = M.pins_from_manifest({"targets": {"linux-arm64": {**_entry(("linux", "arm64")), "sha256": "nope"},
                                            "linux-x64": {**_entry(("linux", "x64")), "file": "other.tar.xz"}}})
    assert bad == M.PUBLISHER_PINS
    # the committed manifest: every target it does not name keeps its publisher pin
    named = set((M._read_data("manifest.json").get("targets") or {}))
    for key in SHIPPED:
        if f"{key[0]}-{key[1]}" not in named:
            assert M.PINS[key] is M.PUBLISHER_PINS[key], key


def test_apple_silicon_installs_swarmai_build_alone():
    """macOS arm64 has no publisher build (its only redistributable one went offline): the committed manifest
    gives it SwarmAI's build with no fallback, and without a readable manifest entry it has no pin at all"""
    pin = M.PINS[APPLE_SILICON]
    assert pin.build == "swarmai" and pin.fallback is None
    assert APPLE_SILICON not in M.pins_from_manifest({})
    bad = {"targets": {"darwin-arm64": {**_entry(APPLE_SILICON), "sha256": "nope"}}}
    assert APPLE_SILICON not in M.pins_from_manifest(bad)
    assert M.pins_from_manifest({"targets": {"darwin-arm64": _entry(APPLE_SILICON)}})[APPLE_SILICON].fallback is None


def test_pins_use_swarmai_build_once_manifest_names_target():
    key = ("linux", "arm64")
    pins = M.pins_from_manifest({"targets": {"linux-arm64": _entry(key, "cd" * 32)}})
    pin = pins[key]
    assert pin.build == "swarmai" and pin.id == "ffmpeg-9.1-swarmai-linux-arm64" and pin.publisher == "SwarmAI"
    assert pin.fallback is M.PUBLISHER_PINS[key]                     # the dead-source fallback
    assert [s.name for s in pin.sources] == ["swarmai-release"]
    (a,) = pin.archives
    assert a.url == ("https://github.com/xg-gh-25/SwarmAI/releases/download/media-tools-ffmpeg-9.1/"
                     "ffmpeg-9.1-linux-arm64.tar.xz") and a.sha256 == "cd" * 32 and a.size == 9_000_000
    assert a.members["ffmpeg"] == "ffmpeg-9.1-linux-arm64/ffmpeg" and "LICENSE.txt" in a.members
    assert "GPL-2.0-or-later" in pin.licence and pin.source.endswith("/releases/tag/media-tools-ffmpeg-9.1")
    for other in SHIPPED - {key}:
        assert pins.get(other) is M.PUBLISHER_PINS.get(other)
    win = M.pins_from_manifest({"targets": {"win32-x64": _entry(("win32", "x64"))}})[("win32", "x64")]
    assert set(win.archives[0].members) >= {"ffmpeg.exe", "ffprobe.exe"} and win.archives[0].url.endswith(".zip")


def test_committed_manifest_is_valid():
    """the manifest the product ships names only entries it can turn into a pin"""
    manifest = M._read_data("manifest.json")
    assert manifest.get("schema") == 1 and isinstance(manifest.get("targets"), dict)
    for target, entry in manifest["targets"].items():
        key = tuple(target.split("-", 1))
        assert key in SHIPPED, target
        assert M.swarmai_pin(key, entry, M.PUBLISHER_PINS.get(key)).build == "swarmai"
    assert M.RELEASE_REPO == "xg-gh-25/SwarmAI"


def test_backend_bundle_ships_media_tools_data():
    """the packaged desktop backend carries pins.json and manifest.json next to core/media_tools.py (the Hive
    package ships every tracked backend file)"""
    spec = (REPO / "desktop" / "scripts" / "build-backend.sh").read_text(encoding="utf-8")
    assert "datas += [('core/media_tools_data', 'core/media_tools_data')]" in spec


def test_mirror_script_is_gone():
    """option A replaced the script that republished third-party builds; nothing refers to it any more"""
    gone = "mirror_" + "media_tools"                 # spelled apart, so this file is not a reference itself
    assert not (BACKEND / "scripts" / f"{gone}.py").exists()
    assert not (BACKEND / "tests" / f"test_{gone}.py").exists()
    if not (REPO / ".git").exists():
        pytest.skip("not a git checkout: git grep cannot look for references")
    r = subprocess.run(["git", "-C", str(REPO), "grep", "-l", "-e", gone], capture_output=True, text=True)
    assert r.returncode in (0, 1), f"git grep did not run: {r.stderr}"      # 1: nothing found
    assert r.stdout.split() == [], r.stdout


def _swarm_pin(www: Path, base: str, *, serve: bool = True, fallback: M.Pin | None = None) -> M.Pin:
    """SwarmAI's build of this platform as the release step names it, served under base + "rel/" (when *serve*),
    with the fixture publisher pin as its fallback"""
    key = M._platform()
    exe = ".exe" if key[0] == "win32" else ""
    name = _entry(key, release="9.9")["file"]
    top = name.rsplit(".zip", 1)[0].rsplit(".tar.xz", 1)[0]
    files = {f"{top}/ffmpeg{exe}": _fake("ffmpeg"), f"{top}/ffprobe{exe}": _fake("ffprobe"),
             f"{top}/COPYING.GPLv2.txt": b"GPL v2 fixture", f"{top}/BUILD-INFO.txt": b"SwarmAI ffmpeg 9.9 fixture"}
    data = _zip(files) if name.endswith(".zip") else _tar_xz(files)
    (www / "rel").mkdir(exist_ok=True)
    if serve:
        (www / "rel" / name).write_bytes(data)
    entry = {**_entry(key, _sha(data), release="9.9"), "size": len(data)}
    return M.swarmai_pin(key, entry, fallback or _tar_pin(www, base, pin_id="ffmpeg-9.9-publisher-fixture"),
                         base=base + "rel/")


@posix_only
def test_swarmai_build_installs_and_records_its_build(server, clean_env):
    www, base, hits = server
    pin = _swarm_pin(www, base)
    tools = M.ensure(pins=_pins(pin))
    assert (tools.pin, tools.build, tools.downloaded_from, tools.fallback_for) == (pin.id, "swarmai", "swarmai-release",
                                                                                     None)
    ready = json.loads((_folder(pin) / "ready.json").read_text())
    assert ready["build"] == "swarmai" and ready["pin"] == pin.id and "fallback_for" not in ready
    assert (_folder(pin) / "BUILD-INFO.txt").read_bytes() == b"SwarmAI ffmpeg 9.9 fixture"
    assert _requests(hits) == ["/rel/" + pin.archives[0].name]          # the publisher is never asked
    assert tools.as_dict()["build"] == "swarmai"


@posix_only
@pytest.mark.parametrize("dead", ["404", "checksum"])
def test_dead_swarmai_build_installs_the_publisher_pin(server, clean_env, dead):
    www, base, hits = server
    pin = _swarm_pin(www, base, serve=(dead != "404"))
    if dead == "checksum":
        (www / "rel" / pin.archives[0].name).write_bytes(b"replaced")
    tools = M.ensure(pins=_pins(pin))
    fb = pin.fallback
    assert (tools.pin, tools.build, tools.fallback_for) == (fb.id, "publisher", pin.id)
    assert not _folder(pin).exists()
    ready = json.loads((_folder(fb) / "ready.json").read_text())
    assert ready["build"] == "publisher" and ready["fallback_for"] == pin.id
    assert ("404" if dead == "404" else "checksum does not match") in ready["fallback_from_reason"]
    assert tools.as_dict()["fallback_for"] == pin.id
    # later calls use the publisher build at once, with no download (and without install too)
    n = len(hits)
    again = M.ensure(pins=_pins(pin), install=False)
    assert (again.pin, again.build, again.fallback_for) == (fb.id, "publisher", pin.id) and len(hits) == n
    assert M.ensure(pins=_pins(pin)).pin == fb.id and len(hits) == n


@posix_only
@pytest.mark.parametrize("failure", ["dns", "timeout", "503", "429", "cut short"])
def test_offline_swarmai_build_does_not_fall_back(server, clean_env, failure):
    www, base, _ = server
    pin = _swarm_pin(www, base)
    calls: list[str] = []

    def offline(url, dest):
        calls.append(url)
        if failure == "dns":
            raise urllib.error.URLError(OSError(-2, "Name or service not known"))
        if failure == "timeout":
            raise TimeoutError("timed out")
        if failure.isdigit():
            raise urllib.error.HTTPError(url, int(failure), "temporary", {}, None)
        raise http.client.IncompleteRead(b"x", 10)
    with pytest.raises(M.MediaToolsUnavailable, match="download failed"):
        M.ensure(pins=_pins(pin), download=offline)
    assert calls == [pin.archives[0].url]                                 # the publisher build was not tried
    assert not _folder(pin).exists() and not _folder(pin.fallback).exists()


@posix_only
@pytest.mark.parametrize("now", ["install=False", "offline", "503"])
def test_a_publisher_build_already_here_keeps_working_until_the_switch(server, clean_env, now):
    """SwarmAI's build named but not installable now: the publisher build installed before keeps answering
    (unmarked, with the reason), and the next install that can switches"""
    www, base, _ = server
    old = M.ensure(pins=_pins(_tar_pin(www, base, pin_id="ffmpeg-9.9-publisher-fixture")))
    pin = _swarm_pin(www, base)

    def blip(url, dest):
        if now == "offline":
            raise urllib.error.URLError(OSError(-2, "Name or service not known"))
        raise urllib.error.HTTPError(url, 503, "unavailable", {}, None)
    tools = (M.ensure(pins=_pins(pin), install=False) if now == "install=False"
             else M.ensure(pins=_pins(pin), download=blip))
    assert (tools.source, tools.pin, tools.build, tools.ffmpeg) == ("pinned", old.pin, "publisher", old.ffmpeg)
    assert pin.id in tools.pinned_reason and tools.fallback_for is None
    assert "fallback_for" not in json.loads((_folder(pin.fallback) / "ready.json").read_text())
    assert not _folder(pin).exists()
    switched = M.ensure(pins=_pins(pin))
    assert (switched.pin, switched.build, switched.pinned_reason) == (pin.id, "swarmai", None)


@posix_only
def test_a_fallback_that_fails_too_names_both(server, clean_env):
    www, base, _ = server
    pin = _swarm_pin(www, base, serve=False)                              # SwarmAI's build: 404, dead

    def dead_then_offline(url, dest):
        if "/rel/" in url:
            M._download(url, dest)
        raise urllib.error.URLError(OSError(-2, "Name or service not known"))
    with pytest.raises(M.MediaToolsUnavailable) as e:
        M.ensure(pins=_pins(pin), download=dead_then_offline)
    assert "404" in e.value.reason and "and the publisher build:" in e.value.reason
    assert "download failed" in e.value.reason.split("and the publisher build:", 1)[1]
    assert not _folder(pin).exists() and not _folder(pin.fallback).exists()


@posix_only
def test_a_publisher_build_installed_before_the_manifest_moves_to_swarmai_build(server, clean_env):
    """a machine that installed the publisher pin before the manifest named its target switches once"""
    www, base, _ = server
    old = M.ensure(pins=_pins(_tar_pin(www, base, pin_id="ffmpeg-9.9-publisher-fixture")))
    assert old.build == "publisher"
    pin = _swarm_pin(www, base)
    tools = M.ensure(pins=_pins(pin))
    assert (tools.pin, tools.build) == (pin.id, "swarmai")
    # and when SwarmAI's build is then dead, the publisher folder already there is kept and marked
    (www / "rel" / pin.archives[0].name).unlink()
    dead = dataclasses.replace(pin, id="ffmpeg-9.9-swarmai-dead")
    tools = M.ensure(pins=_pins(dead))
    assert (tools.pin, tools.fallback_for) == ("ffmpeg-9.9-publisher-fixture", dead.id)
    assert os.stat(tools.ffmpeg).st_ino == os.stat(old.ffmpeg).st_ino


# ---------------------------------------------------------------- several sources for the same bytes

@posix_only
def test_the_swarmai_release_is_tried_first(server, clean_env):
    www, base, hits = server
    pin = _two_source_pin(www, base)
    (www / "mirror" / "fixture.tar.xz").write_bytes((www / "fixture.tar.xz").read_bytes())
    tools = M.ensure(pins=_pins(pin))
    assert (tools.downloaded_from, tools.fallback_reason) == ("swarmai-release", None)
    assert _requests(hits) == ["/mirror/fixture.tar.xz"]                   # the publisher is never asked
    ready = json.loads((_folder(pin) / "ready.json").read_text())
    assert ready["downloaded_from"] == "swarmai-release" and ready["fallback_reason"] is None
    assert ready["archives"] == {base + "mirror/fixture.tar.xz": pin.archives[0].sha256}


@posix_only
def test_mirror_404_falls_back_to_publisher_with_same_checksum(server, clean_env):
    www, base, hits = server
    pin = _two_source_pin(www, base)                                       # the release has no such asset
    tools = M.ensure(pins=_pins(pin))
    assert tools.source == "pinned" and tools.downloaded_from == "publisher"
    assert "swarmai-release:" in tools.fallback_reason and "404" in tools.fallback_reason
    assert _requests(hits) == ["/mirror/fixture.tar.xz", "/fixture.tar.xz"]
    ready = json.loads((_folder(pin) / "ready.json").read_text())
    assert ready["downloaded_from"] == "publisher" and ready["fallback_reason"] == tools.fallback_reason
    assert ready["archives"] == {pin.archives[0].url: pin.archives[0].sha256}
    out = tools.as_dict()
    assert out["downloaded_from"] == "publisher" and out["fallback_reason"] == tools.fallback_reason
    again = M.ensure(pins=_pins(pin), install=False)                       # read back from ready.json
    assert (again.downloaded_from, again.fallback_reason) == ("publisher", tools.fallback_reason)


@posix_only
def test_mirror_asset_with_wrong_checksum_is_refused(server, clean_env):
    www, base, _ = server
    evil = _tar_xz({"ffmpeg-9.9-fixture/bin/ffmpeg": _fake("ffmpeg-evil"),
                    "ffmpeg-9.9-fixture/bin/ffprobe": _fake("ffprobe"),
                    "ffmpeg-9.9-fixture/LICENSE.txt": b"GPL fixture"})
    pin = _two_source_pin(www, base, mirror=evil)
    tools = M.ensure(pins=_pins(pin))
    assert tools.downloaded_from == "publisher" and "checksum does not match" in tools.fallback_reason
    assert "ffmpeg-evil" not in _run(tools.ffmpeg) and "ffmpeg version 9.9-fixture" in _run(tools.ffmpeg)
    # every source wrong: nothing installed, each source named
    (www / "fixture.tar.xz").write_bytes(evil)
    pin2 = dataclasses.replace(pin, id="ffmpeg-9.9-both-wrong")
    with pytest.raises(M.MediaToolsUnavailable) as e:
        M.ensure(pins=_pins(pin2))
    assert "swarmai-release:" in e.value.reason and "publisher:" in e.value.reason
    assert e.value.reason.count("checksum does not match") == 2 and "nothing installed" in e.value.reason
    assert not _folder(pin2).exists() and not list(_folder(pin2).parent.glob(".install-*"))


@posix_only
@pytest.mark.parametrize("failure", ["503", "429", "408", "dns", "timeout", "cut short"])
def test_a_temporary_failure_ends_the_install_without_the_next_source(server, clean_env, failure):
    www, base, _ = server
    pin = _two_source_pin(www, base)
    (www / "mirror" / "fixture.tar.xz").write_bytes((www / "fixture.tar.xz").read_bytes())
    calls: list[str] = []

    def flaky(url, dest):
        calls.append(url)
        if failure.isdigit():
            raise urllib.error.HTTPError(url, int(failure), "temporary", {}, None)
        if failure == "dns":
            raise urllib.error.URLError(OSError(-2, "Name or service not known"))
        if failure == "timeout":
            raise TimeoutError("timed out")
        raise http.client.IncompleteRead(b"x", 10)
    with pytest.raises(M.MediaToolsUnavailable, match="download failed") as e:
        M.ensure(pins=_pins(pin), download=flaky)
    assert calls == [base + "mirror/fixture.tar.xz"]                       # the publisher was not tried
    assert "\n" not in e.value.reason and not _folder(pin).exists()
    calls.clear()
    tools = M.ensure(pins=_pins(pin), download=lambda url, dest: (calls.append(url), M._download(url, dest)))
    assert calls == [base + "mirror/fixture.tar.xz"] and tools.downloaded_from == "swarmai-release"


@posix_only
def test_a_redirect_to_a_refused_url_is_refused(server, clean_env, tmp_path):
    www, base, _ = server
    (www / "hop.redirect").write_text(base + "fixture.tar.xz")             # http on this machine: followed
    _tar_pin(www, base)
    M._download(base + "hop", tmp_path / "hop")
    assert (tmp_path / "hop").read_bytes() == (www / "fixture.tar.xz").read_bytes()
    assert M._allowed_url("https://release-assets.githubusercontent.com/github-production-release-asset/1/x")
    # urllib's own handler would follow this; ours refuses it before connecting
    (www / "away.redirect").write_text("ftp://127.0.0.1:1/ffmpeg.tar.xz")
    with pytest.raises(OSError, match="refusing a redirect") as e:
        M._download(base + "away", tmp_path / "away")
    assert M._dead(e.value)
    # an https download never follows a redirect to plain http, not even to this machine
    with pytest.raises(OSError, match="refusing a redirect"):
        M._CheckedRedirects().redirect_request(urllib.request.Request("https://example.com/a.zip"), io.BytesIO(),
                                               302, "Found", {}, "http://127.0.0.1:18321/api")
    assert M._CheckedRedirects().redirect_request(urllib.request.Request("https://example.com/a.zip"), io.BytesIO(),
                                                  302, "Found", {}, "https://objects.example.com/a.zip") is not None
    # a source that redirects away is dead: the publisher serves the same bytes
    pin = _two_source_pin(www, base)
    (www / "mirror" / "fixture.tar.xz.redirect").write_text("ftp://127.0.0.1:1/ffmpeg.tar.xz")
    tools = M.ensure(pins=_pins(pin))
    assert tools.downloaded_from == "publisher" and "refusing a redirect" in tools.fallback_reason


@posix_only
def test_a_body_shorter_than_its_content_length_is_temporary(server, clean_env, tmp_path):
    www, base, hits = server
    (www / "cut.short").write_bytes(b"0123456789")
    with pytest.raises(http.client.IncompleteRead):
        M._download(base + "cut", tmp_path / "cut")
    pin = _two_source_pin(www, base)
    (www / "mirror" / "fixture.tar.xz.short").write_bytes((www / "fixture.tar.xz").read_bytes()[:100])
    with pytest.raises(M.MediaToolsUnavailable, match="download failed"):
        M.ensure(pins=_pins(pin))
    assert "/fixture.tar.xz" not in _requests(hits) and not _folder(pin).exists()


def test_smoke_package_checks_media_tools():
    """hive/smoke_package.sh installs the media tools through this module in its temp data folder and fails
    when they cannot encode (the script itself needs a release archive; this reads what it runs)"""
    script = (REPO / "hive" / "smoke_package.sh").read_text(encoding="utf-8")
    m = re.search(r'MEDIA="\$\(cd "\$\{APP\}/backend" && env -i .*?SWARM_DATA_DIR="\$\{HOME_DIR\}/\.swarm-ai".*?'
                  r'-m core\.media_tools --check.*?\|\| fail', script, re.S)
    assert m, "smoke_package.sh has no media tools step"


# ---------------------------------------------------------------- the CLI

def _cli(*args, env_extra=None, tmp_path=None):
    env = {k: v for k, v in os.environ.items() if k != M.MEDIA_TOOLS_ENV}
    env.update(env_extra or {})
    return subprocess.run([sys.executable, "-m", "core.media_tools", *args], cwd=str(BACKEND), env=env,
                          capture_output=True, text=True, timeout=60)


@pytest.fixture
def provisioned(tmp_path):
    folder = tmp_path / "tools"
    folder.mkdir()
    for tool in M.TOOLS:
        name = tool + (".exe" if sys.platform == "win32" else "")
        (folder / name).write_bytes(_fake(tool))
        (folder / name).chmod(0o755)
    return folder


@posix_only
def test_cli_which_prints_path_exit_0(provisioned):
    for tool in M.TOOLS:
        r = _cli("--which", tool, env_extra={M.MEDIA_TOOLS_ENV: str(provisioned)})
        assert r.returncode == 0, r.stderr
        assert r.stdout == f"{provisioned / tool}\n" and r.stderr == ""


def test_cli_unavailable_one_line_exit_2(tmp_path):
    r = _cli("--which", "ffmpeg", env_extra={M.MEDIA_TOOLS_ENV: str(tmp_path / "missing")})
    assert r.returncode == 2 and r.stdout == ""
    assert r.stderr.count("\n") == 1 and r.stderr.startswith("media_tools: SWARM_MEDIA_TOOLS=")
    r = _cli("--which", "ffplay")
    assert r.returncode == 64 and r.stdout == ""


@posix_only
def test_cli_json_report(provisioned, tmp_path):
    r = _cli("--json", "--no-install", env_extra={M.MEDIA_TOOLS_ENV: str(provisioned)})
    assert r.returncode == 0, r.stderr
    out = json.loads(r.stdout)
    assert out["ok"] is True and out["source"] == "override"
    assert out["ffmpeg"] == str(provisioned / "ffmpeg") and out["ffprobe"] == str(provisioned / "ffprobe")
    assert out["version"].startswith("ffmpeg version 9.9-fixture") and out["folder"] == str(provisioned)
    r = _cli("--json", env_extra={M.MEDIA_TOOLS_ENV: str(tmp_path / "missing")})
    assert r.returncode == 2
    out = json.loads(r.stdout)
    assert out["ok"] is False and "SWARM_MEDIA_TOOLS" in out["reason"]


# ---------------------------------------------------------------- one resolver for every consumer

CONSUMER_PATTERNS = [
    (re.compile(r"""which\(\s*["']ff(mpeg|probe)"""), "looks ffmpeg/ffprobe up on PATH itself"),
    (re.compile(r"/opt/homebrew/bin.*(ff|\bname\b)"), "hard-codes the Homebrew folder for ffmpeg"),
    (re.compile(r"""\[\s*["']ff(mpeg|probe)(\.exe)?["']\s*,"""), "runs a bare ffmpeg/ffprobe"),
    (re.compile(r"""create_subprocess_exec\(\s*["']ff(mpeg|probe)"""), "runs a bare ffmpeg/ffprobe"),
    (re.compile(r"brew install ffmpeg|winget install Gyan|apt(-get)? install ffmpeg|dnf install ffmpeg"),
     "tells the person to install ffmpeg"),
]


MULTILINE_EXEC = re.compile(r"""(create_subprocess_exec|Popen|run|call|check_output|check_call)\(\s*\[?\s*["']ff(mpeg|probe)""")


def test_no_consumer_finds_ffmpeg_itself():
    """every ffmpeg/ffprobe consumer in the backend and the skills (code, tests and the docs an agent follows) takes
    them from core.media_tools; only that module looks at PATH"""
    me = Path(__file__).resolve()
    allowed = {(BACKEND / "core" / "media_tools.py").resolve(), me}
    bad = []
    for path in sorted(BACKEND.rglob("*")):
        if path.suffix not in (".py", ".md", ".sh", ".mjs") or not path.is_file():
            continue
        rel = path.relative_to(BACKEND).parts
        if rel[0] in (".venv", "node_modules", "build", "dist") or "node_modules" in rel or path.resolve() in allowed:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        if "ffmpeg" not in text and "ffprobe" not in text and "homebrew" not in text:
            continue
        for i, line in enumerate(text.splitlines(), 1):
            for pat, why in CONSUMER_PATTERNS:
                if pat.search(line):
                    bad.append(f"{path.relative_to(REPO)}:{i}: {why}: {line.strip()[:120]}")
        if path.suffix == ".py":                       # a call whose arguments start on the next line
            for m in MULTILINE_EXEC.finditer(text):
                bad.append(f"{path.relative_to(REPO)}:{text.count(chr(10), 0, m.start()) + 1}: runs a bare "
                           f"ffmpeg/ffprobe: {' '.join(m.group(0).split())[:120]}")
    assert not bad, "\n".join(bad)


def test_the_consumer_scan_sees_a_multi_line_exec():
    old_shape = 'proc = await asyncio.create_subprocess_exec(\n                "ffmpeg", "-y",\n'
    assert MULTILINE_EXEC.search(old_shape)
    assert not MULTILINE_EXEC.search('await asyncio.create_subprocess_exec(\n    str(ffmpeg), "-y",')


# ---------------------------------------------------------------- opt-in: the real pins

REAL = os.environ.get("MEDIA_TOOLS_REAL_DOWNLOAD") == "1"
real_only = pytest.mark.skipif(not REAL, reason="downloads every pinned archive: set MEDIA_TOOLS_REAL_DOWNLOAD=1")


@real_only
@pytest.mark.integration
@pytest.mark.timeout(1800)
@pytest.mark.parametrize("platform_key, pin_id", [(k, p.id) for k in sorted(SHIPPED)
                                                 for p in (M.PINS[k], M.PINS[k].fallback) if p is not None],
                         ids=lambda v: "-".join(v) if isinstance(v, tuple) else v)
def test_real_download_every_pin(platform_key, pin_id, tmp_path):
    """each pinned archive (SwarmAI's build where the manifest names one, and every publisher build) is still
    where each of its pin's sources says, byte for byte"""
    pin = M.PINS[platform_key] if M.PINS[platform_key].id == pin_id else M.PINS[platform_key].fallback
    for src in pin.sources:
        for a in pin.archives:
            dest = tmp_path / a.name
            M._download(src.url(a), dest)
            assert M._sha256(dest) == a.sha256, src.url(a)
            dest.unlink()


@real_only
@pytest.mark.integration
@pytest.mark.timeout(1800)
def test_real_download_installs_on_this_platform(clean_env):
    """the pin of this machine installs, runs, has no --enable-nonfree, and encodes H.264 yuv420p + AAC"""
    if M.pin_for_platform() is None:
        pytest.skip(f"no pin for {M._platform()}")
    tools = M.ensure()
    assert tools.source == "pinned"
    conf = subprocess.run([str(tools.ffmpeg), "-hide_banner", "-buildconf"], capture_output=True, text=True).stdout
    assert "--enable-libx264" in conf and "--enable-nonfree" not in conf
    assert M.check(tools)["codecs"] == ["aac", "h264"]


@posix_only
def test_a_download_cut_short_is_one_reason(server, clean_env):
    import http.client
    www, base, _ = server
    pin = _tar_pin(www, base)

    def cut_short(url, dest):
        raise http.client.IncompleteRead(b"partial", 100)
    with pytest.raises(M.MediaToolsUnavailable, match="download failed") as e:
        M.ensure(pins=_pins(pin), download=cut_short)
    assert "\n" not in e.value.reason and not _folder(pin).exists()



# ---------------------------------------------------------------- archive guards, the install lock, the deadline

@posix_only
def test_a_symlink_or_oversized_member_is_refused(server, clean_env, monkeypatch):
    www, base, _ = server
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:xz") as tf:
        link = tarfile.TarInfo("t/ffmpeg")
        link.type, link.linkname = tarfile.SYMTYPE, "/bin/sh"
        tf.addfile(link)
        info = tarfile.TarInfo("t/ffprobe")
        data = _fake("ffprobe")
        info.size = len(data)
        tf.addfile(info, io.BytesIO(data))
    (www / "link.tar.xz").write_bytes(buf.getvalue())
    pin = M.Pin("ffmpeg-link", "9.9", "fixture", "GPL", "fixture",
                (M.Archive(base + "link.tar.xz", _sha(buf.getvalue()), 1, {"ffmpeg": "t/ffmpeg", "ffprobe": "t/ffprobe"}),))
    with pytest.raises(M.MediaToolsUnavailable, match="not a regular file"):
        M.ensure(pins=_pins(pin))
    assert not _folder(pin).exists()
    monkeypatch.setattr(M, "MEMBER_MAX_BYTES", 10)
    big = _tar_pin(www, base, pin_id="ffmpeg-big")
    with pytest.raises(M.MediaToolsUnavailable, match="larger than 10 bytes"):
        M.ensure(pins=_pins(big))
    assert not _folder(big).exists()


@posix_only
def test_an_install_past_its_deadline_stops(server, clean_env, monkeypatch):
    www, base, _ = server
    pin = _tar_pin(www, base)
    monkeypatch.setattr(M, "INSTALL_TIMEOUT_S", -1)
    with pytest.raises(M.MediaToolsUnavailable, match="did not finish in"):
        M.ensure(pins=_pins(pin))
    assert not _folder(pin).exists() and not list(_folder(pin).parent.glob(".install-*"))


def test_the_lock_is_released_only_by_its_owner_and_taken_over_when_abandoned(tmp_path, monkeypatch):
    folder = tmp_path / "media_tools" / "pin"
    lock, token = M._lock(folder)
    assert (lock / "owner").read_text() == token
    M._unlock(lock, "someone-else")                  # a waiter that took over must not lose its lock
    assert lock.is_dir()
    # abandoned: no beat for LOCK_STALE_S -> the next installer takes it over
    monkeypatch.setattr(M, "LOCK_STALE_S", 0)
    old = os.stat(lock).st_mtime - 10
    os.utime(lock, (old, old))
    lock2, token2 = M._lock(folder)
    assert token2 != token and (lock2 / "owner").read_text() == token2
    M._unlock(lock, token)                           # the first owner, coming back, leaves it alone
    assert lock2.is_dir()
    M._unlock(lock2, token2)
    assert not lock2.exists()


@posix_only
def test_background_install_runs_once_on_its_own_thread(server, clean_env, monkeypatch):
    www, base, _ = server
    pin = _tar_pin(www, base)
    monkeypatch.setattr(M, "PINS", _pins(pin))
    monkeypatch.setattr(M, "_BG", {"future": None})
    seen = []
    real_install = M._install

    def install(*a, **kw):
        seen.append(threading.current_thread().name)
        return real_install(*a, **kw)
    monkeypatch.setattr(M, "_install", install)
    fut = M.install_in_background()
    assert M.install_in_background() is fut or fut.done()
    tools = fut.result(timeout=60)
    assert tools.source == "pinned" and seen and all(n.startswith("media-tools-install") for n in seen)
    monkeypatch.setenv(M.MEDIA_TOOLS_ENV, "system")
    assert M.install_in_background() is None          # an override: nothing to install


def test_a_beat_refreshes_the_lock_and_staged_folder(tmp_path):
    lock, work = tmp_path / "x.lock", tmp_path / ".install-x"
    lock.mkdir()
    work.mkdir()
    for d in (lock, work):
        os.utime(d, (1, 1))
    M._CTX.install = {"paths": (lock, work), "deadline": 1e18, "last": 0.0}
    try:
        M._beat()
    finally:
        M._CTX.install = None
    assert os.stat(lock).st_mtime > 1000 and os.stat(work).st_mtime > 1000


@posix_only
def test_an_install_finishing_second_keeps_the_first_folder(server, clean_env):
    www, base, _ = server
    pin = _tar_pin(www, base)
    first = M.ensure(pins=_pins(pin))
    inode = os.stat(first.ffmpeg).st_ino
    lock, token = M._lock(_folder(pin))
    try:
        M._install(_folder(pin), pin, M._download, lock)    # a racing installer that lost the lock
    finally:
        M._unlock(lock, token)
    assert os.stat(first.ffmpeg).st_ino == inode            # the folder in use was not replaced


@posix_only
def test_a_pending_background_install_never_holds_the_process_at_exit(tmp_path):
    """the install thread is a daemon: a backend stopped during a first-use download exits at once"""
    script = tmp_path / "exit_during_install.py"
    script.write_text(
        "import threading, time\n"
        "from core import media_tools as M\n"
        "M.PINS = {M._platform(): M.Pin('p', '1', 'x', 'GPL', 'x', (M.Archive('https://127.0.0.1/a.zip', '0' * 64, 1, {}),))}\n"
        "M._download = lambda url, dest: time.sleep(600)\n"
        "fut = M.install_in_background()\n"
        "time.sleep(0.5)\n"
        "assert not fut.done()\n"
        "print('exiting')\n")
    env = {k: v for k, v in os.environ.items() if k != M.MEDIA_TOOLS_ENV}
    r = subprocess.run([sys.executable, "-c", script.read_text()], cwd=str(BACKEND), env=env, capture_output=True,
                       text=True, timeout=30)                  # -c: this backend (the cwd) first on the import path
    assert r.returncode == 0 and "exiting" in r.stdout, r.stderr


@pytest.mark.skipif(not os.environ.get("MEDIA_TOOLS_BUILT_ARCHIVE"),
                    reason="installs a build_ffmpeg.py archive: set MEDIA_TOOLS_BUILT_ARCHIVE=<archive>")
@pytest.mark.integration
@pytest.mark.timeout(600)
def test_built_archive_installs_and_encodes(server, clean_env):
    """a SwarmAI build (its manifest line beside it, as build_ffmpeg.py writes them) installs through the real
    install path from a local server, and the product's own check encodes and reads back H.264 + AAC"""
    www, base, _ = server
    archive = Path(os.environ["MEDIA_TOOLS_BUILT_ARCHIVE"]).resolve()
    line = json.loads(archive.with_name(archive.name.rsplit(".zip", 1)[0].rsplit(".tar.xz", 1)[0] + ".json")
                      .read_text(encoding="utf-8"))
    if line["target"] != "-".join(M._platform()):
        pytest.skip(f"{line['target']} does not run here")
    (www / "rel").mkdir()
    (www / "rel" / archive.name).write_bytes(archive.read_bytes())
    pins = M.pins_from_manifest({"targets": {line["target"]: line}}, base=base + "rel/")
    tools = M.ensure(pins=pins)
    assert (tools.source, tools.build, tools.downloaded_from) == ("pinned", "swarmai", "swarmai-release")
    assert tools.version.startswith("ffmpeg version " + line["ffmpeg_version"])
    assert M.check(tools)["codecs"] == ["aac", "h264"]

