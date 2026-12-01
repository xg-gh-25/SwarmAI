"""Service Manager — lifecycle management for managed services.

Manages external subprocess services (e.g. Slack bot) that run alongside
the SwarmAI backend.  Services start after backend startup completes and
stop on backend shutdown.  A background health monitor restarts crashed
services automatically.

Design:
- Services are discovered from ``SwarmWS/Services/*/service.json``
- Each service.json declares: name, command, enabled, restart_policy
- Only the backend that owns ``backend.json`` (``owns_data_dir=True``) starts the
  services and writes ``~/.swarm-ai/backend.port`` so they can discover it without
  lsof scanning; a second backend on the same data dir starts no service and neither
  writes nor removes the port file
- Services receive SIGTERM on shutdown (graceful) with a 5s fallback to SIGKILL
- Each started process gets a caller key of its own in ``SWARM_CALLER_KEY`` (the daemon
  refuses a write without one, ``middleware/caller_identity.py``): a fresh
  ``job:service:<name>`` key (``caller_identity.issue_job``; a service is unattended user
  automation, so it has a job's limits), set after the service.json env so it cannot be
  chosen there, in the environment only (never the command line), revoked when that
  process is stopped, found exited, fails to start or is started again
- Health monitor runs every 30s, only restarts if restart_policy == "always"
- All failures are non-fatal — a broken service never blocks the backend

Public API:
    service_manager = ServiceManager()
    await service_manager.start_all(workspace_path, backend_port, owns_data_dir=True)
    await service_manager.stop_all(still_owner=True)
    service_manager.get_status() -> list[dict]
"""

import asyncio
import json
import logging
import os
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Optional

from core import caller_identity
from jobs.paths import PORT_FILE

logger = logging.getLogger(__name__)

# Port file path — written by backend, read by services (imported from jobs.paths)

# Health check interval
_HEALTH_CHECK_INTERVAL = 30  # seconds

# Grace period before SIGKILL after SIGTERM
_SHUTDOWN_GRACE_SECONDS = 5

# Cooldown between restart attempts to prevent thrashing
_RESTART_COOLDOWN_SECONDS = 10

# Max consecutive crashes before giving up
_MAX_CRASH_COUNT = 5


class ManagedService:
    """A single managed subprocess service."""

    __slots__ = (
        "name", "command", "cwd", "env", "restart_policy",
        "process", "pgid", "crash_count", "last_start_time", "enabled", "caller_key",
    )

    def __init__(
        self,
        name: str,
        command: list[str],
        cwd: str,
        env: Optional[dict] = None,
        restart_policy: str = "always",
        enabled: bool = True,
    ):
        self.name = name
        self.command = command
        self.cwd = cwd
        self.env = env
        self.restart_policy = restart_policy  # "always" | "never"
        self.enabled = enabled
        self.process: Optional[subprocess.Popen] = None
        self.pgid: Optional[int] = None  # Process group ID for tree-kill
        self.crash_count = 0
        self.last_start_time: float = 0
        self.caller_key: Optional[str] = None  # this process's SWARM_CALLER_KEY

    @property
    def is_running(self) -> bool:
        return self.process is not None and self.process.poll() is None

    @property
    def pid(self) -> Optional[int]:
        return self.process.pid if self.process else None

    def to_status(self) -> dict:
        return {
            "name": self.name,
            "enabled": self.enabled,
            "running": self.is_running,
            "pid": self.pid,
            "crash_count": self.crash_count,
            "restart_policy": self.restart_policy,
            "uptime_seconds": (
                round(time.monotonic() - self.last_start_time)
                if self.is_running else 0
            ),
        }


class ServiceManager:
    """Manages subsidiary service subprocesses.

    Discovers services from ``{workspace}/Services/*/service.json``,
    starts them after the backend is ready, monitors health, and
    stops them on shutdown.
    """

    def __init__(self) -> None:
        self._services: list[ManagedService] = []
        self._monitor_task: Optional[asyncio.Task] = None
        self._running = False
        self._backend_port: Optional[int] = None
        self._wrote_port_file = False

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    async def start_all(self, workspace_path: str, backend_port: int, *,
                        owns_data_dir: bool = False) -> None:
        """Discover and start all enabled services.

        Args:
            workspace_path: Path to SwarmWS (e.g. ``~/.swarm-ai/SwarmWS``)
            backend_port: The port the backend is listening on
            owns_data_dir: True only for the backend that wrote ``backend.json``
                (``main.write_backend_json`` returned True). Any other backend (a
                probe, an accidental second launch) starts no service (a second
                Slack bot on the same token) and leaves the owner's ``backend.port``
                alone. The default is False, so a caller that does not say does
                neither.
        """
        self._backend_port = backend_port
        if not owns_data_dir:
            logger.info("Not the backend that owns backend.json: no managed services, "
                        "backend.port left to the owner")
            return
        self._wrote_port_file = self._write_port_file(backend_port)

        # Discover services
        services_dir = Path(workspace_path) / "Services"
        if not services_dir.is_dir():
            logger.info("No Services/ directory — skipping service discovery")
            return

        # OFF-LOOP (run_a1f4c2d8): the Services/ scan is a directory listing on the
        # startup path. One hop for the listing; the per-service config parse below
        # already has its own error handling and stays where it is.
        service_dirs = await asyncio.to_thread(lambda: sorted(services_dir.iterdir()))
        for service_dir in service_dirs:
            config_file = service_dir / "service.json"
            if not config_file.is_file():
                continue
            try:
                svc = self._load_service(config_file)
                if svc:
                    self._services.append(svc)
            except Exception as exc:
                logger.warning(
                    "Failed to load service from %s: %s", config_file, exc
                )

        if not self._services:
            logger.info("No services discovered")
            return

        # Start each enabled service
        for svc in self._services:
            if svc.enabled:
                self._start_service(svc)

        started = [s.name for s in self._services if s.is_running]
        skipped = [s.name for s in self._services if not s.enabled]
        logger.info(
            "Services started: %s%s",
            started or "(none)",
            f" | skipped (disabled): {skipped}" if skipped else "",
        )

        # Start health monitor
        self._running = True
        self._monitor_task = asyncio.create_task(self._health_monitor())

    async def stop_all(self, *, still_owner: bool = True) -> None:
        """Stop all running services and clean up.

        ``backend.port`` is removed only if this manager wrote it AND
        ``still_owner`` (the caller re-checked that ``backend.json`` still names this
        process): after a restart overlap the new owner has written its own file,
        which the old process must not delete.
        """
        self._running = False

        # Cancel health monitor
        if self._monitor_task and not self._monitor_task.done():
            self._monitor_task.cancel()
            try:
                await self._monitor_task
            except asyncio.CancelledError:
                pass

        # Stop services in reverse order
        for svc in reversed(self._services):
            self._stop_service(svc)

        self._services.clear()
        if self._wrote_port_file and still_owner:
            # only the file this manager wrote, while it is still ours
            self._remove_port_file()
            self._wrote_port_file = False
            logger.info("All services stopped, port file removed")
        else:
            logger.info("All services stopped (port file not ours, left in place)")

    def get_status(self) -> list[dict]:
        """Return status of all managed services."""
        return [svc.to_status() for svc in self._services]

    # ------------------------------------------------------------------
    # Service discovery
    # ------------------------------------------------------------------

    def _load_service(self, config_path: Path) -> Optional[ManagedService]:
        """Load a service definition from service.json.

        Expected format::

            {
                "name": "my-service",
                "command": ["./venv/bin/python", "service.py"],
                "enabled": true,
                "restart_policy": "always"
            }
        """
        with open(config_path) as f:
            config = json.load(f)

        name = config.get("name")
        command = config.get("command")
        if not name or not command:
            logger.warning("service.json missing name/command: %s", config_path)
            return None

        enabled = config.get("enabled", True)
        restart_policy = config.get("restart_policy", "always")
        cwd = str(config_path.parent)

        # Build environment: inherit current env + add backend port
        env = dict(os.environ)
        env["SWARM_BACKEND_PORT"] = str(self._backend_port or "")
        env["SWARM_BACKEND_URL"] = (
            f"http://127.0.0.1:{self._backend_port}"
            if self._backend_port else ""
        )
        # Merge any custom env from service.json
        for k, v in config.get("env", {}).items():
            env[k] = str(v)

        return ManagedService(
            name=name,
            command=command,
            cwd=cwd,
            env=env,
            restart_policy=restart_policy,
            enabled=enabled,
        )

    # ------------------------------------------------------------------
    # Subprocess lifecycle
    # ------------------------------------------------------------------

    def _start_service(self, svc: ManagedService) -> bool:
        """Start a single service subprocess. Returns True on success."""
        if svc.is_running:
            return True

        # Cooldown check
        elapsed = time.monotonic() - svc.last_start_time
        if elapsed < _RESTART_COOLDOWN_SECONDS and svc.crash_count > 0:
            logger.debug(
                "Service %s in cooldown (%.0fs since last start)",
                svc.name, elapsed,
            )
            return False

        self._revoke_key(svc)  # a key of a previous process of this service
        try:
            log_dir = Path(svc.cwd) / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            stdout_log = open(log_dir / "managed-stdout.log", "a")
            stderr_log = open(log_dir / "managed-stderr.log", "a")

            env = dict(svc.env if svc.env is not None else os.environ)
            svc.caller_key = caller_identity.issue_job(f"service:{svc.name}")
            env[caller_identity.ENV] = svc.caller_key
            svc.process = subprocess.Popen(
                svc.command,
                cwd=svc.cwd,
                env=env,
                stdout=stdout_log,
                stderr=stderr_log,
                # Start in new process group so SIGTERM doesn't propagate
                # from parent to child unexpectedly
                preexec_fn=os.setpgrp if sys.platform != "win32" else None,
            )
            svc.last_start_time = time.monotonic()
            # Track pgid for clean tree-kill on shutdown (G4 fix).
            # setpgrp makes the child its own group leader, so pgid == pid.
            svc.pgid = svc.process.pid if sys.platform != "win32" else None
            logger.info(
                "Started service %s (pid=%d, pgid=%s, cmd=%s)",
                svc.name, svc.process.pid, svc.pgid, " ".join(svc.command),
            )
            return True

        except Exception as exc:
            logger.error("Failed to start service %s: %s", svc.name, exc)
            self._revoke_key(svc)
            svc.crash_count += 1
            return False

    @staticmethod
    def _revoke_key(svc: ManagedService) -> None:
        """The caller key of *svc*'s last process stops being valid."""
        if svc.caller_key:
            caller_identity.revoke(svc.caller_key)
            svc.caller_key = None

    def _stop_service(self, svc: ManagedService) -> None:
        """Stop a service with SIGTERM to process group, fallback to SIGKILL; its caller
        key is revoked either way."""
        if not svc.process or not svc.is_running:
            self._revoke_key(svc)
            return

        pid = svc.process.pid
        pgid = getattr(svc, "pgid", None)
        try:
            # Kill entire process group if available (catches forked children)
            if pgid is not None:
                try:
                    os.killpg(pgid, signal.SIGTERM)
                except (ProcessLookupError, PermissionError):
                    svc.process.terminate()  # fallback to direct SIGTERM
            else:
                svc.process.terminate()  # SIGTERM
            try:
                svc.process.wait(timeout=_SHUTDOWN_GRACE_SECONDS)
                logger.info("Service %s (pid=%d) stopped gracefully", svc.name, pid)
            except subprocess.TimeoutExpired:
                # SIGKILL the entire group to prevent orphans
                if pgid is not None:
                    try:
                        os.killpg(pgid, signal.SIGKILL)
                    except (ProcessLookupError, PermissionError):
                        svc.process.kill()
                else:
                    svc.process.kill()  # SIGKILL
                svc.process.wait(timeout=2)
                logger.warning(
                    "Service %s (pid=%d) killed after %ds grace period",
                    svc.name, pid, _SHUTDOWN_GRACE_SECONDS,
                )
        except ProcessLookupError:
            pass  # Already dead
        except Exception as exc:
            logger.error("Error stopping service %s: %s", svc.name, exc)
        finally:
            svc.process = None
            self._revoke_key(svc)

    # ------------------------------------------------------------------
    # Health monitor
    # ------------------------------------------------------------------

    async def _health_monitor(self) -> None:
        """Background loop that restarts crashed services."""
        while self._running:
            try:
                await asyncio.sleep(_HEALTH_CHECK_INTERVAL)
            except asyncio.CancelledError:
                return

            for svc in self._services:
                if svc.process is not None and not svc.is_running:
                    self._revoke_key(svc)  # its process has ended, whatever the policy
                if not svc.enabled or svc.restart_policy != "always":
                    continue

                if not svc.is_running and svc.process is not None:
                    # Process was started but has exited
                    exit_code = svc.process.returncode
                    svc.process = None
                    svc.crash_count += 1

                    if svc.crash_count >= _MAX_CRASH_COUNT:
                        logger.error(
                            "Service %s crashed %d times (exit=%s), "
                            "giving up — manual restart required",
                            svc.name, svc.crash_count, exit_code,
                        )
                        svc.enabled = False
                        continue

                    logger.warning(
                        "Service %s exited (code=%s, crash #%d/%d), restarting...",
                        svc.name, exit_code, svc.crash_count, _MAX_CRASH_COUNT,
                    )
                    self._start_service(svc)

    # ------------------------------------------------------------------
    # Port file
    # ------------------------------------------------------------------

    @staticmethod
    def _write_port_file(port: int) -> bool:
        """Write backend port to a well-known file for service discovery; True if written."""
        try:
            PORT_FILE.parent.mkdir(parents=True, exist_ok=True)
            PORT_FILE.write_text(str(port))
            logger.info("Wrote backend port %d to %s", port, PORT_FILE)
            return True
        except Exception as exc:
            logger.warning("Failed to write port file: %s", exc)
            return False

    @staticmethod
    def _remove_port_file() -> None:
        """Remove port file on shutdown."""
        try:
            PORT_FILE.unlink(missing_ok=True)
        except Exception:
            pass


# Module-level singleton
service_manager = ServiceManager()
