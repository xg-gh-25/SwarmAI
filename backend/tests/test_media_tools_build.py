"""scripts/media-tools: SwarmAI's own ffmpeg build (build_ffmpeg.py), its self-test (selftest.py) and the
release step (release_ffmpeg.py).

No compiler and no network here: the inputs come from a local server, the binaries are fixture scripts or
hand-made executable headers, and gh is a fixture program on PATH that records its calls. The real build
is ``python scripts/media-tools/build_ffmpeg.py build --target <t> --out DIR`` (a few minutes per target);
test_media_tools.py::test_built_archive_installs_and_encodes installs its result through the product.
"""
from __future__ import annotations

import functools
import hashlib
import http.server
import importlib.util
import json
import os
import re
import struct
import sys
import tarfile
import threading
import zipfile
from pathlib import Path

import pytest

from core import media_tools as M

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
SCRIPTS = REPO / "scripts" / "media-tools"
posix_only = pytest.mark.skipif(sys.platform == "win32", reason="the fixture programs are POSIX shell scripts")


def _load(name: str):
    if str(SCRIPTS) not in sys.path:
        sys.path.insert(0, str(SCRIPTS))
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


B = _load("build_ffmpeg")
S = _load("selftest")
R = _load("release_ffmpeg")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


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
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield www, f"http://127.0.0.1:{httpd.server_address[1]}/", hits
    finally:
        httpd.shutdown()
        httpd.server_close()


# ---------------------------------------------------------------- inputs

def test_fetch_refuses_an_input_whose_checksum_differs(server, tmp_path):
    www, base, _ = server
    (www / "src.tar.gz").write_bytes(b"the real source")
    (www / "mirror").mkdir()
    (www / "mirror" / "src.tar.gz").write_bytes(b"a replaced copy")
    item = {"file": "src.tar.gz", "url": base + "src.tar.gz", "sha256": _sha(b"the real source")}
    # SwarmAI's release copy differs: refused, the upstream file with the pinned bytes is taken
    got = B.fetch(item, tmp_path / "dl", base + "mirror/")
    assert got.read_bytes() == b"the real source"
    # every source differs from the pin: the build stops, no file is left behind
    with pytest.raises(B.BuildError, match="src.tar.gz could not be had with its pinned SHA-256") as e:
        B.fetch({**item, "sha256": "0" * 64}, tmp_path / "dl2", base + "mirror/")
    assert e.value.args[0].count("is not the pinned") == 2
    assert not (tmp_path / "dl2" / "src.tar.gz").exists()


def test_a_build_stops_before_configure_when_an_input_is_wrong(server, tmp_path):
    """build(): a wrong FFmpeg tarball stops the build before any tool or configure runs, and no archive is
    written"""
    www, base, _ = server
    (www / "ffmpeg-9.9.tar.xz").write_bytes(b"not FFmpeg")
    pins = json.loads((REPO / "backend" / "core" / "media_tools_data" / "pins.json").read_text())
    pins["ffmpeg"] = {**pins["ffmpeg"], "file": "ffmpeg-9.9.tar.xz", "url": base + "ffmpeg-9.9.tar.xz"}
    offline_release = []

    def get(url, dest):
        if url.startswith("https://"):
            offline_release.append(url)
            raise OSError("no network in this test")
        B.download(url, dest)
    target = {("linux", "arm64"): "linux-arm64", ("linux", "x64"): "linux-x64",
              ("darwin", "arm64"): "darwin-arm64", ("darwin", "x64"): "darwin-x64"}.get(B.host())
    if target is None:
        pytest.skip(f"no target builds on {B.host()}")
    out, work = tmp_path / "out", tmp_path / "work"
    with pytest.raises(B.BuildError, match="ffmpeg-9.9.tar.xz could not be had"):
        B.build(target, out, work, tmp_path / "dl", 2, defer_selftest=False, signature=True, python=sys.executable,
                pins=pins, get=get)
    assert not out.exists() or not list(out.iterdir())
    assert not (work / "logs").exists() or not list((work / "logs").iterdir())     # no step ran
    assert offline_release and all("/releases/download/media-tools-ffmpeg-" in u for u in offline_release)


def test_extract_refuses_links_and_paths_outside(tmp_path):
    good = tmp_path / "good.tar"
    with tarfile.open(good, "w") as tf:
        for name in ("pkg-1/configure", "pkg-1/src/a.c"):
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = 1, 0o755, 1_000_000
            tf.addfile(info, __import__("io").BytesIO(b"x"))
    top = B.extract(good, tmp_path / "x")
    assert top.name == "pkg-1" and (top / "src" / "a.c").read_bytes() == b"x"
    assert int((top / "configure").stat().st_mtime) == 1_000_000      # make compares the times it carries
    for bad_name, kind in (("../evil", tarfile.REGTYPE), ("pkg-1/link", tarfile.SYMTYPE)):
        bad = tmp_path / f"bad-{kind!r}.tar"
        with tarfile.open(bad, "w") as tf:
            info = tarfile.TarInfo(bad_name)
            info.type, info.linkname = kind, "/etc/passwd"
            tf.addfile(info)
        with pytest.raises(B.BuildError, match="refusing the member"):
            B.extract(bad, tmp_path / "y")


FAKE_GPG = """#!/bin/sh
# prints the status lines gpg prints: the key it imported ($FAKE_GPG_KEY), the key that signed ($FAKE_GPG_SIGNER)
case "$*" in
  *--import*) echo "[GNUPG:] IMPORT_OK 1 $FAKE_GPG_KEY"; exit 2 ;;
  *--verify*) [ "$FAKE_GPG_BAD" = "1" ] && { echo "[GNUPG:] BADSIG 1234 fixture"; exit 1; }
              echo "[GNUPG:] GOODSIG 1234 fixture"; echo "[GNUPG:] VALIDSIG SUB 2026-11-30 0 4 0 1 10 00 $FAKE_GPG_SIGNER"
              # "exit": a valid signature by the key printed, then a second, bad one in the same .asc (gpg exits 1)
              [ "$FAKE_GPG_BAD" = "exit" ] && { echo "[GNUPG:] BADSIG 5678 another"; exit 1; }
              exit 0 ;;
esac
exit 0
"""


@pytest.fixture
def fake_gpg(tmp_path, monkeypatch):
    bin_dir = tmp_path / "gpgbin"
    bin_dir.mkdir()
    (bin_dir / "gpg").write_text(FAKE_GPG)
    (bin_dir / "gpg").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")

    def use(key, signer, bad=False):
        monkeypatch.setenv("FAKE_GPG_KEY", key)
        monkeypatch.setenv("FAKE_GPG_SIGNER", signer)
        if bad:
            monkeypatch.setenv("FAKE_GPG_BAD", "1" if bad is True else bad)
        else:
            monkeypatch.delenv("FAKE_GPG_BAD", raising=False)
    return use


PINNED, OTHER = "A" * 40, "B" * 40


@posix_only
@pytest.mark.parametrize("key, signer, bad, ok", [(PINNED, PINNED, False, True), (PINNED, OTHER, False, False),
                                                  (OTHER, PINNED, False, False), (PINNED, PINNED, True, False),
                                                  (PINNED, PINNED, "exit", False)],
                         ids=["pinned-key-signed", "other-signer", "other-key-imported", "bad-signature",
                              "valid-and-bad-signature"])
def test_the_ffmpeg_signature_is_checked_against_the_pinned_key(server, tmp_path, fake_gpg, key, signer, bad, ok):
    """gpg's status lines decide: FFmpeg's pinned key imported, and a VALIDSIG by it (a gpg without an agent
    exits non-zero on import, as the fake does)"""
    www, base, _ = server
    (www / "key.asc").write_text("key")
    tarball, sig = tmp_path / "ffmpeg-9.9.tar.xz", tmp_path / "ffmpeg-9.9.tar.xz.asc"
    tarball.write_bytes(b"source")
    sig.write_text("signature")
    fake_gpg(key, signer, bad)
    work = tmp_path / "work"
    work.mkdir()
    if ok:
        assert PINNED in B.verify_signature(tarball, sig, base + "key.asc", PINNED, work)
    else:                     # valid-and-bad-signature: only gpg's exit code refuses it (a VALIDSIG by the key is there)
        with pytest.raises(B.BuildError, match="release key"):
            B.verify_signature(tarball, sig, base + "key.asc", PINNED, work)


@posix_only
def test_the_release_refuses_sources_whose_signature_does_not_verify(server, tmp_path, fake_gpg):
    """the release step always checks the FFmpeg signature: another signer refuses it before anything is
    gathered for upload"""
    www, base, _ = server
    pins = B.load_pins()
    for item, data in ((pins["ffmpeg"], b"ffmpeg source"), (pins["x264"], b"x264 source"),
                       (pins["musl"], b"musl source")):
        (www / item["file"]).write_bytes(data)
        item.update(url=base + item["file"], sha256=_sha(data))
    (www / pins["ffmpeg"]["signature_file"]).write_bytes(b"sig")
    pins["ffmpeg"].update(signature_url=base + pins["ffmpeg"]["signature_file"], signature_sha256=_sha(b"sig"),
                          key_url=base + pins["ffmpeg"]["signature_file"])

    def local_only(url, dest):
        if url.startswith("https://"):
            raise OSError("no network in this test")
        B.download(url, dest)
    fake_gpg(pins["ffmpeg"]["key_fingerprint"], OTHER)
    rel, work = tmp_path / "rel", tmp_path / "work"
    rel.mkdir()
    work.mkdir()
    with pytest.raises(R.Refused, match="does not verify against FFmpeg's release key"):
        R.gather_sources(pins, rel, tmp_path / "dl", work, get=local_only)
    assert not (rel / R.SOURCES_FILE).exists() and not list(rel.iterdir())


# ---------------------------------------------------------------- the configuration

def test_configuration_policy():
    deployment = B.macos_deployment_target()
    for target in B.TARGETS:
        for cross in (False, True):
            flags = B.ffmpeg_flags(target, deployment, "x86_64-w64-mingw32-gcc", cross)
            B.check_configuration(flags)
            assert set(B.REQUIRED_FLAGS) <= set(flags)
            assert [f for f in flags if f.startswith("--enable-lib")] == ["--enable-libx264"]
            assert not [f for f in flags if re.search(r"(^|[=\s])/", f)], flags      # no host path in -buildconf
    base = B.ffmpeg_flags("linux-arm64", None, None, False)
    # build-time helpers run during make: built by the host gcc, not musl-gcc, whose dynamic
    # loader the --disable-shared musl never installs ("ffbuild/bin2c: not found" on CI)
    for target in ("linux-x64", "linux-arm64"):
        assert "--host-cc=gcc" in B.ffmpeg_flags(target, None, None, False)
    for extra in ("--enable-libmp3lame", "--enable-zlib", "--enable-nonfree", "--enable-version3",
                  "--enable-videotoolbox", "--enable-libx265", "--enable-autodetect"):
        with pytest.raises(B.BuildError, match="more than FFmpeg and x264"):
            B.check_configuration(base + [extra])
    for gone in ("--disable-autodetect", "--enable-gpl", "--enable-libx264", "--disable-ffplay"):
        with pytest.raises(B.BuildError, match="lacks"):
            B.check_configuration([f for f in base if f != gone])
    # the -buildconf text the binary prints, and its flags read back
    conf = " ".join(base)
    text = B.buildconf_text(conf)
    assert text.startswith("  configuration:\n    --enable-gpl\n")
    assert B.buildconf_flags("\n" + text + "\nExiting with exit code 0\n") == base == B.flags_of(conf)


def test_macos_deployment_target_comes_from_tauri_conf():
    conf = json.loads((REPO / "desktop" / "src-tauri" / "tauri.conf.json").read_text())
    want = conf["bundle"]["macOS"]["minimumSystemVersion"]
    assert B.macos_deployment_target() == want
    for target in ("darwin-arm64", "darwin-x64"):
        flags = B.ffmpeg_flags(target, want, None, False)
        assert f"--extra-cflags=-arch {'arm64' if target.endswith('arm64') else 'x86_64'} -mmacosx-version-min={want}" \
            in flags
    cross = B.ffmpeg_flags("darwin-x64", want, None, True)
    assert {"--enable-cross-compile", "--arch=x86_64", "--target-os=darwin"} <= set(cross)


# ---------------------------------------------------------------- static linking

def _elf(phdr_types: list[int]) -> bytes:
    head = bytearray(64)
    head[:4], head[4], head[5], head[6] = b"\x7fELF", 2, 1, 1
    struct.pack_into("<Q", head, 0x20, 64)                       # e_phoff
    struct.pack_into("<HH", head, 0x36, 56, len(phdr_types))     # e_phentsize, e_phnum
    return bytes(head) + b"".join(struct.pack("<I", t) + bytes(52) for t in phdr_types)


def _macho(libs: list[str], minos: tuple[int, int]) -> bytes:
    cmds = b""
    for lib in libs:
        name = lib.encode() + b"\0"
        size = (24 + len(name) + 7) // 8 * 8
        cmds += struct.pack("<IIIIII", 0xC, size, 24, 0, 0, 0) + name.ljust(size - 24, b"\0")
    cmds += struct.pack("<IIIIII", 0x32, 24, 1, (minos[0] << 16) | (minos[1] << 8), 0, 0)
    return struct.pack("<IiiIIIII", 0xFEEDFACF, 0, 0, 2, len(libs) + 1, len(cmds), 0, 0) + cmds


def test_static_check_refuses_a_dynamic_binary(tmp_path):
    exe = tmp_path / "ffmpeg"
    exe.write_bytes(_elf([1, 1]))                                 # two PT_LOAD: static
    assert "fully static" in B.static_check(exe, "linux-arm64", None)
    for types, why in (([1, 3, 2], "interpreter"), ([1, 2], "dynamic section")):
        exe.write_bytes(_elf(types))
        with pytest.raises(B.BuildError, match=why):
            B.static_check(exe, "linux-x64", None)
    if sys.platform.startswith("linux"):                          # this interpreter is a dynamic ELF
        with pytest.raises(B.BuildError, match="not fully static"):
            B.static_check(Path(os.path.realpath(sys.executable)), "linux-x64", None)
    exe.write_bytes(_macho(["/usr/lib/libSystem.B.dylib"], (10, 15)))
    assert "macOS 10.15 or later" in B.static_check(exe, "darwin-arm64", "10.15")
    exe.write_bytes(_macho(["/usr/lib/libSystem.B.dylib", "/opt/homebrew/lib/libx264.164.dylib"], (10, 15)))
    with pytest.raises(B.BuildError, match="libraries macOS does not have"):
        B.static_check(exe, "darwin-arm64", "10.15")
    exe.write_bytes(_macho(["/usr/lib/libSystem.B.dylib"], (14, 0)))
    with pytest.raises(B.BuildError, match="needs macOS 14.0"):
        B.static_check(exe, "darwin-x64", "10.15")


# ---------------------------------------------------------------- the archive and its manifest line

@pytest.mark.parametrize("target", ["linux-arm64", "win32-x64", "darwin-arm64"])
def test_archive_layout_and_manifest_line(tmp_path, target):
    pins = B.load_pins()
    exe = ".exe" if target.startswith("win32") else ""
    src = tmp_path / "src"
    src.mkdir()
    for name in (f"ffmpeg{exe}", f"ffprobe{exe}", "COPYING.GPLv2", "COPYING.GPLv3"):
        (src / name).write_bytes(name.encode())
    args = (pins, target, {f"ffmpeg{exe}": src / f"ffmpeg{exe}", f"ffprobe{exe}": src / f"ffprobe{exe}"},
            {"COPYING.GPLv2.txt": src / "COPYING.GPLv2", "COPYING.GPLv3.txt": src / "COPYING.GPLv3"},
            "BUILD-INFO fixture\n", "passed", 17, 12.3)
    line = B.package(tmp_path / "a", *args)
    name = f"ffmpeg-{pins['release']}-{target}.{'tar.xz' if target.startswith('linux') else 'zip'}"
    archive = tmp_path / "a" / name
    assert line["file"] == name and line["sha256"] == _sha(archive.read_bytes()) and line["size"] == archive.stat().st_size
    assert (line["target"], line["release"], line["selftest"]) == (target, pins["release"], "passed")
    assert line["x264_commit"] == pins["x264"]["commit"] and line["build_files_sha256"] == B.build_files_digest()
    assert json.loads((tmp_path / "a" / name.replace(".tar.xz", ".json").replace(".zip", ".json")).read_text()) == line
    files = B.read_archive(archive)
    assert set(files) == {f"ffmpeg{exe}", f"ffprobe{exe}", "BUILD-INFO.txt", "COPYING.GPLv2.txt", "COPYING.GPLv3.txt"}
    top = name.rsplit(".zip", 1)[0].rsplit(".tar.xz", 1)[0]
    if name.endswith(".zip"):
        with zipfile.ZipFile(archive) as zf:
            modes = {i.filename: (i.external_attr >> 16) & 0o777 for i in zf.infolist()}
    else:
        with tarfile.open(archive) as tf:
            modes = {m.name: m.mode for m in tf.getmembers()}
    assert modes[f"{top}/ffmpeg{exe}"] == 0o755 and modes[f"{top}/BUILD-INFO.txt"] == 0o644
    # the same inputs give the same bytes (fixed times, sorted entries)
    assert B.package(tmp_path / "b", *args)["sha256"] == line["sha256"]
    # and the product installs exactly this layout
    key = tuple(target.split("-", 1))
    pin = M.swarmai_pin(key, line, None)
    assert set(pin.archives[0].members.values()) <= {f"{top}/{n}" for n in files}


# ---------------------------------------------------------------- the self-test

FAKE_HELP = """#!/bin/sh
# answers `-h <kind>=<name>` the way ffmpeg does, for every component in $HAVE (one "kind=name" per line)
q="$3"                                   # ffmpeg -hide_banner -h <kind>=<name>
if grep -qx "$q" "$HAVE"; then
  kind="${q%%=*}"; name="${q#*=}"
  case "$kind" in filter) K=Filter ;; encoder) K=Encoder ;; decoder) K=Decoder ;; muxer) K=Muxer ;; demuxer) K=Demuxer ;; esac
  echo "$K $name [fixture]:"
else
  echo "Unknown ${q%%=*} '${q#*=}'."
fi
exit 0
"""


@posix_only
def test_selftest_fails_a_build_missing_a_filter_the_product_uses(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    for tool in ("ffmpeg", "ffprobe"):
        (bin_dir / tool).write_text(FAKE_HELP)
        (bin_dir / tool).chmod(0o755)
    have = [f"{kind}={name}" for kind, names in S.REQUIRED.items() for name in names]
    listing = tmp_path / "have.txt"
    monkeypatch.setenv("HAVE", str(listing))
    listing.write_text("\n".join(have) + "\n")
    assert S.check_components(bin_dir / "ffmpeg") == len(have)          # a complete build passes this step
    listing.write_text("\n".join(h for h in have if h != "filter=xfade") + "\n")
    with pytest.raises(S.SelfTestFailed) as e:
        S.run(bin_dir, tmp_path / "work")
    assert "filter xfade" in str(e.value) and "render.py" in str(e.value)
    assert not (tmp_path / "work" / "film").exists()                    # no case ran
    # every component the product's code needs is in the list it checks
    for kind, name in (("filter", "xfade"), ("filter", "sidechaincompress"), ("encoder", "libx264"),
                       ("decoder", "opus"), ("demuxer", "concat"), ("muxer", "segment"), ("encoder", "bmp")):
        assert name in S.REQUIRED[kind], (kind, name)


RUNS_FFMPEG = re.compile(r'''tool\(\s*["']ff(mpeg|probe)["']|\bffmpeg\(\)|ffprobe_path\(\)|tools\.ffmpeg|'''
                         r'''\.ffmpeg\b\)|str\(ffmpeg\)|"\$FF(MPEG|PROBE)"''')


def test_selftest_covers_every_file_that_runs_ffmpeg():
    """every product file that runs ffmpeg or ffprobe has self-test cases, and every case exists"""
    found = set()
    for path in sorted(BACKEND.rglob("*")):
        if path.suffix not in (".py", ".md", ".sh", ".mjs") or not path.is_file():
            continue
        rel = path.relative_to(BACKEND).parts
        if rel[0] in (".venv", "node_modules", "build", "dist") or "tests" in rel or "node_modules" in rel:
            continue
        if RUNS_FFMPEG.search(path.read_text(encoding="utf-8", errors="replace")):
            found.add(path.relative_to(REPO).as_posix())
    assert found == set(S.PRODUCT_FILES), (sorted(found - set(S.PRODUCT_FILES)), sorted(set(S.PRODUCT_FILES) - found))
    names = [n for n, _ in S.CASES]
    assert len(names) == len(set(names))
    for path, cases in S.PRODUCT_FILES.items():
        assert cases and set(cases) <= set(names), path


def test_whisper_commands_are_the_skill_documents():
    """the self-test runs the whisper-transcribe commands exactly as its INSTRUCTIONS.md writes them, and the
    document asks for nothing outside FFmpeg + x264 (no MP3 encoder)"""
    doc = S.WHISPER_DOC.read_text(encoding="utf-8")
    for name, cmd in S.WHISPER_COMMANDS.items():
        assert cmd in doc, name
    assert "libmp3lame" not in doc
    mp3 = S.MP3_FIXTURE.read_bytes()
    assert len(mp3) < 20_000 and (mp3[:3] == b"ID3" or mp3[0] == 0xFF)


def test_review_frames_need_no_zlib():
    """review_evidence.py extracts frames in a format FFmpeg writes without zlib (no PNG in an FFmpeg + x264 build)"""
    text = (BACKEND / "skills" / "s_motion-video" / "scripts" / "review_evidence.py").read_text(encoding="utf-8")
    assert '"%05d.bmp"' in text and ".png" not in text


# ---------------------------------------------------------------- the release

def _line(builds: Path, target: str, data: bytes, **over) -> dict:
    pins = B.load_pins()
    name = B.archive_name(pins["release"], target)
    (builds / name).write_bytes(data)
    line = {"target": target, "file": name, "sha256": _sha(data), "size": len(data), "release": pins["release"],
            "ffmpeg_version": pins["ffmpeg"]["version"], "x264_commit": pins["x264"]["commit"], "selftest": "passed",
            "build_files_sha256": B.build_files_digest(), **over}
    (builds / (name.rsplit(".zip", 1)[0].rsplit(".tar.xz", 1)[0] + ".json")).write_text(json.dumps(line))
    return line


def test_release_takes_only_self_tested_builds_of_these_scripts(tmp_path):
    pins = B.load_pins()
    builds = tmp_path / "builds"
    builds.mkdir()
    _line(builds, "linux-arm64", b"linux build")
    win = _line(builds, "win32-x64", b"windows build", selftest="deferred")
    with pytest.raises(R.Refused, match="win32-x64.zip: its self-test has not passed"):
        R.collect_builds(builds, pins, B.build_files_digest())
    (builds / (win["file"] + ".selftest.json")).write_text(json.dumps({"selftest": "passed", "sha256": win["sha256"]}))
    assert [ln["target"] for ln in R.collect_builds(builds, pins, B.build_files_digest())] == ["linux-arm64", "win32-x64"]
    with pytest.raises(R.Refused, match="another build script"):
        R.collect_builds(builds, pins, "0" * 64)
    (builds / win["file"]).write_bytes(b"swapped after the self-test")
    with pytest.raises(R.Refused, match="is not its manifest line's"):
        R.collect_builds(builds, pins, B.build_files_digest())


FAKE_GH = """#!{python}
import json, os, sys
state = json.load(open(os.environ["GH_STATE"]))
log = open(os.environ["GH_LOG"], "a")
log.write(json.dumps(sys.argv[1:]) + "\\n")
args = sys.argv[1:]
if args[:2] == ["release", "view"]:
    if state.get("assets") is None:
        sys.stderr.write("release not found\\n"); sys.exit(1)
    print(json.dumps({{"assets": state["assets"]}}))
sys.exit(0)
"""


@pytest.fixture
def gh(tmp_path, monkeypatch):
    """a gh on PATH that answers `release view` from a state file and records every call"""
    bin_dir = tmp_path / "ghbin"
    bin_dir.mkdir()
    (bin_dir / "gh").write_text(FAKE_GH.format(python=sys.executable))
    (bin_dir / "gh").chmod(0o755)
    state, log = tmp_path / "gh-state.json", tmp_path / "gh-log.jsonl"
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("GH_STATE", str(state))
    monkeypatch.setenv("GH_LOG", str(log))

    def calls():
        return [json.loads(x) for x in log.read_text().splitlines()] if log.exists() else []
    return state, calls


def _release_folder(tmp_path) -> tuple[Path, list[str]]:
    rel = tmp_path / "out" / "media-tools-ffmpeg-9.1"
    rel.mkdir(parents=True)
    order = [R.SOURCES_FILE, "ffmpeg-9.1.tar.xz", "COPYING.GPLv2.txt", "ffmpeg-9.1-linux-arm64.tar.xz",
             "ffmpeg-9.1-win32-x64.zip"]
    for name in order:
        (rel / name).write_bytes(f"bytes of {name}".encode())
    return rel, order


@posix_only
def test_release_refuses_an_asset_whose_sha256_differs(tmp_path, gh):
    state, calls = gh
    rel, order = _release_folder(tmp_path)
    state.write_text(json.dumps({"assets": [
        {"name": "ffmpeg-9.1.tar.xz", "digest": "sha256:" + _sha(b"bytes of ffmpeg-9.1.tar.xz")},
        {"name": "ffmpeg-9.1-linux-arm64.tar.xz", "digest": "sha256:" + "0" * 64}]}))
    with pytest.raises(R.Refused, match="already holds ffmpeg-9.1-linux-arm64.tar.xz with other content"):
        R.publish("media-tools-ffmpeg-9.1", rel, order, "o/r", "t", "abc123")
    assert [c[:2] for c in calls()] == [["release", "view"]]                 # nothing created, nothing uploaded


@posix_only
def test_release_keeps_same_asset_and_uploads_sources_first(tmp_path, gh):
    state, calls = gh
    rel, order = _release_folder(tmp_path)
    state.write_text(json.dumps({"assets": None}))                           # no release yet
    got = R.publish("media-tools-ffmpeg-9.1", rel, order, "o/r", "Media tools", "abc123")
    assert got == {"created": True, "kept": [], "uploaded": order}
    create = [c for c in calls() if c[:2] == ["release", "create"]]
    assert len(create) == 1 and "--latest=false" in create[0] and create[0][create[0].index("--target") + 1] == "abc123"
    uploads = [Path(c[3]).name for c in calls() if c[:2] == ["release", "upload"]]
    assert uploads == order and uploads.index("ffmpeg-9.1.tar.xz") < uploads.index("ffmpeg-9.1-linux-arm64.tar.xz")
    # a second run: the release holds the same bytes under the same names; one asset is new
    log = Path(os.environ["GH_LOG"])
    log.unlink()
    state.write_text(json.dumps({"assets": [{"name": n, "digest": "sha256:" + _sha((rel / n).read_bytes())}
                                            for n in order[:-1]]}))
    got = R.publish("media-tools-ffmpeg-9.1", rel, order, "o/r", "Media tools", "abc123")
    assert got == {"created": False, "kept": order[:-1], "uploaded": [order[-1]]}
    assert [c[:2] for c in calls()] == [["release", "view"], ["release", "upload"]]


def test_release_sources_document_does_not_depend_on_the_targets(tmp_path):
    """MEDIA-TOOLS-SOURCES.md is the same bytes whichever targets a run publishes (a later run that adds one
    uploads the same document), and names every source file with its SHA-256"""
    pins = B.load_pins()
    rel = tmp_path / "rel"
    rel.mkdir()
    names = [pins["ffmpeg"]["file"], pins["ffmpeg"]["signature_file"], pins["x264"]["file"], pins["musl"]["file"],
             "COPYING.GPLv2.txt", "COPYING.GPLv3.txt", f"ffmpeg-{pins['release']}-build-scripts.tar.gz"]
    for n in names:
        (rel / n).write_bytes(n.encode())
    doc = R.sources_markdown(pins, rel, names, "signature checked")
    assert doc == R.sources_markdown(pins, rel, names, "signature checked")
    for n in names:
        assert f"`{n}`" in doc and _sha(n.encode()) in doc
    for target in B.TARGETS:
        assert B.archive_name(pins["release"], target) in doc
    assert "GPL" in doc and "Via LA" in doc and "--disable-autodetect" in doc


def test_release_writes_the_manifest_the_product_reads(tmp_path):
    builds = tmp_path / "b"
    builds.mkdir()
    arm = _line(builds, "linux-arm64", b"x" * 2_000_000)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"schema": 1, "about": "kept", "targets": {
        "win32-x64": {"release": "9.0", "file": "ffmpeg-9.0-win32-x64.zip", "sha256": "ef" * 32, "size": 5,
                      "ffmpeg_version": "9.0", "x264_commit": "x"}}}))
    written = R.update_manifest(manifest, [arm])
    assert json.loads(manifest.read_text()) == written and written["about"] == "kept"
    assert set(written["targets"]) == {"linux-arm64", "win32-x64"}                # other targets are kept
    pins = M.pins_from_manifest(written)
    pin = pins[("linux", "arm64")]
    assert pin.build == "swarmai" and pin.archives[0].sha256 == arm["sha256"] and pin.archives[0].size == arm["size"]
    assert pin.archives[0].url.endswith(f"/releases/download/{B.mirror_tag(arm['release'])}/{arm['file']}")
    assert M.mirror_tag("9.1") == B.mirror_tag("9.1")
    assert B.load_pins()["repo"] == M.RELEASE_REPO


@pytest.mark.parametrize("arch,app_minimum,want", [
    ("arm64", "10.15", "11.0"),   # no Apple-silicon Mac runs older than 11: a 10.15 floor refused every build
    ("arm64", "12.3", "12.3"),    # the app's own floor wins when it is newer
    ("x64", "10.15", "10.15"),    # an Intel build keeps the app's floor
])
def test_the_macos_build_target_is_the_apps_floor_raised_to_apple_silicons(arch, app_minimum, want):
    assert B.deployment_for({"os": "darwin", "arch": arch}, app_minimum) == want
