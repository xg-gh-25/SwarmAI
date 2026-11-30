"""The pinned media tools every SwarmAI feature uses: ffmpeg and ffprobe, provided by the product.

Installed on first use into the app data folder, never relying on an ffmpeg the person happens to
have, and never bundled in the app: ``<app data>/media_tools/<pin id>/`` holds ``ffmpeg[.exe]``,
``ffprobe[.exe]``, the build's licence text when its archive carries one, and ``ready.json``. The
same pattern as the browser runtime (``core.feature_map.runtime``): pinned versions, SHA-256
checksums held in code, one versioned folder per pin, ``ready.json`` written last (inside a
staged folder that is renamed into place), so a half-written folder is never used.

**Licence.** libx264 (the H.264 encoder the motion-video output contract needs) makes an ffmpeg
build GPL, and SwarmAI's own code is not GPL. Every pin below is a GPL static build downloaded on
first use from its own publisher's URL; SwarmAI never bundles, hosts or mirrors one, and runs it
only as a separate program (arguments and pipes), so SwarmAI's code is not a work based on it. No
pin is a build configured with ``--enable-nonfree`` (FFmpeg marks those unredistributable), and
every pin carries libx264, which ``_install`` checks before it writes ``ready.json``. The decision,
the rejected options and their sources: ``docs/design/2026-11-30-media-tools.md``.

**Builds.** A pin is one or more builds of the same version, tried in order: the pin's own build
first, then its ``fallbacks``. Each build has its own archives and SHA-256 constants and is
installed whole or not at all; the first that downloads, verifies and runs is installed into the
pin's folder, and ``ready.json`` and the result name it (``Tools.build``) and why the earlier ones
failed (``Tools.fallback_reason``). Only a failure that says the build cannot be had moves on (the
archive is gone, replaced or does not run here); a temporary one (offline, a timeout, a server
error) ends the install, so the next one tries the same build again. Apple silicon falls back to
evermeet.cx's versioned x86_64 build (the macOS x86_64 pin's archives), run through Rosetta 2:
SwarmAI checks that Rosetta is there (``arch -x86_64 /usr/bin/true``) before it announces or
downloads such a build, and never installs Rosetta (the reason names the person's own command).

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

Exports: MEDIA_TOOLS_ENV, PINS, Archive, Build, Pin, Tools, MediaToolsUnavailable, ensure, check,
install_in_background, media_tools_dir, pin_for_platform.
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
    """One file to download: where, its SHA-256, and which members become which file."""
    url: str
    sha256: str
    size: int                                   # bytes, for the first-use notice
    members: Mapping[str, str]                  # output file name -> member name in the archive


@dataclass(frozen=True)
class Build:
    """One publisher's build of a pin's version: installed whole (every archive) or not at all."""
    name: str                                   # names the build in the result and ready.json
    publisher: str
    licence: str
    source: str                                 # where the publisher points for the build's source
    archives: tuple[Archive, ...]
    rosetta: bool = False                       # a macOS x86_64 build that runs on Apple silicon through Rosetta 2


@dataclass(frozen=True)
class Pin:
    id: str                                     # the versioned folder's name
    version: str
    publisher: str
    licence: str
    source: str                                 # where the publisher points for the build's source
    archives: tuple[Archive, ...]
    fallbacks: tuple[Build, ...] = ()           # tried in order when the pin's own build cannot be installed

    @property
    def builds(self) -> tuple[Build, ...]:
        """The pin's own build first, then its fallbacks: the order an install tries them in."""
        return (Build(self.publisher, self.publisher, self.licence, self.source, self.archives),
                *self.fallbacks)


_GPL3 = "GPL-3.0-or-later (FFmpeg built with --enable-gpl --enable-version3, libx264 GPL-2.0-or-later)"
_EVERMEET_SOURCE = "https://evermeet.cx/ffmpeg/ (FFmpeg 9.1: https://ffmpeg.org/releases/)"
# evermeet.cx keeps its versioned release archives for years (its index lists zips from 6.1 to 9.1,
# and dmgs back to 3.3.2), so these URLs outlive the next release; the macOS x86_64 pin and the
# Apple-silicon fallback share them.
_EVERMEET_91 = (
    Archive("https://evermeet.cx/ffmpeg/ffmpeg-9.1.zip",
            "9962f7b3c01af9ac89673c91df9ef998343a280ac0857c295e2d2a301820598a",  # pragma: allowlist secret  (public archive checksum)
            26555632, {"ffmpeg": "ffmpeg"}),
    Archive("https://evermeet.cx/ffmpeg/ffprobe-9.1.zip",
            "fe81b028c213d6387a5c6b315692b3ceddcd31eb6dae55bbcae257a862573918",  # pragma: allowlist secret  (public archive checksum)
            26451133, {"ffprobe": "ffprobe"}),
)
_BTBN = "https://github.com/BtbN/FFmpeg-Builds/releases/download/autobuild-2026-10-31-12-59/"
_BTBN_TOP = "ffmpeg-n9.0.2-39-g7adfbe40dc-{arch}-gpl-9.0"

# Every URL and SHA-256 was read on 2026-11-30 from the download itself (and, for the GitHub
# release assets, also equals the digest GitHub lists). docs/design/2026-11-30-media-tools.md
# carries the same table, one row per archive of every build; tests/test_media_tools.py checks
# the two agree.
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
        # osxexperts.net keeps only its newest build: when it moves on, the versioned Intel build
        # (the macOS x86_64 pin's own archives) keeps Apple-silicon Macs working through Rosetta 2.
        fallbacks=(
            Build("evermeet.cx x86_64 (Rosetta 2)", "evermeet.cx", _GPL3, _EVERMEET_SOURCE,
                  _EVERMEET_91, rosetta=True),
        )),
    ("darwin", "x64"): Pin(
        id="ffmpeg-9.1-evermeet-darwin-x64", version="9.1", publisher="evermeet.cx",
        licence=_GPL3, source=_EVERMEET_SOURCE, archives=_EVERMEET_91),
    ("win32", "x64"): Pin(
        id="ffmpeg-9.1-gyan-win32-x64", version="9.1", publisher="gyan.dev (GitHub GyanD/codexffmpeg)",
        licence=_GPL3, source="https://github.com/FFmpeg/FFmpeg/commit/74e4393595 (README.txt of the build)",
        archives=(
            Archive("https://github.com/GyanD/codexffmpeg/releases/download/9.1/ffmpeg-9.1-essentials_build.zip",
                    "b9bbbb3acece000cbeec994f856649354e52c773807841e78908374b24d658fd",  # pragma: allowlist secret  (public archive checksum)
                    119467219, {"ffmpeg.exe": "ffmpeg-9.1-essentials_build/bin/ffmpeg.exe",
                                "ffprobe.exe": "ffmpeg-9.1-essentials_build/bin/ffprobe.exe",
                                "LICENSE.txt": "ffmpeg-9.1-essentials_build/LICENSE"}),
        )),
    ("linux", "x64"): Pin(
        id="ffmpeg-9.0.2-btbn-linux-x64", version="9.0.2", publisher="BtbN/FFmpeg-Builds",
        licence=_GPL3, source="https://github.com/FFmpeg/FFmpeg/tree/n9.0.2 (build n9.0.2-39-g7adfbe40dc)",
        archives=(
            Archive(_BTBN + _BTBN_TOP.format(arch="linux64") + ".tar.xz",
                    "73e29a56974ae5a651133a04584c7483b21afe941e17dc91d79814a758b608d3",  # pragma: allowlist secret  (public archive checksum)
                    153175100, {"ffmpeg": _BTBN_TOP.format(arch="linux64") + "/bin/ffmpeg",
                                "ffprobe": _BTBN_TOP.format(arch="linux64") + "/bin/ffprobe",
                                "LICENSE.txt": _BTBN_TOP.format(arch="linux64") + "/LICENSE.txt"}),
        )),
    ("linux", "arm64"): Pin(
        id="ffmpeg-9.0.2-btbn-linux-arm64", version="9.0.2", publisher="BtbN/FFmpeg-Builds",
        licence=_GPL3, source="https://github.com/FFmpeg/FFmpeg/tree/n9.0.2 (build n9.0.2-39-g7adfbe40dc)",
        archives=(
            Archive(_BTBN + _BTBN_TOP.format(arch="linuxarm64") + ".tar.xz",
                    "6cad88ae5bcec356cfc5d7979a036cc4007128201928a0cf243df3db483276cc",  # pragma: allowlist secret  (public archive checksum)
                    128664064, {"ffmpeg": _BTBN_TOP.format(arch="linuxarm64") + "/bin/ffmpeg",
                                "ffprobe": _BTBN_TOP.format(arch="linuxarm64") + "/bin/ffprobe",
                                "LICENSE.txt": _BTBN_TOP.format(arch="linuxarm64") + "/LICENSE.txt"}),
        )),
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
    build: str | None = None                     # which of the pin's builds is installed (source "pinned")
    fallback_reason: str | None = None           # why the pin's earlier builds were not installed

    def as_dict(self) -> dict:
        return {"ok": True, "ffmpeg": str(self.ffmpeg), "ffprobe": str(self.ffprobe),
                "source": self.source, "version": self.version,
                "folder": str(self.folder) if self.folder else None,
                "pin": self.pin, "build": self.build, "fallback_reason": self.fallback_reason,
                "pinned_reason": self.pinned_reason}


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
                 build=ready.get("build") or pin.builds[0].name,     # a ready.json written before builds
                 fallback_reason=ready.get("fallback_reason"))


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


_CTX = threading.local()          # this thread's running install: its lock, staged folder and deadline


class _DeadlinePassed(MediaToolsUnavailable):
    """The whole install ran out of time: no later build is tried."""


class _Temporary(MediaToolsUnavailable):
    """A download failure that may pass (offline, a timeout, a server error, a connection cut short):
    the build may still be there, so the next install tries it again instead of a later build now."""


def _gone(exc: BaseException) -> bool:
    """Whether a download failure says the archive cannot be had from there: an HTTP client error
    (404, 410, 403, ...; not 408 or 429). A host name that does not resolve is not one: an offline
    Mac reports it the same way, and a publisher whose host is really gone shows up in the weekly
    media-tools workflow instead of a silent, lasting fallback."""
    return isinstance(exc, urllib.error.HTTPError) and 400 <= exc.code < 500 and exc.code not in (408, 429)


def _beat() -> None:
    """Called as an install makes progress. Past the install's deadline it stops the install;
    every few seconds it refreshes the lock's and the staged folder's mtime, so a waiting process
    never takes a live install for an abandoned one."""
    ctx = getattr(_CTX, "install", None)
    if ctx is None:
        return
    now = time.monotonic()
    if now > ctx["deadline"]:
        raise _DeadlinePassed(f"the media tools install did not finish in {INSTALL_TIMEOUT_S}s")
    if now - ctx["last"] >= BEAT_EVERY_S:
        ctx["last"] = now
        for path in ctx["paths"]:
            try:
                os.utime(path)
            except OSError:
                pass


def _download(url: str, dest: Path) -> None:
    if not _allowed_url(url):
        raise OSError(f"refusing a non-https download: {url}")
    with urllib.request.urlopen(url, timeout=60) as resp, open(dest, "wb") as out:  # noqa: S310 — pinned URL, checked above
        for chunk in iter(lambda: resp.read(1 << 20), b""):
            out.write(chunk)
            _beat()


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
                raise MediaToolsUnavailable(f"archive member {dest.name} is larger than {MEMBER_MAX_BYTES} bytes")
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
                        raise MediaToolsUnavailable(f"archive member {member} is not a file")
                    with zf.open(info) as src:
                        _copy_member(src, stage / out_name)
        elif name.endswith((".tar.xz", ".tar.gz", ".tgz", ".tar")):
            with tarfile.open(archive_path) as tf:
                for out_name, member in archive.members.items():
                    info = tf.getmember(member)
                    if not info.isfile():
                        raise MediaToolsUnavailable(f"archive member {member} is not a regular file")
                    src = tf.extractfile(info)
                    if src is None:
                        raise MediaToolsUnavailable(f"archive member {member} cannot be read")
                    with src:
                        _copy_member(src, stage / out_name)
        else:
            raise MediaToolsUnavailable(f"unknown archive type: {name}")
    except KeyError as exc:
        raise MediaToolsUnavailable(f"the pinned archive has no member {exc}") from exc
    except (zipfile.BadZipFile, tarfile.TarError, EOFError, ImportError) as exc:
        raise MediaToolsUnavailable(f"the pinned archive cannot be read: {exc}") from exc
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


ROSETTA_PROBE = ("/usr/bin/arch", "-x86_64", "/usr/bin/true")   # starts an x86_64 program; fails without Rosetta 2
ROSETTA_MISSING = ("it is an x86_64 build and Rosetta 2 is not installed on this Mac; install it with "
                   "`softwareupdate --install-rosetta --agree-to-license`, then try again")


def _rosetta_present() -> bool:
    """Whether this Mac runs x86_64 programs (Rosetta 2). It only probes: it never installs anything."""
    try:
        return subprocess.run(list(ROSETTA_PROBE), capture_output=True, timeout=RUN_TIMEOUT_S).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _install_build(work: Path, n: int, build: Build, download: Callable[[str, Path], None]) -> tuple[Path, dict]:
    """Download, check, extract and verify one build into its own staged folder ``work/stage-<n>``;
    returns that folder and the build's part of ready.json. Raises ``MediaToolsUnavailable`` when
    this build cannot be had, ``_Temporary`` when its download failed in a way that may pass (the
    caller removes its staged folder)."""
    stage = work / f"stage-{n}"
    stage.mkdir()
    sums = {}
    for i, archive in enumerate(build.archives):
        path = work / f"archive-{n}-{i}-{Path(urllib.parse.urlsplit(archive.url).path).name}"
        try:
            download(archive.url, path)
        except (OSError, http.client.HTTPException) as exc:    # offline, HTTP error, cut short
            why = f"the pinned ffmpeg download failed ({archive.url}): {exc}"
            raise (MediaToolsUnavailable(why) if _gone(exc) else _Temporary(why)) from exc
        got = _sha256(path)
        if got != archive.sha256:
            raise MediaToolsUnavailable(
                f"the pinned ffmpeg archive checksum does not match ({archive.url}): expected "
                f"{archive.sha256[:12]}…, got {got[:12]}…; nothing installed")
        sums[archive.url] = got
        _extract(path, archive, stage)
        path.unlink()
    ffmpeg_version, ffprobe_version = _verify(stage)
    return stage, {"build": build.name, "publisher": build.publisher, "licence": build.licence,
                   "source": build.source, "rosetta": build.rosetta, "archives": sums,
                   "ffmpeg_version": ffmpeg_version, "ffprobe_version": ffprobe_version}


def _install(folder: Path, pin: Pin, download: Callable[[str, Path], None], lock: Path,
             notice: Callable[[str], None] | None = None) -> dict:
    """Install the first of the pin's builds that can be had (``Pin.builds``, in order). A build that
    cannot be had (its archive gone, a checksum mismatch, an unreadable archive, a binary that does
    not run, no libx264, no Rosetta) leaves nothing behind and the next one is tried. A temporary
    download failure, the install deadline and an OSError of the data folder end the whole install."""
    folder.parent.mkdir(parents=True, exist_ok=True)
    work = Path(tempfile.mkdtemp(prefix=".install-", dir=str(folder.parent)))
    _CTX.install = {"paths": (lock, work), "deadline": time.monotonic() + INSTALL_TIMEOUT_S, "last": 0.0}
    try:
        builds = pin.builds
        failed: list[tuple[str, str]] = []                  # (build name, reason) per build that could not be had
        installed = None
        for n, build in enumerate(builds):
            try:
                if build.rosetta and not _rosetta_present():
                    raise MediaToolsUnavailable(ROSETTA_MISSING)    # before any notice or download
                if failed and notice is not None:
                    mb = sum(a.size for a in build.archives) / 1e6
                    notice(f"the {failed[-1][0]} build of ffmpeg {pin.version} could not be installed "
                           f"({failed[-1][1]}); trying {build.name} ({mb:.0f} MB)...")
                installed = _install_build(work, n, build, download)
                break
            except _DeadlinePassed:
                raise
            except MediaToolsUnavailable as exc:            # this build only: the next one may still be had
                why = exc.reason
                if isinstance(exc, _Temporary) and n + 1 < len(builds):
                    why += "; it may be temporary, so no other build was tried"
                failed.append((build.name, why))
                shutil.rmtree(work / f"stage-{n}", ignore_errors=True)
                if isinstance(exc, _Temporary):
                    break
        if installed is None:
            if len(failed) == 1:
                raise MediaToolsUnavailable(failed[0][1])
            # each build's reason capped, so the one line keeps every build's (and Rosetta's) part
            raise MediaToolsUnavailable(f"no build of the pinned ffmpeg {pin.version} could be installed: "
                                        + "; ".join(f"{name}: {why if why == ROSETTA_MISSING else why[:200]}"
                                                    for name, why in failed))
        stage, got = installed
        fallback_reason = "; ".join(f"{name}: {why}" for name, why in failed) or None
        system, arch = _platform()
        ready = {"pin": pin.id, "version": pin.version, **got, "platform": [system, arch],
                 "fallback_reason": fallback_reason, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        (stage / "ready.json").write_text(json.dumps(ready, indent=1), encoding="utf-8")
        if fallback_reason:
            logger.warning("media tools: installed the %s build of %s because %s", build.name, pin.id,
                           fallback_reason)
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
                ready = _install(folder, pin, download, lock, notice)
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
