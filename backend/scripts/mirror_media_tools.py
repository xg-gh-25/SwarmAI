"""mirror_media_tools — build SwarmAI's ``media-tools-ffmpeg-<version>`` releases from the pins in code.

SwarmAI's first-use install (``core/media_tools.py``) downloads each pinned ffmpeg/ffprobe archive from
SwarmAI's own GitHub Release first and from its publisher second, checked against the same SHA-256. This
script builds those releases: the unmodified publisher archives together with their GPL corresponding
source. It never runs in the product; a maintainer or a CI workflow runs it.

    python scripts/mirror_media_tools.py --dry-run --out DIR     # everything but the upload, into DIR
    python scripts/mirror_media_tools.py --out DIR               # and create or update the releases with gh
      [--version 9.1 ...]          only these pin versions (default: every pin)
      [--repo OWNER/NAME]          default: core.media_tools.MIRROR_REPO
      [--allow-unsigned-source]    accept an FFmpeg release tarball whose signature cannot be checked
                                   (no gpg, or no .asc published); the sources file says so
      [--skip-unsourced]           leave out a build whose x264 revision cannot be named (default: refuse)

For each pin version (one release, ``DIR/media-tools-ffmpeg-<version>/``):

1. Every pinned archive is downloaded from its publisher (https, every redirect checked) and refused on
   any SHA-256 mismatch with the pin. Two archives of one release under one name with different
   checksums are refused.
2. From each binary (ffmpeg and ffprobe), read from the strings it embeds so that any host can read
   any platform's build: its build configuration (``FFMPEG_CONFIGURATION``, which ``-buildconf``
   prints), its FFmpeg version (``FFMPEG_VERSION``) and the x264 revision libx264 embeds when it was
   built from git (``X264_VERSION``, e.g. `` r3223 0480cb0``). A binary of this host's platform is also
   run: its ``-version`` gives the version and its ``-buildconf`` must name the same flags. Refused: a
   configuration with ``--enable-nonfree`` (FFmpeg marks such builds unredistributable) or without
   ``--enable-gpl --enable-libx264``, or a version that is not the pin's release (``Pin.version``) or
   commit (``Pin.ffmpeg_commit``). The configuration is written as ``<pin id>-<tool>-buildconf.txt``,
   the same bytes on every host.
3. The x264 revision of each build: the commit its publisher names (``Pin.x264_commit``, e.g. from the
   publisher's build scripts), else the one its binaries report; the two must agree when both exist.
   A build with neither is refused (``--skip-unsourced`` leaves it out of the release instead; the
   product then installs it from its publisher only).
4. The corresponding source: the FFmpeg release tarball of the pin's version from ffmpeg.org, its
   ``.asc`` signature checked with gpg against FFmpeg's release signing key (fingerprint held below),
   or, for a pin built from an FFmpeg commit, GitHub's archive of that commit (its top folder must name
   the commit); the x264 source at the revision from code.videolan.org; the GPL texts from the FFmpeg
   source; the publisher's build-script repository and the commit its tag names now, where the pin
   names one (``Pin.build_scripts``). A source file the release already holds is taken from the
   release (and checked the same way), so a re-run keeps the bytes it published even when an archive
   host regenerates its archive.
5. ``MEDIA-TOOLS-SOURCES.md``: what each archive is, its licence, and where its source is in the release.
6. Without ``--dry-run``: ``gh release view`` / ``create`` (never marked latest), then the missing assets
   are uploaded, every source file before the binary archives. An asset already there with the same
   SHA-256 is kept; a different one is refused before anything is uploaded. ``--dry-run`` never calls gh.
   Nothing is uploaded until every release asked for is built.

Output: one JSON object on stdout; progress on stderr. Exit 0 when every release was built (and, without
``--dry-run``, holds every file), 1 when refused, 2 on bad use.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import mmap
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.error
import urllib.parse
from dataclasses import dataclass, field
from pathlib import Path
from typing import Mapping

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core import media_tools as M  # noqa: E402

FFMPEG_RELEASES = "https://ffmpeg.org/releases/"
FFMPEG_KEY_URL = "https://ffmpeg.org/ffmpeg-devel.asc"
# "FFmpeg release signing key <ffmpeg-devel@ffmpeg.org>"
FFMPEG_KEY_FINGERPRINT = "FCF986EA15E6E293A5644F10B4322F04D67658D8"  # pragma: allowlist secret  (public key fingerprint)
FFMPEG_GIT_ARCHIVE = "https://github.com/FFmpeg/FFmpeg/archive/{commit}.tar.gz"
X264_ARCHIVE = "https://code.videolan.org/videolan/x264/-/archive/{rev}/x264-{rev}.tar.gz"
RELEASE_DOWNLOADS = "https://github.com/{repo}/releases/download/{tag}/"   # an asset already in the release
SOURCES_FILE = "MEDIA-TOOLS-SOURCES.md"
GH_TIMEOUT_S = 1800
RUN_TIMEOUT_S = 60

# the strings a static ffmpeg/ffprobe embeds (NUL-terminated C strings in ELF, Mach-O and PE alike)
_CONFIG_RE = re.compile(rb"(?<=\x00)(--[\x20-\x7e]*)(?=\x00)")   # FFMPEG_CONFIGURATION: the one that has --enable-gpl
_X264_RE = re.compile(rb" r(\d{3,5}) ([0-9a-f]{7})(?=\x00)")       # libx264's X264_VERSION " r<rev> <hash>"


class Refused(Exception):
    """The release cannot be built or published as asked; nothing is uploaded."""


def _one_line(text: str) -> str:
    return " | ".join(ln.strip() for ln in str(text).splitlines() if ln.strip())


def _log(msg: str) -> None:
    print(f"mirror_media_tools: {msg}", file=sys.stderr, flush=True)


def _sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def _fetch(url: str, dest: Path) -> None:
    """*url* into *dest* through the product's own downloader (https or loopback http, every redirect
    checked, a short body refused)."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    part = dest.with_name(dest.name + ".part")
    try:
        M._download(url, part)
    except Exception as exc:                                   # noqa: BLE001 — every failure refuses the release
        part.unlink(missing_ok=True)
        raise Refused(f"download failed ({url}): {exc}") from exc
    part.replace(dest)


# ---------------------------------------------------------------- what a binary carries

@dataclass
class BinaryInfo:
    tool: str
    configuration: list[str]                    # one configure flag per item
    version: str                                # FFMPEG_VERSION, e.g. "9.1-tessus"
    x264: str | None                            # the x264 commit (short hash) the binary reports, if it does
    buildconf_file: str = ""


def _strings(path: Path, pattern: re.Pattern) -> set:
    with open(path, "rb") as fh, mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ) as mm:
        return {m.groups() if len(m.groups()) > 1 else m.group(1) for m in pattern.finditer(mm)}


def _version_pattern(pin: M.Pin) -> re.Pattern:
    """FFMPEG_VERSION as the pin's build must report it: ``<version>[-<suffix>]`` for a release, or
    ``[n]<tag>-<n>-g<commit>[-<suffix>]`` for a build of an FFmpeg commit."""
    if pin.ffmpeg_commit:
        body = rb"n?\d+(?:\.\d+)+-\d+-g[0-9a-f]{7,40}(?:-[\x21-\x7e]+)?"
    else:
        body = re.escape(pin.version).encode() + rb"(?:-[\x21-\x7e]+)?"
    return re.compile(rb"(?<=\x00)(" + body + rb")(?=\x00)")


def read_binary(path: Path, tool: str, pin: M.Pin, run_here: bool) -> BinaryInfo:
    """The build configuration, FFmpeg version and x264 revision *path* carries. Read from the strings
    it embeds; a binary this host runs is asked for its version too (``-version``)."""
    configs = {c for c in _strings(path, _CONFIG_RE) if re.search(rb"(?:^| )--enable-gpl(?: |$)", c)}
    if len(configs) != 1:
        raise Refused(f"{pin.id} {tool}: expected one embedded FFmpeg configuration, found {len(configs)}")
    version = None
    if run_here:
        try:
            proc = subprocess.run([str(path), "-hide_banner", "-version"], capture_output=True, text=True,
                                  timeout=RUN_TIMEOUT_S)
            m = re.match(r"\S+ version (\S+)", proc.stdout or "")
            version = m.group(1) if proc.returncode == 0 and m else None
        except (OSError, subprocess.TimeoutExpired):
            version = None
    if version is None:
        found = {v.decode("ascii") for v in _strings(path, _version_pattern(pin))}
        if len(found) != 1:
            raise Refused(f"{pin.id} {tool}: expected one embedded FFmpeg version string of the pinned "
                          f"{pin.ffmpeg_commit or pin.version}, found {sorted(found) or 'none'}")
        version = found.pop()
    x264 = {h.decode("ascii") for _rev, h in _strings(path, _X264_RE)}
    if len(x264) > 1:
        raise Refused(f"{pin.id} {tool}: more than one x264 revision in the binary: {sorted(x264)}")
    config = configs.pop().decode("ascii")
    return BinaryInfo(tool, ["--" + f for f in re.split(r"(?:^| )--", config) if f], version,
                      x264.pop() if x264 else None)


def check_redistributable(info: BinaryInfo, pin: M.Pin) -> None:
    flags = set(info.configuration)
    if "--enable-nonfree" in flags:
        raise Refused(f"{pin.id} {info.tool}: configured with --enable-nonfree, which FFmpeg marks unredistributable")
    if "--enable-gpl" not in flags or "--enable-libx264" not in flags:
        raise Refused(f"{pin.id} {info.tool}: its configuration lacks --enable-gpl or --enable-libx264")
    if pin.ffmpeg_commit:
        m = re.search(r"-g([0-9a-f]{7,40})(?:-|$)", info.version)
        if not m or not pin.ffmpeg_commit.startswith(m.group(1)):
            raise Refused(f"{pin.id} {info.tool}: reports FFmpeg {info.version}, not commit {pin.ffmpeg_commit}")
    elif not re.fullmatch(re.escape(pin.version) + r"(?:-[\x21-\x7e]+)?", info.version):
        raise Refused(f"{pin.id} {info.tool}: reports FFmpeg {info.version}, not the {pin.version} release")
    if info.x264 and pin.x264_commit and not pin.x264_commit.startswith(info.x264):
        raise Refused(f"{pin.id} {info.tool}: carries x264 {info.x264}, but the pin names x264 {pin.x264_commit}")


class Unsourced(Refused):
    """The x264 revision of a build cannot be established: neither the binary nor its pin names it."""


def x264_revision(pin: M.Pin, binaries: list[BinaryInfo]) -> tuple[str, str]:
    """The x264 commit to fetch for *pin* and where it was read: the pin's full commit (named by the
    publisher), else the short hash the binaries report."""
    reported = {b.x264 for b in binaries if b.x264}
    if len(reported) > 1:
        raise Refused(f"{pin.id}: its binaries report different x264 revisions: {sorted(reported)}")
    if pin.x264_commit:
        how = "named by the publisher" + (f" (the binaries report {reported.pop()})" if reported else "")
        return pin.x264_commit, how
    if reported:
        return reported.pop(), "reported by the binaries"
    raise Unsourced(f"{pin.id}: the binaries report no x264 revision and the pin names none (Pin.x264_commit), "
                    "so the x264 source of this build cannot be named")


def _buildconf_text(info: BinaryInfo, pin: M.Pin) -> str:
    """The same text on every host: the configuration the binary embeds, which ``-buildconf`` prints."""
    head = (f"# {pin.id} {info.tool}: the build configuration embedded in the binary, which "
            f"`{info.tool} -buildconf` prints\n")
    return head + "  configuration:\n" + "".join(f"    {flag}\n" for flag in info.configuration)


def _check_buildconf(binary: Path, info: BinaryInfo, pin: M.Pin) -> None:
    """A binary this host runs: its ``-buildconf`` must name the same flags the embedded string does."""
    try:
        proc = subprocess.run([str(binary), "-hide_banner", "-buildconf"], capture_output=True, text=True,
                              timeout=RUN_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise Refused(f"{pin.id} {info.tool}: -buildconf did not run on its own platform: {exc}") from exc
    body = proc.stdout.split("configuration:", 1)[-1] if proc.returncode == 0 else ""
    flags = " ".join(ln.strip() for ln in body.splitlines() if ln.strip().startswith("--"))  # not "Exiting with ..."
    ran = ["--" + f for f in re.split(r"(?:^| )--", flags) if f]
    if ran != info.configuration:
        raise Refused(f"{pin.id} {info.tool}: `-buildconf` and the embedded configuration differ")


# ---------------------------------------------------------------- the corresponding source

@dataclass
class SourceFile:
    name: str
    what: str
    origin: str
    check: str


@dataclass
class _Release:
    tag: str
    base: str                                   # where its existing assets download from


def _get_source(name: str, origin: str, rel: Path, release: _Release) -> str:
    """*name* into *rel*: the release's own copy when it already holds one (so a re-run keeps the bytes
    it published, whatever the origin serves now), else *origin*; returns where it came from."""
    url = release.base + name
    try:
        _fetch(url, rel / name)
        return url
    except Refused as exc:
        if not isinstance(exc.__cause__, urllib.error.HTTPError) or exc.__cause__.code != 404:
            raise
    _fetch(origin, rel / name)
    return origin


def _top_dir(path: Path) -> str:
    with tarfile.open(path) as tf:
        tops = {n.split("/", 1)[0] for n in tf.getnames()}
    if len(tops) != 1:
        raise Refused(f"{path.name}: expected one top folder, found {sorted(tops)[:5]}")
    return tops.pop()


def _verify_signature(tarball: Path, sig: Path, work: Path) -> str:
    gpg = shutil.which("gpg")
    if gpg is None:
        raise Refused("gpg is not installed, so the FFmpeg release signature cannot be checked")
    key = work / "ffmpeg-release-key.asc"
    _fetch(FFMPEG_KEY_URL, key)
    home = Path(tempfile.mkdtemp(prefix="gnupg-", dir=str(work)))
    os.chmod(home, 0o700)
    try:
        # judged by the status lines, not the exit code: a gpg without gpg-agent exits non-zero after
        # importing a public key it does not need the agent for
        imp = subprocess.run([gpg, "--batch", "--homedir", str(home), "--status-fd", "1", "--import", str(key)],
                             capture_output=True, text=True, timeout=RUN_TIMEOUT_S)
        if not any(ln.split()[-1:] == [FFMPEG_KEY_FINGERPRINT] for ln in imp.stdout.splitlines()
                   if ln.startswith("[GNUPG:] IMPORT_OK ")):
            raise Refused(f"gpg did not import FFmpeg's release key {FFMPEG_KEY_FINGERPRINT} from {FFMPEG_KEY_URL}: "
                          f"{_one_line(imp.stderr)[:300]}")
        ver = subprocess.run([gpg, "--batch", "--homedir", str(home), "--status-fd", "1", "--verify",
                              str(sig), str(tarball)], capture_output=True, text=True, timeout=RUN_TIMEOUT_S)
        valid = [ln.split() for ln in ver.stdout.splitlines() if ln.startswith("[GNUPG:] VALIDSIG ")]
        if ver.returncode != 0 or not any(FFMPEG_KEY_FINGERPRINT in (row[2], row[-1]) for row in valid):
            raise Refused(f"{tarball.name}: its signature does not verify against FFmpeg's release key "
                          f"{FFMPEG_KEY_FINGERPRINT}")
    finally:
        gpgconf = shutil.which("gpgconf")
        if gpgconf is not None:                          # an agent the import may have started
            subprocess.run([gpgconf, "--homedir", str(home), "--kill", "gpg-agent"], capture_output=True,
                           timeout=RUN_TIMEOUT_S)
        shutil.rmtree(home, ignore_errors=True)
    return f"signature {sig.name} verified with gpg against FFmpeg's release signing key {FFMPEG_KEY_FINGERPRINT}"


def ffmpeg_release_source(version: str, rel: Path, work: Path, allow_unsigned: bool,
                          release: _Release) -> list[SourceFile]:
    name = f"ffmpeg-{version}.tar.xz"
    url = FFMPEG_RELEASES + name
    _get_source(name, url, rel, release)
    if _top_dir(rel / name) != f"ffmpeg-{version}":
        raise Refused(f"{name}: its top folder is not ffmpeg-{version}")
    sig = rel / (name + ".asc")
    try:
        _get_source(sig.name, url + ".asc", rel, release)
        check = _verify_signature(rel / name, sig, work)
        files = [SourceFile(sig.name, f"the OpenPGP signature of {name}", url + ".asc", "published by FFmpeg")]
    except Refused as exc:
        if not allow_unsigned:
            raise
        sig.unlink(missing_ok=True)
        check, files = f"signature NOT checked ({exc}; --allow-unsigned-source)", []
    return [SourceFile(name, f"FFmpeg {version} release source", url, check), *files]


def ffmpeg_commit_source(commit: str, rel: Path, release: _Release) -> list[SourceFile]:
    name = f"ffmpeg-git-{commit}.tar.gz"
    url = FFMPEG_GIT_ARCHIVE.format(commit=commit)
    _get_source(name, url, rel, release)
    top = _top_dir(rel / name)
    if commit not in top:
        raise Refused(f"{name}: its top folder {top} does not name commit {commit}")
    return [SourceFile(name, f"FFmpeg source at commit {commit}", url,
                       f"GitHub's archive of the commit (top folder {top}); FFmpeg publishes no checksum for it")]


def x264_source(rev: str, rel: Path, release: _Release) -> SourceFile:
    name = f"x264-{rev}.tar.gz"
    url = X264_ARCHIVE.format(rev=rev)
    _get_source(name, url, rel, release)
    if _top_dir(rel / name) != f"x264-{rev}":
        raise Refused(f"{name}: its top folder is not x264-{rev}")
    return SourceFile(name, f"x264 source at revision {rev}", url,
                      "code.videolan.org's archive of the revision; x264 publishes no checksum for it")


def gpl_texts(ffmpeg_tarball: Path, rel: Path) -> list[SourceFile]:
    out = []
    with tarfile.open(ffmpeg_tarball) as tf:
        for member in sorted(tf.getmembers(), key=lambda m: m.name):
            base = member.name.split("/", 1)[-1]
            if base in ("COPYING.GPLv3", "COPYING.GPLv2") and member.isfile():
                src = tf.extractfile(member)
                if src is None:
                    continue
                (rel / f"{base}.txt").write_bytes(src.read())
                out.append(SourceFile(f"{base}.txt", f"the GNU GPL text ({base[-2:]}) shipped with FFmpeg",
                                      ffmpeg_tarball.name, "copied from the FFmpeg source"))
    if len(out) != 2:
        raise Refused(f"{ffmpeg_tarball.name} carries no COPYING.GPLv3 and COPYING.GPLv2")
    return out


def resolve_ref(url: str) -> str | None:
    """The commit a ``https://github.com/<owner>/<repo>/tree/<ref>`` URL names now (git ls-remote)."""
    m = re.fullmatch(r"(https://github\.com/[^/]+/[^/]+)/tree/(.+)", url)
    git = shutil.which("git")
    if not m or git is None:
        return None
    try:
        proc = subprocess.run([git, "ls-remote", m.group(1), f"refs/tags/{m.group(2)}", f"refs/heads/{m.group(2)}"],
                              capture_output=True, text=True, timeout=RUN_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired):
        return None
    first = proc.stdout.split()
    return first[0] if proc.returncode == 0 and first and re.fullmatch(r"[0-9a-f]{40}", first[0]) else None


# ---------------------------------------------------------------- one release

@dataclass
class PinRecord:
    key: tuple[str, str]
    pin: M.Pin
    binaries: list[BinaryInfo] = field(default_factory=list)
    ffmpeg_source: list[str] = field(default_factory=list)
    x264_source: str = ""
    x264: str = ""
    x264_how: str = ""
    licence_member: str | None = None
    build_scripts_rev: str | None = None


def _binary_members(archive: M.Archive) -> dict[str, str]:
    return {out: member for out, member in archive.members.items() if out.split(".")[0] in M.TOOLS}


def build_release(version: str, pins: list[tuple[tuple[str, str], M.Pin]], out: Path, *, repo: str,
                  allow_unsigned: bool, skip_unsourced: bool = False) -> tuple[Path, list[str], list[dict]]:
    """Build one release folder; returns it, its files in upload order (sources first, archives last)
    and the pins left out of it (``skip_unsourced``: a build whose x264 revision cannot be named)."""
    tag = M.mirror_tag(version)
    release = _Release(tag, RELEASE_DOWNLOADS.format(repo=repo, tag=tag))
    rel = out / tag
    work = out / f"{tag}.work"
    rel.mkdir(parents=True, exist_ok=True)
    shutil.rmtree(work, ignore_errors=True)
    work.mkdir(parents=True)
    (rel / SOURCES_FILE).unlink(missing_ok=True)       # written last, only when everything checked out
    try:
        names: dict[str, str] = {}
        archives: list[str] = []
        records: list[PinRecord] = []
        skipped: list[dict] = []
        for key, pin in pins:
            rec = PinRecord(key, pin)
            for archive in pin.archives:
                if names.setdefault(archive.name, archive.sha256) != archive.sha256:
                    raise Refused(f"two archives of {tag} are named {archive.name} with different checksums")
                dest = rel / archive.name
                if not (dest.is_file() and _sha256(dest) == archive.sha256):
                    _log(f"downloading {archive.url}")
                    _fetch(archive.url, dest)
                got = _sha256(dest)
                if got != archive.sha256:
                    dest.unlink()
                    raise Refused(f"{archive.url}: SHA-256 {got} is not the pinned {archive.sha256}")
                if archive.name not in archives:
                    archives.append(archive.name)
                stage = work / pin.id
                stage.mkdir(exist_ok=True)
                try:
                    M._extract(dest, archive, stage)
                except M.MediaToolsUnavailable as exc:
                    raise Refused(f"{archive.name}: {exc.reason}") from exc
                for out_name in archive.members:
                    if out_name.split(".")[0] not in M.TOOLS:
                        rec.licence_member = f"{archive.name}: {archive.members[out_name]}"
                for out_name in _binary_members(archive):
                    tool = out_name.split(".")[0]
                    here = key == M._platform()
                    info = read_binary(stage / out_name, tool, pin, here)
                    check_redistributable(info, pin)
                    if here:
                        _check_buildconf(stage / out_name, info, pin)
                    info.buildconf_file = f"{pin.id}-{tool}-buildconf.txt"
                    (rel / info.buildconf_file).write_text(_buildconf_text(info, pin), encoding="utf-8")
                    rec.binaries.append(info)
            if {b.tool for b in rec.binaries} != set(M.TOOLS):
                raise Refused(f"{pin.id}: the pin does not hold both ffmpeg and ffprobe")
            if len({b.version for b in rec.binaries}) != 1:
                raise Refused(f"{pin.id}: its binaries report different FFmpeg versions")
            try:
                rec.x264, rec.x264_how = x264_revision(pin, rec.binaries)
            except Unsourced as exc:
                if not skip_unsourced:
                    raise
                _log(f"leaving {pin.id} out of {tag}: {exc}")
                skipped.append({"pin": pin.id, "reason": str(exc), "archives": [a.name for a in pin.archives]})
                for b in rec.binaries:
                    (rel / b.buildconf_file).unlink(missing_ok=True)
                continue
            if pin.build_scripts:
                rec.build_scripts_rev = resolve_ref(pin.build_scripts)
            records.append(rec)
        if not records:
            raise Refused(f"{tag}: no build of it can be redistributed with its source")
        kept = {a.name for rec in records for a in rec.pin.archives}    # an archive a kept pin shares stays
        archives = [name for name in archives if name in kept]
        for left_out in skipped:
            for name in left_out.pop("archives"):
                if name not in kept:
                    (rel / name).unlink(missing_ok=True)

        sources: dict[str, SourceFile] = {}
        gpl: list[SourceFile] = []
        fetched: dict[str, list[SourceFile]] = {}         # one FFmpeg source per commit or release, shared
        for rec in records:
            ref = rec.pin.ffmpeg_commit or rec.pin.version
            if ref not in fetched:
                fetched[ref] = (ffmpeg_commit_source(ref, rel, release) if rec.pin.ffmpeg_commit else
                                ffmpeg_release_source(ref, rel, work, allow_unsigned, release))
            files = fetched[ref]
            for f in files:
                sources[f.name] = f
            rec.ffmpeg_source = [f.name for f in files]
            if not gpl:
                gpl = gpl_texts(rel / files[0].name, rel)
            name = f"x264-{rec.x264}.tar.gz"
            if name not in sources:
                sources[name] = x264_source(rec.x264, rel, release)
            rec.x264_source = name
        for f in gpl:
            sources[f.name] = f

        text = sources_markdown(version, records, sources, rel, skipped)
        (rel / SOURCES_FILE).write_text(text, encoding="utf-8")
        buildconfs = [b.buildconf_file for rec in records for b in rec.binaries]
        order = [SOURCES_FILE, *sorted(sources), *buildconfs, *archives]
        return rel, order, skipped
    finally:
        shutil.rmtree(work, ignore_errors=True)


def sources_markdown(version: str, records: list[PinRecord], sources: Mapping[str, SourceFile], rel: Path,
                     skipped: list[dict] = ()) -> str:
    tag = M.mirror_tag(version)
    lines = [
        f"# SwarmAI media tools: ffmpeg {version} builds and their source",
        "",
        f"This release (`{tag}`) redistributes ffmpeg/ffprobe builds exactly as their publishers made them, "
        "byte for byte, for SwarmAI's first-use install (`backend/core/media_tools.py` in "
        f"https://github.com/{M.MIRROR_REPO}). Each archive is the publisher's own file; its SHA-256 is the "
        "one SwarmAI's code checks, whichever of the two places it is downloaded from (this release first, "
        "the publisher second). SwarmAI did not modify, rebuild or relink any of them.",
        "",
        "**Licence.** Each build is FFmpeg configured with `--enable-gpl --enable-version3`, so it is licensed "
        "under the GNU General Public License version 3 or later; it includes libx264, licensed under GPL "
        "version 2 or later (https://ffmpeg.org/legal.html, https://www.videolan.org/developers/x264.html). "
        "The GPL texts are in this release (`COPYING.GPLv3.txt`, `COPYING.GPLv2.txt`). The corresponding "
        "source of every build is in this same release, listed below. SwarmAI's own code only starts these "
        "programs and talks to them through arguments and pipes; it is not licensed under the GPL.",
        "",
        "## Archives",
        "",
        "| Platform | Archive | SHA-256 | Bytes | Publisher | Publisher's URL |",
        "|---|---|---|---|---|---|",
    ]
    for rec in records:
        for a in rec.pin.archives:
            lines.append(f"| {rec.key[0]} {rec.key[1]} | `{a.name}` | `{a.sha256}` | {a.size} | "
                         f"{rec.pin.publisher} | {a.url} |")
    lines += ["", "## Each build and where its source is", ""]
    for rec in records:
        b0 = rec.binaries[0]
        libs = sorted({f for b in rec.binaries for f in b.configuration
                       if f.startswith("--enable-lib") and f != "--enable-libx264"})
        lines += [
            f"### `{rec.pin.id}` ({rec.key[0]} {rec.key[1]})",
            "",
            f"- **Archives:** {', '.join(f'`{a.name}`' for a in rec.pin.archives)}, made by {rec.pin.publisher}; "
            f"where the publisher points for the source: {rec.pin.source}.",
            f"- **Licence:** {rec.pin.licence}."
            + (f" The publisher's licence text is in the archive ({rec.licence_member})." if rec.licence_member else ""),
            f"- **FFmpeg version the binaries report:** `{b0.version}`.",
            f"- **FFmpeg source:** {', '.join(f'`{n}`' for n in rec.ffmpeg_source)}.",
            f"- **x264 source:** `{rec.x264_source}` (x264 commit {rec.x264}, {rec.x264_how}).",
            f"- **Build configuration:** {', '.join(f'`{b.buildconf_file}`' for b in rec.binaries)}.",
        ]
        if rec.pin.build_scripts:
            at = f" at commit {rec.build_scripts_rev}" if rec.build_scripts_rev else ""
            lines.append(f"- **The publisher's build scripts:** {rec.pin.build_scripts}{at}; they pin the version "
                         "and source of every library the build links.")
        else:
            lines.append("- **The publisher's build scripts:** the publisher names no public build-script repository.")
        if libs:
            lines.append(f"- **Other libraries the configuration enables:** {' '.join(f'`{f}`' for f in libs)}. "
                         "Their source is not in this release"
                         + (": the build scripts above name each one's version and source." if rec.pin.build_scripts
                            else "."))
        lines.append("")
    if skipped:
        lines += ["## Builds not in this release", ""]
        lines += [f"- `{s['pin']}`: {s['reason'].split(': ', 1)[-1]}. SwarmAI installs it from its publisher only."
                  for s in skipped]
        lines.append("")
    lines += ["## Source files in this release", "", "| File | What | SHA-256 | From | Checked |", "|---|---|---|---|---|"]
    for name in sorted(sources):
        f = sources[name]
        lines.append(f"| `{f.name}` | {f.what} | `{_sha256(rel / f.name)}` | {f.origin} | {f.check} |")
    lines.append("")
    return "\n".join(lines)


# ---------------------------------------------------------------- publish with gh

def _gh(args: list[str]) -> subprocess.CompletedProcess:
    """Every gh call this script makes goes through here."""
    exe = shutil.which("gh")
    if exe is None:
        raise Refused("gh is not installed (it uploads the release)")
    return subprocess.run([exe, *args], capture_output=True, text=True, timeout=GH_TIMEOUT_S)


def _remote_sha256(tag: str, repo: str, asset: dict, scratch: Path) -> str:
    digest = str(asset.get("digest") or "")
    if digest.startswith("sha256:"):
        return digest.split(":", 1)[1]
    folder = Path(tempfile.mkdtemp(prefix="asset-", dir=str(scratch)))
    try:
        r = _gh(["release", "download", tag, "--repo", repo, "--pattern", asset["name"], "--dir", str(folder)])
        got = folder / asset["name"]
        if r.returncode != 0 or not got.is_file():
            raise Refused(f"could not read the existing asset {asset['name']} of {tag}: {r.stderr.strip()[:300]}")
        return _sha256(got)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def publish(tag: str, rel: Path, order: list[str], repo: str, version: str) -> dict:
    view = _gh(["release", "view", tag, "--repo", repo, "--json", "assets"])
    if view.returncode == 0:
        existing = {a["name"]: a for a in json.loads(view.stdout or "{}").get("assets", [])}
        created = False
    elif "not found" in (view.stderr or "").lower():
        existing, created = {}, True
    else:
        raise Refused(f"gh release view {tag} failed: {(view.stderr or '').strip()[:300]}")
    keep, upload, differ = [], [], []
    for name in order:
        if name in existing:
            (keep if _remote_sha256(tag, repo, existing[name], rel.parent) == _sha256(rel / name) else differ).append(name)
        else:
            upload.append(name)
    if differ:
        raise Refused(f"{tag} already holds {', '.join(differ)} with other content; nothing uploaded "
                      "(a release asset is never replaced)")
    if created:
        r = _gh(["release", "create", tag, "--repo", repo, "--title", f"Media tools: ffmpeg {version}",
                 "--notes-file", str(rel / SOURCES_FILE), "--latest=false"])
        if r.returncode != 0:
            raise Refused(f"gh release create {tag} failed: {r.stderr.strip()[:300]}")
    for name in upload:                                # sources first, archives last (the order given)
        _log(f"uploading {name} to {tag}")
        r = _gh(["release", "upload", tag, str(rel / name), "--repo", repo])
        if r.returncode != 0:
            raise Refused(f"gh release upload {name} to {tag} failed: {r.stderr.strip()[:300]}")
    return {"created": created, "kept": keep, "uploaded": upload}


# ---------------------------------------------------------------- main

def main(argv: list[str] | None = None, *, pins: Mapping[tuple[str, str], M.Pin] | None = None) -> int:
    class _Parser(argparse.ArgumentParser):
        def error(self, message):
            self.print_usage(sys.stderr)
            print(f"mirror_media_tools: {message}", file=sys.stderr)
            raise SystemExit(2)

    ap = _Parser(prog="python scripts/mirror_media_tools.py",
                 description="Build SwarmAI's media-tools-ffmpeg-<version> releases from the pins in code.")
    ap.add_argument("--out", required=True, help="folder that receives one subfolder per release")
    ap.add_argument("--dry-run", action="store_true", help="build everything, upload nothing, never call gh")
    ap.add_argument("--version", action="append", help="only this pin version (repeatable)")
    ap.add_argument("--repo", default=M.MIRROR_REPO)
    ap.add_argument("--allow-unsigned-source", action="store_true",
                    help="accept an FFmpeg release tarball whose signature cannot be checked")
    ap.add_argument("--skip-unsourced", action="store_true",
                    help="leave out of the release a build whose x264 revision cannot be named (default: refuse)")
    a = ap.parse_args(argv)
    pins = M.PINS if pins is None else pins
    by_version: dict[str, list[tuple[tuple[str, str], M.Pin]]] = {}
    for key, pin in sorted(pins.items()):
        by_version.setdefault(pin.version, []).append((key, pin))
    wanted = sorted(by_version) if not a.version else a.version
    unknown = [v for v in wanted if v not in by_version]
    if unknown:
        ap.error(f"no pin has version {', '.join(unknown)} (pins: {', '.join(sorted(by_version))})")
    out = Path(a.out).resolve()
    result = {"ok": True, "dry_run": a.dry_run, "repo": a.repo, "releases": []}
    try:
        built = []
        for version in wanted:
            rel, order, skipped = build_release(version, by_version[version], out, repo=a.repo,
                                                allow_unsigned=a.allow_unsigned_source,
                                                skip_unsourced=a.skip_unsourced)
            built.append((version, rel, order, skipped))
            _log(f"built {rel} ({len(order)} files)")
        for version, rel, order, skipped in built:     # nothing is uploaded until every release is built
            entry = {"tag": M.mirror_tag(version), "folder": str(rel), "files": order, "not_mirrored": skipped}
            if a.dry_run:
                entry["would_upload_in_order"] = order
            else:
                entry.update(publish(M.mirror_tag(version), rel, order, a.repo, version))
            result["releases"].append(entry)
    except Refused as exc:
        print(f"mirror_media_tools: refused: {exc}", file=sys.stderr)
        print(json.dumps({"ok": False, "reason": str(exc)}))
        return 1
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":  # pragma: no cover — exercised in-process by tests/test_mirror_media_tools.py
    sys.exit(main())
