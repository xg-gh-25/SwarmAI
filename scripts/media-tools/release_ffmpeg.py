"""release_ffmpeg — publish SwarmAI's ffmpeg builds with their exact sources, and write the manifest.

    python scripts/media-tools/release_ffmpeg.py --builds DIR --out DIR
      [--dry-run]          gather and check everything, call no gh, write the manifest into --out only
      [--repo OWNER/NAME]  default: the pins file's repo
      [--target COMMIT]    the commit the release tag points at (default: this checkout's HEAD)
      [--manifest FILE]    default: backend/core/media_tools_data/manifest.json
      [--downloads DIR]    where the source files are downloaded (default: inside --out)

A CI job runs it once the build jobs (``build_ffmpeg.py build``, one per target) are done; their outputs
(``ffmpeg-<release>-<target>.<zip|tar.xz>``, its ``.json`` manifest line, and for a target whose self-test
ran on another host its ``.selftest.json``) are in ``--builds``. Then:

1. Each build is checked: its archive's SHA-256 and size are its manifest line's; its release label is the
   pins file's; its self-test passed (in the line, or in a ``.selftest.json`` naming the same SHA-256); it
   was made with the build script, self-test and pins of this checkout (``build_files_sha256``, so the
   scripts published below are the ones that built it). Any failure refuses the whole release.
2. The sources, into ``--out/<tag>/``: the FFmpeg release tarball and its .asc (the signature checked with
   gpg against the release key in the pins), the x264 source archive, the musl source (the Linux builds
   link it statically), the build script, self-test and pins file of this commit
   (``ffmpeg-<release>-build-scripts.tar.gz``), the GPL texts, and ``MEDIA-TOOLS-SOURCES.md`` (what each
   file is, which sources every binary archive was built from). These depend only on the pins and the
   scripts, never on which targets are being published, so a later run that adds a target uploads the
   same bytes. Each source is taken from the release itself when it holds it, then from upstream, and
   only with its pinned SHA-256.
3. Without ``--dry-run``: ``gh release view``; an asset already there under the same name is kept when its
   SHA-256 is the same, and refuses the whole run, before anything is uploaded, when it differs (a
   published asset is never replaced: a rebuild needs a new release label in the pins file). The release
   is created when missing (tag at ``--target``, never marked latest), then the missing assets are
   uploaded, every source before any binary archive.
4. The manifest (``backend/core/media_tools_data/manifest.json``) gets one entry per published target
   (release, file, SHA-256, size, FFmpeg version, x264 commit); entries of other targets are kept.
   Committing it switches those targets' first-use install to SwarmAI's build.

Standard-library Python 3.9 or later, plus gpg and (without --dry-run) an authenticated gh with
``contents: write`` on the repo. Output: one JSON object on stdout; progress on stderr. Exit 0 published
(or, with --dry-run, everything checked), 1 refused, 2 bad use.
"""
from __future__ import annotations

import argparse
import gzip
import io
import json
import shutil
import subprocess
import sys
import tarfile
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import build_ffmpeg as B  # noqa: E402

MANIFEST = B.REPO / "backend" / "core" / "media_tools_data" / "manifest.json"
SOURCES_FILE = "MEDIA-TOOLS-SOURCES.md"
GH_TIMEOUT_S = 1800


class Refused(Exception):
    """The release cannot be published as asked; nothing is uploaded."""


def log(msg: str) -> None:
    print(f"release_ffmpeg: {msg}", file=sys.stderr, flush=True)


# ---------------------------------------------------------------- the builds

def collect_builds(builds: Path, pins: dict, digest: str) -> list[dict]:
    """The manifest lines in *builds*, each checked against its archive (see the module docstring, 1)."""
    lines, seen = [], set()
    for path in sorted(builds.glob("ffmpeg-*.json")):
        if path.name.endswith(".selftest.json"):
            continue
        try:
            line = json.loads(path.read_text(encoding="utf-8"))
        except ValueError as exc:
            raise Refused(f"{path.name} is not JSON: {exc}") from exc
        target, name = line.get("target"), line.get("file")
        if target not in B.TARGETS or name != B.archive_name(str(pins["release"]), target):
            raise Refused(f"{path.name}: not a build of release {pins['release']} ({target!r}, {name!r})")
        if target in seen:
            raise Refused(f"two builds of {target} in {builds}")
        seen.add(target)
        archive = builds / name
        if not archive.is_file():
            raise Refused(f"{name} is missing from {builds}")
        got = B.sha256(archive)
        if got != line.get("sha256") or archive.stat().st_size != line.get("size"):
            raise Refused(f"{name}: SHA-256 {got} or size {archive.stat().st_size} is not its manifest line's")
        if line.get("release") != pins["release"] or line.get("ffmpeg_version") != pins["ffmpeg"]["version"] \
                or line.get("x264_commit") != pins["x264"]["commit"]:
            raise Refused(f"{name} was built from other pins than this checkout's")
        if line.get("build_files_sha256") != digest:
            raise Refused(f"{name} was built with another build script, self-test or pins file than this checkout's "
                          "(build_files_sha256 differs), so its script would not be the one published")
        if line.get("selftest") != "passed":
            record = archive.with_name(name + ".selftest.json")
            try:
                st = json.loads(record.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                st = {}
            if st.get("selftest") != "passed" or st.get("sha256") != got:
                raise Refused(f"{name}: its self-test has not passed (run `build_ffmpeg.py selftest --archive {name}` "
                              f"on a {target} host)")
        lines.append(line)
    if not lines:
        raise Refused(f"no build in {builds}")
    return lines


# ---------------------------------------------------------------- the sources

def _tar_gz(out: Path, files: dict[str, bytes]) -> Path:
    """A deterministic .tar.gz (sorted, fixed time, no owner)."""
    raw = io.BytesIO()
    with tarfile.open(fileobj=raw, mode="w", format=tarfile.PAX_FORMAT) as tf:
        for name in sorted(files):
            info = tarfile.TarInfo(name)
            info.size, info.mode, info.mtime = len(files[name]), 0o644, B.ARCHIVE_EPOCH
            info.uid = info.gid = 0
            info.uname = info.gname = ""
            tf.addfile(info, io.BytesIO(files[name]))
    with open(out, "wb") as fh, gzip.GzipFile(filename="", mode="wb", fileobj=fh, mtime=0, compresslevel=9) as gz:
        gz.write(raw.getvalue())
    return out


def gpl_texts(ffmpeg_tarball: Path, rel: Path) -> list[str]:
    names = []
    with tarfile.open(ffmpeg_tarball) as tf:
        for member in tf.getmembers():
            base = member.name.split("/", 1)[-1]
            if base in ("COPYING.GPLv2", "COPYING.GPLv3") and member.isfile():
                (rel / f"{base}.txt").write_bytes(tf.extractfile(member).read())
                names.append(f"{base}.txt")
    if sorted(names) != ["COPYING.GPLv2.txt", "COPYING.GPLv3.txt"]:
        raise Refused(f"{ffmpeg_tarball.name} carries no COPYING.GPLv2 and COPYING.GPLv3")
    return sorted(names)


def gather_sources(pins: dict, rel: Path, downloads: Path, work: Path, get=B.download) -> tuple[list[str], str]:
    """Every source file into *rel*; returns their names in upload order and the signature check's line.
    The FFmpeg signature is always checked here (there is no way to skip it)."""
    ff = pins["ffmpeg"]
    mirror = B.release_base(pins)
    try:
        files = [B.fetch(ff, downloads, mirror, get=get), B.fetch(ff, downloads, mirror, key="signature_", get=get),
                 B.fetch(pins["x264"], downloads, mirror, get=get), B.fetch(pins["musl"], downloads, mirror, get=get)]
        check = B.verify_signature(files[0], files[1], ff["key_url"], ff["key_fingerprint"], work, get=get)
    except B.BuildError as exc:
        raise Refused(str(exc)) from exc
    for f in files:
        shutil.copyfile(f, rel / f.name)
    names = [f.name for f in files]
    names += gpl_texts(files[0], rel)
    scripts = f"ffmpeg-{pins['release']}-build-scripts.tar.gz"
    _tar_gz(rel / scripts, {r: (B.REPO / r).read_bytes() for r in B.BUILD_FILES})
    names.append(scripts)
    (rel / SOURCES_FILE).write_text(sources_markdown(pins, rel, names, check), encoding="utf-8")
    return [SOURCES_FILE, *names], check


def sources_markdown(pins: dict, rel: Path, names: list[str], check: str) -> str:
    ff, x264, musl = pins["ffmpeg"], pins["x264"], pins["musl"]
    release, tag = str(pins["release"]), B.mirror_tag(str(pins["release"]))
    what = {
        ff["file"]: f"FFmpeg {ff['version']} release source, from {ff['url']}",
        ff["signature_file"]: f"its OpenPGP signature, from {ff['signature_url']} ({check})",
        x264["file"]: f"x264 source at commit {x264['commit']} ({x264.get('revision', '')}), from {x264['url']}",
        musl["file"]: f"musl {musl['version']} source (the C library the Linux binaries link statically), from "
                      f"{musl['url']}",
        "COPYING.GPLv2.txt": "the GNU GPL version 2 text, from the FFmpeg source",
        "COPYING.GPLv3.txt": "the GNU GPL version 3 text, from the FFmpeg source",
        f"ffmpeg-{release}-build-scripts.tar.gz": "the build script, its self-test and the pins file the binaries were "
                                                  f"built with ({', '.join(B.BUILD_FILES)})",
    }
    lines = [
        f"# SwarmAI media tools: ffmpeg {release} and its source",
        "",
        f"This release (`{tag}`) holds SwarmAI's own builds of ffmpeg and ffprobe, which SwarmAI installs on first "
        f"use (`backend/core/media_tools.py` in https://github.com/{pins['repo']}), and the complete source they "
        "were built from. Each binary is FFmpeg with x264 as its only component from outside FFmpeg, configured "
        "with `--enable-gpl --enable-libx264 --disable-autodetect --disable-ffplay --disable-doc` and linked "
        "statically.",
        "",
        "**Licence.** The binaries are licensed under the GNU General Public License, version 2 or later: FFmpeg "
        "is LGPL-2.1-or-later and becomes GPL with `--enable-gpl`, x264 is GPL-2.0-or-later "
        "(https://ffmpeg.org/legal.html, https://www.videolan.org/developers/x264.html). The GPL texts are in this "
        "release and in every archive. SwarmAI's own code only starts these programs and talks to them through "
        "arguments and pipes; it is not licensed under the GPL.",
        "",
        "**H.264.** x264 implements the H.264 standard, which patents licensed through Via LA's AVC/H.264 pool "
        "concern (https://www.via-la.com/licensing-2/avc-h-264/). This release grants no patent licence.",
        "",
        "## The binaries",
        "",
        "Every archive below, when this release holds it, was built by "
        f"`scripts/media-tools/build_ffmpeg.py build --target <target>` from exactly the source files listed "
        "further down, nothing else, and passed its self-test (every ffmpeg/ffprobe call SwarmAI makes, run "
        "against it). Inside each, `BUILD-INFO.txt` records the configure line as `ffmpeg -buildconf` prints "
        "it, the FFmpeg version, the x264 commit, the compiler and C library and the build script's commit.",
        "",
        "| Target | Archive | Built on | C library |",
        "|---|---|---|---|",
    ]
    hosts = {"darwin-arm64": "macOS (Apple silicon or Intel)", "darwin-x64": "macOS (Intel, or Apple silicon)",
             "linux-x64": "Linux x86_64", "linux-arm64": "Linux arm64",
             "win32-x64": "Linux or macOS with mingw-w64 (cross)"}
    libc = {"darwin": "macOS libSystem (system)", "linux": f"musl {musl['version']} (static, source below)",
            "win32": "Windows UCRT/MSVCRT (system)"}
    for target in B.TARGETS:
        lines.append(f"| {target} | `{B.archive_name(release, target)}` | {hosts[target]} | "
                     f"{libc[B.TARGETS[target]['os']]} |")
    lines += ["", "## The source files", "", "| File | What | SHA-256 |", "|---|---|---|"]
    for name in names:
        lines.append(f"| `{name}` | {what[name]} | `{B.sha256(rel / name)}` |")
    lines += [
        "",
        "## Building it again",
        "",
        "Unpack the build scripts at the top of a SwarmAI checkout (or check out the commit this release's tag "
        "points at), then run `python scripts/media-tools/build_ffmpeg.py build --target <target> --out dist`. "
        "It reads `backend/core/media_tools_data/pins.json`, takes each source file above from this release "
        "(or its upstream URL) only with the SHA-256 listed, and checks the FFmpeg signature. nasm (x86-64 "
        f"targets) is taken from the host or built from {pins['nasm']['url']}; it is a build tool and no part of "
        "any binary.",
        "",
    ]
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
        return B.sha256(got)
    finally:
        shutil.rmtree(folder, ignore_errors=True)


def publish(tag: str, rel: Path, order: list[str], repo: str, title: str, target_commit: str) -> dict:
    """Create *tag* when missing and upload what it lacks, in *order*; an asset with the same name and other
    bytes refuses the whole run before anything is uploaded."""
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
            same = _remote_sha256(tag, repo, existing[name], rel.parent) == B.sha256(rel / name)
            (keep if same else differ).append(name)
        else:
            upload.append(name)
    if differ:
        raise Refused(f"{tag} already holds {', '.join(differ)} with other content; nothing uploaded (a published "
                      "asset is never replaced: bump the release label in pins.json and build again)")
    if created:
        r = _gh(["release", "create", tag, "--repo", repo, "--title", title, "--notes-file", str(rel / SOURCES_FILE),
                 "--target", target_commit, "--latest=false"])
        if r.returncode != 0:
            raise Refused(f"gh release create {tag} failed: {r.stderr.strip()[:300]}")
    for name in upload:                                 # sources first, archives last (the order given)
        log(f"uploading {name} to {tag}")
        r = _gh(["release", "upload", tag, str(rel / name), "--repo", repo])
        if r.returncode != 0:
            raise Refused(f"gh release upload {name} to {tag} failed: {r.stderr.strip()[:300]}")
    return {"created": created, "kept": keep, "uploaded": upload}


# ---------------------------------------------------------------- the manifest

def update_manifest(path: Path, lines: list[dict], out: Path | None = None) -> dict:
    """One entry per published target in the manifest at *path* (others kept), written to *out* or *path*."""
    try:
        manifest = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        manifest = {"schema": 1, "targets": {}}
    targets = dict(manifest.get("targets") or {})
    for line in lines:
        targets[line["target"]] = {k: line[k] for k in ("release", "file", "sha256", "size", "ffmpeg_version",
                                                       "x264_commit")}
    manifest["targets"] = {k: targets[k] for k in sorted(targets)}
    dest = out or path
    dest.write_text(json.dumps(manifest, indent=1) + "\n", encoding="utf-8")
    return manifest


def _head() -> str:
    r = subprocess.run(["git", "-C", str(B.REPO), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30)
    if r.returncode != 0:
        raise Refused("cannot read this checkout's commit (git rev-parse HEAD); pass --target")
    return r.stdout.strip()


def main(argv: list[str] | None = None) -> int:
    class _Parser(argparse.ArgumentParser):
        def error(self, message):
            self.print_usage(sys.stderr)
            print(f"release_ffmpeg: {message}", file=sys.stderr)
            raise SystemExit(2)

    ap = _Parser(prog="python scripts/media-tools/release_ffmpeg.py", description=__doc__.split("\n\n")[0])
    ap.add_argument("--builds", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--repo")
    ap.add_argument("--target")
    ap.add_argument("--manifest", default=str(MANIFEST))
    ap.add_argument("--downloads")
    a = ap.parse_args(argv)
    try:
        pins = B.load_pins()
        repo = a.repo or pins["repo"]
        tag = B.mirror_tag(str(pins["release"]))
        builds = Path(a.builds).resolve()
        lines = collect_builds(builds, pins, B.build_files_digest())
        out = Path(a.out).resolve()
        rel = out / tag
        rel.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix="release-", dir=str(out)))
        try:
            sources, _check = gather_sources(pins, rel, Path(a.downloads).resolve() if a.downloads else out / "downloads",
                                             work)
        finally:
            shutil.rmtree(work, ignore_errors=True)
        archives = sorted(line["file"] for line in lines)
        for name in archives:
            shutil.copyfile(builds / name, rel / name)
        order = sources + archives
        result = {"ok": True, "dry_run": a.dry_run, "repo": repo, "tag": tag, "files": order,
                  "targets": sorted(line["target"] for line in lines)}
        if a.dry_run:
            result["manifest"] = str(out / "manifest.json")
            update_manifest(Path(a.manifest), lines, out / "manifest.json")
        else:
            result.update(publish(tag, rel, order, repo, f"Media tools: ffmpeg {pins['release']}",
                                  a.target or _head()))
            update_manifest(Path(a.manifest), lines)
            result["manifest"] = a.manifest
    except (Refused, B.BuildError) as exc:
        print(f"release_ffmpeg: refused: {exc}", file=sys.stderr)
        print(json.dumps({"ok": False, "reason": str(exc)}))
        return 1
    print(json.dumps(result, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
