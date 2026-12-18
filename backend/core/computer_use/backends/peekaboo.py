"""peekaboo: the macOS execution backend of computer use, at a pinned version.

**Install.** SwarmAI never relies on a peekaboo the person installed. ``ensure()`` installs
the pinned release (``PINS``: version, archive URL, SHA-256 and size per architecture) into
``<app data>/computer_use/<pin id>/``, the media tools' pattern (``core.media_tools``):
one folder per pin, the archive's SHA-256 checked before anything is extracted, only the
regular files of the archive's top folder extracted (no paths, no links), ``ready.json``
written last inside a staged folder that is then renamed into place, so a half-written
folder is never used; one installer at a time (``core.media_tools._lock``), downloads
through ``core.media_tools._download`` (https only, every redirect checked). On macOS the
fresh binary must answer ``--version`` with the pinned version before ``ready.json`` is
written. ``SWARM_COMPUTER_USE_PEEKABOO`` names a peekaboo binary to use instead (a machine
that provisions it itself, or a test); nothing else is tried.

**Calls.** Every call runs the pinned binary with an argument list (never a shell) and
``--json``, waits at most ``RUN_TIMEOUT_S`` (a hang, not a slow app), and reads the result
envelope (``success``, ``data``, ``error``). Text the agent wrote is passed after ``--``,
so it can never be read as an option. The person's Stop ends the running program
(``cancel``, only the programs of the stopped session's call). Which app is in front is read
with macOS's own ``lsappinfo`` (no permission needed); the app the agent names, a name or
a bundle id, becomes LaunchServices' canonical bundle id (``osascript``, the name passed as
an argument, never inside the script), the id every check and call then uses.

Public: ``VERSION``, ``PINS``, ``Pin``, ``PEEKABOO_ENV``, ``Stopped``, ``ComputerUseUnavailable``,
``install_dir``, ``pin_for_platform``, ``installed``, ``ensure``, ``PeekabooBackend``.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable, Mapping, Optional

from ..guards import Element, Observation
from . import BackendError, current_token

from core import process_group

logger = logging.getLogger(__name__)

VERSION = "4.9.12"
PEEKABOO_ENV = "SWARM_COMPUTER_USE_PEEKABOO"
RUN_TIMEOUT_S = 60              # one peekaboo call; a call still running then is hung
MEMBER_MAX_BYTES = 256 << 20    # no file of the pinned archives comes near this
_RELEASES = "https://github.com/openclaw/Peekaboo/releases/download"


@dataclass(frozen=True)
class Pin:
    id: str
    version: str
    url: str
    sha256: str
    size: int
    top: str        # the archive's top folder


PINS: dict[tuple[str, str], Pin] = {
    ("darwin", "arm64"): Pin(
        id=f"peekaboo-{VERSION}-darwin-arm64", version=VERSION,
        url=f"{_RELEASES}/v{VERSION}/peekaboo-macos-arm64.tar.gz",
        sha256="935757d19bc677755aaaeb15a4faa67a3cee3ce2de9c4aed7ffc1886b923f69f",  # pragma: allowlist secret  (public release checksum)
        size=15682082, top="peekaboo-macos-arm64"),
    ("darwin", "x64"): Pin(
        id=f"peekaboo-{VERSION}-darwin-x64", version=VERSION,
        url=f"{_RELEASES}/v{VERSION}/peekaboo-macos-x86_64.tar.gz",
        sha256="a78c9e9cfd9952c4da69541af5914d082b891b770d46af8580237f2dfbb020c3",  # pragma: allowlist secret  (public release checksum)
        size=17030162, top="peekaboo-macos-x86_64"),
}


class Stopped(BackendError):
    """The program was ended (the person's Stop): no later step is taken."""


class ComputerUseUnavailable(BackendError):
    """The pinned peekaboo is not installed and cannot be installed now (the message says why)."""


def _platform() -> tuple[str, str]:
    from core.media_tools import _platform as media_platform
    return media_platform()


def pin_for_platform(pins: Optional[Mapping[tuple[str, str], Pin]] = None) -> Optional[Pin]:
    return (PINS if pins is None else pins).get(_platform())


def install_dir() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "computer_use"


def _read_ready(folder: Path, pin: Pin) -> Optional[dict]:
    try:
        ready = json.loads((folder / "ready.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(ready, dict) or ready.get("pin") != pin.id:
        return None
    return ready if (folder / "peekaboo").is_file() else None


def installed(pins: Optional[Mapping[tuple[str, str], Pin]] = None) -> Optional[Path]:
    """The pinned binary when it is ready on this machine (or the override), else None."""
    override = os.environ.get(PEEKABOO_ENV)
    if override:
        path = Path(override).expanduser()
        return path if path.is_file() else None
    pin = pin_for_platform(pins)
    if pin is None:
        return None
    folder = install_dir() / pin.id
    return folder / "peekaboo" if _read_ready(folder, pin) is not None else None


_FILE_NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]{0,100}")


def _extract(archive: Path, pin: Pin, stage: Path) -> list[str]:
    """The regular files directly in the archive's top folder, into *stage*; nothing else
    (no subfolder, link, device or path outside it)."""
    names: list[str] = []
    try:
        with tarfile.open(archive, "r:gz") as tar:
            for member in tar.getmembers():
                parent, _, name = member.name.rstrip("/").rpartition("/")
                if member.isdir() or parent != pin.top:
                    continue
                if not member.isfile() or not _FILE_NAME.fullmatch(name):
                    raise ComputerUseUnavailable(f"the peekaboo archive holds an unexpected entry "
                                                 f"{member.name!r}; nothing installed")
                if member.size > MEMBER_MAX_BYTES:
                    raise ComputerUseUnavailable(f"{member.name} is larger than expected")
                src = tar.extractfile(member)
                if src is None:
                    continue
                dest = stage / name
                with src, open(dest, "wb") as out:
                    shutil.copyfileobj(src, out, 1 << 20)
                os.chmod(dest, 0o755 if member.mode & 0o111 else 0o644)
                names.append(name)
    except (tarfile.TarError, OSError) as exc:
        raise ComputerUseUnavailable(f"the peekaboo archive cannot be read: {exc}") from exc
    if "peekaboo" not in names:
        raise ComputerUseUnavailable("the peekaboo archive holds no peekaboo binary")
    return names


def _check_version(binary: Path, pin: Pin) -> str:
    """``peekaboo --version`` of a fresh install must name the pinned version (macOS only:
    the binary runs nowhere else)."""
    if sys.platform != "darwin":
        return pin.version
    try:
        proc = subprocess.run([str(binary), "--version"], capture_output=True, text=True,  # lifetime: prints its version and exits
                              timeout=RUN_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ComputerUseUnavailable(f"the installed peekaboo does not run: {exc}") from exc
    out = (proc.stdout or "") + (proc.stderr or "")
    if proc.returncode != 0 or pin.version not in out:
        raise ComputerUseUnavailable(f"the installed peekaboo reports {out.strip()[:120]!r}, "
                                     f"not {pin.version}")
    return pin.version


def ensure(*, install: bool = True, pins: Optional[Mapping[tuple[str, str], Pin]] = None,
           download: Optional[Callable[[str, Path], None]] = None) -> Path:
    """The pinned peekaboo binary of this machine, installed first when it is not there and
    *install* is true. Raises ``ComputerUseUnavailable`` with the reason."""
    override = os.environ.get(PEEKABOO_ENV)
    if override:
        path = Path(override).expanduser()
        if not path.is_file():
            raise ComputerUseUnavailable(f"{PEEKABOO_ENV}={override} is not a file")
        return path
    pin = pin_for_platform(pins)
    if pin is None:
        system, arch = _platform()
        raise ComputerUseUnavailable(f"computer use is not available on this system "
                                     f"({system or 'unknown'}-{arch}): it needs macOS")
    folder = install_dir() / pin.id
    if _read_ready(folder, pin) is not None:
        return folder / "peekaboo"
    if not install:
        raise ComputerUseUnavailable("computer use is not installed yet: turn it on in "
                                     "Capabilities")
    from core.media_tools import _download, _lock, _sha256, _unlock
    fetch = download or _download
    lock, token = _lock(folder, error=ComputerUseUnavailable)
    try:
        if _read_ready(folder, pin) is not None:            # another installer finished first
            return folder / "peekaboo"
        folder.parent.mkdir(parents=True, exist_ok=True)
        work = Path(tempfile.mkdtemp(prefix=".install-", dir=str(folder.parent)))
        try:
            archive = work / "peekaboo.tar.gz"
            try:
                fetch(pin.url, archive)
            except ComputerUseUnavailable:
                raise
            except Exception as exc:  # noqa: BLE001 — offline, refused, cut short: one line
                raise ComputerUseUnavailable(f"peekaboo {pin.version} could not be downloaded: "
                                             f"{exc}") from exc
            got = _sha256(archive)
            if got != pin.sha256:
                raise ComputerUseUnavailable(f"the peekaboo archive checksum does not match "
                                             f"(expected {pin.sha256[:12]}…, got {got[:12]}…); "
                                             "nothing installed")
            stage = work / "stage"
            stage.mkdir()
            files = _extract(archive, pin, stage)
            version = _check_version(stage / "peekaboo", pin)
            ready = {"pin": pin.id, "version": version, "url": pin.url, "sha256": got,
                     "files": sorted(files), "platform": list(_platform()),
                     "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
            (stage / "ready.json").write_text(json.dumps(ready, indent=1), encoding="utf-8")
            if folder.exists():
                shutil.rmtree(folder, ignore_errors=True)    # a half-written folder (no ready.json)
            stage.rename(folder)
        finally:
            shutil.rmtree(work, ignore_errors=True)
    finally:
        _unlock(lock, token)
    logger.info("computer_use: installed %s into %s", pin.id, folder)
    return folder / "peekaboo"


# ── the backend ─────────────────────────────────────────────────────────────────────

_BUNDLE_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]*(?:\.[A-Za-z0-9][A-Za-z0-9-]*)+")
_CHORD = re.compile(r"[A-Za-z0-9_]+(?:\+[A-Za-z0-9_]+)*")
_ASN = re.compile(r"ASN:0x[0-9a-fA-F]+-0x[0-9a-fA-F]+:?")
_BUNDLE_LINE = re.compile(r'"CFBundleIdentifier"\s*=\s*"([^"]+)"')


class PeekabooBackend:
    """``core.computer_use.backends.Backend`` on the pinned peekaboo."""

    def __init__(self, binary: Optional[Path] = None) -> None:
        self._binary = binary
        self._procs: dict[int, tuple[Optional[str], subprocess.Popen]] = {}   # pid -> (token, proc)
        self._killed: set[int] = set()          # pids cancel() ended (the person's Stop)
        self._lock = threading.Lock()
        self._shots = Path(tempfile.gettempdir()) / "swarmai-computer-use"

    # -- running a program --------------------------------------------------------

    def _bin(self) -> Path:
        if self._binary is None:
            self._binary = ensure(install=False)
        return self._binary

    def _run(self, argv: list[str], *, timeout: float = RUN_TIMEOUT_S) -> str:
        # its own process group (core/process_group): the timeout, the person's Stop
        # (cancel), an exception here and the daemon's shutdown end it with what it started
        try:
            proc = process_group.spawn(argv, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                       stdin=subprocess.DEVNULL, text=True)
        except OSError as exc:
            raise BackendError(f"{os.path.basename(argv[0])} could not start: {exc}") from exc
        with self._lock:
            self._procs[proc.pid] = (current_token(), proc)
        try:
            out, err = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            process_group.kill_group(proc, grace=0)
            proc.communicate()
            raise BackendError(f"{os.path.basename(argv[0])} {argv[1] if len(argv) > 1 else ''} "
                               f"did not finish in {timeout:.0f}s and was ended")
        except BaseException:
            process_group.kill_group(proc, grace=0)
            raise
        finally:
            with self._lock:
                self._procs.pop(proc.pid, None)
                stopped = proc.pid in self._killed
                self._killed.discard(proc.pid)
        process_group.release(proc)
        if stopped:
            raise Stopped("stopped")
        if proc.returncode < 0:
            raise BackendError(f"{os.path.basename(argv[0])} ended by signal {-proc.returncode}")
        if proc.returncode != 0 and not out.strip():
            raise BackendError((err or out or f"exit {proc.returncode}").strip().splitlines()[-1][:300])
        return out

    def _peekaboo(self, *args: str) -> dict:
        out = self._run([str(self._bin()), *args])
        try:
            env = json.loads(out)
        except ValueError as exc:
            raise BackendError(f"peekaboo {args[0]} answered no JSON: {out.strip()[:200]}") from exc
        if not isinstance(env, dict) or not env.get("success"):
            error = env.get("error") if isinstance(env, dict) else None
            message = (error or {}).get("message") if isinstance(error, dict) else None
            hint = (error or {}).get("hint") if isinstance(error, dict) else None
            raise BackendError(" ".join(x for x in (message or f"peekaboo {args[0]} failed",
                                                     hint or "") if x)[:400])
        data = env.get("data")
        return data if isinstance(data, dict) else {}

    def cancel(self, token: Optional[str] = None) -> None:
        """End the programs running for the calls tagged *token* (every one when None)."""
        with self._lock:
            procs = [p for t, p in self._procs.values() if token is None or t == token]
            self._killed.update(p.pid for p in procs if p.poll() is None)
        for proc in procs:
            if proc.poll() is None:
                process_group.kill_group(proc, grace=0)

    # -- the interface ------------------------------------------------------------

    def resolve(self, app: str) -> Optional[str]:
        """The canonical bundle id LaunchServices gives for *app*, never the string as the
        agent wrote it: a bundle-id-shaped string is looked up as an id first (so
        ``com.apple.terminal`` comes back as ``com.apple.Terminal``), then as a name (so
        ``Terminal.app`` is Terminal's id, not an unknown one); None when neither finds an
        installed app."""
        app = (app or "").strip()
        if not app:
            return None
        lookups = (("id of application id (item 1 of argv)", "id of application (item 1 of argv)")
                   if _BUNDLE_ID.fullmatch(app) else ("id of application (item 1 of argv)",))
        for script in lookups:
            try:
                out = self._run(["/usr/bin/osascript", "-e", "on run argv", "-e", f"return {script}",
                                 "-e", "end run", "--", app], timeout=20)
            except Stopped:
                raise                       # the person's Stop: not a failed lookup
            except BackendError:
                continue
            bid = out.strip()
            if _BUNDLE_ID.fullmatch(bid):
                return bid
        return None

    def frontmost(self) -> Optional[str]:
        asn = _ASN.search(self._run(["/usr/bin/lsappinfo", "front"], timeout=10))
        if asn is None:
            return None
        info = self._run(["/usr/bin/lsappinfo", "info", "-only", "bundleid", asn.group(0)],
                         timeout=10)
        m = _BUNDLE_LINE.search(info)
        return m.group(1) if m else None

    def activate(self, bundle_id: str) -> None:
        self._peekaboo("app", "focus", bundle_id, "--foreground", "--json")

    def observe(self, bundle_id: str) -> Observation:
        self._shots.mkdir(parents=True, exist_ok=True)
        shot = self._shots / f"{bundle_id}-{int(time.time() * 1000)}.png"
        data = self._peekaboo("see", "--app", bundle_id, "--json", "--path", str(shot))
        elements: list[Element] = []
        for raw in data.get("ui_elements") or []:
            if not isinstance(raw, dict) or not raw.get("id"):
                continue
            names = tuple(str(raw.get(k) or "") for k in
                          ("label", "title", "description", "help", "identifier"))
            elements.append(Element(ref=len(elements) + 1, id=str(raw["id"]),
                                    role=str(raw.get("role") or raw.get("ax_role") or ""),
                                    names=names,
                                    settable=bool(raw.get("is_value_settable")),
                                    actionable=bool(raw.get("is_actionable"))))
        return Observation(bundle_id=bundle_id, snapshot=data.get("snapshot_id"),
                           elements=tuple(elements),
                           screenshot=str(shot) if shot.is_file() else None)

    def _target(self, obs: Observation) -> list[str]:
        return ["--snapshot", obs.snapshot] if obs.snapshot else ["--app", obs.bundle_id]

    def press(self, obs: Observation, element_id: str) -> None:
        self._peekaboo("action", "AXPress", "--on", element_id, *self._target(obs),
                       "--foreground", "--json")

    def click(self, obs: Observation, element_id: str) -> None:
        self._peekaboo("click", "--on", element_id, *self._target(obs), "--json")

    def set_value(self, obs: Observation, element_id: str, text: str) -> None:
        self._peekaboo("set-value", "--on", element_id, *self._target(obs), "--json", "--", text)

    def type_keys(self, bundle_id: str, text: str) -> None:
        self._peekaboo("type", "--app", bundle_id, "--foreground", "--json", "--", text)

    def hotkey(self, bundle_id: str, keys: str) -> None:
        chords = str(keys).split()
        if not chords or not all(_CHORD.fullmatch(c) for c in chords):
            raise BackendError(f"not a key chord: {keys!r} (use names like cmd+n, tab, return)")
        self._peekaboo("press", *chords, "--app", bundle_id, "--foreground", "--json")
