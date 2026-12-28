"""The replay user: who a replay's processes run as on a machine with an instance metadata
service (design §6.3), where a private namespace (``core.feature_map.replay_ns``, tried
first) is not to be had.

On a cloud machine the metadata service (169.254.169.254, and fd00:ec2::254 on EC2) hands
the instance role's credentials to any process that asks; emptying the environment does not
stop that. So on such a machine every process the sandbox starts (prepare, setup, services,
command walks, Playwright and its browser) runs as a separate unprivileged user,
``swarm-replay``, whose traffic to those addresses the host's firewall rejects. The host
sets that up as root (``hive/replay-host.sh`` on a Hive: the user, an nftables rule matching
its uid, and a sudoers rule letting the Hive user run commands as it); this module only uses
it, and checks it first: a probe run as that user must fail to connect to the metadata
service, and must fail to open the person's data (``private_paths``: the app data folder's
``data.db``, and listing that folder), or replay is ``not_run: runtime unavailable`` and
nothing of the repo starts.

The replay user has no way into the Hive user's home (the replayed code is the repo under
test, and the home holds the person's conversations, memory and stored secrets). So nothing
a replay runs lives there: on such a machine the pinned runtime and the task tools are in
the shared location (``shared_dir``, ``SHARED_DIR``), which the host makes as root (the Hive
user writes it, the replay user's group reads it), and the PATH a replay process gets holds
no folder inside the home (``outside_home``) and always reaches the system tool folders a
Hive's root setup installs into (``replay_path``: uv in /usr/local/bin, hive/replay-host.sh);
a tool the Hive user has only inside the home is named when it is missing (``home_only``).
The shared location holds tools only, never the person's data:
a replay can read every task's tools there, another task's venv included. What the Hive
user writes there with its 0077 umask is made readable for the replay user (``publish``)
before every probe.

Which machines need it (``needs_replay_user``) is decided from fixed facts first, never from
a probe that could fail open: a Hive (``SWARMAI_MODE=hive``) and a Linux machine where the
replay user exists always do; only elsewhere does a TCP connect to the metadata service
decide (a desktop: it does not answer, and the sandbox runs as the person, as before). That
"not needed" answer is never cached. Where the replay user is needed, the unit that loads its
network rule must be active (``network_rule_loaded``, a fixed fact: a container such as an
Elastic Workers microVM has no systemd and no root at run time, so it never is; it replays in
a private namespace) before the probe runs at all. Those fixed facts (``precheck``) are checked before replay fetches the pinned
runtime, the rule before the user: a machine that can never run the repo's code as the replay
user downloads nothing for it, and its walks say why (on a machine systemd did not start, that
the rule can never be loaded there, ``NO_RULE_WITHOUT_SYSTEMD``).

The sandbox a replay user's processes run in is made in the system's shared temporary folder
(``sandbox_parent``: /var/tmp or /tmp, sticky and open to every user), never under the
caller's TMPDIR, which may be private (a Hive task's is a 0700 folder inside the Hive user's
home): the replay user must pass through every folder above the sandbox, and the probe checks
it can. A machine without one is refused with the fixed facts (``NO_SANDBOX_PARENT``). The
first replay of a process, holding the lock below, removes every sandbox an earlier replay
left there (``sweep_sandboxes``: a killed one, or one ``--keep`` kept until then).

One replay at a time uses the replay user on a machine: ``resolve`` takes a lock (held until
the process ends) and stops every process of the replay user before the replay starts, and
refuses when one survives; ``Sandbox.close`` stops them all again. So nothing a replay
started, also a process that cleared its environment or left its group, outlives it or
touches the next replay's files.

Every start goes ``sudo -n -u swarm-replay -- /usr/bin/env -i FEATURE_MAP_SPAWN=<tag>
<python> -I replay_user_helper.py exec <envfile> <cwd> <program> ...``: the environment
travels in a new file of the sandbox only the two users read (``Sandbox.write_new``; never on
a command line), the tag in every process of that start, so stopping one start (``kill``,
between start states) finds its tree by its tag, and acts as the replay user (the Hive user
may not signal it). Files the replay user wrote are removed as that user first
(``remove_tree``); a start state's folder and its fixture are made as that user (``mkdir``,
``copy``), because by then a process of that user may have put links in the sandbox.

Exports: NO_SANDBOX_PARENT, REPLAY_USER, SANDBOX_PARENT_ENV, SANDBOX_PREFIX, SHARED_DIR,
SYSTEM_TMP_DIRS, SYSTEM_TOOL_DIRS, ReplayUser, Unavailable, current, home_only, imds_answers,
needs_replay_user, outside_home, precheck, private_paths, publish, remove_tree, replay_path,
resolve, sandbox_parent, shared_dir, sweep_sandboxes.
"""
from __future__ import annotations

import json
import logging
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Iterable

try:
    import pwd  # Unix-only: absent on Windows, where no replay user is ever used
except ImportError:
    pwd = None  # type: ignore[assignment]

REPLAY_USER = "swarm-replay"
METADATA = (("169.254.169.254", 80), ("fd00:ec2::254", 80))
HELPER = Path(__file__).resolve().with_name("replay_user_helper.py")
LOCK_WAIT_S = 2 * 3600          # a hang guard for another replay holding the replay user
_HELPER_TIMEOUT_S = 60
_SUDO_ENV = {"PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}
#: the systemd unit hive/replay-host.sh installs to load the replay user's network rule at
#: boot (its NFT_UNIT): active only once that rule loaded
NETWORK_RULE_UNIT = "swarmai-replay-imds.service"
#: why a replay user without its network rule cannot be used
NO_NETWORK_RULE = (f"the network rule that keeps {REPLAY_USER} off the instance metadata service "
                   f"is not in force on this machine ({NETWORK_RULE_UNIT} is not active: "
                   "hive/replay-host.sh loads the rule as root with nftables at boot; a machine "
                   "without nftables, without CAP_NET_ADMIN or without root at run time, such as a "
                   "container image, has none)")
#: the folder systemd makes when it is the machine's init (sd_booted(3)): without it nothing
#: on the machine can ever start the rule's unit
SYSTEMD_RUN_DIR = Path("/run/systemd/system")
#: why a replay user cannot be used on a machine systemd did not start
NO_RULE_WITHOUT_SYSTEMD = (
    f"no {REPLAY_USER} either: this machine was not started by systemd (a container), so "
    f"nothing can load the network rule ({NETWORK_RULE_UNIT}) that keeps that user off the "
    "instance metadata service; a container replays in a private namespace only")
#: where the pinned runtime and the task tools live on a machine that uses the replay user,
#: outside the Hive user's home: hive/replay-host.sh makes it as root (its SHARED_DIR), owned
#: by the Hive user with the replay user's group. SWARM_REPLAY_SHARED_DIR names another
#: folder; set but empty, there is none (the test suite's setting).
SHARED_DIR = Path("/var/lib/swarmai/replay")
#: The system's own temporary folders, in order (``sandbox_parent``): one every user may make
#: entries in and none may remove another's (open to every user, sticky), outside every home.
#: /var/tmp first: it is on disk by convention, where /tmp is often a tmpfs in memory, and a
#: sandbox holds a checkout copy with freshly installed dependencies.
SYSTEM_TMP_DIRS = ("/var/tmp", "/tmp")
#: names another folder for ``sandbox_parent`` (it must pass the same checks); set but empty,
#: there is none. Never set by the product: the test suite's setting (tests/conftest.py), so
#: no test makes, or sweeps, sandboxes in the machine's own temporary folders.
SANDBOX_PARENT_ENV = "SWARM_REPLAY_SANDBOX_PARENT"
#: the name a sandbox made for the replay user starts with (``Sandbox.__enter__``; one the
#: person's own processes run in keeps ``swarm-feature-map-`` and the caller's TMPDIR, and is
#: never swept: the lock does not cover it); ``sweep_sandboxes`` takes only the names
#: tempfile.mkdtemp gives it (the prefix, then 8 of its letters, which hold no hyphen)
SANDBOX_PREFIX = "swarm-feature-map-replay-"
_SANDBOX_NAME = re.compile(re.escape(SANDBOX_PREFIX) + r"[a-z0-9_]{8}")
#: why a replay user cannot be used on a machine without one
NO_SANDBOX_PARENT = (
    f"this machine has no shared temporary folder ({', '.join(SYSTEM_TMP_DIRS)}: a real folder "
    f"every user may write, with the sticky bit) to make a sandbox {REPLAY_USER} can reach in; "
    "the caller's TMPDIR may be private or inside the Hive user's home, out of its reach")
#: why a replay user that can read the person's data cannot be used
NO_PRIVATE_DATA = (f"{REPLAY_USER} can read the Hive user's data, and the replayed code must "
                   "not: hive/replay-host.sh (run as root by every Hive update) removes its way "
                   "into the Hive user's home and makes that home 0700")


class Unavailable(RuntimeError):
    """The machine needs the replay user and it cannot be used; ``reason`` says why."""

    def __init__(self, reason: str):
        self.reason = reason
        super().__init__(reason)


def imds_answers(timeout_s: float = 0.5) -> bool:
    """Whether a TCP connection from this process to an instance metadata address succeeds."""
    for host, port in METADATA:
        try:
            socket.create_connection((host, port), timeout=timeout_s).close()
            return True
        except OSError:
            continue
    return False


def _user_exists() -> bool:
    if pwd is None:  # Windows
        return False
    try:
        pwd.getpwnam(REPLAY_USER)
        return True
    except KeyError:
        return False


def shared_dir() -> Path | None:
    """The shared location for the runtime and the task tools when this machine has it: a
    real folder (not a link) this user can write that keeps everyone else out (no access
    for others: what ``publish`` opens below it is reached only through its group or ACL);
    else None."""
    raw = os.environ.get("SWARM_REPLAY_SHARED_DIR")
    if raw == "":
        return None
    path = Path(raw) if raw else SHARED_DIR
    try:
        st = path.lstat()
        if not stat.S_ISDIR(st.st_mode) or st.st_mode & 0o007 or not os.access(path, os.W_OK):
            return None
    except OSError:
        return None
    return path


def publish(root: Path) -> None:
    """Make every folder and file this user owns below *root* readable by others (folders
    and files with the owner's execute bit runnable too), so the replay user, which reads
    *root* through its group, can use what this user wrote with a 0077 umask. *root* keeps
    its own mode; links are neither changed nor followed, nor is what another user owns."""
    me = os.getuid()
    for dirpath, dirnames, filenames in os.walk(root, followlinks=False):
        for name in (*dirnames, *filenames):
            path = os.path.join(dirpath, name)
            try:
                st = os.lstat(path)
            except OSError:
                continue
            if st.st_uid != me or stat.S_ISLNK(st.st_mode):
                continue
            mode = stat.S_IMODE(st.st_mode)
            if stat.S_ISDIR(st.st_mode):
                want = mode | 0o055
            elif stat.S_ISREG(st.st_mode):
                want = mode | 0o044 | (0o011 if mode & stat.S_IXUSR else 0)
            else:
                continue
            if want != mode:
                try:
                    os.chmod(path, want)
                except OSError:
                    pass


def _sandbox_parents() -> list[Path]:
    """Every folder a sandbox may be made in, in order: each of ``SYSTEM_TMP_DIRS`` (or the
    one ``SANDBOX_PARENT_ENV`` names; set but empty, none) that is a real folder (not a link),
    sticky, and readable, writable and passable by every user (what the probe asks of it)."""
    raw_env = os.environ.get(SANDBOX_PARENT_ENV)
    out = []
    for raw in ((raw_env,) if raw_env else () if raw_env == "" else SYSTEM_TMP_DIRS):
        try:
            st = os.lstat(raw)
        except OSError:
            continue
        if stat.S_ISDIR(st.st_mode) and st.st_mode & stat.S_ISVTX and st.st_mode & 0o007 == 0o007:
            out.append(Path(raw))
    return out


def sandbox_parent() -> Path | None:
    """The folder a sandbox whose processes run as the replay user is made in
    (``Sandbox.__enter__``): the first of ``_sandbox_parents``; None when there is none.
    Never the caller's TMPDIR: the replay user must pass through every folder above the
    sandbox, and TMPDIR may be private (on a Hive a task's TMPDIR is a 0700 folder inside the
    Hive user's home, which the replay user has no way into by design). The sandbox folder
    itself is 0700 with an ACL for the replay user only (``ReplayUser.grant``); what an
    earlier replay left there is removed before the next one runs anything
    (``sweep_sandboxes``)."""
    parents = _sandbox_parents()
    return parents[0] if parents else None


def sweep_sandboxes(user: "ReplayUser") -> int:
    """Remove every sandbox folder this user (the person's process) made for the replay user
    in any of ``_sandbox_parents`` (not only the one chosen now: an earlier version may have
    chosen another), each a real folder it owns, by the name mkdtemp gave it
    (``SANDBOX_PREFIX``; a sandbox the person's own processes run in has another name): as the
    replay user first (what that user wrote, whatever its mode), then as the person. How many are
    gone; one that is still there is logged. ``resolve`` calls it once per replay process,
    holding the machine's replay-user lock with no process of the replay user left, so none of
    them is in use: a killed replay's sandbox, and one ``--keep`` left, which lasts until the
    next replay on this machine. So nothing an earlier replay copied in (a checkout with its
    untracked files, a caller-key header) is left where the next replay's code runs as the
    same user."""
    me = os.getuid()
    removed = 0
    for parent in _sandbox_parents():
        try:
            entries = list(os.scandir(parent))
        except OSError:
            continue
        for entry in entries:
            if not _SANDBOX_NAME.fullmatch(entry.name):
                continue
            try:
                st = os.lstat(entry.path)
            except OSError:
                continue
            if not stat.S_ISDIR(st.st_mode) or st.st_uid != me:
                continue                   # a link, or a name another user (the replay user) made
            user.remove(Path(entry.path))
            shutil.rmtree(entry.path, ignore_errors=True)
            if os.path.lexists(entry.path):
                logging.getLogger(__name__).warning(
                    "feature map: an earlier replay's sandbox %s could not be removed", entry.path)
            else:
                removed += 1
    return removed


def private_paths() -> list[Path]:
    """The person's data the replay user must not reach: ``data.db`` and the app data
    folder itself, for the folder in effect and the default one (a SWARM_DATA_DIR override
    never hides the real store), and the Hive user's home (the boundary itself: a folder
    counts as reached when it can be listed or passed through)."""
    from config import default_app_data_dir, get_app_data_dir
    out: list[Path] = []
    for folder in (Path(get_app_data_dir()), Path(default_app_data_dir())):
        for path in (folder / "data.db", folder):
            if path not in out:
                out.append(path)
    if pwd is not None:
        try:
            home = Path(pwd.getpwuid(os.getuid()).pw_dir)
        except KeyError:
            home = None
        if home is not None and str(home) != os.sep and home not in out:
            out.append(home)
    return out


def _homes() -> set[str]:
    """The Hive user's home folders (its passwd home and $HOME, links resolved)."""
    homes = set()
    if pwd is not None:
        try:
            homes.add(os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir))
        except KeyError:
            pass
    homes.add(os.path.realpath(str(Path.home())))
    homes.discard(os.sep)                # a home of "/" would take every folder away
    return homes


def _inside(entry: str, homes: set[str]) -> bool:
    real = os.path.realpath(entry)
    return any(real == h or real.startswith(h.rstrip(os.sep) + os.sep) for h in homes)


def outside_home(path_value: str) -> str:
    """*path_value* (a PATH) without the folders inside the Hive user's home (its passwd
    home and $HOME, links resolved): the replay user cannot run anything there, and a
    program found there by the Hive user would not start as the replay user."""
    homes = _homes()
    return os.pathsep.join(e for e in path_value.split(os.pathsep) if e and not _inside(e, homes))


#: Where a Hive's root setup installs the tools a replay runs (hive/replay-host.sh: uv in
#: /usr/local/bin, as ensure-node.sh links node there), and the system's own.
SYSTEM_TOOL_DIRS = ("/usr/local/bin", "/usr/bin", "/bin")


def replay_path(path_value: str) -> str:
    """The PATH a replay user's process gets: *path_value* without the Hive user's home
    (``outside_home``), then each of ``SYSTEM_TOOL_DIRS`` it lacked, so a tool the Hive's own
    setup installed is found whatever PATH the caller had."""
    keep = outside_home(path_value)
    have = set(keep.split(os.pathsep)) if keep else set()
    extra = [d for d in SYSTEM_TOOL_DIRS if d not in have]
    return os.pathsep.join([*([keep] if keep else []), *extra])


def home_only(program: str, path_value: str) -> str | None:
    """The folder inside the Hive user's home where *path_value* finds *program*, when it is
    found there and in no folder outside the home; else None. Says why a replay user could
    not run a tool the Hive user has."""
    homes = _homes()
    found = None
    for entry in path_value.split(os.pathsep):
        if not entry:
            continue
        candidate = os.path.join(entry, program)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            if not _inside(entry, homes):
                return None
            found = found or entry
    return found


def needs_replay_user() -> bool:
    """Whether a replay here must run as the replay user: on a Hive, on a Linux machine
    where the replay user exists, and wherever the metadata service answers."""
    if os.environ.get("SWARMAI_MODE") == "hive":
        return True
    if sys.platform.startswith("linux") and _user_exists():
        return True
    return imds_answers()


@dataclass(frozen=True)
class ReplayUser:
    name: str
    uid: int
    home: Path                  # its own home: its package caches
    sudo: str
    python: str

    def command(self, mode: str, *args: str, tag: str | None = None) -> list[str]:
        """The argv that runs the helper's *mode* as this user."""
        env = [f"FEATURE_MAP_SPAWN={tag}"] if tag else []
        return [self.sudo, "-n", "-u", self.name, "--", "/usr/bin/env", "-i", *env,
                self.python, "-I", str(HELPER), mode, *args]

    def _helper(self, mode: str, *args: str) -> subprocess.CompletedProcess:
        return subprocess.run(self.command(mode, *args), capture_output=True, text=True,  # lifetime: a short helper call through sudo as the replay user; our signals cannot reach its processes, its own tag kill (kill) ends what it starts
                              timeout=_HELPER_TIMEOUT_S, env=_SUDO_ENV, stdin=subprocess.DEVNULL)

    def kill(self, tag: str, *, prefix: bool = False) -> None:
        """Stop every process of this user tagged *tag* (or tagged with a value starting
        with *tag*): TERM, up to 3 s, KILL."""
        try:
            self._helper("kill", tag, *(["--prefix"] if prefix else []))
        except (OSError, subprocess.SubprocessError):
            pass

    def kill_all(self) -> int | None:
        """Stop every process of this user (TERM, up to 3 s, KILL); how many are still
        there after it (None: the helper did not answer)."""
        if self.uid == os.getuid():
            return None                  # never the caller's own processes
        try:
            proc = self._helper("kill", "--all", str(os.getuid()))
            return int(json.loads(proc.stdout.strip().splitlines()[-1])["left"])
        except (OSError, subprocess.SubprocessError, ValueError, KeyError, IndexError):
            return None

    def remove(self, path: Path) -> None:
        """Remove what this user may of *path* (the caller removes the rest)."""
        try:
            self._helper("rm", str(path))
        except (OSError, subprocess.SubprocessError):
            pass

    def _must(self, mode: str, *args: str) -> str:
        """Run helper *mode*; "" when it succeeded, else why not."""
        try:
            proc = self._helper(mode, *args)
        except (OSError, subprocess.SubprocessError) as exc:
            return f"sudo -u {self.name} {mode} could not run: {exc}"
        if proc.returncode == 0:
            return ""
        return (proc.stderr or proc.stdout or f"exit {proc.returncode}").strip()[-300:]

    def mkdir(self, path: Path) -> None:
        """Make folder *path* as this user (its parent must exist). Raises ``OSError``."""
        problem = self._must("mkdir", str(path))
        if problem:
            raise OSError(f"{self.name} could not make {path}: {problem}")

    def copy(self, src: Path, dest: Path) -> str:
        """Copy file or folder *src* to *dest* as this user (links copied as links, a
        folder merged into an existing one); "" when done, else why not."""
        return self._must("copy", str(src), str(dest))

    def probe(self, paths: Iterable[Path | str] = ()) -> list[str]:
        """Why this user cannot be used ([] = it can): sudo refused, the metadata service
        answers it, a path it must read or run is out of its reach, or it can read the
        person's data (``private_paths``)."""
        try:
            proc = self._helper("probe", *[str(p) for p in paths], "--private",
                                *[str(p) for p in private_paths()])
        except subprocess.TimeoutExpired:
            return [f"sudo -u {self.name} did not answer in {_HELPER_TIMEOUT_S}s"]
        except OSError as exc:
            return [f"sudo could not start: {exc}"]
        try:
            out = json.loads(proc.stdout.strip().splitlines()[-1])
        except (IndexError, ValueError):
            tail = (proc.stderr or proc.stdout or "").strip().splitlines()[-2:]
            return [f"sudo -n -u {self.name} failed (exit {proc.returncode}): "
                    + " | ".join(tail)[:300]]
        if out.get("uid") != self.uid:
            return [f"the probe ran as uid {out.get('uid')}, not {self.name} ({self.uid})"]
        return list(out.get("problems") or ([] if proc.returncode == 0 else
                                             [f"probe exit {proc.returncode}"]))

    def grant(self, folder: Path) -> None:
        """Give this user rwX on *folder* and everything in it, and on what is made in it
        later (default ACL), keeping the person's own access to what this user makes."""
        me = os.getuid()
        spec = f"u:{self.uid}:rwX,d:u:{self.uid}:rwX,d:u:{me}:rwX"
        try:
            proc = subprocess.run(["setfacl", "-R", "-m", spec, str(folder)],  # lifetime: setfacl over one folder, bounded by it; starts no children
                                  capture_output=True, text=True, timeout=300)
        except (OSError, subprocess.SubprocessError) as exc:
            raise Unavailable(f"setfacl could not give {self.name} the sandbox: {exc}") from exc
        if proc.returncode != 0:
            raise Unavailable(f"setfacl could not give {self.name} the sandbox: "
                              f"{(proc.stderr or '').strip()[:300]}")


_current: ReplayUser | None = None
_lock_fd: int | None = None


def current() -> ReplayUser | None:
    """The replay user this process resolved (None when it runs as the person or has not
    resolved yet)."""
    return _current


def _find_sudo() -> str | None:
    return shutil.which("sudo", path=_SUDO_ENV["PATH"])


def network_rule_loaded() -> bool:
    """Whether the unit that loads the replay user's network rule is active (``systemctl
    is-active``, readable without root). A fixed fact checked before any probe, so a machine
    whose credentials come some other way than the two metadata addresses the probe tries
    is refused too: no unit, no systemd, no answer all count as not loaded."""
    systemctl = shutil.which("systemctl", path=_SUDO_ENV["PATH"])
    if systemctl is None:
        return False
    try:
        proc = subprocess.run([systemctl, "is-active", "--quiet", NETWORK_RULE_UNIT], capture_output=True,  # lifetime: a short system query; starts no children
                              timeout=_HELPER_TIMEOUT_S, env=_SUDO_ENV, stdin=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def _lock_path() -> Path:
    from config import get_app_data_dir
    return Path(get_app_data_dir()) / "feature_map" / "replay-user.lock"


def _take_lock(wait_s: float) -> None:
    """Hold the machine's replay-user lock until this process ends (one replay at a time
    uses the replay user). Raises ``Unavailable`` when it is not free within *wait_s*."""
    global _lock_fd
    if _lock_fd is not None:
        return
    import fcntl
    path = _lock_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_RDWR | os.O_CREAT, 0o600)
    deadline = time.monotonic() + wait_s
    while True:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            _lock_fd = fd
            return
        except OSError:
            if time.monotonic() >= deadline:
                os.close(fd)
                raise Unavailable(f"another replay has used {REPLAY_USER} for over "
                                  f"{int(wait_s)}s (lock {path})") from None
            time.sleep(1)


def _helper_in_home(user: ReplayUser) -> str:
    """Why the replay user may not have been able to run its helper at all: the helper or the
    Python it runs with lies inside the Hive user's home, which that user cannot enter by
    design (a replay started from a checkout there, such as a task's clone). "" otherwise."""
    homes = _homes()

    def reached_through_home(path: str) -> bool:
        # sudo runs the path as given: a venv's python inside the home is a link out of it,
        # and the replay user cannot pass through the home to follow that link
        given = os.path.abspath(path)
        return _inside(path, homes) or any(
            given == h or given.startswith(h.rstrip(os.sep) + os.sep) for h in homes)
    inside = [p for p in (user.python, str(HELPER)) if reached_through_home(p)]
    if not inside:
        return ""
    return (f": its helper runs from {', '.join(inside)}, inside the Hive user's home, which "
            f"{user.name} cannot enter (by design: the home holds the person's data); replay with "
            "the installed SwarmAI, \"$SWARM_BACKEND_BIN\" py -m scripts.feature_map, whose code "
            "and Python are outside the home")


def _no_rule_reason() -> str:
    """Why the replay user cannot be used while its network rule's unit is not active: on a
    machine systemd did not start, that it can never be (``NO_RULE_WITHOUT_SYSTEMD``)."""
    return NO_NETWORK_RULE if SYSTEMD_RUN_DIR.is_dir() else NO_RULE_WITHOUT_SYSTEMD


def _fixed_facts(needed: bool | None = None):
    """The fixed facts of the boundary, before anything is locked, stopped or probed: None
    when this machine does not need the replay user (*needed*: what ``needs_replay_user``
    said moments before in the same replay; None: asked here); else ``(its passwd entry, sudo)``.
    Raises ``Unavailable`` when it is needed and one of them rules it out. The network rule
    comes before the user: without it the user could never be used, whatever else is there."""
    if not (needs_replay_user() if needed is None else needed):
        return None
    if not sys.platform.startswith("linux"):
        raise Unavailable("this machine has an instance metadata service, and replay keeps "
                          "it from the replayed app only on Linux (a replay user the "
                          "firewall keeps off it)")
    if not network_rule_loaded():
        raise Unavailable(_no_rule_reason())
    try:
        pw = pwd.getpwnam(REPLAY_USER)
    except KeyError:
        raise Unavailable(
            f"this machine needs a replay user and has no {REPLAY_USER}: replay runs the "
            f"repo's code only as a user the firewall keeps off the instance metadata "
            f"service (on a Hive the next update sets it up, hive/replay-host.sh)") from None
    sudo = _find_sudo()
    if sudo is None:
        raise Unavailable(f"no sudo to start the replay as {REPLAY_USER}")
    if sandbox_parent() is None:
        raise Unavailable(NO_SANDBOX_PARENT)
    return pw, sudo


#: ``resolve``'s default: no fixed facts handed in, it works them out itself
_UNSET = object()


def precheck(needed: bool | None = None):
    """Raise ``Unavailable`` when this machine needs the replay user and a fixed fact rules it
    out (``_fixed_facts``); nothing is locked, stopped or probed, and nothing is remembered.
    Replay calls it before it fetches the pinned runtime, so a machine that can never run the
    repo's code as the replay user downloads nothing for it and reports the boundary's reason.
    Returns what it found, for the same replay's ``resolve(..., facts=)`` (worked out once per
    replay, never kept across replays); None when a replay user is already resolved.
    *needed*: see ``_fixed_facts``."""
    if _current is None:
        return _fixed_facts(needed)
    return None


def resolve(paths: Iterable[Path | str] = (), *, lock_wait_s: float = LOCK_WAIT_S,
            facts=_UNSET) -> ReplayUser | None:
    """Who the sandbox runs as: None when this machine does not need the replay user (the
    person, as before); else the replay user, once this process holds the machine's
    replay-user lock, no process of that user is left, and a probe as that user found the
    metadata service closed, *paths* within reach and the person's data out of it (the
    shared location published first). Raises ``Unavailable`` when the
    replay user is needed and cannot be used. Only a usable replay user is remembered.
    *facts*: what ``precheck`` returned moments before in the same replay (else they are
    worked out here)."""
    global _current
    user = _current
    first = user is None                # this process's first replay as the replay user
    if user is None:
        if facts is _UNSET:
            facts = _fixed_facts()
        if facts is None:
            return None
        pw, sudo = facts
        user = ReplayUser(REPLAY_USER, pw.pw_uid, Path(pw.pw_dir), sudo, sys.executable)
        _take_lock(lock_wait_s)
    # every replay of this process, also the second (a base and a head replay): none of that
    # user's processes may be left from an earlier one
    left = user.kill_all()
    if left is None:
        raise Unavailable(f"sudo -n -u {REPLAY_USER} could not stop that user's processes"
                          + _helper_in_home(user))
    if left:
        raise Unavailable(f"{left} process(es) of {REPLAY_USER} outlived an earlier replay "
                          "and could not be stopped")
    if first:
        # the lock held and none of that user's processes left: no sandbox of an earlier
        # replay process is in use, and none is left for this replay's code to read
        sweep_sandboxes(user)
    shared = shared_dir()
    if shared is not None:
        publish(shared)                 # what the Hive user wrote there, readable for this user
    problems = user.probe(paths)
    if problems:
        if any("only the person may read" in p for p in problems):
            problems = [NO_PRIVATE_DATA, *problems]
        if any("metadata service answers" in p for p in problems):
            # the user is there but the boundary is not: say which rule, and who loads it
            problems = [NO_NETWORK_RULE, *problems]
        raise Unavailable(f"replay user {REPLAY_USER}: " + "; ".join(problems))
    _current = user
    return user


def remove_tree(path: Path | str) -> None:
    """Remove *path*: first as the replay user (the files it wrote), then as the person."""
    user = current()
    if user is not None and Path(path).exists():
        user.remove(Path(path))
    shutil.rmtree(path, ignore_errors=True)
