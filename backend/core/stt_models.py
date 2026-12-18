"""The pinned on-device speech-recognition models SwarmAI downloads on first use.

The on-device transcription engine (``core.stt_engines.sensevoice``) runs SenseVoice-Small
through sherpa-onnx. Its model is never bundled with the app: it is downloaded the first time
the person selects that engine and speaks, at a pinned revision, each file checked against its
SHA-256 before anything is kept. The layout follows ``core.media_tools``:
``<app data>/stt_models/<pin id>/`` holds the files, ``ready.json`` is written last, the files
are staged in a temporary folder next to it and the whole folder is renamed into place, and one
installer runs at a time (``media_tools._lock``; a waiting process takes over a lock whose
installer stopped). A folder without ``ready.json`` is never used.

Public API:
    PINS, SENSEVOICE                    — the pins (id → ModelPin)
    ModelPin, ModelFile                 — what a pin names
    SttModelUnavailable                 — raised with one line when the model cannot be had
    models_dir()                        — <app data>/stt_models
    ready_folder(pin)                   — the installed folder, or None (never downloads)
    ensure(pin, install=True, download) — the installed folder, downloading it when allowed
    install_in_background(pin)          — the install on a daemon thread; its Future
"""
from __future__ import annotations

import hashlib
import http.client
import json
import logging
import shutil
import tempfile
import threading
import time
import urllib.parse
import urllib.request
from concurrent.futures import Future
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from core import media_tools

logger = logging.getLogger(__name__)

INSTALL_TIMEOUT_S = 1800        # the whole download (a ~240 MB model) must finish within this

#: hosts a model file may be served from: the pinned URL's host and the CDN it redirects to.
#: Checked on the first URL and on every redirect hop (``_download``).
ALLOWED_HOSTS = ("huggingface.co", ".hf.co")


@dataclass(frozen=True)
class ModelFile:
    name: str          # the file's name in the installed folder
    url: str           # pinned URL (a fixed revision, never a branch)
    sha256: str
    size: int


@dataclass(frozen=True)
class ModelPin:
    id: str                       # the installed folder's name; a new revision is a new id
    engine: str
    files: tuple[ModelFile, ...]
    licence: str
    source: str                   # where the model is published

    @property
    def size(self) -> int:
        return sum(f.size for f in self.files)


_SV_REPO = "https://huggingface.co/csukuangfj/sherpa-onnx-sense-voice-zh-en-ja-ko-yue-2024-07-17"
_SV_REV = "2365baeacb507f821a0c8120fcee3d484dba7a07"  # pragma: allowlist secret  (public git commit of the model repo)

SENSEVOICE = ModelPin(
    id=f"sensevoice-small-int8-{_SV_REV[:12]}",
    engine="sensevoice",
    files=(
        ModelFile("model.int8.onnx", f"{_SV_REPO}/resolve/{_SV_REV}/model.int8.onnx",
                  "c71f0ce00bec95b07744e116345e33d8cbbe08cef896382cf907bf4b51a2cd51", 239233841),  # pragma: allowlist secret  (public SHA-256 of the model file)
        ModelFile("tokens.txt", f"{_SV_REPO}/resolve/{_SV_REV}/tokens.txt",
                  "f449eb28dc567533d7fa59be34e2abca8784f771850c78a47fb731a31429a1dc", 315894),  # pragma: allowlist secret  (public SHA-256 of tokens.txt)
    ),
    licence="FunASR model licence (https://github.com/modelscope/FunASR#license); converted from FunAudioLLM/SenseVoice",
    source=_SV_REPO,
)

PINS: dict[str, ModelPin] = {SENSEVOICE.id: SENSEVOICE}


class SttModelUnavailable(RuntimeError):
    """The pinned model cannot be had now; ``reason`` is one line for the log (it may name URLs)."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


def models_dir() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "stt_models"


def _allowed(url: str) -> bool:
    parts = urllib.parse.urlsplit(url)
    host = (parts.hostname or "").lower()
    return parts.scheme == "https" and any(host == h or (h.startswith(".") and host.endswith(h))
                                           for h in ALLOWED_HOSTS)


class _HostRedirects(urllib.request.HTTPRedirectHandler):
    """Follows a redirect only to an https URL on ``ALLOWED_HOSTS``."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if not _allowed(newurl):
            fp.close()
            raise SttModelUnavailable(f"refusing a model download redirected to {newurl}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_OPENER = urllib.request.build_opener(_HostRedirects)


def _pinned_size(url: str) -> int | None:
    for pin in PINS.values():
        for f in pin.files:
            if f.url == url:
                return f.size
    return None


def _download(url: str, dest: Path) -> None:
    """A pinned model file into *dest*: only a URL a pin names, only from ``ALLOWED_HOSTS`` (every
    redirect hop too), never more bytes than the pin's size, and a body shorter than its
    Content-Length raises. The SHA-256 check after it decides what is kept."""
    size = _pinned_size(url)
    if size is None or not _allowed(url):
        raise SttModelUnavailable(f"refusing a model download from {url}")
    with _OPENER.open(url, timeout=60) as resp, open(dest, "wb") as out:  # noqa: S310 — pinned URL, checked above
        length = (resp.headers.get("Content-Length") or "").strip()
        got = 0
        for chunk in iter(lambda: resp.read(1 << 20), b""):
            got += len(chunk)
            if got > size:
                raise SttModelUnavailable(f"the model file at {url} is larger than its pinned {size} bytes")
            out.write(chunk)
            media_tools._beat()
        if length.isdigit() and got < int(length):
            raise http.client.IncompleteRead(b"", int(length) - got)


def _sha256(path: Path, deadline: float) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
            if time.monotonic() > deadline:
                raise SttModelUnavailable(f"the model install did not finish in {INSTALL_TIMEOUT_S}s")
    return h.hexdigest()


def _read_ready(folder: Path, pin: ModelPin) -> dict | None:
    """ready.json of a finished install of *pin* whose files are all there; None otherwise."""
    try:
        ready = json.loads((folder / "ready.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if not isinstance(ready, dict) or ready.get("pin") != pin.id:
        return None
    if not all((folder / f.name).is_file() for f in pin.files):
        return None
    return ready


def ready_folder(pin: ModelPin) -> Path | None:
    folder = models_dir() / pin.id
    return folder if _read_ready(folder, pin) is not None else None


def _install(folder: Path, pin: ModelPin, download: Callable[[str, Path], None], lock: Path) -> None:
    """Every file of *pin* into a staged folder, each checked against its SHA-256, ready.json last,
    then the staged folder renamed to *folder* (the caller holds the lock)."""
    folder.parent.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".install-", dir=str(folder.parent)))
    deadline = time.monotonic() + INSTALL_TIMEOUT_S
    # media_tools' downloader beats while it reads: it keeps the lock's and the staged folder's
    # mtime fresh (a waiting process never takes this live install for an abandoned one) and
    # stops the download past the deadline
    media_tools._CTX.install = {"paths": (lock, stage), "deadline": deadline, "last": 0.0}
    try:
        sums = {}
        for f in pin.files:
            path = stage / f.name
            try:
                download(f.url, path)
            except SttModelUnavailable:
                raise
            except media_tools.MediaToolsUnavailable as exc:     # only the beat's deadline raises it here
                raise SttModelUnavailable(f"the {pin.engine} model download did not finish in "
                                          f"{INSTALL_TIMEOUT_S}s") from exc
            except Exception as exc:  # noqa: BLE001 — offline, HTTP error, cut short: one line for the log
                raise SttModelUnavailable(f"the {pin.engine} model download failed ({f.url}): {exc}") from exc
            got = _sha256(path, deadline)
            if got != f.sha256:
                raise SttModelUnavailable(f"the {pin.engine} model file {f.name} does not match its pinned "
                                          f"checksum (expected {f.sha256[:12]}…, got {got[:12]}…); nothing kept")
            sums[f.name] = got
        ready = {"pin": pin.id, "engine": pin.engine, "source": pin.source, "licence": pin.licence,
                 "files": sums, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z")}
        (stage / "ready.json").write_text(json.dumps(ready, indent=1), encoding="utf-8")
        if folder.exists():
            shutil.rmtree(folder, ignore_errors=True)       # a half-written folder (no ready.json)
        stage.rename(folder)
    finally:
        media_tools._CTX.install = None
        shutil.rmtree(stage, ignore_errors=True)


def ensure(pin: ModelPin, *, install: bool = True,
           download: Callable[[str, Path], None] = _download) -> Path:
    """The installed folder of *pin*; downloaded first when *install* (a ~240 MB first-use download:
    never call this with install=True on a request path, see ``install_in_background``)."""
    folder = models_dir() / pin.id
    if _read_ready(folder, pin) is not None:
        return folder
    if not install:
        raise SttModelUnavailable(f"the {pin.engine} model is not installed yet (SwarmAI downloads it on first use)")
    lock, token = media_tools._lock(folder, error=SttModelUnavailable)
    try:
        if _read_ready(folder, pin) is None:                 # another process may have finished meanwhile
            media_tools._sweep_stale(folder.parent)
            logger.info("stt models: downloading %s (%.0f MB, a one-time download)", pin.id, pin.size / 1e6)
            try:
                _install(folder, pin, download, lock)
            except OSError as exc:                           # an unwritable data folder, a rename that fails
                raise SttModelUnavailable(f"the {pin.engine} model could not be installed in "
                                          f"{folder.parent}: {exc}") from exc
        return folder
    finally:
        media_tools._unlock(lock, token)


_BG_LOCK = threading.Lock()
_BG: dict[str, Future] = {}


def install_in_background(pin: ModelPin) -> "Future[Path]":
    """``ensure(pin)`` on its own daemon thread, started when none is running for *pin*; its future
    (the folder, or ``SttModelUnavailable``). A finished attempt is started again on the next call."""
    with _BG_LOCK:
        fut = _BG.get(pin.id)
        if fut is None or fut.done():
            fut = Future()

            def run(fut=fut):
                if not fut.set_running_or_notify_cancel():
                    return
                try:
                    fut.set_result(ensure(pin, install=True))
                except BaseException as exc:      # noqa: BLE001 — handed to whoever awaits the future
                    if isinstance(exc, SttModelUnavailable):
                        logger.warning("stt models: the first-use install failed: %s", exc.reason)
                    fut.set_exception(exc)
            threading.Thread(target=run, name=f"stt-model-install-{pin.engine}", daemon=True).start()
            _BG[pin.id] = fut
        return fut

