"""build_ffmpeg — build SwarmAI's ffmpeg and ffprobe for one target, FFmpeg + x264 only, static.

    python scripts/media-tools/build_ffmpeg.py build --target TARGET --out DIR
      [--work DIR]            build here (default: a new temporary folder, removed after a success)
      [--downloads DIR]       keep the downloaded inputs here, to reuse them for the next target
      [--jobs N]              parallel make jobs (default: the CPU count)
      [--defer-selftest]      the host cannot run this target's binaries (win32-x64 on Linux or macOS):
                              write the archive with "selftest": "deferred"; run `selftest` on a host of
                              the target before the release (release_ffmpeg.py refuses it until then)
      [--no-signature-check]  no gpg on this host: BUILD-INFO says the FFmpeg signature was not checked
                              here (the release step always checks it)
      [--python PY]           the interpreter the self-test runs on (default: backend/.venv's, else this one)
    python scripts/media-tools/build_ffmpeg.py selftest --archive FILE [--python PY]
      the self-test of a built archive on a host of its target; writes FILE.selftest.json when it passes

Targets: darwin-arm64, darwin-x64 (built on a Mac, either architecture), linux-x64, linux-arm64 (built on
Linux of the same architecture), win32-x64 (cross-built on Linux or macOS with a mingw-w64 toolchain whose
x86_64-w64-mingw32-gcc or -clang is on PATH).

What it does, and what stops it (each with one line on stderr; no archive is written):

1. Reads every input from ``backend/core/media_tools_data/pins.json`` (the product reads the same file):
   the FFmpeg release tarball and its .asc, the x264 source at one commit, nasm (only for an x86-64
   target on a host with no nasm 2.13+) and musl (Linux targets). Each is taken from SwarmAI's own
   release of this build first (it holds the same files) and from its upstream URL second, and only when
   its SHA-256 equals the pin. The FFmpeg tarball's signature must verify with gpg against the release key
   whose fingerprint the pins hold.
2. Builds the tools it needs from those sources: musl (the Linux binaries link it statically, so they run
   on any distribution), nasm when the host has none (x264 keeps its assembly), and a pkg-config that
   answers only from this build's own prefix (no host library can be found).
3. Builds x264 (static, its assembly on) and FFmpeg with ``--enable-gpl --enable-libx264
   --disable-autodetect --disable-ffplay --disable-doc --enable-static --disable-shared`` and threads, which
   --disable-autodetect would otherwise drop (the ffmpeg program needs them): no other outside library.
   The configuration is checked against that policy before and after configure.
4. Checks the binaries: Linux ones have no ELF interpreter and no dynamic section; Windows ones import
   only Windows system DLLs; macOS ones link only /usr/lib and /System libraries and carry the deployment
   target read from desktop/src-tauri/tauri.conf.json (bundle.macOS.minimumSystemVersion).
5. Runs the self-test (``selftest.py``: every ffmpeg/ffprobe invocation the product makes, through the
   product's own code) against them. A missing filter or codec fails the build here.
6. Writes ``DIR/ffmpeg-<release>-<target>.<zip|tar.xz>`` (zip for Windows and macOS, tar.xz for Linux)
   holding one folder of that name with ffmpeg, ffprobe, BUILD-INFO.txt and the GPL texts (entries sorted,
   fixed times and modes), and ``DIR/ffmpeg-<release>-<target>.json``: the manifest line (target, file,
   SHA-256, size, release, versions, self-test, build time) the release step reads.

Standard-library Python 3.9 or later; the self-test needs the backend's environment. Output: one JSON
object on stdout; progress on stderr. Exit 0 built (or self-test passed), 1 refused or failed, 2 bad use.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import ipaddress
import json
import os
import platform
import re
import shutil
import stat
import struct
import subprocess
import sys
import tarfile
import tempfile
import time
import urllib.parse
import urllib.request
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[1]
PINS_FILE = REPO / "backend" / "core" / "media_tools_data" / "pins.json"
TAURI_CONF = REPO / "desktop" / "src-tauri" / "tauri.conf.json"
SELFTEST = HERE / "selftest.py"
# what a build is made from besides its pinned sources: these files' SHA-256 is in every manifest line, and
# the release refuses a build whose scripts are not the ones it publishes
BUILD_FILES = ("scripts/media-tools/build_ffmpeg.py", "scripts/media-tools/selftest.py",
               "scripts/media-tools/fixtures/tone-then-silence-24k-mono.mp3",
               "backend/core/media_tools_data/pins.json")

TARGETS = {
    "darwin-arm64": {"os": "darwin", "arch": "arm64", "archive": "zip"},
    "darwin-x64": {"os": "darwin", "arch": "x64", "archive": "zip"},
    "linux-x64": {"os": "linux", "arch": "x64", "archive": "tar.xz"},
    "linux-arm64": {"os": "linux", "arch": "arm64", "archive": "tar.xz"},
    "win32-x64": {"os": "win32", "arch": "x64", "archive": "zip"},
}
_GNU_ARCH = {"x64": "x86_64", "arm64": "aarch64"}
REQUIRED_FLAGS = ("--enable-gpl", "--enable-libx264", "--disable-autodetect", "--disable-ffplay", "--disable-doc",
                  "--enable-static", "--disable-shared")
MINGW = "x86_64-w64-mingw32-"
# a fixed time for every archive entry (zip cannot hold an earlier one), so a rebuild of the same bytes
# gives the same archive
ARCHIVE_EPOCH = 315532800 + 86400 * 2                      # 1980-01-03
WINDOWS_SYSTEM_DLLS = {"kernel32.dll", "user32.dll", "advapi32.dll", "shell32.dll", "ole32.dll", "oleaut32.dll",
                       "ws2_32.dll", "bcrypt.dll", "msvcrt.dll", "ucrtbase.dll", "psapi.dll", "secur32.dll",
                       "gdi32.dll", "shlwapi.dll", "ntdll.dll", "crypt32.dll", "winmm.dll", "iphlpapi.dll",
                       "avicap32.dll"}   # avicap32: Video for Windows capture (the vfwcap input device), in System32
CMD_TIMEOUT_S = 3600


class BuildError(Exception):
    """The build cannot go on; str() is one line saying why."""


def log(msg: str) -> None:
    print(f"build_ffmpeg: {msg}", file=sys.stderr, flush=True)


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def load_pins(path: Path = PINS_FILE) -> dict:
    try:
        pins = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise BuildError(f"cannot read the pins file {path}: {exc}") from exc
    for key in ("repo", "release", "ffmpeg", "x264", "nasm", "musl"):
        if key not in pins:
            raise BuildError(f"the pins file {path} has no {key!r}")
    if not re.fullmatch(r"[0-9][0-9A-Za-z.\-]*", str(pins["release"])):
        raise BuildError(f"the pins file's release label {pins['release']!r} is not a version")
    return pins


def mirror_tag(release: str) -> str:
    """The GitHub Release of one build (the same name core.media_tools.mirror_tag gives)."""
    return f"media-tools-ffmpeg-{release}"


def release_base(pins: dict) -> str:
    return f"https://github.com/{pins['repo']}/releases/download/{mirror_tag(pins['release'])}/"


def archive_name(release: str, target: str) -> str:
    return f"ffmpeg-{release}-{target}.{TARGETS[target]['archive']}"


def macos_deployment_target(conf: Path = TAURI_CONF) -> str:
    """The oldest macOS the desktop app supports: bundle.macOS.minimumSystemVersion of the Tauri config."""
    try:
        value = json.loads(conf.read_text(encoding="utf-8"))["bundle"]["macOS"]["minimumSystemVersion"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise BuildError(f"cannot read bundle.macOS.minimumSystemVersion from {conf}: {exc}") from exc
    if not re.fullmatch(r"\d+(\.\d+){0,2}", str(value)):
        raise BuildError(f"{conf}: bundle.macOS.minimumSystemVersion {value!r} is not a version")
    return str(value)


#: the oldest macOS that runs on Apple silicon: an arm64 Mach-O always records at least this, whatever
#: -mmacosx-version-min asks for, and no Apple-silicon Mac runs an older system
ARM64_MACOS_FLOOR = "11.0"


def deployment_for(target: dict, app_minimum: str) -> str:
    """The macOS a build of *target* is made for: the app's oldest supported macOS, raised to
    ARM64_MACOS_FLOOR for an Apple-silicon build (a 10.15 floor on arm64 would refuse every build)."""
    if target.get("arch") != "arm64":
        return app_minimum
    as_list = lambda v: [int(x) for x in v.split(".")]  # noqa: E731
    return max(app_minimum, ARM64_MACOS_FLOOR, key=as_list)


def build_files_digest(repo: Path = REPO) -> str:
    """One SHA-256 over the scripts, the self-test fixture and the pins a build was made with."""
    h = hashlib.sha256()
    for rel in BUILD_FILES:
        h.update(rel.encode() + b"\0" + bytes.fromhex(sha256(repo / rel)) + b"\0")
    return h.hexdigest()


# ---------------------------------------------------------------- downloads

def _allowed_url(url: str) -> bool:
    """https anywhere; plain http only to this machine (a test's local server)."""
    parts = urllib.parse.urlsplit(url)
    if parts.scheme == "https":
        return True
    if parts.scheme != "http" or not parts.hostname:
        return False
    if parts.hostname == "localhost":
        return True
    try:
        return ipaddress.ip_address(parts.hostname).is_loopback
    except ValueError:
        return False


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        https_only = urllib.parse.urlsplit(req.full_url).scheme == "https"
        if not _allowed_url(newurl) or (https_only and urllib.parse.urlsplit(newurl).scheme != "https"):
            raise OSError(f"refusing a redirect to {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_Redirects)


def download(url: str, dest: Path) -> None:
    """*url* into *dest* (https, every redirect checked; a body shorter than its Content-Length is an error)."""
    if not _allowed_url(url):
        raise OSError(f"refusing a non-https download: {url}")
    part = dest.with_name(dest.name + ".part")
    try:
        with _OPENER.open(url, timeout=120) as resp, open(part, "wb") as out:   # noqa: S310 — checked above
            length = (resp.headers.get("Content-Length") or "").strip()
            got = 0
            for chunk in iter(lambda: resp.read(1 << 20), b""):
                got += len(chunk)
                out.write(chunk)
            if length.isdigit() and got < int(length):
                raise http.client.IncompleteRead(b"", int(length) - got)
        part.replace(dest)
    finally:
        part.unlink(missing_ok=True)


def fetch(item: dict, folder: Path, mirror: str | None, *, key: str = "", get=download) -> Path:
    """The pinned file *item* ({file, url, sha256}, or the signature: key "signature_") in *folder*: a copy
    already there with the pinned SHA-256, else SwarmAI's release copy (*mirror* + file), else its upstream
    URL. A source whose bytes differ is refused and the next one tried; none left stops the build."""
    name, want = item[key + "file"], item[key + "sha256"]
    dest = folder / name
    folder.mkdir(parents=True, exist_ok=True)
    if dest.is_file() and sha256(dest) == want:
        return dest
    failed = []
    for url in ([mirror + name] if mirror else []) + [item[key + "url"]]:
        try:
            get(url, dest)
        except (OSError, http.client.HTTPException) as exc:
            failed.append(f"{url}: {exc}")
            continue
        got = sha256(dest)
        if got == want:
            return dest
        dest.unlink()
        failed.append(f"{url}: SHA-256 {got} is not the pinned {want}")
    raise BuildError(f"{name} could not be had with its pinned SHA-256: " + "; ".join(failed))


def verify_signature(tarball: Path, sig: Path, key_url: str, fingerprint: str, work: Path, get=download) -> str:
    """gpg --verify of *sig* over *tarball* with the key at *key_url*, which must have *fingerprint*."""
    gpg = shutil.which("gpg")
    if gpg is None:
        raise BuildError("gpg is not installed, so the FFmpeg release signature cannot be checked (install gnupg, "
                         "or pass --no-signature-check; the release step checks it again)")
    key = work / "ffmpeg-release-key.asc"
    try:
        get(key_url, key)
    except (OSError, http.client.HTTPException) as exc:
        raise BuildError(f"cannot download FFmpeg's release key {key_url}: {exc}") from exc
    home = Path(tempfile.mkdtemp(prefix="gnupg-", dir=str(work)))
    os.chmod(home, 0o700)
    try:
        # judged by the status lines, not the exit code (a gpg without an agent exits non-zero after an import)
        imp = subprocess.run([gpg, "--batch", "--homedir", str(home), "--status-fd", "1", "--import", str(key)],
                             capture_output=True, text=True, timeout=120)
        if not any(ln.split()[-1:] == [fingerprint] for ln in imp.stdout.splitlines()
                   if ln.startswith("[GNUPG:] IMPORT_OK ")):
            raise BuildError(f"gpg did not import FFmpeg's release key {fingerprint} from {key_url}")
        ver = subprocess.run([gpg, "--batch", "--homedir", str(home), "--status-fd", "1", "--verify", str(sig),
                              str(tarball)], capture_output=True, text=True, timeout=120)
        valid = [ln.split() for ln in ver.stdout.splitlines() if ln.startswith("[GNUPG:] VALIDSIG ")]
        if ver.returncode != 0 or not any(fingerprint in (row[2], row[-1]) for row in valid):
            raise BuildError(f"{tarball.name}: its signature does not verify against FFmpeg's release key {fingerprint}")
    finally:
        gpgconf = shutil.which("gpgconf")
        if gpgconf:
            subprocess.run([gpgconf, "--homedir", str(home), "--kill", "gpg-agent"], capture_output=True, timeout=60)
        shutil.rmtree(home, ignore_errors=True)
    return f"signature {sig.name} verified with gpg against FFmpeg's release signing key {fingerprint}"


def extract(archive: Path, dest: Path) -> Path:
    """Unpack a source tarball into *dest*; returns its one top folder. Refuses absolute paths, '..', links
    and anything but files and folders."""
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(archive) as tf:
        members = tf.getmembers()
        tops = set()
        for m in members:
            parts = Path(m.name).parts
            if m.name.startswith(("/", "\\")) or ".." in parts or not (m.isfile() or m.isdir()) or not parts:
                if m.type == tarfile.XGLTYPE or m.type == tarfile.XHDTYPE or m.name == "pax_global_header":
                    continue
                raise BuildError(f"{archive.name}: refusing the member {m.name!r} (a link, a device or outside the "
                                 "folder)")
            tops.add(parts[0])
        if len(tops) != 1:
            raise BuildError(f"{archive.name}: expected one top folder, found {sorted(tops)[:5]}")
        for m in members:
            if m.isdir():
                (dest / m.name).mkdir(parents=True, exist_ok=True)
            elif m.isfile():
                out = dest / m.name
                out.parent.mkdir(parents=True, exist_ok=True)
                src = tf.extractfile(m)
                with src, open(out, "wb") as fh:
                    shutil.copyfileobj(src, fh)
                os.chmod(out, 0o755 if m.mode & 0o111 else 0o644)
                os.utime(out, (m.mtime, m.mtime))     # kept: make compares them (a generated configure must stay newer)
    return dest / tops.pop()


# ---------------------------------------------------------------- running the builds

class Runner:
    """Runs one build's commands with a clean environment, each step's output in work/logs/<step>.log."""

    def __init__(self, work: Path, jobs: int, path_first: list[Path]):
        self.logs = work / "logs"
        self.logs.mkdir(parents=True, exist_ok=True)
        self.jobs = jobs
        env = {k: v for k, v in os.environ.items()
               if k not in ("CFLAGS", "CXXFLAGS", "CPPFLAGS", "LDFLAGS", "LIBS", "CC", "CXX", "AS", "LD", "AR",
                            "PKG_CONFIG", "MAKEFLAGS", "MFLAGS") and not k.startswith("PKG_CONFIG_")}
        env["PATH"] = os.pathsep.join([str(p) for p in path_first] + [env.get("PATH", "")])
        env["LC_ALL"] = "C"
        self.env = env

    def run(self, step: str, cmd: list[str], cwd: Path, env: dict | None = None) -> str:
        logf = self.logs / f"{step}.log"
        t0 = time.monotonic()
        with open(logf, "w", encoding="utf-8", errors="replace") as fh:
            fh.write("$ " + " ".join(cmd) + "\n")
            fh.flush()
            try:
                proc = subprocess.run(cmd, cwd=str(cwd), env={**self.env, **(env or {})}, stdout=fh,
                                      stderr=subprocess.STDOUT, timeout=CMD_TIMEOUT_S)
            except (OSError, subprocess.TimeoutExpired) as exc:
                raise BuildError(f"{step}: {exc}") from exc
        if proc.returncode != 0:
            tail = logf.read_text(encoding="utf-8", errors="replace").splitlines()[-25:]
            raise BuildError(f"{step} failed (exit {proc.returncode}; {logf}): " + " | ".join(t.strip() for t in tail))
        log(f"{step} ({time.monotonic() - t0:.0f}s)")
        return logf.read_text(encoding="utf-8", errors="replace")

    def output(self, cmd: list[str]) -> str:
        """The first line a tool prints for its version (BUILD-INFO)."""
        try:
            r = subprocess.run(cmd, capture_output=True, text=True, env=self.env, timeout=60)
        except (OSError, subprocess.TimeoutExpired):
            return "unknown"
        lines = (r.stdout or r.stderr or "").strip().splitlines()
        return lines[0].strip() if lines else "unknown"


PKG_CONFIG_SHIM = r'''#!{python}
"""pkg-config for one build: answers only from {pcdir} (build_ffmpeg.py writes it)."""
import os, re, sys
PCDIR = {pcdir!r}
def pc(name):
    path = os.path.join(PCDIR, name + ".pc")
    if not os.path.isfile(path):
        return None
    var, fields = {{}}, {{}}
    sub = lambda s: re.sub(r"\$\{{(\w+)\}}", lambda m: var.get(m.group(1), ""), s)
    for line in open(path, encoding="utf-8"):
        line = line.split("#", 1)[0].strip()
        m = re.match(r"^(\w[\w.]*)\s*=\s*(.*)$", line)
        if m:
            var[m.group(1)] = sub(m.group(2)); continue
        m = re.match(r"^([\w.]+):\s*(.*)$", line)
        if m:
            fields[m.group(1)] = sub(m.group(2))
    return fields
def vers(v):
    return [int(x) if x.isdigit() else 0 for x in re.findall(r"\d+", v)]
args = sys.argv[1:]
if "--version" in args:
    print("0.29.2"); sys.exit(0)
static = "--static" in args
want = [a for a in args if not a.startswith("--")]
mods, i = [], 0
words = " ".join(want).split()
while i < len(words):
    name, op, ver = words[i], None, None
    if i + 2 < len(words) and words[i + 1] in (">=", "<=", "=", ">", "<"):
        op, ver = words[i + 1], words[i + 2]; i += 2
    mods.append((name, op, ver)); i += 1
out = []
for name, op, ver in mods:
    f = pc(name)
    if f is None:
        if "--print-errors" in args:
            sys.stderr.write("Package %s was not found in the build's pkg-config search path\n" % name)
        sys.exit(1)
    have = f.get("Version", "0").split()[0]
    if op and not {{">=": vers(have) >= vers(ver), "<=": vers(have) <= vers(ver), "=": vers(have) == vers(ver),
                   ">": vers(have) > vers(ver), "<": vers(have) < vers(ver)}}[op]:
        sys.exit(1)
    if "--modversion" in args:
        out.append(have)
    if "--cflags" in args:
        out.append(f.get("Cflags", ""))
    if "--libs" in args:
        out.append(f.get("Libs", "") + (" " + f.get("Libs.private", "") if static else ""))
if out:
    print(" ".join(x for x in out if x).strip())
'''


def write_pkg_config(tools: Path, prefix: Path) -> Path:
    """The shim as ``pkg-config`` and as ``x86_64-w64-mingw32-pkg-config`` (FFmpeg's configure asks for
    ``<cross-prefix>pkg-config`` when it cross-compiles)."""
    tools.mkdir(parents=True, exist_ok=True)
    text = PKG_CONFIG_SHIM.format(python=sys.executable, pcdir=str(prefix / "lib" / "pkgconfig"))
    for name in ("pkg-config", MINGW + "pkg-config"):
        (tools / name).write_text(text, encoding="utf-8")
        (tools / name).chmod(0o755)
    return tools / "pkg-config"


def host() -> tuple[str, str]:
    system = {"Darwin": "darwin", "Linux": "linux", "Windows": "win32"}.get(platform.system(), platform.system())
    machine = platform.machine().lower()
    return system, {"aarch64": "arm64", "arm64": "arm64", "x86_64": "x64", "amd64": "x64"}.get(machine, machine)


def check_host(target: str) -> None:
    t, (hos, harch) = TARGETS[target], host()
    if t["os"] == "linux" and (hos, harch) != ("linux", t["arch"]):
        raise BuildError(f"{target} is built on Linux {t['arch']} (musl is built for the host's own architecture); "
                         f"this host is {hos} {harch}")
    if t["os"] == "darwin" and hos != "darwin":
        raise BuildError(f"{target} is built on a Mac; this host is {hos}")
    if t["os"] == "win32" and hos not in ("linux", "darwin"):
        raise BuildError(f"{target} is cross-built with mingw-w64 on Linux or macOS; this host is {hos}")


def _nasm_ok(runner: Runner) -> str | None:
    """The host nasm's version line when it is 2.13 or later (x264's minimum), else None."""
    exe = shutil.which("nasm", path=runner.env["PATH"])
    if not exe:
        return None
    line = runner.output([exe, "-v"])
    m = re.search(r"version (\d+)\.(\d+)", line)
    return line if m and (int(m.group(1)), int(m.group(2))) >= (2, 13) else None


def mingw_cc(runner: Runner) -> str:
    for cc in (MINGW + "gcc", MINGW + "clang"):
        if shutil.which(cc, path=runner.env["PATH"]):
            return cc
    raise BuildError(f"win32-x64 needs a mingw-w64 cross toolchain: no {MINGW}gcc or {MINGW}clang on PATH "
                     "(Ubuntu: apt-get install mingw-w64; elsewhere llvm-mingw)")


# ---------------------------------------------------------------- the configuration

def ffmpeg_flags(target: str, deployment: str | None, cross_cc: str | None, cross_arch: bool) -> list[str]:
    """FFmpeg's configure flags for *target*. No path of the build host appears in them (the binary carries
    them as its -buildconf): tools are found on PATH, include and library folders come from pkg-config."""
    t = TARGETS[target]
    flags = list(REQUIRED_FLAGS) + ["--enable-w32threads" if t["os"] == "win32" else "--enable-pthreads",
                                     "--pkg-config-flags=--static", "--extra-version=swarmai"]
    if t["os"] == "linux":
        # --host-cc: FFmpeg builds its build-time helpers (bin2c, aarch64's ops_static) with
        # the host compiler, which defaults to --cc when not cross-compiling. musl-gcc links
        # them dynamically against a musl loader this build never installs (musl is built
        # --disable-shared), so they fail with "not found" when make runs them; the host's
        # own gcc builds helpers that run here and never ship
        flags += ["--cc=musl-gcc", "--host-cc=gcc", "--extra-ldexeflags=-static"]
    elif t["os"] == "win32":
        flags += ["--target-os=mingw32", "--arch=x86_64", f"--cross-prefix={MINGW}", "--enable-cross-compile",
                  f"--cc={cross_cc}", "--extra-ldexeflags=-static"]
    else:
        arch = "-arch " + ("arm64" if t["arch"] == "arm64" else "x86_64")
        mac = f"{arch} -mmacosx-version-min={deployment}"
        flags += ["--cc=clang", f"--extra-cflags={mac}", f"--extra-ldflags={mac}"]
        if cross_arch:
            flags += ["--enable-cross-compile", f"--arch={_GNU_ARCH[t['arch']]}", "--target-os=darwin"]
    return flags


def check_configuration(flags: list[str]) -> None:
    """SwarmAI's build policy: FFmpeg + x264 only. Every required flag is there; no other outside library,
    nothing nonfree, no version3 (the build stays GPL-2.0-or-later), nothing autodetected."""
    have = set(flags)
    missing = [f for f in REQUIRED_FLAGS if f not in have]
    if missing:
        raise BuildError(f"the configuration lacks {' '.join(missing)}")
    others = sorted(f for f in flags if re.match(r"--enable-(lib|nonfree|version3|autodetect|zlib|bzlib|lzma|iconv|"
                                                  r"sdl|xlib|opencl|vulkan|cuda|nvenc|nvdec|vaapi|vdpau|videotoolbox|"
                                                  r"audiotoolbox|mediafoundation|d3d|dxva|schannel|securetransport|"
                                                  r"openssl|gnutls|mbedtls|libxcb|alsa|sndio|jack|v4l2|opengl)", f)
                    and f != "--enable-libx264")
    if others:
        raise BuildError(f"the configuration enables more than FFmpeg and x264: {' '.join(others)}")


def buildconf_text(configuration: str) -> str:
    """What ``ffmpeg -hide_banner -buildconf`` prints for this configuration string (FFmpeg's print_buildconf:
    each ' --' starts a line)."""
    s = configuration.replace(" --", "~--").replace("pkg-config~", "pkg-config ")
    return "  configuration:\n" + "".join(f"    {part}\n" for part in s.split("~") if part)


def buildconf_flags(text: str) -> list[str]:
    """The flags of a ``-buildconf`` block, one per line starting with ``--`` (ffmpeg also prints "Exiting with
    exit code 0" there)."""
    body = text.split("configuration:", 1)[1] if "configuration:" in text else ""
    return [ln.strip() for ln in body.splitlines() if ln.strip().startswith("--")]


def configuration_from_config_h(config_h: Path) -> str:
    m = re.search(r'^#define FFMPEG_CONFIGURATION "((?:[^"\\]|\\.)*)"', config_h.read_text(encoding="utf-8",
                                                                                          errors="replace"), re.M)
    if not m:
        raise BuildError(f"{config_h} has no FFMPEG_CONFIGURATION")
    return re.sub(r"\\(.)", r"\1", m.group(1))


def flags_of(configuration: str) -> list[str]:
    return [p for p in configuration.replace(" --", "~--").split("~") if p]


# ---------------------------------------------------------------- static linking checks

def _elf_static(data: bytes) -> str | None:
    if data[4] != 2:
        return "not a 64-bit ELF"
    end = "<" if data[5] == 1 else ">"
    phoff, = struct.unpack_from(end + "Q", data, 0x20)
    phentsize, phnum = struct.unpack_from(end + "HH", data, 0x36)
    for i in range(phnum):
        p_type, = struct.unpack_from(end + "I", data, phoff + i * phentsize)
        if p_type == 3:
            return "it has an ELF interpreter (dynamically linked)"
        if p_type == 2:
            return "it has a dynamic section (shared libraries)"
    return None


def _macho_libs(data: bytes) -> tuple[list[str], str | None]:
    magic, = struct.unpack_from("<I", data, 0)
    if magic != 0xFEEDFACF:
        raise BuildError("not a 64-bit Mach-O file (a universal binary is not built here)")
    ncmds, = struct.unpack_from("<I", data, 16)
    off, libs, minos = 32, [], None
    for _ in range(ncmds):
        cmd, size = struct.unpack_from("<II", data, off)
        if cmd in (0xC, 0x80000018, 0x8000001F, 0x80000023):        # LC_(LOAD|LOAD_WEAK|REEXPORT|LOAD_UPWARD)_DYLIB
            name_off, = struct.unpack_from("<I", data, off + 8)
            libs.append(data[off + name_off:off + size].split(b"\0", 1)[0].decode("utf-8", "replace"))
        elif cmd == 0x32:                                            # LC_BUILD_VERSION
            v, = struct.unpack_from("<I", data, off + 12)
            minos = f"{v >> 16}.{(v >> 8) & 0xFF}" + (f".{v & 0xFF}" if v & 0xFF else "")
        elif cmd == 0x24:                                            # LC_VERSION_MIN_MACOSX
            v, = struct.unpack_from("<I", data, off + 8)
            minos = f"{v >> 16}.{(v >> 8) & 0xFF}" + (f".{v & 0xFF}" if v & 0xFF else "")
        off += size
    return libs, minos


def pe_imports(data: bytes) -> list[str]:
    """The DLL names a PE32+ executable imports."""
    pe, = struct.unpack_from("<I", data, 0x3C)
    if data[pe:pe + 4] != b"PE\0\0":
        raise BuildError("not a PE executable")
    nsec, = struct.unpack_from("<H", data, pe + 6)
    opt_size, = struct.unpack_from("<H", data, pe + 20)
    opt = pe + 24
    if struct.unpack_from("<H", data, opt)[0] != 0x20B:
        raise BuildError("not a PE32+ (64-bit) executable")
    imp_rva, imp_size = struct.unpack_from("<II", data, opt + 112 + 8)
    sections = []
    for i in range(nsec):
        s = opt + opt_size + i * 40
        vsize, vaddr, rawsize, rawptr = struct.unpack_from("<IIII", data, s + 8)
        sections.append((vaddr, max(vsize, rawsize), rawptr))

    def at(rva: int) -> int:
        for vaddr, size, rawptr in sections:
            if vaddr <= rva < vaddr + size:
                return rva - vaddr + rawptr
        raise BuildError(f"import table RVA {rva:#x} outside every section")
    names, off = [], at(imp_rva) if imp_size else None
    while off is not None:
        _ilt, _ts, _fw, name_rva, iat = struct.unpack_from("<IIIII", data, off)
        if not (name_rva or iat):
            break
        n = at(name_rva)
        names.append(data[n:data.index(b"\0", n)].decode("ascii", "replace"))
        off += 20
    return names


def static_check(binary: Path, target: str, deployment: str | None) -> str:
    """One line saying how *binary* is linked; raises BuildError when it needs anything beyond the OS."""
    data = binary.read_bytes()
    os_ = TARGETS[target]["os"]
    if os_ == "linux":
        if data[:4] != b"\x7fELF":
            raise BuildError(f"{binary.name} is not an ELF file")
        why = _elf_static(data)
        if why:
            raise BuildError(f"{binary.name} is not fully static: {why}")
        return "fully static ELF (no interpreter, no dynamic section)"
    if os_ == "win32":
        dlls = pe_imports(data)
        bad = [d for d in dlls if d.lower() not in WINDOWS_SYSTEM_DLLS and not d.lower().startswith("api-ms-win-")]
        if bad:
            raise BuildError(f"{binary.name} needs DLLs Windows does not have: {', '.join(bad)}")
        return "imports only Windows system DLLs: " + ", ".join(sorted(set(d.lower() for d in dlls)))
    libs, minos = _macho_libs(data)
    bad = [lib for lib in libs if not lib.startswith(("/usr/lib/", "/System/Library/"))]
    if bad:
        raise BuildError(f"{binary.name} links libraries macOS does not have: {', '.join(bad)}")
    if deployment and minos and [int(x) for x in minos.split(".")] > [int(x) for x in deployment.split(".")]:
        raise BuildError(f"{binary.name} needs macOS {minos}, the app supports {deployment}")
    return f"links only system libraries ({', '.join(libs)}); macOS {minos or '?'} or later"


# ---------------------------------------------------------------- the archive

def make_archive(out: Path, top: str, files: dict[str, Path | bytes], kind: str) -> Path:
    """*files* (name in the folder -> path or bytes) as one archive of folder *top*; entries sorted, one fixed
    time, mode 755 for the programs and 644 for the rest."""
    out.parent.mkdir(parents=True, exist_ok=True)
    tmp = out.with_name(out.name + ".part")
    items = []
    for name in sorted(files):
        src = files[name]
        data = src if isinstance(src, bytes) else Path(src).read_bytes()
        exe = name.split(".")[0] in ("ffmpeg", "ffprobe")
        items.append((f"{top}/{name}", data, 0o755 if exe else 0o644))
    if kind == "zip":
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            dt = time.gmtime(ARCHIVE_EPOCH)[:6]
            for arc, data, mode in items:
                info = zipfile.ZipInfo(arc, date_time=dt)
                info.external_attr = (stat.S_IFREG | mode) << 16
                info.create_system = 3
                info.compress_type = zipfile.ZIP_DEFLATED
                zf.writestr(info, data)
    else:
        import io
        import lzma
        with lzma.open(tmp, "wb", preset=9 | lzma.PRESET_EXTREME) as xz, \
                tarfile.open(fileobj=xz, mode="w", format=tarfile.PAX_FORMAT) as tf:
            for arc, data, mode in items:
                info = tarfile.TarInfo(arc)
                info.size, info.mode, info.mtime = len(data), mode, ARCHIVE_EPOCH
                info.uid = info.gid = 0
                info.uname = info.gname = ""
                tf.addfile(info, io.BytesIO(data))
    tmp.replace(out)
    return out


def read_archive(path: Path) -> dict[str, bytes]:
    """name in the archive's folder -> bytes"""
    out = {}
    if path.name.endswith(".zip"):
        with zipfile.ZipFile(path) as zf:
            for info in zf.infolist():
                if not info.is_dir():
                    out[info.filename.split("/", 1)[1]] = zf.read(info)
    else:
        with tarfile.open(path) as tf:
            for m in tf.getmembers():
                if m.isfile():
                    out[m.name.split("/", 1)[1]] = tf.extractfile(m).read()
    return out


# ---------------------------------------------------------------- the self-test

def default_python() -> str:
    for rel in (("bin", "python"), ("Scripts", "python.exe")):
        p = REPO / "backend" / ".venv" / Path(*rel)
        if p.is_file():
            return str(p)
    return sys.executable


def runs_here(binary: Path) -> bool:
    try:
        r = subprocess.run([str(binary), "-hide_banner", "-version"], capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.TimeoutExpired):
        return False
    return r.returncode == 0


def run_selftest(bin_dir: Path, python: str, work: Path) -> dict:
    """selftest.py against *bin_dir* on *python* (the backend's environment); raises BuildError on failure."""
    t0 = time.monotonic()
    proc = subprocess.run([python, str(SELFTEST), "--bin", str(bin_dir), "--work", str(work)], capture_output=True,
                          text=True, timeout=1800, cwd=str(REPO))
    for line in (proc.stderr or "").splitlines():
        if line.startswith("selftest: "):
            log(line)
    try:
        result = json.loads((proc.stdout or "").strip().splitlines()[-1])
    except (IndexError, ValueError):
        result = {"ok": False, "reason": f"no answer (exit {proc.returncode}): {(proc.stderr or '')[-600:]}"}
    if proc.returncode != 0 or not result.get("ok"):
        raise BuildError(f"the self-test failed: {result.get('reason')}")
    result["seconds"] = round(time.monotonic() - t0, 1)
    return result


def selftest_archive(archive: Path, python: str) -> dict:
    """The self-test of a built archive on a host of its target; writes <archive>.selftest.json on a pass."""
    files = read_archive(archive)
    info = files.get("BUILD-INFO.txt", b"").decode("utf-8", "replace")
    exe = ".exe" if "ffmpeg.exe" in files else ""
    with tempfile.TemporaryDirectory(prefix="ffmpeg-selftest-") as tmp:
        bin_dir = Path(tmp) / "bin"
        bin_dir.mkdir()
        for tool in ("ffmpeg", "ffprobe"):
            (bin_dir / (tool + exe)).write_bytes(files[tool + exe])
            (bin_dir / (tool + exe)).chmod(0o755)
        conf = subprocess.run([str(bin_dir / ("ffmpeg" + exe)), "-hide_banner", "-buildconf"], capture_output=True,
                              text=True, timeout=60).stdout
        if not buildconf_flags(conf) or buildconf_flags(conf) != buildconf_flags(info.split("ffmpeg -buildconf:", 1)[-1]):
            raise BuildError(f"{archive.name}: ffmpeg -buildconf is not the configuration BUILD-INFO.txt records")
        check_configuration(buildconf_flags(conf))
        result = run_selftest(bin_dir, python, Path(tmp) / "work")
    record = {"file": archive.name, "sha256": sha256(archive), "selftest": "passed",
              "host": f"{platform.system()} {platform.machine()}", "cases": len(result["cases"])}
    archive.with_name(archive.name + ".selftest.json").write_text(json.dumps(record, indent=1) + "\n",
                                                                   encoding="utf-8")
    return record


# ---------------------------------------------------------------- the build

def package(out: Path, pins: dict, target: str, binaries: dict[str, Path], gpl: dict[str, Path], info: str,
            selftest_state: str, cases: int, seconds: float) -> dict:
    """The target's archive (ffmpeg, ffprobe, BUILD-INFO.txt, the GPL texts, in one folder named after it) and
    its manifest line ``<folder>.json``; returns the line."""
    name = archive_name(str(pins["release"]), target)
    top = name.rsplit(".zip", 1)[0].rsplit(".tar.xz", 1)[0]
    files: dict[str, Path | bytes] = {**binaries, **gpl, "BUILD-INFO.txt": info.encode("utf-8")}
    archive = make_archive(out / name, top, files, TARGETS[target]["archive"])
    line = {"target": target, "file": name, "sha256": sha256(archive), "size": archive.stat().st_size,
            "release": str(pins["release"]), "ffmpeg_version": pins["ffmpeg"]["version"],
            "x264_commit": pins["x264"]["commit"], "selftest": selftest_state,
            "build_files_sha256": build_files_digest(), "build_seconds": round(seconds), "selftest_cases": cases}
    (out / (top + ".json")).write_text(json.dumps(line, indent=1) + "\n", encoding="utf-8")
    return line


def build(target: str, out: Path, work: Path, downloads: Path, jobs: int, *, defer_selftest: bool,
          signature: bool, python: str, pins: dict | None = None, get=download) -> dict:
    t_start = time.monotonic()
    pins = pins or load_pins()
    check_host(target)
    t = TARGETS[target]
    deployment = deployment_for(t, macos_deployment_target()) if t["os"] == "darwin" else None
    tools, prefix, src = work / "tools" / "bin", work / "prefix", work / "src"
    for d in (tools, prefix, src):
        d.mkdir(parents=True, exist_ok=True)
    musl_bin = work / "musl" / "bin"
    runner = Runner(work, jobs, [tools, musl_bin])
    mirror = release_base(pins)

    # 1. the inputs
    ff, x264 = pins["ffmpeg"], pins["x264"]
    tarball = fetch(ff, downloads, mirror, get=get)
    sig = fetch(ff, downloads, mirror, key="signature_", get=get)
    x264_tar = fetch(x264, downloads, mirror, get=get)
    musl_tar = fetch(pins["musl"], downloads, mirror, get=get) if t["os"] == "linux" else None
    sig_check = (verify_signature(tarball, sig, ff["key_url"], ff["key_fingerprint"], work, get=get) if signature else
                 "signature NOT checked on this host (--no-signature-check)")
    log(f"inputs ok: {tarball.name}, {x264_tar.name}; {sig_check}")
    cross_cc = mingw_cc(runner) if t["os"] == "win32" else None
    cross_arch = t["os"] == "darwin" and t["arch"] != host()[1]

    # 2. the tools
    nasm = "not used (no x86-64 assembly on this target)"
    if t["arch"] == "x64":
        nasm = _nasm_ok(runner) or ""
        if not nasm:
            nasm_src = extract(fetch(pins["nasm"], downloads, None, get=get), src)
            runner.run("nasm-configure", ["sh", "./configure", f"--prefix={work / 'tools'}"], nasm_src)
            runner.run("nasm-make", ["make", f"-j{jobs}", "nasm"], nasm_src)
            shutil.copy2(nasm_src / "nasm", tools / "nasm")
            nasm = runner.output([str(tools / "nasm"), "-v"]) + f" (built from {pins['nasm']['file']})"
    musl = None
    if t["os"] == "linux":
        musl_src = extract(musl_tar, src)
        runner.run("musl-configure", ["sh", "./configure", f"--prefix={work / 'musl'}", "--disable-shared"], musl_src)
        runner.run("musl-make", ["make", f"-j{jobs}"], musl_src)
        runner.run("musl-install", ["make", "install"], musl_src)
        musl = f"musl {pins['musl']['version']} (built from {pins['musl']['file']}, statically linked)"
    write_pkg_config(tools, prefix)

    # 3. x264, then FFmpeg
    x264_src = extract(x264_tar, src)
    x264_conf = ["sh", "./configure", f"--prefix={prefix}", "--enable-static", "--disable-cli", "--enable-pic",
                 "--disable-opencl", "--disable-avs", "--disable-swscale", "--disable-lavf", "--disable-ffms",
                 "--disable-gpac", "--disable-lsmash"]
    x264_env: dict = {}
    if t["os"] == "linux":
        x264_env["CC"] = "musl-gcc"
    elif t["os"] == "win32":
        x264_conf += [f"--host={MINGW.rstrip('-')}", f"--cross-prefix={MINGW}", "--enable-win32thread"]
        x264_env["CC"] = cross_cc
    else:
        mac = f"-arch {'arm64' if t['arch'] == 'arm64' else 'x86_64'} -mmacosx-version-min={deployment}"
        x264_conf += [f"--host={_GNU_ARCH[t['arch']]}-apple-darwin", f"--extra-cflags={mac}", f"--extra-ldflags={mac}"]
        if t["arch"] == "arm64":
            x264_conf.append(f"--extra-asflags={mac}")
        x264_env["CC"] = "clang"
    runner.run("x264-configure", x264_conf, x264_src, x264_env)
    config = (x264_src / "config.h").read_text(encoding="utf-8", errors="replace")
    asm = r"#define HAVE_MMX 1" if t["arch"] == "x64" else r"#define HAVE_NEON 1"
    if asm not in config:
        raise BuildError(f"x264 was configured without its assembly ({asm} is not in config.h)")
    runner.run("x264-make", ["make", f"-j{jobs}"], x264_src, x264_env)
    runner.run("x264-install", ["make", "install-lib-static"], x264_src, x264_env)

    ff_src = extract(tarball, src)
    flags = ffmpeg_flags(target, deployment, cross_cc, cross_arch)
    check_configuration(flags)
    runner.run("ffmpeg-configure", ["sh", "./configure", *flags], ff_src)
    configuration = configuration_from_config_h(ff_src / "config.h")
    check_configuration(flags_of(configuration))
    cfg = (ff_src / "config.h").read_text(encoding="utf-8", errors="replace")
    need = ["#define CONFIG_LIBX264 1", "#define CONFIG_FFMPEG 1", "#define CONFIG_FFPROBE 1",
            "#define HAVE_W32THREADS 1" if t["os"] == "win32" else "#define HAVE_PTHREADS 1",
            "#define HAVE_X86ASM 1" if t["arch"] == "x64" else "#define HAVE_NEON 1"]
    lacking = [n for n in need if n not in cfg]
    if lacking:
        raise BuildError("FFmpeg's configure did not enable " + ", ".join(n.split()[1] for n in lacking))
    runner.run("ffmpeg-make", ["make", f"-j{jobs}"], ff_src)
    exe = ".exe" if t["os"] == "win32" else ""
    bin_dir = work / "bin"
    bin_dir.mkdir(exist_ok=True)
    for tool in ("ffmpeg", "ffprobe"):
        shutil.copy2(ff_src / (tool + exe), bin_dir / (tool + exe))

    # 4. linking
    linking = {tool: static_check(bin_dir / (tool + exe), target, deployment) for tool in ("ffmpeg", "ffprobe")}
    log(f"ffmpeg {linking['ffmpeg']}")

    # 5. the self-test
    buildconf = buildconf_text(configuration)
    if runs_here(bin_dir / ("ffmpeg" + exe)):
        ran = subprocess.run([str(bin_dir / ("ffmpeg" + exe)), "-hide_banner", "-buildconf"], capture_output=True,
                             text=True, timeout=60).stdout
        if buildconf_flags(ran) != flags_of(configuration):
            raise BuildError("ffmpeg -buildconf differs from the configuration in config.h")
        selftest = run_selftest(bin_dir, python, work / "selftest")
        selftest_state = "passed"
    elif defer_selftest:
        selftest, selftest_state = None, "deferred"
        log(f"this host cannot run {target} binaries: the self-test is deferred to a {target} host")
    else:
        raise BuildError(f"this host cannot run the {target} binaries, so the self-test cannot run here: pass "
                         "--defer-selftest and run `build_ffmpeg.py selftest --archive <file>` on a "
                         f"{target} host before the release")

    # 6. the archive
    cc = {"linux": "musl-gcc", "win32": cross_cc, "darwin": "clang"}[t["os"]]
    info = build_info(pins, target, sig_check, nasm, musl, runner.output([cc, "--version"]), deployment, linking,
                      buildconf)
    line = package(out, pins, target,
                   {tool + exe: bin_dir / (tool + exe) for tool in ("ffmpeg", "ffprobe")},
                   {"COPYING.GPLv2.txt": ff_src / "COPYING.GPLv2", "COPYING.GPLv3.txt": ff_src / "COPYING.GPLv3"},
                   info, selftest_state, len(selftest["cases"]) if selftest else 0, time.monotonic() - t_start)
    log(f"wrote {out / line['file']} ({line['size']} bytes) in {line['build_seconds']}s")
    return line


def _git_commit() -> str:
    try:
        r = subprocess.run(["git", "-C", str(REPO), "rev-parse", "HEAD"], capture_output=True, text=True, timeout=30)
        dirty = subprocess.run(["git", "-C", str(REPO), "status", "--porcelain", "--", *BUILD_FILES],
                               capture_output=True, text=True, timeout=30).stdout.strip()
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"
    return (r.stdout.strip() + (" (with uncommitted changes to the build files)" if dirty else "")) \
        if r.returncode == 0 else "unknown"


def build_info(pins: dict, target: str, sig_check: str, nasm: str, musl: str | None, cc: str,
               deployment: str | None, linking: dict, buildconf: str) -> str:
    ff, x264 = pins["ffmpeg"], pins["x264"]
    tag = mirror_tag(str(pins["release"]))
    lines = [
        f"SwarmAI ffmpeg {pins['release']} for {target}",
        "",
        "Built by scripts/media-tools/build_ffmpeg.py from FFmpeg and x264 only, nothing else from outside FFmpeg.",
        "Licence: GPL-2.0-or-later (FFmpeg built with --enable-gpl, with libx264); the GPL texts are beside this file.",
        f"Source: https://github.com/{pins['repo']}/releases/tag/{tag} holds every source file below, the build script",
        "and its pins file (MEDIA-TOOLS-SOURCES.md there says which file is which).",
        "",
        f"FFmpeg: {ff['version']} ({ff['file']}, SHA-256 {ff['sha256']}); {sig_check}",
        f"x264: commit {x264['commit']} ({x264.get('revision', '')}, {x264['file']}, SHA-256 {x264['sha256']})",
        f"C library: {musl}" if musl else ("C library: the Windows UCRT/MSVCRT (system)" if target.startswith("win32")
                                           else "C library: macOS libSystem (system)"),
        f"nasm: {nasm}",
        f"compiler: {cc}",
        f"macOS deployment target: {deployment} (desktop/src-tauri/tauri.conf.json)" if deployment else None,
        f"build script commit: {_git_commit()}",
        f"build files SHA-256: {build_files_digest()}",
        f"linking: ffmpeg {linking['ffmpeg']}; ffprobe {linking['ffprobe']}",
        "",
        "ffmpeg -buildconf:",
        buildconf.rstrip("\n"),
        "",
    ]
    return "\n".join(x for x in lines if x is not None)


# ---------------------------------------------------------------- main

def main(argv: list[str] | None = None) -> int:
    class _Parser(argparse.ArgumentParser):
        def error(self, message):
            self.print_usage(sys.stderr)
            print(f"build_ffmpeg: {message}", file=sys.stderr)
            raise SystemExit(2)

    ap = _Parser(prog="python scripts/media-tools/build_ffmpeg.py", description=__doc__.split("\n\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    b = sub.add_parser("build", help="build one target")
    b.add_argument("--target", required=True, choices=sorted(TARGETS))
    b.add_argument("--out", required=True)
    b.add_argument("--work")
    b.add_argument("--downloads")
    b.add_argument("--jobs", type=int, default=os.cpu_count() or 2)
    b.add_argument("--defer-selftest", action="store_true")
    b.add_argument("--no-signature-check", action="store_true")
    b.add_argument("--python", default=None)
    s = sub.add_parser("selftest", help="self-test a built archive on a host of its target")
    s.add_argument("--archive", required=True)
    s.add_argument("--python", default=None)
    a = ap.parse_args(argv)
    python = a.python or default_python()
    try:
        if a.cmd == "selftest":
            print(json.dumps({"ok": True, **selftest_archive(Path(a.archive).resolve(), python)}))
            return 0
        out = Path(a.out).resolve()
        own_work = a.work is None
        work = Path(tempfile.mkdtemp(prefix=f"ffmpeg-build-{a.target}-")) if own_work else Path(a.work).resolve()
        if not own_work and work.exists() and any(work.iterdir()):
            ap.error(f"--work {work} is not empty: every build starts from a clean folder")
        work.mkdir(parents=True, exist_ok=True)
        log(f"building {a.target} in {work} (kept when the build fails)")
        downloads = Path(a.downloads).resolve() if a.downloads else work / "downloads"
        line = build(a.target, out, work, downloads, a.jobs, defer_selftest=a.defer_selftest,
                     signature=not a.no_signature_check, python=python)
        if own_work:
            shutil.rmtree(work, ignore_errors=True)
    except BuildError as exc:
        print(f"build_ffmpeg: refused: {exc}", file=sys.stderr)
        print(json.dumps({"ok": False, "reason": str(exc)}))
        return 1
    print(json.dumps({"ok": True, **line}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
