"""scripts/mirror_media_tools.py: building SwarmAI's media-tools-ffmpeg-<version> releases.

Every network fetch goes to a local HTTP server holding fixture archives: fake ffmpeg/ffprobe binaries that
embed the strings a real static build does (its configuration, its version, x264's revision), an FFmpeg
release tarball, an FFmpeg commit archive and x264 archives. gh is replaced by a recorder (``_gh``); gpg,
in the signature test, by a script that prints the status lines gpg prints. The real run against the real
publishers is ``python scripts/mirror_media_tools.py --dry-run --out DIR`` (minutes, ~700 MB).
"""
from __future__ import annotations

import dataclasses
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
from scripts import mirror_media_tools as mirror

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
DESIGN_NOTE = REPO / "docs" / "design" / "2026-11-30-media-tools.md"
COMMIT = "abcdef1234567890abcdef1234567890abcdef12"  # pragma: allowlist secret  (fixture git commit)
X264_FULL = "0480cb05fa188d37ae87e8f4fd8f1aea3711f7ee"  # pragma: allowlist secret  (public git commit)
GOOD_CONFIG = "--prefix=/x --pkg-config-flags=--static --enable-gpl --enable-version3 --enable-libx264 --enable-libvpx"

posix_only = pytest.mark.skipif(sys.platform == "win32", reason="the fake gpg is a POSIX shell script")


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _binary(tool: str, *, version="9.9-fixture", config=GOOD_CONFIG, x264: str | None = " r3223 0480cb0") -> bytes:
    """bytes laid out as a static build lays out its strings: NUL-terminated, among others"""
    strings = [b"\x7fELF fixture", f"{tool} usage".encode(), config.encode(), b"%s version %s", version.encode(),
               b"x264 - core %d%s - H.264/MPEG-4 AVC codec", b"--not-a-configuration"]
    if x264:
        strings.append(x264.encode())
    return b"\x00" + b"\x00".join(strings) + b"\x00"


def _tar(files: dict[str, bytes], mode: str) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode=mode) as tf:
        for name, data in files.items():
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(data), 0o644, 1
            tf.addfile(info, io.BytesIO(data))
    return buf.getvalue()


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


@pytest.fixture
def site(tmp_path, monkeypatch):
    """the fixture publishers, ffmpeg.org, GitHub and code.videolan.org on one local server; yields
    (www folder, base URL, gh calls)"""
    www = tmp_path / "www"
    www.mkdir()

    class Handler(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *a):
            pass

    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Handler, directory=str(www)))
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{httpd.server_address[1]}/"
    monkeypatch.setattr(mirror, "FFMPEG_RELEASES", base + "releases/")
    monkeypatch.setattr(mirror, "FFMPEG_KEY_URL", base + "key.asc")
    monkeypatch.setattr(mirror, "FFMPEG_GIT_ARCHIVE", base + "git/{commit}.tar.gz")
    monkeypatch.setattr(mirror, "X264_ARCHIVE", base + "x264/{rev}/x264-{rev}.tar.gz")
    monkeypatch.setattr(mirror, "RELEASE_DOWNLOADS", base + "gh/{repo}/{tag}/")
    monkeypatch.setattr(mirror, "resolve_ref", lambda url: "f" * 40)
    calls: list[list[str]] = []

    def no_gh(args):
        calls.append(args)
        raise AssertionError(f"gh was called: {args}")
    monkeypatch.setattr(mirror, "_gh", no_gh)
    (www / "releases").mkdir()
    (www / "releases" / "ffmpeg-9.9.tar.xz").write_bytes(_tar(
        {"ffmpeg-9.9/COPYING.GPLv3": b"GPL v3 text", "ffmpeg-9.9/COPYING.GPLv2": b"GPL v2 text",
         "ffmpeg-9.9/configure": b"#!/bin/sh"}, "w:xz"))
    (www / "git").mkdir()
    (www / "git" / f"{COMMIT}.tar.gz").write_bytes(_tar(
        {f"FFmpeg-{COMMIT}/COPYING.GPLv3": b"GPL v3 text", f"FFmpeg-{COMMIT}/COPYING.GPLv2": b"GPL v2 text"}, "w:gz"))
    for rev in ("0480cb0", X264_FULL):
        (www / "x264" / rev).mkdir(parents=True)
        (www / "x264" / rev / f"x264-{rev}.tar.gz").write_bytes(_tar({f"x264-{rev}/x264.h": b"#define X264_BUILD 165"}, "w:gz"))
    try:
        yield www, base, calls
    finally:
        httpd.shutdown()
        httpd.server_close()


def _release_pin(www: Path, base: str, *, pin_id="ffmpeg-9.9-fixture-a", **binary) -> M.Pin:
    """a release build (9.9): one tar.xz with ffmpeg, ffprobe and the publisher's licence"""
    top = "ffmpeg-9.9-fixture"
    data = _tar({f"{top}/bin/ffmpeg": _binary("ffmpeg", **binary), f"{top}/bin/ffprobe": _binary("ffprobe", **binary),
                 f"{top}/LICENSE.txt": b"GPL fixture"}, "w:xz")
    name = f"{pin_id}.tar.xz"
    (www / "pub").mkdir(exist_ok=True)
    (www / "pub" / name).write_bytes(data)
    return M.Pin(pin_id, "9.9", "fixture publisher", "GPL-3.0-or-later", "fixture source",
                 (M.Archive(base + "pub/" + name, _sha(data), len(data),
                            {"ffmpeg": f"{top}/bin/ffmpeg", "ffprobe": f"{top}/bin/ffprobe",
                             "LICENSE.txt": f"{top}/LICENSE.txt"}),),
                 sources=(M.swarmai_release("9.9"), M.PUBLISHER))


def _commit_pin(www: Path, base: str) -> M.Pin:
    """a build of an FFmpeg commit (9.8): a zip pair whose binaries carry no x264 revision; the pin names it"""
    archives = []
    for tool in M.TOOLS:
        data = _zip({tool: _binary(tool, version=f"n9.8-3-g{COMMIT[:10]}-20261031", x264=None)})
        (www / "pub").mkdir(exist_ok=True)
        (www / "pub" / f"{tool}-9.8.zip").write_bytes(data)
        archives.append(M.Archive(base + f"pub/{tool}-9.8.zip", _sha(data), len(data), {tool: tool}))
    return M.Pin("ffmpeg-9.8-fixture-b", "9.8", "fixture builds", "GPL-3.0-or-later", "fixture source",
                 tuple(archives), sources=(M.swarmai_release("9.8"), M.PUBLISHER), ffmpeg_commit=COMMIT,
                 build_scripts="https://github.com/fixture/builds/tree/autobuild-1", x264_commit=X264_FULL)


def _run(capsys, pins, *args) -> tuple[int, dict, str]:
    code = mirror.main([*args], pins=pins)
    out, err = capsys.readouterr()
    return code, json.loads(out), err


# ---------------------------------------------------------------- the dry run

def test_dry_run_builds_the_release_folder_without_gh(site, tmp_path, capsys):
    www, base, calls = site
    a, b = _release_pin(www, base), _commit_pin(www, base)
    pins = {("fixture", "a"): a, ("fixture", "b"): b}
    out = tmp_path / "out"
    code, result, err = _run(capsys, pins, "--dry-run", "--out", str(out), "--allow-unsigned-source")
    assert code == 0, err
    assert calls == [] and result["dry_run"] is True

    rel = out / "media-tools-ffmpeg-9.9"
    archive = a.archives[0]
    assert _sha((rel / archive.name).read_bytes()) == archive.sha256                 # the publisher's bytes
    assert (rel / "ffmpeg-9.9.tar.xz").read_bytes() == (www / "releases" / "ffmpeg-9.9.tar.xz").read_bytes()
    assert (rel / "x264-0480cb0.tar.gz").is_file()                                   # the revision the binary reports
    assert (rel / "COPYING.GPLv3.txt").read_bytes() == b"GPL v3 text" and (rel / "COPYING.GPLv2.txt").is_file()
    conf = (rel / f"{a.id}-ffmpeg-buildconf.txt").read_text()
    assert "    --enable-libx264\n" in conf and "    --pkg-config-flags=--static\n" in conf
    doc = (rel / mirror.SOURCES_FILE).read_text()
    for needle in (archive.name, archive.sha256, archive.url, "x264-0480cb0.tar.gz", "ffmpeg-9.9.tar.xz",
                   "COPYING.GPLv3.txt", "9.9-fixture", "signature NOT checked", "`--enable-libvpx`",
                   "GPL-3.0-or-later", "reported by the binaries"):
        assert needle in doc, needle
    entry = {r["tag"]: r for r in result["releases"]}["media-tools-ffmpeg-9.9"]
    assert entry["would_upload_in_order"][-1] == archive.name                       # binaries after their source
    assert entry["would_upload_in_order"][0] == mirror.SOURCES_FILE

    rel_b = out / "media-tools-ffmpeg-9.8"
    assert (rel_b / f"ffmpeg-git-{COMMIT}.tar.gz").is_file() and (rel_b / f"x264-{X264_FULL}.tar.gz").is_file()
    doc_b = (rel_b / mirror.SOURCES_FILE).read_text()
    assert "named by the publisher" in doc_b and "https://github.com/fixture/builds/tree/autobuild-1" in doc_b
    assert "f" * 40 in doc_b                                                          # the build scripts' commit
    order_b = {r["tag"]: r for r in result["releases"]}["media-tools-ffmpeg-9.8"]["would_upload_in_order"]
    assert order_b[-2:] == ["ffmpeg-9.8.zip", "ffprobe-9.8.zip"]

    # a second run builds the same bytes (a release asset is never replaced, so a re-run must match)
    first = {p.name: p.read_bytes() for p in rel.iterdir()}
    code, _, err = _run(capsys, pins, "--dry-run", "--out", str(out), "--allow-unsigned-source")
    assert code == 0, err
    assert {p.name: p.read_bytes() for p in rel.iterdir()} == first


def test_dry_run_refuses_a_mismatched_archive(site, tmp_path, capsys):
    www, base, calls = site
    a = _release_pin(www, base)
    bad = dataclasses.replace(a, archives=(dataclasses.replace(a.archives[0], sha256="0" * 64),))
    out = tmp_path / "out"
    code, result, err = _run(capsys, {("fixture", "a"): bad}, "--dry-run", "--out", str(out), "--allow-unsigned-source")
    assert code == 1 and result["ok"] is False
    assert a.archives[0].url in result["reason"] and "is not the pinned " + "0" * 64 in result["reason"]
    rel = out / "media-tools-ffmpeg-9.9"
    assert not (rel / mirror.SOURCES_FILE).exists() and not (rel / a.archives[0].name).exists()
    assert calls == []


@pytest.mark.parametrize("case", ["nonfree", "no libx264", "other version", "other commit", "no x264 revision",
                                  "unsigned", "pin and binary disagree on x264"])
def test_a_build_that_cannot_be_redistributed_is_refused(site, tmp_path, capsys, case):
    www, base, calls = site
    args = ["--dry-run", "--out", str(tmp_path / "out"), "--allow-unsigned-source"]
    if case == "nonfree":
        pin, why = _release_pin(www, base, config=GOOD_CONFIG + " --enable-nonfree"), "--enable-nonfree"
    elif case == "no libx264":
        pin, why = _release_pin(www, base, config="--prefix=/x --enable-gpl"), "--enable-libx264"
    elif case == "other version":
        pin, why = _release_pin(www, base, version="9.8"), "version string of the pinned 9.9"
    elif case == "other commit":
        pin = dataclasses.replace(_commit_pin(www, base), ffmpeg_commit="1" * 40)
        why = "not commit " + "1" * 40
    elif case == "no x264 revision":
        pin, why = _release_pin(www, base, x264=None), "report no x264 revision"
    elif case == "pin and binary disagree on x264":
        pin = dataclasses.replace(_release_pin(www, base), x264_commit="1" * 40)
        why = "but the pin names x264"
    else:
        pin, why = _release_pin(www, base), "ffmpeg-9.9.tar.xz.asc"
        args.remove("--allow-unsigned-source")                                   # and no .asc is published
    code, result, err = _run(capsys, {("fixture", "a"): pin}, *args)
    assert code == 1 and why in result["reason"], result
    assert not (tmp_path / "out" / f"media-tools-ffmpeg-{pin.version}" / mirror.SOURCES_FILE).exists()
    assert calls == []


def test_skip_unsourced_leaves_the_build_out_of_the_release(site, tmp_path, capsys):
    www, base, _ = site
    unsourced = _release_pin(www, base, pin_id="ffmpeg-9.9-fixture-c", x264=None)
    pins = {("fixture", "a"): _release_pin(www, base), ("fixture", "c"): unsourced}
    out = tmp_path / "out"
    code, result, err = _run(capsys, pins, "--dry-run", "--skip-unsourced", "--out", str(out), "--allow-unsigned-source")
    assert code == 0, err
    entry = result["releases"][0]
    assert [s["pin"] for s in entry["not_mirrored"]] == [unsourced.id]
    assert unsourced.archives[0].name not in entry["files"] and not (out / entry["tag"] / unsourced.archives[0].name).exists()
    doc = (out / entry["tag"] / mirror.SOURCES_FILE).read_text()
    assert "## Builds not in this release" in doc and unsourced.id in doc

    # an archive a kept pin shares with the left-out one stays in the release
    kept = _release_pin(www, base)
    no_x264 = _release_pin(www, base, pin_id="ffmpeg-9.9-fixture-e", x264=None)
    licence_only = dataclasses.replace(kept.archives[0], members={"LICENSE.txt": "ffmpeg-9.9-fixture/LICENSE.txt"})
    shared = dataclasses.replace(no_x264, archives=(licence_only, *no_x264.archives))   # same file as the kept pin
    code, result, err = _run(capsys, {("fixture", "a"): kept, ("fixture", "e"): shared}, "--dry-run",
                             "--skip-unsourced", "--out", str(tmp_path / "out2"), "--allow-unsigned-source")
    assert code == 0, err
    files = result["releases"][0]["files"]
    assert kept.archives[0].name in files and (tmp_path / "out2" / result["releases"][0]["tag"] / kept.archives[0].name).is_file()
    assert no_x264.archives[0].name not in files


# ---------------------------------------------------------------- the FFmpeg release signature

FAKE_GPG = """#!/bin/sh
case "$*" in
  *--import*) echo "[GNUPG:] IMPORT_OK 1 $FAKE_GPG_KEY"; exit 2 ;;
  *--verify*) echo "[GNUPG:] GOODSIG 1234 fixture"; echo "[GNUPG:] VALIDSIG SUB 2026-11-30 0 4 0 1 10 00 $FAKE_GPG_SIGNER"; exit 0 ;;
esac
exit 0
"""


@posix_only
@pytest.mark.parametrize("key, signer, ok", [("PINNED", "PINNED", True), ("PINNED", "OTHER", False),
                                             ("OTHER", "PINNED", False)])
def test_the_ffmpeg_release_signature_is_checked_against_the_pinned_key(site, tmp_path, capsys, monkeypatch,
                                                                        key, signer, ok):
    """gpg's own status lines decide: a VALIDSIG by FFmpeg's pinned key, after importing that key (a gpg
    without gpg-agent exits non-zero on import, as the fake does)"""
    www, base, _ = site
    bin_dir = tmp_path / "fake-bin"
    bin_dir.mkdir()
    (bin_dir / "gpg").write_text(FAKE_GPG)
    (bin_dir / "gpg").chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setenv("FAKE_GPG_KEY", key)
    monkeypatch.setenv("FAKE_GPG_SIGNER", signer)
    monkeypatch.setattr(mirror, "FFMPEG_KEY_FINGERPRINT", "PINNED")
    (www / "key.asc").write_text("public key")
    (www / "releases" / "ffmpeg-9.9.tar.xz.asc").write_text("signature")
    code, result, err = _run(capsys, {("fixture", "a"): _release_pin(www, base)},
                             "--dry-run", "--out", str(tmp_path / "out"))
    assert (code == 0) is ok, result
    if ok:
        doc = (tmp_path / "out" / "media-tools-ffmpeg-9.9" / mirror.SOURCES_FILE).read_text()
        assert "verified with gpg against FFmpeg's release signing key PINNED" in doc
        assert "ffmpeg-9.9.tar.xz.asc" in result["releases"][0]["files"]
    else:
        assert "release key" in result["reason"]


# ---------------------------------------------------------------- publishing with gh

class FakeGitHub:
    """gh release view/create/upload/download against an in-memory release"""

    def __init__(self, assets: dict[str, bytes] | None = None, digests: bool = True):
        self.assets = assets
        self.digests = digests
        self.calls: list[list[str]] = []

    def __call__(self, args):
        self.calls.append(args)
        verb = args[1]
        if verb == "view":
            if self.assets is None:
                return subprocess.CompletedProcess(args, 1, "", "release not found")
            rows = [{"name": n, **({"digest": "sha256:" + _sha(d)} if self.digests else {})} for n, d in self.assets.items()]
            return subprocess.CompletedProcess(args, 0, json.dumps({"assets": rows}), "")
        if verb == "create":
            self.assets = {}
            return subprocess.CompletedProcess(args, 0, "", "")
        if verb == "upload":
            path = Path(args[3])
            self.assets[path.name] = path.read_bytes()
            return subprocess.CompletedProcess(args, 0, "", "")
        if verb == "download":
            name, folder = args[args.index("--pattern") + 1], Path(args[args.index("--dir") + 1])
            (folder / name).write_bytes(self.assets[name])
            return subprocess.CompletedProcess(args, 0, "", "")
        raise AssertionError(args)


def test_upload_keeps_matching_assets_and_refuses_a_different_one(site, tmp_path, capsys, monkeypatch):
    www, base, _ = site
    pins = {("fixture", "a"): _release_pin(www, base)}
    archive = pins[("fixture", "a")].archives[0].name
    args = ["--out", str(tmp_path / "out"), "--allow-unsigned-source", "--repo", "fixture/repo"]

    gh = FakeGitHub()                                                   # no release yet: created, then every file
    monkeypatch.setattr(mirror, "_gh", gh)
    code, result, err = _run(capsys, pins, *args)
    assert code == 0, err
    create = next(c for c in gh.calls if c[1] == "create")
    assert create[2] == "media-tools-ffmpeg-9.9" and "--latest=false" in create and "fixture/repo" in create
    uploaded = [Path(c[3]).name for c in gh.calls if c[1] == "upload"]
    assert uploaded == result["releases"][0]["files"] and uploaded[-1] == archive
    assert result["releases"][0]["created"] is True

    gh2 = FakeGitHub(dict(gh.assets))                                    # everything there: nothing uploaded
    monkeypatch.setattr(mirror, "_gh", gh2)
    code, result, err = _run(capsys, pins, *args)
    assert code == 0, err
    assert [c[1] for c in gh2.calls] == ["view"] and result["releases"][0]["uploaded"] == []

    gh3 = FakeGitHub(dict(gh.assets), digests=False)                    # no digest listed: downloaded and hashed
    monkeypatch.setattr(mirror, "_gh", gh3)
    code, result, err = _run(capsys, pins, *args)
    assert code == 0, err
    assert not [c for c in gh3.calls if c[1] == "upload"] and [c for c in gh3.calls if c[1] == "download"]

    changed = dict(gh.assets)
    changed["COPYING.GPLv3.txt"] = b"something else"
    del changed[archive]
    gh4 = FakeGitHub(changed)                                            # a different asset: refused, nothing uploaded
    monkeypatch.setattr(mirror, "_gh", gh4)
    code, result, err = _run(capsys, pins, *args)
    assert code == 1 and "COPYING.GPLv3.txt" in result["reason"] and "never replaced" in result["reason"]
    assert not [c for c in gh4.calls if c[1] in ("upload", "create")]


def test_a_source_the_release_holds_is_taken_from_the_release(site, tmp_path, capsys):
    """an archive host that regenerates its archive (other gzip bytes) does not change what was published"""
    www, base, _ = site
    published = _tar({"x264-0480cb0/x264.h": b"#define X264_BUILD 165", "x264-0480cb0/README": b"published"}, "w:gz")
    held = www / "gh" / M.MIRROR_REPO / "media-tools-ffmpeg-9.9"
    held.mkdir(parents=True)
    (held / "x264-0480cb0.tar.gz").write_bytes(published)
    out = tmp_path / "out"
    code, result, err = _run(capsys, {("fixture", "a"): _release_pin(www, base)},
                             "--dry-run", "--out", str(out), "--allow-unsigned-source")
    assert code == 0, err
    rel = out / "media-tools-ffmpeg-9.9"
    assert (rel / "x264-0480cb0.tar.gz").read_bytes() == published
    assert _sha(published) in (rel / mirror.SOURCES_FILE).read_text()


# ---------------------------------------------------------------- where it runs

def test_the_design_note_names_the_mirror_workflow_command():
    """the workflow that runs the mirror is set up on the person's machine (no .github change lands from a
    run): the design note says what it runs, and nothing in the product runs the script"""
    note = DESIGN_NOTE.read_text(encoding="utf-8")
    assert "python scripts/mirror_media_tools.py" in note and "--dry-run" in note and "--skip-unsourced" in note
    runs = re.compile(r"^\s*(?:from|import)\s[^\n]*mirror_media_tools|[\"']scripts[./]mirror_media_tools", re.M)
    product = [p for p in (BACKEND / "core").rglob("*.py") if runs.search(p.read_text(encoding="utf-8"))]
    assert product == []
    assert runs.search("from scripts import mirror_media_tools") and runs.search('["python", "scripts/mirror_media_tools.py"]')
