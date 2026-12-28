"""A Host and a Hive on this machine for the ``swarm_out exec`` tests.

``Hive``: a process of its own (this file run as a script) serving the real Hive routes behind
the real Hive login, with its own data directory and workspace. ``Host``: the real Swarm Out
routes in a thread of the test process, whose one SSH machine is that Hive (the tunnel is the
only part that is not real: its local port is a ``Wire``, a TCP relay a test can cut). The
command itself is run as a process, as an agent's shell runs it.
"""
from __future__ import annotations

import asyncio
import contextlib
import os
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
URL = "https://github.com/acme/lib.git"
USER, WORD = "admin", "exec-pair-test"


def git(cwd, *args, env=None) -> str:
    return subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@t", *args], cwd=str(cwd),
                          capture_output=True, text=True, check=True, env=env).stdout.strip()


def make_checkout(tmp: Path) -> tuple[Path, Path]:
    """(a clone of a bare remote that stands for URL, the git config that says so)."""
    remote, conf, repo = tmp / "remote.git", tmp / "gitconfig", tmp / "checkout"
    git(tmp, "init", "-q", "--bare", "-b", "main", str(remote))
    conf.write_text(f'[url "{remote}"]\n\tinsteadOf = {URL}\n')
    env = {**os.environ, "GIT_CONFIG_GLOBAL": str(conf)}
    git(tmp, "clone", "-q", URL, str(repo), env=env)
    git(repo, "checkout", "-q", "-b", "main")
    (repo / "sub").mkdir()
    (repo / "tracked.txt").write_text("committed\n")
    (repo / "sub" / "here.txt").write_text("sub\n")
    (repo / ".gitignore").write_text("ignored.txt\nbuild/\n")
    git(repo, "add", "-A")
    git(repo, "commit", "-qm", "one")
    git(repo, "push", "-q", "origin", "main", env=env)
    return repo, conf


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def wait_port(port: int, seconds: float = 30) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        try:
            socket.create_connection(("127.0.0.1", port), 0.5).close()
            return
        except OSError:
            time.sleep(0.05)
    raise AssertionError(f"nothing listens on {port}")


class Wire:
    """A TCP relay to *target*: ``cut`` drops every connection and refuses new ones."""

    def __init__(self, target: int):
        self.target, self.port, self.up = target, free_port(), True
        self._socks: set[socket.socket] = set()
        self._srv = socket.create_server(("127.0.0.1", self.port))
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self):
        while True:
            try:
                a, _ = self._srv.accept()
            except OSError:
                return
            if not self.up:
                a.close()
                continue
            try:
                b = socket.create_connection(("127.0.0.1", self.target), 5)
            except OSError:
                a.close()
                continue
            self._socks |= {a, b}
            for x, y in ((a, b), (b, a)):
                threading.Thread(target=self._pump, args=(x, y), daemon=True).start()

    @staticmethod
    def _pump(x, y):
        try:
            while data := x.recv(65536):
                y.sendall(data)
        except OSError:
            pass
        for s in (x, y):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass

    def cut(self):
        self.up = False
        for s in list(self._socks):
            try:
                s.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self._socks.discard(s)

    def mend(self):
        self.up = True

    def close(self):
        self.cut()
        self._srv.close()


class Hive:
    def __init__(self, tmp: Path, conf: Path, **env: str):
        self.data, self.port = tmp / "hive-data", free_port()
        self.ws = self.data / "SwarmWS"
        self.ws.mkdir(parents=True, exist_ok=True)
        self.env = {**os.environ, "SWARMAI_MODE": "hive", "SWARM_DATA_DIR": str(self.data), "PYTHONPATH": str(BACKEND),
                    "SWARM_WORKSPACE": str(self.ws), "EXEC_PAIR_GITCONFIG": str(conf), "HIVE_USER": USER,
                    "EXEC_PAIR_PORT": str(self.port), "GIT_CONFIG_GLOBAL": str(conf), **env}
        self.start()

    def start(self):
        self.proc = subprocess.Popen([sys.executable, __file__], cwd=str(BACKEND), env=self.env)
        wait_port(self.port)

    def kill(self):
        self.proc.kill()
        self.proc.wait()

    def stop(self):
        self.proc.terminate()
        try:
            self.proc.wait(15)
        except subprocess.TimeoutExpired:
            self.kill()

    def worktrees(self) -> list[str]:
        d = self.ws / "Hive" / "work"
        return sorted(os.listdir(d)) if d.is_dir() else []


class Host:
    """The Swarm Out routes on a port, in a thread with a loop of its own."""

    def __init__(self):
        self.port = free_port()
        self.start()

    def start(self):
        import uvicorn
        from fastapi import FastAPI, Request
        from fastapi.responses import JSONResponse

        from core import caller_identity, swarm_exec
        from middleware.caller_identity import CallerIdentityMiddleware
        from routers.swarm_out import router

        @contextlib.asynccontextmanager
        async def lifespan(_app):
            swarm_exec.resume()
            yield
            tasks = list(swarm_exec._TASKS)
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
        app = FastAPI(lifespan=lifespan)

        @app.exception_handler(caller_identity.CallerRefused)
        async def refused(_r: Request, exc):
            return JSONResponse({"detail": str(exc)}, 403)
        app.add_middleware(CallerIdentityMiddleware)
        app.include_router(router, prefix="/api/swarm-out")
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=self.port, log_level="warning",
                                                    timeout_graceful_shutdown=1))
        self.server.install_signal_handlers = lambda: None
        self.thread = threading.Thread(target=self.server.run, daemon=True)
        self.thread.start()
        wait_port(self.port)

    def stop(self):
        self.server.should_exit = True
        self.thread.join(20)


class Cli:
    """``swarm_out exec`` as a process; ``line()`` is the next line it printed."""

    def __init__(self, cwd: Path, *args: str, env: dict):
        self.p = subprocess.Popen([sys.executable, "-m", "scripts.swarm_out", "exec", *args], cwd=str(cwd), env=env,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.err: list[str] = []
        self._t = threading.Thread(target=self._drain, daemon=True)
        self._t.start()

    def _drain(self):
        for raw in self.p.stderr:
            self.err.append(raw.decode("utf-8", "replace").rstrip("\n"))

    def id(self, seconds: float = 40) -> str:
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            for x in self.err:
                if x.startswith("exec: ex_"):
                    return x.split()[1]
            if self.p.poll() is not None:
                break
            time.sleep(0.02)
        raise AssertionError(f"no exec started: {self.err}")

    def line(self) -> str:
        return self.p.stdout.readline().decode()

    def end(self, seconds: float = 60) -> tuple[int, bytes, list[str]]:
        out = self.p.stdout.read()
        code = self.p.wait(seconds)
        self._t.join(5)
        return code, out, self.err


def _serve() -> None:
    import bcrypt
    os.environ["HIVE_PASS_HASH"] = bcrypt.hashpw(WORD.encode(), bcrypt.gensalt(4)).decode()
    os.environ["HIVE_ONLY_FOR_THE_DAEMON"] = "a daemon credential"
    import uvicorn
    from fastapi import FastAPI, Request
    from fastapi.responses import JSONResponse

    from core import caller_identity, exec_wire, hive_exec, hive_workspace, process_group
    from middleware.caller_identity import CallerIdentityMiddleware
    from middleware.hive_auth import HiveAuthMiddleware
    from routers.hive_brains import router
    from utils.backend_bin import export_backend_bin
    export_backend_bin()
    hive_workspace.GLOBAL_CONFIG = os.environ["EXEC_PAIR_GITCONFIG"]
    exec_wire.MAX_LOG_BYTES = int(os.environ.get("EXEC_PAIR_LOG", exec_wire.MAX_LOG_BYTES))
    process_group.enable_ledger(hive_workspace._state() / "groups.json")
    process_group.sweep_ledgers(hive_workspace._state() / "groups.json")
    hive_exec.recover()
    app = FastAPI()

    @app.exception_handler(caller_identity.CallerRefused)
    async def refused(_r: Request, exc):
        return JSONResponse({"detail": str(exc)}, 403)

    @app.get("/api/chat/sessions/admission-state")
    async def admission():
        return {"streaming_count": 0, "saturated": False, "memory_percent": 10.0, "work_orders": True,
                "fixed_reserved": True, "zero_touch": True, "max_repos": 10}
    if os.environ.get("EXEC_PAIR_OLD"):
        router.routes[:] = [r for r in router.routes if not r.path.startswith("/exec")]
    app.include_router(router, prefix="/api/hive")
    app.add_middleware(CallerIdentityMiddleware)
    app.add_middleware(HiveAuthMiddleware)
    uvicorn.run(app, host="127.0.0.1", port=int(os.environ["EXEC_PAIR_PORT"]), log_level="warning",
                timeout_graceful_shutdown=1)


if __name__ == "__main__":
    _serve()
