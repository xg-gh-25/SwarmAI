"""Daemon lifecycle guard — C034 defense-in-depth.

This module holds the *testable core* of the daemon-lifecycle robustness
system. Shell scripts (``scripts/daemon-lib.sh``) and the guardian launchd
agent (``swarmai_guardian.sh``) orchestrate launchctl; the judgment logic
that decides *whether* an action is safe lives here so it can be unit-tested.

Two responsibilities:

1. **Prevention** — ``is_daemon_descendant()`` detects when a lifecycle
   operation is being invoked from inside a process tree rooted at the
   daemon (the C034 root cause: sending ``launchctl kill SIGTERM`` from a
   child session leaves the daemon in HTTP-dead-but-not-exited limbo).
   ``reexec_detached()`` relaunches the operation in a new session group
   (``start_new_session=True``) so it survives the daemon's death. It is
   fire-and-forget: a daemon-killing op reaps its own caller, so no result can
   be relayed back — the outcome is observed out-of-band (health check,
   guardian).

2. **Recovery** — ``guardian_decision()`` is the pure function the guardian
   agent calls every poll. It re-bootstraps the daemon ONLY when it is
   deregistered AND no intent-sentinel is present AND the port has been dead
   for N consecutive probes. The sentinel (written by ``stop`` and by a plist
   reload before bootout) is what prevents the guardian from
   racing an intentional shutdown or corrupting an in-flight rsync
   (COE 2026-05-01 PYZ/zlib corruption).

Public CLI (``python -m core.daemon_guard <cmd>``) lets the shell layer reuse
this logic without reimplementing it in bash:

    write-sentinel        write the intent sentinel before a bootout
    clear-sentinel        remove the intent sentinel after a healthy start
    guardian-decision     print SHOULD_BOOTSTRAP / SKIP for the guardian loop

Mechanism declarations (Step 1.7):
- ppid ancestry: ``os.getppid`` chain reaches the daemon pid even though SDK
  subprocesses use ``start_new_session=True`` (new pgid, preserved ppid).
  Verified live: chain 54489→54487→50035→49520(daemon)→1.
- detached re-exec: ``Popen(start_new_session=True)`` survives daemon death;
  verified live.
- sentinel staleness: JSON ``written_at`` vs ``time.time()`` — plain stdlib.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

# ── Constants ──────────────────────────────────────────────────────────────

DAEMON_LABEL = "com.swarmai.backend"
DAEMON_PORT = 18321

#: Intent sentinel — its presence tells the guardian "this down-state is
#: intentional (stop / plist reload), do not resurrect the daemon".
SENTINEL_PATH = Path.home() / ".swarm-ai" / ".daemon-intentional-down"

#: backend.json records the running daemon's pid (written by the daemon itself).
BACKEND_JSON_PATH = Path.home() / ".swarm-ai" / "backend.json"

#: Sentinel older than this (and port still dead) is treated as stale — a
#: crash *during* a plist reload must not suppress recovery forever. Bounds the
#: worst-case outage when the reloading script dies mid-flight. A legitimate
#: reload completes in well under a minute, so 5 minutes is a generous
#: ceiling — far better than a longer window that would let a crashed-reload
#: sentinel suppress recovery and regress past the C034 7-minute outage.
#: Note: ``permanent`` sentinels (from ``stop``) are never stale (see below).
SENTINEL_STALE_SECONDS = 5 * 60  # 5 minutes

#: Cap the ppid walk so a (pathological) pid cycle can't loop forever.
MAX_ANCESTRY_HOPS = 12

# ── Daemon pid discovery ─────────────────────────────────────────────────────


def _read_backend_json_pid(backend_json: Path = BACKEND_JSON_PATH) -> Optional[int]:
    """Return the daemon pid recorded in backend.json, or None, also when the record's owner
    (a core/owner_id token: pid and start time) is gone: its pid may belong to another
    process by now."""
    try:
        data = json.loads(backend_json.read_text())
        pid = data.get("pid")
        if pid is None:
            return None
        if _owner_gone(data.get("owner")):
            return None
        return int(pid)
    except (OSError, ValueError, TypeError, AttributeError, json.JSONDecodeError):
        return None


def _launchctl_pid(label: str = DAEMON_LABEL) -> Optional[int]:
    """Return the pid launchd reports for the daemon service, or None.

    Parses ``launchctl print gui/<uid>/<label>`` for the ``pid = N`` line.
    This is the authoritative source — if backend.json disagrees (stale after
    a recycle), trust launchd.
    """
    try:
        uid = os.getuid()
        out = subprocess.run(  # lifetime: a short system query; starts no children
            ["launchctl", "print", f"gui/{uid}/{label}"],
            capture_output=True, text=True, timeout=5,
        )
        if out.returncode != 0:
            return None
        for line in out.stdout.splitlines():
            stripped = line.strip()
            if stripped.startswith("pid ="):
                return int(stripped.split("=", 1)[1].strip())
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return None


def read_daemon_pid() -> Optional[int]:
    """Resolve the daemon pid, trusting launchd over backend.json on mismatch.

    backend.json can go stale (pid recycled to an unrelated process after a
    crash). launchctl is the source of truth for "what pid is the service
    actually running as". We prefer launchctl; fall back to backend.json only
    when launchd has no answer (e.g. service deregistered but we still want a
    best-effort pid for ancestry).
    """
    lc = _launchctl_pid()
    if lc is not None:
        return lc
    return _read_backend_json_pid()


# ── Prevention: ancestry walk ────────────────────────────────────────────────


def _parent_pid(pid: int) -> Optional[int]:
    """Return the parent pid of ``pid`` via ``ps -o ppid=``, or None."""
    try:
        out = subprocess.run(  # lifetime: a short system query; starts no children
            ["ps", "-o", "ppid=", "-p", str(pid)],
            capture_output=True, text=True, timeout=5,
        )
        text = out.stdout.strip()
        if not text:
            return None
        return int(text)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def build_ancestry(start_pid: Optional[int] = None,
                   max_hops: int = MAX_ANCESTRY_HOPS) -> list[int]:
    """Return the ppid chain from ``start_pid`` up toward init (pid 1).

    Includes ``start_pid`` itself as the first element. Stops at pid <= 1, at
    ``max_hops``, or when the parent can't be resolved.
    """
    if start_pid is None:
        start_pid = os.getpid()
    chain: list[int] = []
    pid = start_pid
    for _ in range(max_hops):
        chain.append(pid)
        if pid <= 1:
            break
        parent = _parent_pid(pid)
        if parent is None or parent in chain:  # unresolved or cycle
            break
        pid = parent
    return chain


def is_daemon_descendant(daemon_pid: Optional[int] = None,
                         start_pid: Optional[int] = None) -> bool:
    """True if the current (or ``start_pid``) process should be treated as a
    daemon descendant for the C034 prevention guard.

    FAIL-CLOSED: when the daemon pid cannot be resolved we return ``True`` —
    i.e. "treat as descendant, re-exec detached". Rationale: the pid is
    unresolvable exactly when launchctl is flaky / backend.json is missing —
    the messy partial-failure states where C034 is MOST likely (an agent
    subprocess running ``daemon stop`` while launchctl momentarily errors,
    then bootout reaps its own host). Fail-open would silently disable the
    guard in the highest-risk moment. The detached re-exec is harmless even
    on a false positive (the op just runs in a clean session), so there is no
    downside to defaulting to the safe path.

    The daemon pid is resolved via :func:`read_daemon_pid` unless explicitly
    supplied (tests inject it).
    """
    if daemon_pid is None:
        daemon_pid = read_daemon_pid()
    if daemon_pid is None:
        return True  # fail-closed: re-exec detached when we can't prove safety
    return daemon_pid in build_ancestry(start_pid=start_pid)


# ── Prevention: detached re-exec (fire-and-forget) ───────────────────────────


def reexec_detached(argv: list[str], op: str) -> None:
    """Re-launch ``argv`` in a NEW session group, fire-and-forget.

    This is the C034 prevention primitive. The whole reason we detach is that
    the operation (``stop``/``restart``) is about to KILL the daemon — and the
    original caller is a child of that daemon, so it will be reaped before the
    operation completes. ``start_new_session=True`` puts the re-execed command
    in its own session group so it survives the daemon's death.

    **No result relay.** A relay back to the original session is physically
    impossible for daemon-killing ops: the caller is dead before the op
    finishes — there is nobody left to read a /tmp file. The outcome of these
    ops is observed out-of-band instead:
      - ``stop``    → next health check / guardian sees the daemon down
      - ``restart`` → the next request lands on the fresh daemon (new version)

    The detached child gets ``_SWARM_LIFECYCLE_DETACHED=1`` so its own guard
    short-circuits (no recursion).
    """
    env = {
        **os.environ,
        "PATH": "/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:/opt/homebrew/bin",
        # Mark the detached child so its own guard short-circuits (no recursion).
        "_SWARM_LIFECYCLE_DETACHED": "1",
    }
    subprocess.Popen(  # lifetime: outlives the daemon on purpose: the detached re-exec that replaces it
        argv,
        start_new_session=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        env=env,
    )


# ── Owner liveness, pure stdlib (core/owner_id's token: "<pid>:<start time>[@<boot>]") ──
# The same reading as core/owner_id, which this standalone script cannot import: on Linux the
# start in seconds since boot plus the boot id, elsewhere the epoch start time.

_LINUX = sys.platform.startswith("linux")


def _boot() -> str:
    """This boot's id as core/owner_id names it (Linux; "" elsewhere)."""
    if not _LINUX:
        return ""
    try:
        with open("/proc/sys/kernel/random/boot_id", encoding="ascii") as f:
            return f.read().strip().replace("-", "")[:8]
    except OSError:
        return ""


def _parse_etime(text: str) -> Optional[float]:
    """Seconds of a ``ps -o etime=`` value (``[[dd-]hh:]mm:ss``), or None."""
    days, _, clock = text.strip().rpartition("-")
    try:
        parts = [int(x) for x in clock.split(":")]
        secs = 0
        for x in parts:
            secs = secs * 60 + x
        return float(secs + (int(days) * 86400 if days else 0))
    except ValueError:
        return None


def _proc_start(pid: int) -> Optional[float]:
    """Start time of *pid*, or None when it is gone or cannot be read: on Linux seconds since
    boot (``/proc/<pid>/stat``), elsewhere epoch seconds (psutil when the backend's Python runs
    this, else now minus ``ps -o etime=``: the kernel's own elapsed time, no local-time parse)."""
    if _LINUX:
        try:
            with open(f"/proc/{int(pid)}/stat", "rb") as f:
                raw = f.read()
            fields = raw[raw.rindex(b")") + 2:].split()
            return round(int(fields[19]) / os.sysconf("SC_CLK_TCK"), 2)
        except (OSError, ValueError, IndexError):
            return None
    try:
        import psutil
    except ImportError:
        psutil = None
    if psutil is not None:
        try:
            return psutil.Process(pid).create_time()
        except (psutil.Error, OSError):     # gone or unreadable
            return None
    try:
        out = subprocess.run(  # lifetime: a short system query; starts no children
            ["ps", "-o", "etime=", "-p", str(int(pid))], capture_output=True, text=True,
            timeout=5, env={**os.environ, "LC_ALL": "C"})
        elapsed = _parse_etime(out.stdout) if out.returncode == 0 else None
        return None if elapsed is None else time.time() - elapsed
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _pid_exists(pid: int) -> Optional[bool]:
    """Whether *pid* exists: True, False, or None when it cannot be told (Windows without
    psutil: ``os.kill`` there would end the process)."""
    if os.name == "nt":
        try:
            import psutil
            return psutil.pid_exists(pid)
        except ImportError:
            return None
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True                     # exists, another user's
    return True


def _owner_gone(token: object) -> bool:
    """True only when *token* names a process that is gone: of an earlier boot, no such pid,
    or the pid belongs to a process started at another time (``ps`` gives whole seconds, so
    2 s apart is the same one). Not a token, or a start that cannot be read: False (never
    taken as gone)."""
    if not isinstance(token, str) or ":" not in token:
        return False
    pid_s, _, rest = token.partition(":")
    start_s, _, boot = rest.partition("@")
    try:
        pid = int(pid_s)
        start = float(start_s) if start_s else None
    except ValueError:
        return False
    if pid <= 0:
        return False
    if boot and _LINUX and _boot() and boot != _boot():
        return True                     # an owner of an earlier boot
    exists = _pid_exists(pid)
    if exists is not True:
        return exists is False
    if start is None:
        return False
    now = _proc_start(pid)
    return now is not None and abs(now - start) > 2.0


# ── Sentinel: intent signal for the guardian ─────────────────────────────────

#: ``sentinel-held``'s exit code for "not held" (0 is "held"; anything else is no answer)
NOT_HELD = 3


def write_sentinel(reason: str, written_by: str,
                   sentinel_path: Path = SENTINEL_PATH,
                   permanent: bool = False, owner_pid: Optional[int] = None) -> None:
    """Write the intent sentinel BEFORE a bootout (stop / plist reload).

    Its presence suppresses the guardian.

    ``permanent=True`` (used by ``stop``): the daemon should stay down until an
    explicit ``start`` — the stale-guard must NOT resurrect it. Without this, a
    user who runs ``stop`` would see the daemon mysteriously restart 5 minutes
    later (the guardian treating the stop-sentinel as stale).

    ``permanent=False`` (used by the plist reload in ``scripts/daemon-lib.sh``):
    carries a timestamp so the guardian's stale-guard can recover if the reload
    crashed mid-flight and left the sentinel behind (bounded outage).

    ``owner_pid``: the process doing the operation (the reload's shell). The sentinel
    records it with its start time (``owner``), so a reload that died leaves a
    sentinel that is stale at once (``sentinel_is_stale``); the timestamp then only
    guards an operation alive but stuck.
    """
    sentinel_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "reason": reason,
        "written_by": written_by,
        "written_at": time.time(),
        "written_at_iso": time.strftime("%Y-%m-%d %H:%M:%S"),
        "permanent": permanent,
    }
    if owner_pid is not None:
        start = _proc_start(owner_pid)
        boot = _boot()
        payload["owner"] = (f"{int(owner_pid)}:{'' if start is None else round(start, 2)}"
                            + (f"@{boot}" if boot and start is not None else ""))
    sentinel_path.write_text(json.dumps(payload, indent=2))


def read_sentinel(sentinel_path: Path = SENTINEL_PATH) -> Optional[dict]:
    """Return the sentinel payload, or None if absent/unreadable."""
    try:
        return json.loads(sentinel_path.read_text())
    except (OSError, ValueError, json.JSONDecodeError):
        return None


def clear_sentinel(sentinel_path: Path = SENTINEL_PATH) -> None:
    """Remove the intent sentinel (after a confirmed-healthy start)."""
    try:
        sentinel_path.unlink()
    except FileNotFoundError:
        pass


def sentinel_is_stale(sentinel: dict, now: Optional[float] = None,
                      stale_seconds: int = SENTINEL_STALE_SECONDS) -> bool:
    """True if the sentinel is old enough that the guardian should recover.

    - ``permanent`` sentinels (written by ``stop``) are NEVER stale — the
      daemon stays down until an explicit ``start``. Returning stale here would
      make the guardian resurrect a deliberately-stopped daemon.
    - A sentinel without a parseable ``written_at`` is treated as stale (we
      cannot trust an intent signal we can't age).
    - A FUTURE-dated ``written_at`` (clock moved backward, or a bogus value)
      is treated as stale: we won't let an unageable signal suppress recovery
      of a down daemon indefinitely.
    """
    if sentinel.get("permanent"):
        return False
    if _owner_gone(sentinel.get("owner")):
        return True                     # the operation that wrote it is gone
    if now is None:
        now = time.time()
    written_at = sentinel.get("written_at")
    try:
        age = now - float(written_at)
    except (TypeError, ValueError):
        return True
    if age < -60:  # dated >60s in the future → untrustworthy → stale
        return True
    return age > stale_seconds


def sentinel_held_for_reload(sentinel: dict, now: Optional[float] = None,
                             stale_seconds: int = SENTINEL_STALE_SECONDS) -> bool:
    """Whether a plist reload must wait for the op that wrote *sentinel*: its owner still runs
    and it is younger than the stale window. Unlike the guardian (``sentinel_is_stale``), a
    permanent ``stop`` sentinel holds a reload only within that window: the reload re-registers
    the job on purpose (a deploy after a manual stop), as the shell's age check did."""
    if _owner_gone(sentinel.get("owner")):
        return False
    try:
        age = (time.time() if now is None else now) - float(sentinel.get("written_at"))
    except (TypeError, ValueError):
        return False
    return -60 <= age <= stale_seconds


# ── Recovery: guardian decision (pure function) ──────────────────────────────

SHOULD_BOOTSTRAP = "SHOULD_BOOTSTRAP"
SKIP = "SKIP"


def guardian_decision(*, registered: bool, port_alive: bool,
                      dead_probe_count: int, required_dead_probes: int,
                      sentinel: Optional[dict], now: Optional[float] = None) -> dict:
    """Decide whether the guardian should re-bootstrap the daemon.

    Returns a dict: ``{"action": SHOULD_BOOTSTRAP|SKIP, "reason": str,
    "clear_sentinel": bool}``.

    Decision table (the daemon is healthy if registered AND port_alive):
    - registered OR port_alive            → SKIP (daemon is fine / restarting)
    - not enough consecutive dead probes  → SKIP (avoid racing a normal restart)
    - fresh sentinel present              → SKIP (intentional stop / reload)
    - stale sentinel present              → SHOULD_BOOTSTRAP + clear_sentinel
    - no sentinel                         → SHOULD_BOOTSTRAP
    """
    if registered or port_alive:
        return {"action": SKIP, "reason": "daemon registered or port alive",
                "clear_sentinel": False}

    if dead_probe_count < required_dead_probes:
        return {"action": SKIP,
                "reason": f"only {dead_probe_count}/{required_dead_probes} dead probes "
                          "(may be a normal restart in flight)",
                "clear_sentinel": False}

    if sentinel is not None:
        if sentinel_is_stale(sentinel, now=now):
            return {"action": SHOULD_BOOTSTRAP,
                    "reason": "sentinel present but stale — recovering",
                    "clear_sentinel": True}
        return {"action": SKIP,
                "reason": f"intentional down (sentinel by {sentinel.get('written_by')})",
                "clear_sentinel": False}

    return {"action": SHOULD_BOOTSTRAP,
            "reason": "deregistered, no sentinel, port dead — accidental down",
            "clear_sentinel": False}


# ── CLI dispatch ─────────────────────────────────────────────────────────────


def _main(argv: list[str]) -> int:
    if not argv:
        print("usage: python -m core.daemon_guard "
              "<reexec-if-descendant|write-sentinel|sentinel-held|clear-sentinel|guardian-decision>")
        return 2

    cmd = argv[0]

    if cmd == "reexec-if-descendant":
        # The production prevention path. If the current process is a daemon
        # descendant, re-exec the given argv detached (new session group) so it
        # survives the daemon's death, and return 0 (caller should STOP — the
        # detached copy owns the operation now). If not a descendant, return 1
        # (caller proceeds inline). argv[1:] is the command to re-exec. The
        # detached child gets _SWARM_LIFECYCLE_DETACHED=1 so it won't recurse.
        if os.environ.get("_SWARM_LIFECYCLE_DETACHED"):
            return 1  # already detached → proceed inline
        if not is_daemon_descendant():
            return 1  # not a descendant → proceed inline
        child_argv = argv[1:]
        if not child_argv:
            return 1
        reexec_detached(child_argv, op="lifecycle")  # fire-and-forget
        return 0

    if cmd == "write-sentinel":
        # write-sentinel <reason> <written_by> [permanent] [--owner <pid>]
        rest = list(argv[1:])
        owner = None
        if "--owner" in rest:
            i = rest.index("--owner")
            try:
                owner = int(rest[i + 1])
            except (IndexError, ValueError):
                print("write-sentinel: --owner needs a pid")
                return 2
            del rest[i:i + 2]
        reason = rest[0] if len(rest) > 0 else "lifecycle"
        written_by = rest[1] if len(rest) > 1 else "shell"
        permanent = len(rest) > 2 and rest[2] == "permanent"
        write_sentinel(reason, written_by, permanent=permanent, owner_pid=owner)
        return 0

    if cmd == "sentinel-held":
        # exit 0 while another lifecycle op owns the down window (reload's preflight), 3 when
        # there is no sentinel or it is a leftover the reload may take over. Any other code
        # (a traceback, a Python that cannot run this) is no answer: the caller falls back to
        # the sentinel's age.
        sentinel = read_sentinel()
        return 0 if sentinel is not None and sentinel_held_for_reload(sentinel) else NOT_HELD

    if cmd == "clear-sentinel":
        clear_sentinel()
        return 0

    if cmd == "guardian-decision":
        # Gather live signals for the guardian loop.
        registered = _launchctl_pid() is not None
        port_alive = _port_alive(DAEMON_PORT)
        # dead_probe_count / required come from the shell loop via argv.
        dead = int(argv[1]) if len(argv) > 1 else (0 if port_alive else 1)
        required = int(argv[2]) if len(argv) > 2 else 3
        decision = guardian_decision(
            registered=registered, port_alive=port_alive,
            dead_probe_count=dead, required_dead_probes=required,
            sentinel=read_sentinel(),
        )
        print(json.dumps(decision))
        # exit 0 = should bootstrap (shell-friendly)
        return 0 if decision["action"] == SHOULD_BOOTSTRAP else 1

    print(f"unknown command: {cmd}")
    return 2


def _port_alive(port: int) -> bool:
    """True if something is listening on the local port."""
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(0.5)
    try:
        s.connect(("127.0.0.1", port))
        return True
    except (ConnectionRefusedError, OSError):
        return False
    finally:
        s.close()


if __name__ == "__main__":
    import sys
    # This module is pure-stdlib by design, so it can be copied to
    # ~/.swarm-ai/guardian/daemon_guard.py and run as a standalone script by the
    # installed guardian — no repo checkout, no PYTHONPATH, no frozen-bundle
    # dependency. Both `python -m core.daemon_guard <cmd>` (dev) and
    # `python /path/to/daemon_guard.py <cmd>` (production guardian) work.
    raise SystemExit(_main(sys.argv[1:]))
