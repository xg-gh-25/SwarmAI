"""The platform's window: the installed Google Chrome with the kept sign-in, in the person's sight.

``of(store)`` is the one window of a platform. ``open`` starts it, or uses the one that is
open, for an upload, a read of the numbers or the platform's own start page; ``state`` says
what it shows (design docs/design/2026-12-29-publishing-bot.md, "The window").

- **What runs.** ``driver/window.mjs`` on the pinned Node, started in a process group of its
  own that the browser stays in. One thread per open window starts it, turns its events into
  the state and ends what is left of the group, however the driver ended. Only then is the
  window closed: a new one never meets the old one's hold on the profile.
- **The note.** Files and texts come from the store by the note's id. Its state follows:
  ``uploading`` when the upload starts, ``published`` when the page was seen to be past its
  publish, else back to ``ready`` when the window ends. What the person said meanwhile wins.
- **Never.** It presses no publish, closes no window of the person's, and only creates or uses
  the profile's folder.
- **A read** passes the notes and comments in what the data page loaded to
  ``service.on_payloads`` and keeps them as ``last-read.json`` (addresses without their query, no
  header, no cookie), at most one in ``READ_EVERY_S``. Of any other answer, which may be about the
  account itself, only the address and the names of its fields are kept (``read.only_known``).
  An upload reads first when a published note is there to have numbers.

A failure is in ``state()["error"]``. ``open`` raises only ``Busy``, what the store raises for a
note that cannot be uploaded, and ``FileNotFoundError`` for one whose files are gone.

Public: ``Window``, ``Busy``, ``of``, ``find_chrome``.
"""
from __future__ import annotations

import asyncio
import copy
import functools
import json
import logging
import os
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any, Optional

from core import process_group
from core.executors import run_in
from bot_plugins.publishing import read

logger = logging.getLogger(__name__)

READ_EVERY_S = 600
DRIVER = Path(__file__).resolve().parent / "driver"

_STEPS = {"upload": ("sign_in", "choose", "upload", "fill", "publish"),
          "read": ("sign_in",), "home": ("sign_in",)}

# What the driver and the browser get of the environment: what a program needs to start and to
# open a window. A credential, SWARM_* or NODE_OPTIONS never reaches them.
_ENV = frozenset((
    "PATH", "HOME", "USER", "LOGNAME", "SHELL", "LANG", "LC_ALL", "LC_CTYPE", "TZ",
    "TMPDIR", "TEMP", "TMP", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "ALL_PROXY",
    "DISPLAY", "XAUTHORITY", "WAYLAND_DISPLAY", "XDG_RUNTIME_DIR", "XDG_SESSION_TYPE",
    "XDG_CURRENT_DESKTOP", "DBUS_SESSION_BUS_ADDRESS",
    "USERPROFILE", "USERNAME", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES",
    "PROGRAMFILES(X86)", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "PATHEXT"))


class Busy(Exception):
    """A step of the window runs, or a filled note waits for its publish."""

    code = "busy"


class _Failed(Exception):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(code)
        self.error = {"code": code, "params": {"detail": detail[:300]} if detail else {}}


def find_chrome() -> Optional[Path]:
    """The installed Google Chrome, or None. No other browser: the sign-in is kept in its form."""
    if sys.platform == "darwin":
        tries = [root / "Google Chrome.app/Contents/MacOS/Google Chrome"
                 for root in (Path("/Applications"), Path.home() / "Applications")]
    elif sys.platform == "win32":
        tries = [Path(os.environ[name]) / "Google/Chrome/Application/chrome.exe"
                 for name in ("PROGRAMFILES", "PROGRAMFILES(X86)", "LOCALAPPDATA")
                 if os.environ.get(name)]
    else:
        tries = [Path("/opt/google/chrome/chrome")] + [
            Path(hit) for name in ("google-chrome-stable", "google-chrome") if (hit := shutil.which(name))]
    return next((path for path in tries if path.is_file()), None)


def _launch() -> Optional[dict]:
    """How the browser starts, None without one. Tests put the headless browser here."""
    chrome = find_chrome()
    return {"executable": str(chrome), "headless": False, "args": [], "tempo": 1} if chrome else None


def _now() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _write(path: Path, value: Any) -> None:
    """Whole or not at all, for this account only."""
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fresh = path.with_name(f".{path.name}.new")
    fd = os.open(fresh, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        json.dump(value, out)
    os.replace(fresh, path)


class Window:
    def __init__(self, store: Any) -> None:
        from config import get_app_data_dir
        self._store = store
        self._platform = store.platform
        self._profile = Path(get_app_data_dir()) / self._platform.profile
        self._folder = Path(get_app_data_dir()) / "state" / "social" / self._platform.id
        self._lock = threading.RLock()      # every change; `state` needs none (it is replaced whole)
        self._thread: Optional[threading.Thread] = None
        self._proc: Optional[subprocess.Popen] = None
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._queue: list[dict] = []        # commands from before the driver ran
        self._job = 0                       # the last command's
        self._main = 0                      # the one the state shows: not a read beside a filled form
        self._closing = threading.Lock()    # who waits for the old window's end
        self._asked_read = 0                # the last read's that the person asked for
        self._busy = False
        self._closed = False                # the driver said the window is closed
        self._payloads: list[dict] = []
        try:
            self._reads = json.loads((self._folder / "window.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self._reads = {}
        self._state: dict = {"open": False, "for": None, "note_id": None, "steps": [], "filled": False,
                             "last_read_at": self._reads.get("last_read_at"), "error": None}

    # ── for the routes ────────────────────────────────────────────────────

    def state(self) -> dict:
        """``busy``: a step of it runs (the numbers are being read, a page opens, a form is filled)."""
        return {**copy.deepcopy(self._state), "busy": self._busy}

    async def open(self, for_: str, note_id: Optional[str] = None) -> dict:
        """Open the window for *for_* (``upload``, ``read``, ``home``), or use the open one."""
        self._loop = asyncio.get_running_loop()
        return await run_in("io", self._open, for_, note_id)

    async def front(self) -> None:
        await run_in("io", self._tell, {"do": "front"})

    async def leave(self, note_id: str) -> None:
        """The person decided about a note in ``uploading`` ("not now", "I published it"): what
        still runs for it stops, so that nothing is filled into a page they use for something
        else. The window stays, and is free. Called once the store has the new state: a note
        still ``uploading`` is one a newer upload took up, and goes on."""
        await run_in("io", self._leave, note_id)

    # ── commands ──────────────────────────────────────────────────────────

    def _open(self, for_: str, note_id: Optional[str]) -> dict:
        if for_ not in _STEPS:
            raise ValueError(f"unknown window use {for_!r}")
        thread = self._thread
        if thread is not None and self._closed:     # the browser lets go of the profile
            if not self._closing.acquire(blocking=False):
                raise Busy
            try:
                thread.join(30)
            finally:
                self._closing.release()
        with self._lock:
            held = self._holds_note()
            # an upload the person has decided about may be replaced; nothing else that runs may
            given_up = self._state["for"] == "upload" and not held and self._job == self._main
            if held and for_ == "upload" or self._busy and not given_up:
                raise Busy
            if for_ == "read" and self._read_lately():
                failed = self._reads.get("failed")
                self._set(error=_Failed(failed).error if failed else None)
                return self.state()
            command: dict = {"do": for_, "job": self._job + 1}
            if for_ == "upload":
                command["note"] = self._note(note_id)
                command["read"] = not self._read_lately() and any(
                    n.get("state") == "published" for n in self._store.notes())
                self._store.update_note(note_id, expect_state="ready", state="uploading")
            self._job += 1
            self._busy = True
            self._asked_read = self._job if for_ == "read" else self._asked_read
            self._payloads = []
            if held:                        # beside a filled form, which stays what is shown
                self._set(error=None)
            else:
                self._main = self._job
                film = for_ == "upload" and command["note"]["kind"] == "film"
                steps = [{"id": step, "state": "todo"} for step in _STEPS[for_]
                         if not (film and step == "choose")]
                self._set(open=True, note_id=note_id if for_ == "upload" else None, steps=steps,
                          filled=False, error=None, **{"for": for_})
            self._tell(command)
            if self._thread is None:
                self._closed = False
                self._thread = threading.Thread(target=self._run, daemon=True,
                                                name=f"social-window-{self._platform.id}")
                self._thread.start()
            return self.state()

    def _note(self, note_id: Optional[str]) -> dict:
        """What the driver fills in: the note's texts, and its files by their fixed names."""
        note = self._store.note(note_id)
        folder = Path(self._store.note_dir(note_id))
        film = note["kind"] == "film"
        files = [folder / "film.mp4"] if film else sorted((folder / "pages").glob("[0-9][0-9].png"))
        if not files or not all(path.is_file() for path in files):
            raise FileNotFoundError(f"note {note_id} has no files to upload")
        return {"kind": note["kind"], "files": [str(path) for path in files],
                "title": note["title"], "body": note["body"], "tags": note["tags"]}

    def _leave(self, note_id: str) -> None:
        with self._lock:
            if (self._state["open"] and self._state["for"] == "upload" and self._state["note_id"] == note_id
                    and not self._holds_note()):
                self._tell({"do": "stop", "job": self._main})
                if self._job == self._main:     # else a read runs beside the form, and goes on
                    self._job += 1              # what the stopped job still says is not heard
                    self._busy = False
                self._main = 0
                self._set(steps=[], filled=False, note_id=None, error=None, **{"for": "home"})

    def _tell(self, command: dict) -> None:
        with self._lock:
            if self._proc is None:
                if command["do"] != "front":
                    self._queue.append(command)
                return
            try:
                self._proc.stdin.write(json.dumps(command) + "\n")
                self._proc.stdin.flush()
            except (OSError, ValueError):
                pass                        # it is ending; its thread says how

    # ── the window's thread ───────────────────────────────────────────────

    def _run(self) -> None:
        failed: Optional[_Failed] = None
        proc = None
        try:
            proc = self._start()
            for line in proc.stdout:
                try:
                    said = json.loads(line)
                    if said["event"] == "failed":
                        failed = _Failed(said["code"], said["detail"] if said["code"] == "start_failed" else "")
                    else:
                        self._on(said)
                except Exception:           # noqa: BLE001 - one event must not end the person's window
                    logger.exception("social window: an event of the driver was not taken")
        except _Failed as exc:
            failed = exc
        except Exception as exc:            # noqa: BLE001 - said on the page
            logger.exception("social window: it did not start")
            failed = _Failed("start_failed", f"{type(exc).__name__}: {exc}")
        finally:
            try:
                if proc is not None:
                    self._end(proc)
            finally:
                with self._lock:
                    self._ended(failed)

    def _start(self) -> subprocess.Popen:
        from core.feature_map import runtime
        launch = _launch()
        if launch is None:
            raise _Failed("no_chrome")
        try:
            rt = runtime.ensure()           # minutes on a first install
        except runtime.RuntimeUnavailable as exc:
            raise _Failed("runtime_missing", exc.reason) from None
        self._profile.mkdir(mode=0o700, parents=True, exist_ok=True)
        self._folder.mkdir(mode=0o700, parents=True, exist_ok=True)
        p = self._platform
        ask = {**launch, "playwright": (rt.playwright_pkg / "index.mjs").resolve().as_uri(),
               "driver": f"./{Path(p.driver).stem}.mjs", "profile": str(self._profile),
               "hosts": list(p.hosts), "home_url": p.home_url, "publish_url": p.publish_url,
               "data_url": p.data_url}
        log_fd = os.open(self._folder / "driver.log", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(log_fd, "wb") as log:        # why it ended, when it cannot say so
            proc = process_group.spawn(
                [str(rt.node), str(DRIVER / "window.mjs"), json.dumps(ask)],
                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=log, cwd=str(self._folder),
                text=True, encoding="utf-8", errors="replace",
                env={k: v for k, v in os.environ.items() if k.upper() in _ENV})
        with self._lock:
            self._proc = proc
            queue, self._queue = self._queue, []
            for command in queue:
                self._tell(command)
        return proc

    def _end(self, proc: subprocess.Popen) -> None:
        """The driver is gone or going: so is every process of its group after this."""
        with self._lock:
            self._proc = None
            try:
                proc.stdin.close()
            except OSError:
                pass
        try:
            process_group.wait(proc, 10)
            process_group.release(proc)
        except subprocess.TimeoutExpired:
            process_group.kill_group(proc)
        proc.stdout.close()

    def _ended(self, failed: Optional[_Failed]) -> None:
        error = self._state["error"]
        unfinished = self._busy and self._state["for"] != "home"
        if self._note_to("ready"):
            unfinished = True
        if failed is None and not self._closed:
            failed = _Failed("crashed")
        elif failed is None and unfinished:
            failed = _Failed("closed_early")
        # with the lock, not when the thread is gone: what is asked from now on needs a new one
        self._thread, self._queue, self._busy = None, [], False
        self._set(open=False, steps=[], filled=False, error=failed.error if failed else error)

    # ── events ────────────────────────────────────────────────────────────

    def _on(self, said: dict) -> None:
        kind, job = said["event"], said.get("job")
        with self._lock:
            if kind == "closed":
                self._closed = True
            elif kind == "done" and job == self._job:
                self._busy = False
                if job != self._main and self._main:    # a tab beside the form, closed at its sign-in or done
                    self._step("sign_in", "done")
            elif kind == "payload" and job == self._job:
                # half of a character, cut by the platform, could be stored nowhere
                body = json.dumps(said["body"], ensure_ascii=False).encode("utf-8", "replace")
                self._payloads.append(read.only_known(self._platform, {"url": said["url"], "body": json.loads(body)}))
            elif kind == "read" and job == self._job:
                self._hand_over()
            elif kind == "error" and job == self._main:
                self._note_to("ready")
                self._set(steps=[], filled=False, error=_Failed(said["code"], said["detail"]).error)
            elif kind == "error" and job == self._job and said["code"] != "closed_early":
                self._set(error=_Failed(said["code"], said["detail"]).error)
            elif kind == "step" and (job == self._main or job == self._job and said["id"] == "sign_in"):
                self._step(said["id"], said["state"], said.get("what"))
            elif kind == "filled" and job == self._main:
                self._step("publish", "now")
                self._set(filled=True)
            elif kind == "published" and job == self._main:
                self._note_to("published", published_at=_now(), published_by="seen")
                self._step("publish", "done")

    def _step(self, id_: str, state: str, what: Optional[str] = None) -> None:
        self._set(steps=[{"id": id_, "state": state, **({"what": what} if what else {})}
                         if step["id"] == id_ else step for step in self._state["steps"]])

    def _set(self, **changes: Any) -> None:
        self._state = {**self._state, **changes}

    # ── the note ──────────────────────────────────────────────────────────

    def _holds_note(self) -> bool:
        """Whether the open window still has a note the person has not decided about."""
        s = self._state
        return bool(s["open"] and s["for"] == "upload"
                    and self._store.note(s["note_id"])["state"] == "uploading")

    def _note_to(self, state: str, **more: Any) -> bool:
        """The note of this window from ``uploading`` to *state*; False when it is elsewhere."""
        try:
            if not self._holds_note():
                return False
            self._store.update_note(self._state["note_id"], expect_state="uploading", state=state, **more)
            return True
        except Exception:                   # noqa: BLE001 - the window goes on; the start tidies
            logger.exception("social window: the note's state was not written")
            return False

    # ── numbers ───────────────────────────────────────────────────────────

    def _read_lately(self) -> bool:
        try:
            tried = datetime.fromisoformat(self._reads["tried_at"])
        except (KeyError, TypeError, ValueError):
            return False
        return timedelta(0) <= datetime.now().astimezone() - tried < timedelta(seconds=READ_EVERY_S)

    def _hand_over(self) -> None:
        payloads, self._payloads = self._payloads, []
        at, job = _now(), self._job
        self._keep_reads(tried_at=at, failed=None)
        known = [one for one in payloads if "body" in one]
        if known:
            asyncio.run_coroutine_threadsafe(self._deliver(known, at, job), self._loop)
        else:
            self._delivered(at, job, "page_changed")
        try:
            _write(self._folder / "last-read.json", {"at": at, "payloads": payloads})
        except OSError:                     # it only serves to find out why a read found nothing
            logger.exception("social window: the last read was not kept")

    async def _deliver(self, payloads: list[dict], at: str, job: int) -> None:
        try:
            # a store of the Social Bot takes them itself; the publishing Bot's go to its service
            if (take := getattr(self._store, "on_payloads", None)) is None:
                from bot_plugins.publishing import service
                take = functools.partial(service.on_payloads, self._store)
            error = (await take(payloads)).get("error")
        except Exception:                   # noqa: BLE001 - the person is sent to the other way in
            logger.exception("social window: the numbers were not taken")
            error = "page_changed"
        await run_in("io", self._delivered, at, job, error)

    def _delivered(self, at: str, job: int, error: Optional[str]) -> None:
        """What became of a read. It may come long after, when the window does something else:
        then its error is only kept for the next ask."""
        with self._lock:
            if error is None:
                self._keep_reads(last_read_at=at)
                self._set(last_read_at=at)
                return
            if self._reads.get("tried_at") == at:
                self._keep_reads(failed=error)
            if job == self._asked_read == self._job:
                self._set(error=_Failed(error).error)

    def _keep_reads(self, **changes: Optional[str]) -> None:
        self._reads = {**self._reads, **changes}
        try:
            _write(self._folder / "window.json", self._reads)
        except OSError:                     # known until the next start; the numbers go on
            logger.exception("social window: the time of the read was not kept")


_windows: dict[str, Window] = {}
_windows_lock = threading.Lock()


def of(store: Any) -> Window:
    """The one window of the store's platform."""
    with _windows_lock:
        if store.platform.id not in _windows:
            _windows[store.platform.id] = Window(store)
        return _windows[store.platform.id]
