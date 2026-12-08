"""mutation_check — does each fix's test go red when the fix is taken out?

A fix's test counts only when reverting the fix turns it red (AGENT R28). This runs
that check for any language and any test runner: it only edits text and runs a
command.

    "$SWARM_BACKEND_BIN" py -m scripts.mutation_check <spec.json> [--timeout S] [--cwd DIR] -- <test command ...>
    "$SWARM_BACKEND_BIN" py -m scripts.mutation_check --restore <file ...>

``spec.json`` is a list of mutations, each ``{"file": path, "name": label, "old": text,
"new": text}``: ``old`` must occur exactly once in ``file`` (the fix, or the line that
carries it), ``new`` is what it becomes without the fix. Paths are relative to ``--cwd``
(default: the current directory), which is also where the command runs.

For each mutation, in order:
  1. ``old`` is looked up (as UTF-8 bytes, so the file may be in any encoding); a count
     other than 1 is reported (``anchor``), nothing changes.
  2. the file's bytes are copied to ``<file>.mutation-backup``, created exclusively: if
     another run already holds that backup, or the file changed while it was taken, the
     mutation is reported (``anchor`` with an ``error``) and the file left alone. Then
     the mutation is written.
  3. the command runs (its own process group, wall-clock cap ``--timeout``, default 300s).
     Its status: exit code 0 = ``missed`` (the tests stay green without the fix); any
     other exit = ``caught``; killed at the cap = ``timeout`` (with ``timeout: true``):
     a hang says nothing about whether the test sees the mutation, so it is not counted
     as caught (fix the hang or raise ``--timeout``, then run again).
  Each write moves the file's mtime strictly forward, so a cache keyed on mtime + size
  (``.pyc``, build tools) never runs the previous version of the file.
  4. the original bytes are written back and the backup removed — also on an exception,
     SIGINT (Ctrl-C), SIGTERM, SIGALRM (a wall-clock cap such as ``perl -e 'alarm N;
     exec …'``), SIGHUP or SIGBREAK. A stop signal only interrupts the wait on the
     command: it kills the command's process group (on Windows its process tree);
     arriving during any other step, it is acted on once that step is done, so a file
     is never left half put back, and a second signal changes nothing. The run then
     prints ``{"ok": false, "error": …, "files": [files whose backup is still on
     disk]}`` and exits 1. Only SIGKILL can leave a mutated file; its backup stays on
     disk, and a later run whose spec names that file refuses to start until
     ``--restore`` puts the original back. ``--restore`` keeps the bytes it replaces,
     when they differ from the backup, as ``<file>.mutation-replaced`` (delete it once
     you have checked it holds nothing of yours); so does a run's own restore when the
     file holds an edit saved while the command ran (``replaced_kept`` in its entry).
     On Windows a SIGTERM from another process ends this one at once (it cannot be
     handled there): like SIGKILL, it leaves the backup for ``--restore``.

Before any mutation the command runs once unchanged; if that run is not green, nothing is
mutated (every "caught" would be meaningless). ``--no-baseline`` skips it.

Each run's output goes to its own log in a fresh temp directory (``log_dir`` in the
result), never a shared path. Each mutation's entry names its ``file`` as given and its
``path``, the absolute file written (a pipeline proof checks it is a file the run
changed, in the run's worktree). Output is one JSON object on stdout, with the counts
``caught``, ``missed``, ``anchor`` and ``timeout``; ``ok`` is true and the exit code 0
only when every mutation is caught; exit 1 when one is missed, timed out or has a bad
anchor, the baseline is red, a backup is left over or the run was stopped; 2 on bad use.
"""
from __future__ import annotations

import argparse
import json
import os
import signal
import subprocess
import sys
import tempfile
import time
from pathlib import Path

BACKUP_SUFFIX = ".mutation-backup"


class _Terminated(Exception):
    """A stop signal arrived: unwind so every ``finally`` restores its file."""


# A stop signal never cuts one of this script's own steps short. The handler records
# the stop and raises only while the test command is being waited on (``_run`` sets
# ``interruptible`` inside the try that kills the command on any exception). Every
# other step -- taking a backup, writing a mutation, putting a file back, printing the
# result -- runs to its end, and the stop is acted on at the next ``_stop_point``. The
# handler clears ``interruptible`` before it raises, so a second signal while the run
# unwinds is only recorded: at most one raise per run.
_STOP: dict = {"signal": None, "interruptible": False}


def _on_term(signum, _frame):  # pragma: no cover - exercised through a subprocess test
    if _STOP["signal"] is None:
        _STOP["signal"] = signum
    if _STOP["interruptible"]:
        _STOP["interruptible"] = False
        raise _Terminated()


def _stop_point() -> None:
    """Act on a stop that arrived while a step could not be interrupted."""
    if _STOP["signal"] is not None:
        raise _Terminated()


def _stop_signals() -> list[int]:
    """The signals that stop a run. SIGALRM: the documented test cap (``perl -e 'alarm
    N; exec …'``) delivers it to this process, and its default action ends it before
    any ``finally`` runs. SIGBREAK: Ctrl-Break or a closing console on Windows. SIGINT
    only while Python's own Ctrl-C handler (or ours) holds it: a caller that started
    this process with SIGINT ignored (``nohup``, a background job of a script) keeps
    it ignored."""
    sigs = [getattr(signal, n) for n in ("SIGTERM", "SIGALRM", "SIGHUP", "SIGBREAK")
            if hasattr(signal, n)]
    if signal.getsignal(signal.SIGINT) in (signal.default_int_handler, _on_term):
        sigs.append(signal.SIGINT)
    return sigs


def _install_stop_handlers() -> dict:
    """Install the stop handlers; returns the ones they replace (``_restore_handlers``)."""
    _STOP.update(signal=None, interruptible=False)
    return {signum: signal.signal(signum, _on_term) for signum in _stop_signals()}


def _restore_handlers(old: dict) -> None:
    for signum, handler in old.items():
        signal.signal(signum, handler)
    _STOP.update(signal=None, interruptible=False)


def _write_newer(path: Path, data: bytes) -> None:
    """Write ``data`` and move the mtime strictly forward (at least 2s past the
    file's previous mtime). Caches keyed on mtime + size -- Python's ``.pyc``, many
    build tools -- otherwise keep the old compiled code when a mutation keeps the
    size (``a + b`` -> ``a - b``) and lands within the same second, and the run
    tests the unmutated code: a false "missed"."""
    before = path.stat().st_mtime
    path.write_bytes(data)
    stamp = max(time.time(), before + 2)
    os.utime(path, (stamp, stamp))


def _backup_of(path: Path) -> Path:
    return path.with_name(path.name + BACKUP_SUFFIX)


# the command and everything it starts share one group, so a kill reaches them all
_NEW_GROUP: dict = ({"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
                    if os.name == "nt" else {"start_new_session": True})


def _run(cmd: list[str], cwd: Path, timeout: float, log: Path) -> tuple[int, bool, float]:
    """Run ``cmd`` in its own process group; returns (exit code, timed out, seconds).
    The one step a stop signal interrupts: the command is then killed."""
    _stop_point()
    start = time.monotonic()
    with log.open("wb") as out:
        proc = subprocess.Popen(cmd, cwd=cwd, stdout=out, stderr=subprocess.STDOUT,
                                **_NEW_GROUP)
        try:
            try:
                _STOP["interruptible"] = True
                _stop_point()  # a stop that arrived while the command was starting
                rc, timed_out = _wait(proc, timeout), False
            except subprocess.TimeoutExpired:
                rc, timed_out = -9, True
            finally:
                _STOP["interruptible"] = False
            if timed_out:
                _kill_group(proc)
            return rc, timed_out, time.monotonic() - start
        except BaseException:
            _kill_group(proc)
            raise


def _wait(proc: subprocess.Popen, timeout: float) -> int:
    """``proc.wait(timeout)``; on Windows in short slices, where one long wait runs no
    Python signal handler (Ctrl-C / Ctrl-Break) until it returns."""
    if os.name != "nt":
        return proc.wait(timeout=timeout)
    deadline = time.monotonic() + timeout
    while True:
        try:
            return proc.wait(timeout=max(0.0, min(0.5, deadline - time.monotonic())))
        except subprocess.TimeoutExpired:
            if time.monotonic() >= deadline:
                raise


def _kill_group(proc: subprocess.Popen) -> None:
    """Kill the command and every process it started: its process group, or on
    Windows its process tree (the open handle keeps the pid from being reused)."""
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)], check=False,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10)
            proc.kill()
        else:
            os.killpg(proc.pid, signal.SIGKILL)
    except (OSError, subprocess.SubprocessError):  # already gone
        pass
    try:
        proc.wait(timeout=10)
    except subprocess.TimeoutExpired:
        pass


def _take_backup(path: Path, original: bytes) -> "str | None":
    """Create ``<file>.mutation-backup`` holding ``original``, exclusively, so a second
    run on the same file never takes a mutated file for its original. None once the
    backup is held; otherwise why not (no backup of this run is left on disk)."""
    backup = _backup_of(path)
    try:
        fh = backup.open("xb")
    except FileExistsError:
        return "another run holds this file: its .mutation-backup appeared after this run started"
    except OSError as exc:
        return f"cannot create the backup: {exc.__class__.__name__}"
    try:
        with fh:
            fh.write(original)
        if path.read_bytes() != original:
            # another run's mutation was on disk when this run read the file
            backup.unlink()
            return "the file changed while this run took its backup (another run on it?)"
    except OSError as exc:
        backup.unlink(missing_ok=True)
        return f"cannot write the backup: {exc.__class__.__name__}"
    return None


def _keep_replaced(path: Path, current: bytes) -> str:
    """Keep bytes about to be overwritten as ``<file>.mutation-replaced`` (or ``.N``)."""
    keep = _free_name(path.with_name(path.name + ".mutation-replaced"))
    keep.write_bytes(current)
    return str(keep)


def _put_back(path: Path, original: bytes, backup: Path, mutated: bytes) -> "str | None":
    """Write the original bytes back, then remove the backup: only once the file is
    whole again, so a write that fails leaves the backup for ``--restore``. Bytes that
    are neither the mutation nor the original (an edit saved while the command ran)
    are kept first; returns where, or None."""
    kept = None
    try:
        current = path.read_bytes()
    except OSError:
        current = None
    if current is not None and current not in (mutated, original):
        kept = _keep_replaced(path, current)
    _write_newer(path, original)
    backup.unlink(missing_ok=True)
    return kept


def _spec_files(spec: list[dict], cwd: Path) -> list[Path]:
    return sorted({(cwd / m["file"]).resolve() for m in spec})


def _leftover(files: list[Path]) -> list[str]:
    """The files whose ``.mutation-backup`` is on disk: a mutation that was never put back."""
    return [str(f) for f in files if _backup_of(f).exists()]


def _free_name(path: Path) -> Path:
    n, candidate = 0, path
    while candidate.exists():
        n += 1
        candidate = path.with_name(f"{path.name}.{n}")
    return candidate


def restore(files: list[Path]) -> dict:
    """Put each file's backup back. Bytes it replaces that differ from the backup (the
    mutation a killed run left, or edits made since) are kept beside the file as
    ``<file>.mutation-replaced``, never destroyed."""
    restored, absent, kept = [], [], []
    for f in files:
        b = _backup_of(f)
        if not b.exists():
            absent.append(str(f))
            continue
        saved = b.read_bytes()
        try:
            current = f.read_bytes()
        except FileNotFoundError:
            current = None
        if current is None:
            f.write_bytes(saved)
        else:
            if current != saved:
                kept.append(_keep_replaced(f, current))
            _write_newer(f, saved)
        b.unlink()
        restored.append(str(f))
    return {"ok": True, "restored": restored, "no_backup": absent, "replaced_kept": kept}


def _load_spec(path: Path) -> list[dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, list) or not data:
        raise ValueError("spec must be a non-empty JSON list")
    for i, m in enumerate(data):
        if not isinstance(m, dict) or not all(isinstance(m.get(k), str) for k in ("file", "old", "new")):
            raise ValueError(f"mutation {i}: needs string fields file, old, new")
        if m["old"] == m["new"]:
            raise ValueError(f"mutation {i}: old and new are the same")
    return data


def check(spec: list[dict], cmd: list[str], cwd: Path, timeout: float, baseline: bool) -> dict:
    log_dir = Path(tempfile.mkdtemp(prefix="mutation-check-"))
    leftover = _leftover(_spec_files(spec, cwd))
    if leftover:
        return {"ok": False, "error": "backup left by an earlier run: restore first (--restore)",
                "files": leftover, "log_dir": str(log_dir)}
    result: dict = {"ok": True, "log_dir": str(log_dir), "mutations": []}
    if baseline:
        rc, timed_out, secs = _run(cmd, cwd, timeout, log_dir / "baseline.log")
        result["baseline"] = {"rc": rc, "timeout": timed_out, "seconds": round(secs, 1)}
        if rc != 0:
            result["ok"] = False
            result["error"] = "baseline is not green: nothing was mutated"
            return result
    for i, m in enumerate(spec):
        name = m.get("name") or f"mutation {i}"
        path = (cwd / m["file"]).resolve()
        # path: the file as written (absolute), so a reader can tell which file of
        # which checkout was mutated, whatever --cwd was
        entry: dict = {"name": name, "file": m["file"], "path": str(path)}
        try:
            original = path.read_bytes()
        except OSError as exc:
            entry.update(status="anchor", error=f"cannot read: {exc.__class__.__name__}")
            result["mutations"].append(entry)
            continue
        # matched as bytes: a file in any encoding works when its anchor is UTF-8 text
        old, new = m["old"].encode("utf-8"), m["new"].encode("utf-8")
        count = original.count(old)
        if count != 1:
            entry.update(status="anchor", anchor_count=count)
            result["mutations"].append(entry)
            continue
        _stop_point()  # a stop recorded during the last mutation: take no new backup
        problem = _take_backup(path, original)
        if problem:
            entry.update(status="anchor", error=problem)
            result["mutations"].append(entry)
            continue
        mutated = original.replace(old, new, 1)
        try:
            _write_newer(path, mutated)
            rc, timed_out, secs = _run(cmd, cwd, timeout, log_dir / f"{i:02d}.log")
        finally:
            kept = _put_back(path, original, _backup_of(path), mutated)
        # a run killed at the cap proves nothing either way: neither caught nor missed
        status = "timeout" if timed_out else ("caught" if rc != 0 else "missed")
        entry.update(status=status, rc=rc, timeout=timed_out,
                     seconds=round(secs, 1), log=str(log_dir / f"{i:02d}.log"))
        if kept:
            entry["replaced_kept"] = kept
        result["mutations"].append(entry)
    _stop_point()  # a stop recorded during the last restore
    statuses = [e["status"] for e in result["mutations"]]
    for status in ("caught", "missed", "anchor", "timeout"):
        result[status] = statuses.count(status)
    result["ok"] = result["caught"] == len(statuses)
    return result


def main(argv: list[str] | None = None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd: list[str] = []
    if "--" in argv:
        at = argv.index("--")
        argv, cmd = argv[:at], argv[at + 1:]
    p = argparse.ArgumentParser(
        prog="mutation_check", description=__doc__.splitlines()[0],
        epilog="Each mutation's status: caught (the command failed), missed (it stayed "
               "green), timeout (killed at --timeout: proves nothing), anchor (old not "
               "found exactly once, or the file could not be read or held). ok only "
               "when every mutation is caught.")
    p.add_argument("spec", nargs="?")
    p.add_argument("--restore", nargs="+", metavar="FILE")
    p.add_argument("--timeout", type=float, default=300.0,
                   help="wall-clock cap per run, in seconds (default 300); a mutation "
                        "whose run is killed at the cap has status timeout, not caught")
    p.add_argument("--cwd", default=".")
    p.add_argument("--no-baseline", action="store_true")
    a = p.parse_args(argv)
    cwd = Path(a.cwd).resolve()
    if a.restore:
        print(json.dumps(restore([(cwd / f).resolve() for f in a.restore])))
        return 0
    if not a.spec or not cmd:
        print(json.dumps({"ok": False, "error": "usage: mutation_check <spec.json> -- <test command>"}))
        return 2
    try:
        spec = _load_spec(Path(a.spec))
    except (OSError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": f"bad spec: {exc}"}))
        return 2
    old_handlers = _install_stop_handlers()
    try:
        try:
            out = check(spec, cmd, cwd, a.timeout, baseline=not a.no_baseline)
        except Exception as exc:  # _Terminated included
            # every ``finally`` has run by now; report what is still not back, if anything
            why = ("terminated" if isinstance(exc, _Terminated)
                   else f"stopped by {exc.__class__.__name__}: {exc}")
            left = _leftover(_spec_files(spec, cwd))
            print(json.dumps({"ok": False, "files": left, "error": why + (
                "; a backup is still on disk: run --restore on files" if left
                else "; every file was restored")}))
            return 1
        print(json.dumps(out))
        # a stop recorded after the last checkpoint: the work is done, but never exit 0
        return 0 if out["ok"] and _STOP["signal"] is None else 1
    finally:
        _restore_handlers(old_handlers)


if __name__ == "__main__":
    sys.exit(main())
