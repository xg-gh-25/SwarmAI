"""core.media_tools: the pinned ffmpeg/ffprobe every SwarmAI feature uses.

The install tests serve a fixture archive (fake ffmpeg/ffprobe shell scripts) from a local HTTP server and run
the real downloader, checksum check, extraction, verification and ready.json flow; PATH holds no ffmpeg
(an empty folder), SWARM_DATA_DIR is the per-test folder conftest sets. The fake tools are POSIX shell
scripts, so those tests do not run on Windows.

One opt-in test downloads every real pin (MEDIA_TOOLS_REAL_DOWNLOAD=1; minutes and ~600 MB) and installs and
encodes with the one for this machine.
"""
from __future__ import annotations

import functools
import hashlib
import http.server
import io
import json
import os
import re
import subprocess
import sys
import tarfile
import threading
import zipfile
from pathlib import Path

import pytest

from core import media_tools as M

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
DESIGN_NOTE = REPO / "docs" / "design" / "2026-11-30-media-tools.md"
SHIPPED = {("darwin", "arm64"), ("darwin", "x64"), ("win32", "x64"), ("linux", "x64"), ("linux", "arm64")}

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
    """a local HTTP server over tmp_path/www; yields (folder, base_url, request log)"""
    www = tmp_path / "www"
    www.mkdir()
    hits: list[str] = []

    class Handler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            hits.append(self.path)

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
    assert set(M.PINS) == SHIPPED
    ids = [p.id for p in M.PINS.values()]
    assert len(set(ids)) == len(ids)
    for (system, arch), pin in M.PINS.items():
        assert pin.version and pin.builds[0].archives == pin.archives
        names = [b.name for b in pin.builds]
        assert len(set(names)) == len(names), pin.id
        for build in pin.builds:                       # every build, not only the first
            assert build.name and build.publisher and build.source and "GPL" in build.licence
            assert not build.rosetta or (system, arch) == ("darwin", "arm64"), (pin.id, build.name)
            exe = ".exe" if system == "win32" else ""
            outputs = {name for a in build.archives for name in a.members}
            assert {f"ffmpeg{exe}", f"ffprobe{exe}"} <= outputs, (pin.id, build.name)
            for a in build.archives:
                assert a.url.startswith("https://") and re.fullmatch(r"[0-9a-f]{64}", a.sha256) and a.size > 1_000_000
                assert a.url.endswith((".zip", ".tar.xz")), a.url


def test_the_apple_silicon_pin_falls_back_to_the_versioned_intel_build():
    """osxexperts.net keeps only its newest build: the arm64 pin's second build is evermeet.cx's versioned
    x86_64 build of the same version (the macOS x86_64 pin's own archives), run through Rosetta 2"""
    arm, intel = M.PINS[("darwin", "arm64")], M.PINS[("darwin", "x64")]
    native, fallback = arm.builds
    assert native.publisher == "osxexperts.net" and not native.rosetta
    assert fallback.publisher == "evermeet.cx" and fallback.rosetta and "Rosetta" in fallback.name
    assert fallback.archives == intel.archives and arm.version == intel.version
    assert all(re.search(rf"/ff(mpeg|probe)-{re.escape(arm.version)}\.zip$", a.url) for a in fallback.archives)


def _note_table() -> set[tuple[str, str, str, str]]:
    """the design note's pin table: (platform, n. build, url, sha256) per row"""
    rows = set()
    for line in DESIGN_NOTE.read_text(encoding="utf-8").splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if len(cells) == 4 and re.fullmatch(r"(linux|win32|darwin) (x64|arm64)", cells[0]):
            rows.add(tuple(cells))
    return rows


def test_design_note_lists_every_pin():
    """the note's pin table holds one row per archive of every build, in the code's order, and nothing else"""
    note = DESIGN_NOTE.read_text(encoding="utf-8")
    expected = set()
    for (system, arch), pin in M.PINS.items():
        assert pin.id in note
        for n, build in enumerate(pin.builds, 1):
            for a in build.archives:
                expected.add((f"{system} {arch}", f"{n}. {build.name}", a.url, a.sha256))
    assert _note_table() == expected
    assert "--enable-nonfree" in note and "libx264" in note
    assert "softwareupdate --install-rosetta --agree-to-license" in note and "Rosetta 2" in note


def test_the_weekly_watch_fails_on_a_fallback_install():
    """a fallback build keeps users working, so the weekly job must fail on it: otherwise a dead first build
    would no longer be seen. On Apple silicon it also installs and encodes through the Rosetta fallback.
    A presence guard only (the checks are still in the workflow): whether they behave is shown by the job's
    own runs on GitHub, which this host cannot start."""
    wf = (REPO / ".github" / "workflows" / "media-tools.yml").read_text(encoding="utf-8")
    install = wf.split("install-and-encode:", 1)[1].split("every-pin:", 1)[0]
    assert re.search(r"d\.get\('fallback_reason'\) is None", install), "the install job ignores a fallback install"
    assert "macos-14" in install and re.search(r"fallbacks\[0\]\.name", install), "no Rosetta fallback step"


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


EVERY_ARCHIVE = sorted({a.url: a for p in M.PINS.values() for b in p.builds for a in b.archives}.values(),
                       key=lambda a: a.url)       # each URL once: two pins may share a build's archives


@real_only
@pytest.mark.integration
@pytest.mark.timeout(1800)
@pytest.mark.parametrize("archive", EVERY_ARCHIVE, ids=lambda a: Path(a.url).name)
def test_real_download_every_pin(archive, tmp_path):
    """each archive of every build of every pin is still where the pin says, byte for byte"""
    dest = tmp_path / Path(archive.url).name
    M._download(archive.url, dest)
    assert M._sha256(dest) == archive.sha256, archive.url


@real_only
@pytest.mark.integration
@pytest.mark.timeout(1800)
def test_real_download_installs_on_this_platform(clean_env):
    """the pin of this machine installs, runs, has no --enable-nonfree, and encodes H.264 yuv420p + AAC"""
    if M.pin_for_platform() is None:
        pytest.skip(f"no pin for {M._platform()}")
    tools = M.ensure()
    assert tools.source == "pinned" and tools.fallback_reason is None, tools.fallback_reason   # the first build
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


# ---------------------------------------------------------------- more than one build: tried in order

def _fallback_pin(www: Path, base: str, *, sha=None, rosetta=False, first="gone.tar.xz") -> M.Pin:
    """a pin whose own archive is *first* (absent from the server: a 404) and whose second build is the
    tar fixture"""
    second = _tar_pin(www, base, sha=sha)
    dead = M.Archive(base + first, "1" * 64, 1000, dict(second.archives[0].members))
    return M.Pin(id="ffmpeg-9.9-two-builds", version="9.9", publisher="first-publisher", licence="GPL first",
                 source="first source", archives=(dead,),
                 fallbacks=(M.Build("second-publisher x86_64", "second-publisher", "GPL second", "second source",
                                    second.archives, rosetta=rosetta),))


@posix_only
def test_a_dead_first_build_falls_back_to_the_next(server, clean_env):
    www, base, hits = server
    pin = _fallback_pin(www, base)
    notices = []
    tools = M.ensure(pins=_pins(pin), notice=notices.append)
    folder = _folder(pin)
    assert tools.source == "pinned" and tools.pin == pin.id and tools.folder == folder
    assert tools.build == "second-publisher x86_64"
    assert "first-publisher" in tools.fallback_reason and "404" in tools.fallback_reason
    assert "\n" not in tools.fallback_reason
    assert "ffmpeg version 9.9-fixture" in _run(tools.ffmpeg)
    ready = json.loads((folder / "ready.json").read_text())
    # the build actually installed is credited, never the first one
    assert (ready["build"], ready["publisher"], ready["licence"], ready["source"]) == \
        ("second-publisher x86_64", "second-publisher", "GPL second", "second source")
    assert ready["archives"] == {a.url: a.sha256 for a in pin.fallbacks[0].archives}
    assert ready["fallback_reason"] == tools.fallback_reason and ready["rosetta"] is False
    assert (folder / "LICENSE.txt").is_file() and not (folder / "ffplay").exists()
    assert list(dict.fromkeys(h for h in hits if h.endswith(".tar.xz"))) == ["/gone.tar.xz", "/fixture.tar.xz"]
    assert len(notices) == 2 and "first-publisher" in notices[0]
    assert "could not be installed" in notices[1] and "trying second-publisher x86_64" in notices[1]
    assert not list(folder.parent.glob(".install-*")) and not list(folder.parent.glob("*.lock"))
    again = M.ensure(pins=_pins(pin))                                # ready: the result still names the build
    assert again.build == tools.build and again.fallback_reason == tools.fallback_reason


@posix_only
def test_a_fallback_with_a_wrong_checksum_installs_nothing(server, clean_env):
    www, base, hits = server
    pin = _fallback_pin(www, base, sha="0" * 64)
    with pytest.raises(M.MediaToolsUnavailable) as e:
        M.ensure(pins=_pins(pin))
    reason = e.value.reason
    assert "\n" not in reason and "no build of the pinned ffmpeg 9.9 could be installed" in reason
    assert "first-publisher: the pinned ffmpeg download failed" in reason
    assert "second-publisher x86_64: the pinned ffmpeg archive checksum does not match" in reason
    assert "/fixture.tar.xz" in hits                                 # it was downloaded, and refused
    folder = _folder(pin)
    assert not folder.exists()
    assert not list(folder.parent.glob(".install-*")) and not list(folder.parent.glob("*.lock"))


@posix_only
def test_the_deadline_stops_before_the_next_build(server, clean_env, monkeypatch):
    www, base, hits = server
    (www / "slow.tar.xz").write_bytes(b"x" * 1000)                    # served: the deadline hits mid-download
    pin = _fallback_pin(www, base, first="slow.tar.xz")
    monkeypatch.setattr(M, "INSTALL_TIMEOUT_S", -1)
    with pytest.raises(M.MediaToolsUnavailable, match="did not finish in") as e:
        M.ensure(pins=_pins(pin))
    assert "second-publisher" not in e.value.reason
    assert "/fixture.tar.xz" not in hits                             # the next build was never tried
    assert not _folder(pin).exists() and not list(_folder(pin).parent.glob(".install-*"))


def _probe(tmp_path: Path, exit_code: int) -> tuple[str, ...]:
    script = tmp_path / f"arch-probe-{exit_code}"
    script.write_text(f"#!/bin/sh\nexit {exit_code}\n")
    script.chmod(0o755)
    return (str(script),)


@pytest.fixture
def commands(monkeypatch):
    """every command core.media_tools runs, in order"""
    ran: list[list[str]] = []
    real = subprocess.run

    def run(cmd, *a, **kw):
        ran.append([str(c) for c in cmd])
        return real(cmd, *a, **kw)
    monkeypatch.setattr(M.subprocess, "run", run)
    return ran


@posix_only
def test_without_rosetta_an_x86_build_is_refused_in_one_line(server, clean_env, tmp_path, monkeypatch, commands):
    www, base, hits = server
    pin = _fallback_pin(www, base, rosetta=True)
    probe = _probe(tmp_path, 1)                                      # a Mac without Rosetta 2 (simulated)
    monkeypatch.setattr(M, "ROSETTA_PROBE", probe)
    notices = []
    with pytest.raises(M.MediaToolsUnavailable) as e:
        M.ensure(pins=_pins(pin), notice=notices.append)
    assert len(notices) == 1 and "trying" not in notices[0]          # no download is announced that never starts
    reason = e.value.reason
    assert "\n" not in reason and "Rosetta 2 is not installed" in reason
    assert "`softwareupdate --install-rosetta --agree-to-license`" in reason
    assert "/fixture.tar.xz" not in hits                             # the x86_64 build was never downloaded
    assert commands == [list(probe)]                                 # the probe, and no installer, ever
    assert not _folder(pin).exists() and not list(_folder(pin).parent.glob(".install-*"))


@pytest.mark.parametrize("message", ["Not Found", "N" * 700], ids=["short", "long reason"])
def test_the_rosetta_line_is_whole_in_the_real_apple_silicon_reason(clean_env, tmp_path, monkeypatch, commands,
                                                                     message):
    """the real arm64 pin with every download gone and no Rosetta: the one line still ends in the person's command,
    however long the native build's own reason is"""
    import urllib.error

    def gone(url, dest):
        raise urllib.error.HTTPError(url, 404, message, None, None)
    probe = _probe(tmp_path, 1)
    monkeypatch.setattr(M, "ROSETTA_PROBE", probe)
    with pytest.raises(M.MediaToolsUnavailable) as e:
        M.ensure(pins={M._platform(): M.PINS[("darwin", "arm64")]}, download=gone)
    reason = e.value.reason
    assert "\n" not in reason and "osxexperts.net: the pinned ffmpeg download failed" in reason
    assert "evermeet.cx x86_64 (Rosetta 2): it is an x86_64 build and Rosetta 2 is not installed" in reason
    assert "`softwareupdate --install-rosetta --agree-to-license`, then try again" in reason
    assert reason.endswith("not on PATH")                            # nothing cut short
    assert commands == [list(probe)]


@posix_only
def test_with_rosetta_the_x86_build_installs(server, clean_env, tmp_path, monkeypatch, commands):
    www, base, _ = server
    pin = _fallback_pin(www, base, rosetta=True)
    probe = _probe(tmp_path, 0)
    monkeypatch.setattr(M, "ROSETTA_PROBE", probe)
    tools = M.ensure(pins=_pins(pin))
    assert tools.source == "pinned" and tools.build == "second-publisher x86_64"
    assert json.loads((_folder(pin) / "ready.json").read_text())["rosetta"] is True
    assert commands[0] == list(probe) and not any("softwareupdate" in " ".join(c) for c in commands)


@posix_only
@pytest.mark.parametrize("code", [503, 429])
def test_a_temporary_failure_of_the_first_build_never_falls_back(server, clean_env, code):
    """a server error or a rate limit may pass: the native build may still be there, so the install ends and the
    next one tries it again, instead of leaving that Mac on the slower fallback for good"""
    import urllib.error
    www, base, hits = server
    pin = _fallback_pin(www, base)

    def flaky(url, dest):
        if url.endswith("/gone.tar.xz"):
            raise urllib.error.HTTPError(url, code, "busy", None, None)
        M._download(url, dest)
    with pytest.raises(M.MediaToolsUnavailable) as e:
        M.ensure(pins=_pins(pin), download=flaky)
    assert f"HTTP Error {code}" in e.value.reason and "may be temporary, so no other build was tried" in e.value.reason
    assert "/fixture.tar.xz" not in hits and not _folder(pin).exists()
    assert not list(_folder(pin).parent.glob(".install-*")) and not list(_folder(pin).parent.glob("*.lock"))


def test_which_download_failures_say_the_archive_is_gone():
    import http.client
    import socket
    import urllib.error

    def http_error(code):
        return urllib.error.HTTPError("https://x/a.zip", code, "x", None, None)
    gone = [http_error(404), http_error(410), http_error(403)]
    temporary = [http_error(503), http_error(500), http_error(429), http_error(408),
                 urllib.error.URLError(socket.gaierror(8, "nodename nor servname provided")),   # offline on macOS
                 urllib.error.URLError(socket.gaierror(-3, "Temporary failure in name resolution")),
                 urllib.error.URLError(ConnectionRefusedError(61, "refused")), TimeoutError("timed out"),
                 ConnectionResetError(54, "reset"), http.client.IncompleteRead(b"x", 10)]
    assert all(M._gone(e) for e in gone) and not any(M._gone(e) for e in temporary)
