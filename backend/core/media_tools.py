"""The pinned media tools every SwarmAI feature uses: ffmpeg and ffprobe, provided by the product.

Installed on first use into the app data folder, never relying on an ffmpeg the person happens to
have, and never bundled in the app: ``<app data>/media_tools/<pin id>/`` holds ``ffmpeg[.exe]``,
``ffprobe[.exe]``, the build's licence text when its archive carries one, and ``ready.json``. The
same pattern as the browser runtime (``core.feature_map.runtime``): pinned versions, SHA-256
checksums held in code, one versioned folder per pin, ``ready.json`` written last (inside a
staged folder that is renamed into place), so a half-written folder is never used.

**Licence.** libx264 (the H.264 encoder the motion-video output contract needs) makes an ffmpeg
build GPL, and SwarmAI's own code is not GPL. Every pin below is an unmodified GPL static build
made by its publisher. SwarmAI redistributes the same files, byte for byte, on its own GitHub
Release ``media-tools-ffmpeg-<version>``, together with their corresponding source in that release
(the FFmpeg and x264 source of each build, its build configuration and the GPL texts;
``scripts/mirror_media_tools.py`` builds it, never the product; a build whose x264 source cannot be
named, today the Apple-silicon one, is left out and comes from its publisher only). SwarmAI never
bundles one in the app or the Hive package, and runs it only as a separate program (arguments and
pipes), so SwarmAI's code is not a work based on it. No pin is a build configured with
``--enable-nonfree`` (FFmpeg marks those unredistributable), and every pin carries libx264, which
``_install`` checks before it writes ``ready.json``. The decision, the rejected options and their sources:
``docs/design/2026-11-30-media-tools.md``.

**Sources.** A pin's archives are downloaded from its ``sources``, in order: SwarmAI's GitHub
Release first (https on port 443, versioned, never removed), the publisher's URL second. Every
source serves the same bytes and is checked against the same SHA-256 held in code. Only a source
that cannot serve the archive moves the install to the next one: an HTTP 4xx other than 408/429, a
refused URL or redirect, a checksum mismatch, an unreadable archive. Being offline, a name that does
not resolve, a timeout, a 5xx, 408/429 or a download cut short end the install, so the next install
starts again at the first source. ``ready.json`` and the result name the source used
(``downloaded_from``) and why the earlier ones failed (``fallback_reason``). Every redirect is
checked like the first URL (``_allowed_url``: https, or plain http to this machine only).

**Resolution order** (deterministic; the result says which binary and which version):

1. ``SWARM_MEDIA_TOOLS`` set: a folder holding ``ffmpeg`` and ``ffprobe`` (or a ``bin/`` inside it),
   or ``system`` for the ones on PATH. Tests and machines that pre-provision the tools use it.
   Nothing else is tried: an explicit choice that does not work is reported, not replaced.
2. The pinned tools of this platform: used when their folder is ready, installed first when it
   is not (and ``install`` is true).
3. ffmpeg and ffprobe on PATH, only when the pinned tools cannot be had (no pin for the
   platform, not installed with ``install=False``, a failed download or a checksum mismatch);
   the result carries the pinned reason. An offline machine with its own ffmpeg keeps working.
4. Otherwise ``MediaToolsUnavailable`` with one line naming why the pinned tools failed.

The pinned build comes first because it is the only source whose version and encoders are known
on every machine (a distribution ffmpeg may lack libx264).

CLI, for the skill scripts that stay standard-library only (they never import the backend):
``python -m core.media_tools --which ffmpeg`` prints the path (exit 0) or one line with the reason
on stderr (exit 2); ``--json`` prints the whole result; ``--no-install`` never downloads;
``--check`` also encodes a short H.264 clip and reads it back (``hive/smoke_package.sh``).
A usage error exits 64.

A request path that must not wait for a download (voice transcription) calls ``ensure(install=False)``
and, when that fails, ``install_in_background()``: one install at a time on its own thread, never on a
pool the chat path waits on.

Exports: MEDIA_TOOLS_ENV, MIRROR_REPO, PINS, PUBLISHER, Archive, Pin, Source, Tools,
MediaToolsUnavailable, ensure, check, install_in_background, media_tools_dir, mirror_tag,
pin_for_platform, swarmai_release.
"""
from __future__ import annotations

import hashlib
import http.client
import ipaddress
import json
import logging
import os
import platform
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import uuid
import urllib.error
import urllib.parse
import urllib.request
import zipfile
from concurrent.futures import Future
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Mapping

MEDIA_TOOLS_ENV = "SWARM_MEDIA_TOOLS"
TOOLS = ("ffmpeg", "ffprobe")
INSTALL_TIMEOUT_S = 1200        # the whole install (downloads, extraction, checks) must finish within this
LOCK_STALE_S = 120              # a lock or staged folder whose installer stopped beating this long ago is abandoned
BEAT_EVERY_S = 5                # how often a running install refreshes its lock's and staged folder's mtime

logger = logging.getLogger(__name__)
RUN_TIMEOUT_S = 60              # `ffmpeg -version` of a freshly extracted binary
MEMBER_MAX_BYTES = 1 << 30      # no binary in any pinned archive comes near this


@dataclass(frozen=True)
class Archive:
    """One file to download: the publisher's URL, its SHA-256, and which members become which file."""
    url: str
    sha256: str
    size: int                                   # bytes, for the first-use notice
    members: Mapping[str, str]                  # output file name -> member name in the archive

    @property
    def name(self) -> str:
        """The file name, the same on every source (a release asset is named after it)."""
        return Path(urllib.parse.urlsplit(self.url).path).name


MIRROR_REPO = "xg-gh-25/SwarmAI"                 # whose GitHub Releases host the unmodified builds


def mirror_tag(version: str) -> str:
    """The release that holds the builds of one ffmpeg version and their corresponding source."""
    return f"media-tools-ffmpeg-{version}"


@dataclass(frozen=True)
class Source:
    """Where a pin's archives can be downloaded: ``base`` + each archive's file name, or, with no
    ``base``, each archive's own (publisher's) URL. Every source of a pin serves the same bytes."""
    name: str                                   # names the source in ready.json and the result
    base: str | None = None

    def url(self, archive: Archive) -> str:
        return archive.url if self.base is None else self.base + archive.name


PUBLISHER = Source("publisher")


def swarmai_release(version: str) -> Source:
    """SwarmAI's own GitHub Release of *version*'s builds (``scripts/mirror_media_tools.py``)."""
    return Source("swarmai-release", f"https://github.com/{MIRROR_REPO}/releases/download/{mirror_tag(version)}/")


@dataclass(frozen=True)
class Pin:
    id: str                                     # the versioned folder's name
    version: str
    publisher: str
    licence: str
    source: str                                 # where the publisher points for the build's source
    archives: tuple[Archive, ...]
    sources: tuple[Source, ...] = (PUBLISHER,)  # tried in order, each checked against the archives' SHA-256
    ffmpeg_commit: str | None = None            # the FFmpeg commit built, when it is not the release `version`
    build_scripts: str | None = None            # the publisher's build-script repository at the build's revision
    x264_commit: str | None = None              # the x264 commit built, as its publisher names it


_GPL3 = "GPL-3.0-or-later (FFmpeg built with --enable-gpl --enable-version3, libx264 GPL-2.0-or-later)"
_BTBN = "https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-10-31-12-59/"
_BTBN_TOP = "ffmpeg-n9.0.2-39-g7adfbe40dc-{arch}-gpl-9.0"
_BTBN_COMMIT = "7adfbe40dcde598f93a6963d2f7b22cd75202ccc"  # pragma: allowlist secret  (public git commit; n9.0.2-39-g7adfbe40dc, release/9.0)
_BTBN_SCRIPTS = "https://github.com/BtbN/FFmpeg-Builds/tree/autobuild-2026-10-31-12-59"
_BTBN_X264 = "0480cb05fa188d37ae87e8f4fd8f1aea3711f7ee"  # pragma: allowlist secret  (public git commit; SCRIPT_COMMIT of scripts.d/50-x264.sh at that tag)
# SwarmAI's release first (https on 443: reachable where evermeet.cx's redirect to port 4242 is
# blocked, and kept when osxexperts.net replaces its build), the publisher second.
_SOURCES_91 = (swarmai_release("9.1"), PUBLISHER)
_SOURCES_902 = (swarmai_release("9.0.2"), PUBLISHER)

# Every URL and SHA-256 was read on 2026-11-30 from the download itself (and, for the GitHub
# release assets, also equals the digest GitHub lists). SwarmAI's release holds the same files under
# the same names. docs/design/2026-11-30-media-tools.md carries the same table; tests/test_media_tools.py
# checks the two agree.
PINS: dict[tuple[str, str], Pin] = {
    ("darwin", "arm64"): Pin(
        id="ffmpeg-9.1-osxexperts-darwin-arm64", version="9.1", publisher="osxexperts.net",
        licence=_GPL3, source="https://www.osxexperts.net/ (FFmpeg 9.1: https://ffmpeg.org/releases/)",
        archives=(
            Archive("https://www.osxexperts.net/ffmpeg91arm.zip",
                    "2d645bb619ba294ae7a4f7a01aa251d549610bfdcd82c7ec03fc963afcb59d5a",  # pragma: allowlist secret  (public archive checksum)
                    28645875, {"ffmpeg": "ffmpeg"}),
            Archive("https://www.osxexperts.net/ffprobe91arm.zip",
                    "32e8c86f5373dacdfddb30724342b11ef07dfdbfaa2f8062912e8d719f979c7e",  # pragma: allowlist secret  (public archive checksum)
                    28506341, {"ffprobe": "ffprobe"}),
        ),
        sources=_SOURCES_91),
    ("darwin", "x64"): Pin(
        id="ffmpeg-9.1-evermeet-darwin-x64", version="9.1", publisher="evermeet.cx",
        licence=_GPL3, source="https://evermeet.cx/ffmpeg/ (FFmpeg 9.1: https://ffmpeg.org/releases/)",
        archives=(
            Archive("https://evermeet.cx/ffmpeg/ffmpeg-9.1.zip",
                    "9962f7b3c01af9ac89673c91df9ef998343a280ac0857c295e2d2a301820598a",  # pragma: allowlist secret  (public archive checksum)
                    26555632, {"ffmpeg": "ffmpeg"}),
            Archive("https://evermeet.cx/ffmpeg/ffprobe-9.1.zip",
                    "fe81b028c213d6387a5c6b315692b3ceddcd31eb6dae55bbcae257a862573918",  # pragma: allowlist secret  (public archive checksum)
                    26451133, {"ffprobe": "ffprobe"}),
        ),
        sources=_SOURCES_91),
    ("win32", "x64"): Pin(
        id="ffmpeg-9.1-gyan-win32-x64", version="9.1", publisher="gyan.dev (GitHub GyanD/codexffmpeg)",
        licence=_GPL3, source="https://github.com/FFmpeg/FFmpeg/commit/74e4393595 (README.txt of the build)",
        archives=(
            Archive("https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip",
                    "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd",  # pragma: allowlist secret  (public archive checksum)
                    119467219, {"ffmpeg.exe": "ffmpeg-9.1-essentials_build/bin/ffmpeg.exe",
                                "ffprobe.exe": "ffmpeg-9.1-essentials_build/bin/ffprobe.exe",
                                "LICENSE.txt": "ffmpeg-9.1-essentials_build/LICENSE"}),
        ),
        sources=_SOURCES_91),
    ("linux", "x64"): Pin(
        id="ffmpeg-9.0.2-btbn-linux-x64", version="9.0.2", publisher="BtbN/FFmpeg-Builds",
        licence=_GPL3, source="https://github.com/FFmpeg/FFmpeg/tree/n9.0.2 (build n9.0.2-39-g7adfbe40dc)",
        archives=(
            Archive(_BTBN + _BTBN_TOP.format(arch="linux64") + ".tar.xz",
                    "73e29a56974ae5a651133a04584c7483b21afe941e17dc91d79814a758b608d3",  # pragma: allowlist secret  (public archive checksum)
                    153175100, {"ffmpeg": _BTBN_TOP.format(arch="linux64") + "/bin/ffmpeg",
                                "ffprobe": _BTBN_TOP.format(arch="linux64") + "/bin/ffprobe",
                                "LICENSE.txt": _BTBN_TOP.format(arch="linux64") + "/LICENSE.txt"}),
        ),
        sources=_SOURCES_902, ffmpeg_commit=_BTBN_COMMIT, build_scripts=_BTBN_SCRIPTS,
        x264_commit=_BTBN_X264),
    ("linux", "arm64"): Pin(
        id="ffmpeg-9.0.2-btbn-linux-arm64", version="9.0.2", publisher="BtbN/FFmpeg-Builds",
        licence=_GPL3, source="https://github.com/FFmpeg/FFmpeg/tree/n9.0.2 (build n9.0.2-39-g7adfbe40dc)",
        archives=(
            Archive(_BTBN + _BTBN_TOP.format(arch="linuxarm64") + ".tar.xz",
                    "6cad88ae5bcec356cfc5d7979a036cc4007128201928a0cf243df3db483276cc",  # pragma: allowlist secret  (public archive checksum)
                    128664064, {"ffmpeg": _BTBN_TOP.format(arch="linuxarm64") + "/bin/ffmpeg",
                                "ffprobe": _BTBN_TOP.format(arch="linuxarm64") + "/bin/ffprobe",
                                "LICENSE.txt": _BTBN_TOP.format(arch="linuxarm64") + "/LICENSE.txt"}),
        ),
        sources=_SOURCES_902, ffmpeg_commit=_BTBN_COMMIT, build_scripts=_BTBN_SCRIPTS,
        x264_commit=_BTBN_X264),
}


class MediaToolsUnavailable(RuntimeError):
    """ffmpeg/ffprobe could not be had; ``reason`` is one line saying why."""

    def __init__(self, reason: str):
        self.reason = _one_line(reason)
        super().__init__(self.reason)


@dataclass(frozen=True)
class Tools:
    ffmpeg: Path
    ffprobe: Path
    source: str                                  # "override" | "pinned" | "path"
    version: str | None                          # the first line of `ffmpeg -version`
    folder: Path | None = None
    pinned_reason: str | None = None             # why the pinned tools were not used (source "path")
    pin: str | None = field(default=None)        # the pin id (source "pinned")
    downloaded_from: str | None = None           # which of the pin's sources it was installed from
    fallback_reason: str | None = None           # why the pin's earlier sources were not used

    def as_dict(self) -> dict:
        return {"ok": True, "ffmpeg": str(self.ffmpeg), "ffprobe": str(self.ffprobe),
                "source": self.source, "version": self.version,
                "folder": str(self.folder) if self.folder else None,
                "pin": self.pin, "downloaded_from": self.downloaded_from,
                "fallback_reason": self.fallback_reason, "pinned_reason": self.pinned_reason}


def _one_line(text: object, limit: int = 600) -> str:
    return " | ".join(ln.strip() for ln in str(text).splitlines() if ln.strip())[:limit]


def _platform() -> tuple[str, str]:
    system = {"Darwin": "darwin", "Linux": "linux", "Windows": "win32"}.get(platform.system(), "")
    machine = platform.machine().lower()
    arch = {"arm64": "arm64", "aarch64": "arm64", "x86_64": "x64", "amd64": "x64"}.get(machine, machine)
    return system, arch


def _exe(name: str) -> str:
    return name + ".exe" if _platform()[0] == "win32" else name


def pin_for_platform(pins: Mapping[tuple[str, str], Pin] | None = None) -> Pin | None:
    return (PINS if pins is None else pins).get(_platform())


def media_tools_dir() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "media_tools"


# ---------------------------------------------------------------- version probe

_VERSIONS: dict[tuple[str, float], str | None] = {}


def _version(ffmpeg: Path) -> str | None:
    """The first line of ``ffmpeg -version`` (cached per path and mtime); None when it does not run."""
    try:
        key = (str(ffmpeg), ffmpeg.stat().st_mtime)
    except OSError:
        return None
    if key not in _VERSIONS:
        try:
            proc = subprocess.run([str(ffmpeg), "-hide_banner", "-version"], capture_output=True,
                                  text=True, timeout=RUN_TIMEOUT_S)
            first = (proc.stdout or "").strip().splitlines()
            _VERSIONS[key] = first[0].strip() if proc.returncode == 0 and first else None
        except (OSError, subprocess.TimeoutExpired):
            _VERSIONS[key] = None
    return _VERSIONS[key]


# ---------------------------------------------------------------- the sources

def _in_folder(folder: Path) -> tuple[Path, Path] | None:
    for d in (folder, folder / "bin"):
        ff, fp = d / _exe("ffmpeg"), d / _exe("ffprobe")
        if ff.is_file() and fp.is_file():
            return ff, fp
    return None


def _on_path() -> tuple[Path, Path] | None:
    ff, fp = shutil.which("ffmpeg"), shutil.which("ffprobe")
    return (Path(ff), Path(fp)) if ff and fp else None


def _override(value: str) -> Tools:
    if value.strip().lower() == "system":
        found = _on_path()
        if found is None:
            raise MediaToolsUnavailable(f"{MEDIA_TOOLS_ENV}=system, but ffmpeg and ffprobe are not both on PATH")
        return Tools(found[0], found[1], "override", _version(found[0]))
    folder = Path(value).expanduser()
    found = _in_folder(folder)
    if found is None:
        raise MediaToolsUnavailable(f"{MEDIA_TOOLS_ENV}={value} holds no {_exe('ffmpeg')} and "
                                    f"{_exe('ffprobe')} (nor in its bin/)")
    return Tools(found[0], found[1], "override", _version(found[0]), folder=folder)


def _read_ready(folder: Path, pin: Pin) -> dict | None:
    """ready.json of a finished install of *pin* whose binaries are there; None otherwise."""
    try:
        ready = json.loads((folder / "ready.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(ready, dict) or ready.get("pin") != pin.id:
        return None
    if not all((folder / _exe(t)).is_file() for t in TOOLS):
        return None
    return ready


def _pinned_tools(folder: Path, pin: Pin, ready: dict) -> Tools:
    return Tools(folder / _exe("ffmpeg"), folder / _exe("ffprobe"), "pinned",
                 ready.get("ffmpeg_version") or pin.version, folder=folder, pin=pin.id,
                 downloaded_from=ready.get("downloaded_from"), fallback_reason=ready.get("fallback_reason"))


# ---------------------------------------------------------------- install

_LOOPBACK = ("localhost",)


def _allowed_url(url: str) -> bool:
    """https anywhere; plain http only to this machine (a test's local server)."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "https":
        return True
    if parts.scheme != "http" or not parts.hostname:
        return False
    if parts.hostname in _LOOPBACK:
        return True
    try:
        return ipaddress.ip_address(parts.hostname).is_loopback
    except ValueError:
        return False


class _Refused(OSError):
    """A URL, or a redirect, that ``_allowed_url`` refuses: this source cannot be used, whatever the network does."""


class _CheckedRedirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to https, or to plain http on this machine from a request that was itself
    plain http (a test's local server). urllib's own handler follows any http, https or ftp target, so an
    https download could otherwise end on plain http, ftp or a service on this machine."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urllib.parse.urlsplit(newurl).scheme
        if not _allowed_url(newurl) or (target != "https" and urllib.parse.urlsplit(req.full_url).scheme != "http"):
            fp.close()
            raise _Refused(f"refusing a redirect to {newurl} (an https download follows only https)")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_CheckedRedirects)


class _SourceFailed(MediaToolsUnavailable):
    """This source cannot serve the pinned archive (gone, refused, replaced or unreadable): the next
    source is tried. Any other ``MediaToolsUnavailable`` during an install ends it."""


def _dead(exc: BaseException) -> bool:
    """Whether a download failure says the archive cannot be had from this source: an HTTP client
    error (404, 410, 403, ...; not 408 or 429) or a refused URL. A host name that does not resolve
    is not one: an offline Mac reports it the same way."""
    if isinstance(exc, urllib.error.HTTPError):
        return 400 <= exc.code < 500 and exc.code not in (408, 429)
    return isinstance(exc, _Refused)


_CTX = threading.local()          # this thread's running install: its lock, staged folder and deadline


def _beat() -> None:
    """Called as an install makes progress. Past the install's deadline it stops the install;
    every few seconds it refreshes the lock's and the staged folder's mtime, so a waiting process
    never takes a live install for an abandoned one."""
    ctx = getattr(_CTX, "install", None)
    if ctx is None:
        return
    now = time.monotonic()
    if now > ctx["deadline"]:
        raise MediaToolsUnavailable(f"the media tools install did not finish in {INSTALL_TIMEOUT_S}s")
    if now - ctx["last"] >= BEAT_EVERY_S:
        ctx["last"] = now
        for path in ctx["paths"]:
            try:
                os.utime(path)
            except OSError:
                pass


def _download(url: str, dest: Path) -> None:
    """*url* into *dest*, following only redirects ``_allowed_url`` accepts. A body shorter than its
    Content-Length raises ``IncompleteRead`` (http.client returns a short body without an error when
    the connection closes early, and a checksum mismatch would then read as a replaced file)."""
    if not _allowed_url(url):
        raise _Refused(f"refusing a non-https download: {url}")
    with _OPENER.open(url, timeout=60) as resp, open(dest, "wb") as out:  # noqa: S310 — pinned URL, checked above
        length = (resp.headers.get("Content-Length") or "").strip()
        got = 0
        for chunk in iter(lambda: resp.read(1 << 20), b""):
            got += len(chunk)
            out.write(chunk)
            _beat()
        if length.isdigit() and got < int(length):
            raise http.client.IncompleteRead(b"", int(length) - got)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
            _beat()
    return h.hexdigest()


def _copy_member(src, dest: Path) -> None:
    written = 0
    with open(dest, "wb") as out:
        for chunk in iter(lambda: src.read(1 << 20), b""):
            written += len(chunk)
            if written > MEMBER_MAX_BYTES:
                raise _SourceFailed(f"archive member {dest.name} is larger than {MEMBER_MAX_BYTES} bytes")
            out.write(chunk)
            _beat()


def _extract(archive_path: Path, archive: Archive, stage: Path) -> None:
    """Copy only the named members to their fixed names in *stage*; nothing else is unpacked."""
    name = urllib.parse.urlsplit(archive.url).path
    try:
        if name.endswith(".zip"):
            with zipfile.ZipFile(archive_path) as zf:
                for out_name, member in archive.members.items():
                    info = zf.getinfo(member)
                    if info.is_dir():
                        raise _SourceFailed(f"archive member {member} is not a file")
                    with zf.open(info) as src:
                        _copy_member(src, stage / out_name)
        elif name.endswith((".tar.xz", ".tar.gz", ".tgz", ".tar")):
            with tarfile.open(archive_path) as tf:
                for out_name, member in archive.members.items():
                    info = tf.getmember(member)
                    if not info.isfile():
                        raise _SourceFailed(f"archive member {member} is not a regular file")
                    src = tf.extractfile(info)
                    if src is None:
                        raise _SourceFailed(f"archive member {member} cannot be read")
                    with src:
                        _copy_member(src, stage / out_name)
        else:
            raise _SourceFailed(f"unknown archive type: {name}")
    except KeyError as exc:
        raise _SourceFailed(f"the pinned archive has no member {exc}") from exc
    except (zipfile.BadZipFile, tarfile.TarError, EOFError, ImportError) as exc:
        raise _SourceFailed(f"the pinned archive cannot be read: {exc}") from exc
    for out_name in archive.members:
        if out_name.split(".")[0] in TOOLS:
            os.chmod(stage / out_name, 0o755)


def _verify(stage: Path) -> tuple[str, str]:
    """Both binaries run here and ffmpeg has the libx264 encoder; returns their version lines."""
    lines = []
    for tool in TOOLS:
        try:
            proc = subprocess.run([str(stage / _exe(tool)), "-hide_banner", "-version"],
                                  capture_output=True, text=True, timeout=RUN_TIMEOUT_S)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise MediaToolsUnavailable(f"the pinned {tool} does not run on this machine: {exc}") from exc
        first = (proc.stdout or "").strip().splitlines()
        if proc.returncode != 0 or not first:
            raise MediaToolsUnavailable(f"the pinned {tool} does not run on this machine (exit "
                                        f"{proc.returncode}): {_one_line(proc.stderr)[:300]}")
        lines.append(first[0].strip())
    try:
        enc = subprocess.run([str(stage / _exe("ffmpeg")), "-hide_banner", "-encoders"],
                             capture_output=True, text=True, timeout=RUN_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise MediaToolsUnavailable(f"the pinned ffmpeg cannot list its encoders: {exc}") from exc
    if not re.search(r"^\s*V\S*\s+libx264\s", enc.stdout or "", re.M):
        raise MediaToolsUnavailable("the pinned ffmpeg has no libx264 encoder, which the video output "
                                    "contract needs; nothing installed")
    return lines[0], lines[1]


def _from_source(work: Path, n: int, source: Source, pin: Pin, download: Callable[[str, Path], None],
                 stage: Path) -> dict:
    """Every archive of *pin* from *source*, each checked against its SHA-256 before its named members
    are copied into *stage*; returns {url: sha256}. Raises ``_SourceFailed`` when this source cannot
    serve an archive, ``MediaToolsUnavailable`` when the download failed in a way that may pass."""
    sums = {}
    for i, archive in enumerate(pin.archives):
        url = source.url(archive)
        path = work / f"archive-{n}-{i}-{archive.name}"
        try:
            download(url, path)
        except (OSError, http.client.HTTPException) as exc:    # offline, HTTP error, cut short, refused
            why = f"the pinned ffmpeg download failed ({url}): {exc}"
            raise (_SourceFailed(why) if _dead(exc) else MediaToolsUnavailable(why)) from exc
        got = _sha256(path)
        if got != archive.sha256:
            raise _SourceFailed(f"the pinned ffmpeg archive checksum does not match ({url}): expected "
                                f"{archive.sha256[:12]}…, got {got[:12]}…")
        sums[url] = got
        _extract(path, archive, stage)
        path.unlink()
    return sums


def _install(folder: Path, pin: Pin, download: Callable[[str, Path], None], lock: Path) -> dict:
    folder.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".install-", dir=str(folder.parent)))
    _CTX.install = {"paths": (lock, work), "deadline": time.monotonic() + INSTALL_TIMEOUT_S, "last": 0.0}
    try:
        failed: list[tuple[str, str]] = []                  # (source name, reason) per source that could not serve
        for n, source in enumerate(pin.sources):
            stage = work / f"stage-{n}"
            stage.mkdir()
            try:
                sums = _from_source(work, n, source, pin, download, stage)
                break
            except _SourceFailed as exc:                    # this source only: the next one may serve the same bytes
                failed.append((source.name, exc.reason))
                shutil.rmtree(stage, ignore_errors=True)
                logger.warning("media tools: %s could not serve %s: %s", source.name, pin.id, exc.reason)
            except MediaToolsUnavailable as exc:            # may pass: end here, the next install starts at the first source
                if failed:
                    raise MediaToolsUnavailable(f"{exc.reason} (after {_reasons(failed, 200)})") from exc
                raise
        else:
            if not failed:
                raise MediaToolsUnavailable(f"the pinned ffmpeg {pin.id} has no download source")
            raise MediaToolsUnavailable((failed[0][1] if len(failed) == 1 else
                                         f"no source of the pinned ffmpeg {pin.version} could serve it: "
                                         + _reasons(failed, 250)) + "; nothing installed")
        ffmpeg_version, ffprobe_version = _verify(stage)
        system, arch = _platform()
        fallback_reason = _reasons(failed) or None
        if fallback_reason:
            logger.warning("media tools: installed %s from %s because %s", pin.id, source.name, fallback_reason)
        ready = {"pin": pin.id, "version": pin.version, "publisher": pin.publisher,
                 "licence": pin.licence, "source": pin.source, "platform": [system, arch],
                 "downloaded_from": source.name, "fallback_reason": fallback_reason,
                 "archives": sums, "ffmpeg_version": ffmpeg_version,
                 "ffprobe_version": ffprobe_version, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        (stage / "ready.json").write_text(json.dumps(ready, indent=1), encoding="utf-8")
        theirs = _read_ready(folder, pin)
        if theirs is not None:                              # another installer finished first: keep its folder
            return theirs
        if folder.exists():
            shutil.rmtree(folder, ignore_errors=True)       # a half-written folder (no ready.json)
        stage.rename(folder)
        return ready
    finally:
        _CTX.install = None
        shutil.rmtree(work, ignore_errors=True)


def _reasons(failed: list[tuple[str, str]], cap: int | None = None) -> str:
    """One line naming each failed source and why (each reason capped at *cap* characters)."""
    return "; ".join(f"{name}: {why if cap is None else why[:cap]}" for name, why in failed)


def _sweep_stale(parent: Path) -> None:
    """Staged folders a killed install left behind (no heartbeat for LOCK_STALE_S)."""
    try:
        for d in parent.glob(".install-*"):
            if time.time() - d.stat().st_mtime > LOCK_STALE_S:
                shutil.rmtree(d, ignore_errors=True)
    except OSError:
        pass


def _lock(folder: Path) -> tuple[Path, str]:
    """One installer at a time: an exclusive lock directory holding its owner's token, waited on.
    A live installer refreshes the lock's mtime (``_beat``); a lock with no beat for LOCK_STALE_S
    (its installer was killed) is taken over."""
    lock = folder.with_name(folder.name + ".lock")
    folder.parent.mkdir(parents=True, exist_ok=True)
    token = f"{os.getpid()}-{uuid.uuid4().hex}"
    deadline = time.time() + INSTALL_TIMEOUT_S + LOCK_STALE_S
    while True:
        try:
            lock.mkdir()
            (lock / "owner").write_text(token, encoding="utf-8")
            return lock, token
        except FileExistsError:
            try:
                if time.time() - lock.stat().st_mtime > LOCK_STALE_S:
                    shutil.rmtree(lock, ignore_errors=True)
                    continue
            except OSError:
                continue
            if time.time() > deadline:
                raise MediaToolsUnavailable("another install of the media tools did not finish")
            time.sleep(1)


def _unlock(lock: Path, token: str) -> None:
    """Remove the lock only while it is still ours (a waiter may have taken over an abandoned one)."""
    try:
        if (lock / "owner").read_text(encoding="utf-8") != token:
            return
    except OSError:
        return
    shutil.rmtree(lock, ignore_errors=True)


def _pinned(pin: Pin | None, install: bool, download: Callable[[str, Path], None],
            notice: Callable[[str], None] | None) -> Tools:
    system, arch = _platform()
    if pin is None:
        raise MediaToolsUnavailable(f"SwarmAI has no pinned ffmpeg for {system or '?'}/{arch or '?'}")
    folder = media_tools_dir() / pin.id
    ready = _read_ready(folder, pin)
    if ready is not None:
        return _pinned_tools(folder, pin, ready)
    if not install:
        raise MediaToolsUnavailable("the pinned ffmpeg is not installed yet (SwarmAI installs it on first use)")
    lock, token = _lock(folder)
    try:
        ready = _read_ready(folder, pin)
        if ready is None:
            _sweep_stale(folder.parent)
            if notice is not None:
                mb = sum(a.size for a in pin.archives) / 1e6
                notice(f"SwarmAI is installing ffmpeg {pin.version} ({pin.publisher}, {mb:.0f} MB, "
                       "a one-time download on first use)...")
            try:
                ready = _install(folder, pin, download, lock)
            except OSError as exc:          # an unwritable data folder, a rename that fails
                raise MediaToolsUnavailable(f"the pinned ffmpeg could not be installed in {folder.parent}: "
                                            f"{exc}") from exc
        return _pinned_tools(folder, pin, ready)
    finally:
        _unlock(lock, token)


def ensure(*, install: bool = True, pins: Mapping[tuple[str, str], Pin] | None = None,
           download: Callable[[str, Path], None] = _download,
           notice: Callable[[str], None] | None = None) -> Tools:
    """ffmpeg and ffprobe by the resolution order in this module's docstring. Raises
    ``MediaToolsUnavailable`` with one line when none can be had. *pins* and *download*
    replace the product's pins and downloader (tests); *notice* gets a one-line message
    before a first-use download starts."""
    override = os.environ.get(MEDIA_TOOLS_ENV)
    if override:
        return _override(override)
    try:
        return _pinned(pin_for_platform(pins), install, download, notice)
    except MediaToolsUnavailable as exc:
        found = _on_path()
        if found is None:
            raise MediaToolsUnavailable(f"{exc.reason}; and ffmpeg/ffprobe are not on PATH") from exc
        return Tools(found[0], found[1], "path", _version(found[0]), pinned_reason=exc.reason)


_BG_LOCK = threading.Lock()
_BG: dict = {"future": None}


def _background_install() -> Tools:
    try:
        tools = ensure(install=True, download=_download)
    except MediaToolsUnavailable as exc:
        logger.warning("media tools: the first-use install failed: %s", exc.reason)
        raise
    logger.info("media tools: %s (%s)", tools.version, tools.source)
    return tools


def install_in_background() -> "Future[Tools] | None":
    """The pinned install on its own daemon thread (never a pool the chat path waits on, and never
    holding the process open at exit: a killed install leaves a staged folder and a lock that the
    next install sweeps and takes over): started when none is running, and its future returned
    (``ensure(install=True)``'s result or its ``MediaToolsUnavailable``). A finished attempt is
    started again on the next call. None when ``SWARM_MEDIA_TOOLS`` is set or this platform has no
    pin (nothing to install)."""
    if os.environ.get(MEDIA_TOOLS_ENV) or pin_for_platform() is None:
        return None
    with _BG_LOCK:
        fut = _BG["future"]
        if fut is None or fut.done():
            fut = Future()

            def run(fut=fut):
                if not fut.set_running_or_notify_cancel():
                    return
                try:
                    fut.set_result(_background_install())
                except BaseException as exc:      # noqa: BLE001 — handed to whoever awaits the future
                    fut.set_exception(exc)
            threading.Thread(target=run, name="media-tools-install", daemon=True).start()
            _BG["future"] = fut
        return fut


def check(tools: Tools, timeout_s: int = 120) -> dict:
    """Encode one second of test picture to H.264 yuv420p + AAC MP4 with *tools* and read it back
    with ffprobe; returns what ffprobe saw. Raises ``MediaToolsUnavailable`` when either step fails."""
    with tempfile.TemporaryDirectory(prefix="media-tools-check-") as tmp:
        out = Path(tmp) / "check.mp4"
        cmd = [str(tools.ffmpeg), "-hide_banner", "-loglevel", "error", "-y",
               "-f", "lavfi", "-i", "testsrc2=size=320x180:rate=30:duration=1",
               "-f", "lavfi", "-i", "sine=frequency=440:sample_rate=48000:duration=1",
               "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p",
               "-colorspace", "bt709", "-color_primaries", "bt709", "-color_trc", "bt709",
               "-c:a", "aac", "-b:a", "128k", "-shortest", str(out)]
        try:
            enc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
            if enc.returncode != 0:
                raise MediaToolsUnavailable(f"ffmpeg could not encode H.264: {_one_line(enc.stderr)[:300]}")
            probe = subprocess.run([str(tools.ffprobe), "-v", "error", "-show_entries",
                                    "stream=codec_name,pix_fmt,color_space", "-of", "json", str(out)],
                                   capture_output=True, text=True, timeout=timeout_s)
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise MediaToolsUnavailable(f"the media tools check did not finish: {exc}") from exc
        if probe.returncode != 0:
            raise MediaToolsUnavailable(f"ffprobe could not read the check clip: {_one_line(probe.stderr)[:300]}")
        try:
            streams = json.loads(probe.stdout or "{}").get("streams", [])
        except ValueError as exc:
            raise MediaToolsUnavailable(f"ffprobe printed no JSON for the check clip: {exc}") from exc
        codecs = sorted(s.get("codec_name") for s in streams)
        video = [s for s in streams if s.get("codec_name") == "h264"]
        if codecs != ["aac", "h264"] or not video or video[0].get("pix_fmt") != "yuv420p":
            raise MediaToolsUnavailable(f"the check clip is not H.264 yuv420p + AAC: {streams}")
        return {"codecs": codecs, "pix_fmt": video[0].get("pix_fmt"),
                "color_space": video[0].get("color_space")}


def _main(argv: list[str]) -> int:
    import argparse

    class _Parser(argparse.ArgumentParser):
        def error(self, message):           # usage errors are not "unavailable" (exit 2)
            self.print_usage(sys.stderr)
            print(f"media_tools: {message}", file=sys.stderr)
            raise SystemExit(64)

    ap = _Parser(prog="python -m core.media_tools",
                 description="Resolve SwarmAI's ffmpeg/ffprobe (installed on first use).")
    ap.add_argument("--which", choices=TOOLS, help="print this tool's path")
    ap.add_argument("--json", action="store_true", help="print the whole result as JSON")
    ap.add_argument("--no-install", action="store_true", help="never download")
    ap.add_argument("--check", action="store_true", help="also encode and read back a short H.264 clip")
    a = ap.parse_args(argv)
    try:
        tools = ensure(install=not a.no_install,
                       notice=lambda msg: print(f"media_tools: {msg}", file=sys.stderr, flush=True))
        result = tools.as_dict()
        if a.check:
            result["check"] = check(tools)
    except MediaToolsUnavailable as exc:
        if a.json or a.check:
            print(json.dumps({"ok": False, "reason": exc.reason}))
        else:
            print(f"media_tools: {exc.reason}", file=sys.stderr)
        return 2
    if a.which and not (a.json or a.check):
        print(result[a.which])
    else:
        print(json.dumps(result))
    return 0


if __name__ == "__main__":  # pragma: no cover — exercised through subprocess in tests
    sys.exit(_main(sys.argv[1:]))
