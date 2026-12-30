"""``swarm_out exec`` on the Host: one command on a Hive, on this checkout as it is now.

``start`` takes a snapshot of the checkout (core/checkout_snapshot: nothing in it changes),
packs it as a dispatch packs a commit (core/repo_ship), places it (``swarm_out._place``: the
person's own SSH machine with room, then a running EC2 Hive; Elastic Workers and a stopped
Hive never, ``_unfit``), sends the bundle and asks the Hive to run the argv (core/hive_exec).

From then on a task of this daemon follows the command (``_follow``): it asks the Hive for the
output past what it has, and writes it to the log here. The log's length is the place it goes
on from, so a dropped connection, a restarted tunnel or a restarted daemon (``resume``)
neither loses nor repeats a byte, and the CLI reads this log the same way. When the command
ended it copies the files asked for, has the Hive drop its record, and writes one row to
``execs.jsonl``.

State, under ``swarm_out``'s state directory: ``exec/<id>/`` (``state.json``, ``output.log``,
``files/``; kept KEEP_S after the end) and ``execs.jsonl``, one line per exec: ``id``, ``at``,
``ended_at``, ``hive``, ``location_id``, ``carrier``, ``repo``, ``command`` (its first words),
``session``, ``outcome``, ``exit_code``, ``seconds`` (what the command ran). Read by
core/placement_measure.

What the Hive answers is data: its numbers and names are checked, its files are matched to the
paths asked for by their place in the list, never by a path it names.

- ``start(...)`` / ``output(id, offset, wait)`` / ``stop(id)`` / ``resume()``
- ``running_at(location_id, name)`` — how many run there now (``swarm_out.in_flight_at``)
- ``ended_rows()`` — the rows of ``execs.jsonl``
"""
from __future__ import annotations

import asyncio
import base64
import json
import logging
import os
import re
import shutil
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Optional

import httpx

from core import checkout_snapshot, exec_wire as wire, repo_ship, swarm_out, task_repos
from core.carriers import registry
from core.carriers.base import (AGENTCORE, TIER_COLD, TIER_ELASTIC, LocationUnavailable, Needs, Offer, RunHandle)

logger = logging.getLogger(__name__)

KEEP_S = 14 * 24 * 3600
#: a Hive that has not answered for this long, past the command's cap, is not asked again
LOST_AFTER_S = 1800
_RETRY_S = (0.5, 1, 2, 5, 10, 15)
_FILE_TRIES = 4

#: execs followed now: id -> where they run
_RUNNING: dict[str, RunHandle] = {}
_NAMES: dict[str, str] = {}
_ROWS: dict[str, dict[str, Any]] = {}
_TASKS: set[asyncio.Task] = set()


class _Unanswered(Exception):
    """The Hive answered with an error that may pass."""


@dataclass
class _Packed:
    name: str
    url: str
    ref: str
    sha: str
    cwd: str
    private: tuple[str, ...]
    left_out: tuple[str, ...]
    bundle: Optional[Path]
    size: int


def _root() -> Path:
    return swarm_out._state_dir() / "exec"


def _dir(exec_id: str) -> Path:
    if not wire.EXEC_ID_RE.fullmatch(exec_id or ""):
        raise swarm_out.SwarmOutError("not an exec id")
    return _root() / exec_id


def running_at(location_id: str, name: Optional[str] = None) -> int:
    return sum(1 for i, h in _RUNNING.items() if h.location_id == location_id or (name and _NAMES.get(i) == name))


# ── what goes ────────────────────────────────────────────────────────────────────────

def _config(root: Path, *args: str) -> str:
    try:
        return repo_ship._git(root, "config", *args).strip()
    except repo_ship.ShipError:
        return ""


def _remote_url(root: Path, branch: str) -> str:
    """The URL a Hive clones: the branch's own remote, else ``origin``, else the only one."""
    names = [k[len("remote."):-len(".url")] for k in _config(root, "--name-only", "--get-regexp",
                                                             r"^remote\..*\.url$").splitlines()]
    own = _config(root, "--get", f"branch.{branch}.remote") if branch else ""
    name = next((n for n in (own, "origin", *(names if len(names) == 1 else ())) if n and n in names), None)
    if name is None:
        raise swarm_out.SwarmOutError(f"{root.name} has no remote a Hive can clone")
    return _without_credential(_config(root, "--get", f"remote.{name}.url").splitlines()[0])


def _without_credential(url: str) -> str:
    """*url* without a password or token in it, whatever its scheme (an ssh address keeps its
    user name): it is sent, and quoted when it is refused."""
    m = re.fullmatch(r"([a-z][a-z0-9+.-]*)://([^/\s]*)@(.*)", url.strip(), re.I | re.S)
    if m is None:
        return url.strip()
    user = m.group(2).split(":", 1)[0] + "@" if m.group(1).lower() == "ssh" else ""
    return f"{m.group(1)}://{user}{m.group(3)}"


def _pack(path: Path) -> _Packed:
    """The checkout *path* is in, as it is now, as a bundle. Blocking (git)."""
    root, cwd = checkout_snapshot.toplevel(path)
    branch = ""
    try:
        branch = repo_ship._git(root, "symbolic-ref", "--quiet", "--short", "HEAD").strip()
    except repo_ship.ShipError:
        pass                                          # a detached HEAD: its commit is what counts
    url = _remote_url(root, branch)
    private = _private(root, url)
    snap = checkout_snapshot.take(root)
    try:
        # the branch only names the bundle there; one the wire does not take goes as HEAD's
        ref = branch
        try:
            task_repos.parse([{"url": url, "ref": branch or "detached", "sha": snap.sha}])
        except task_repos.TaskRepoError:
            ref = "detached"
        parsed = task_repos.parse([{"url": url, "ref": ref or "detached", "sha": snap.sha}])[0]
        bundle, _base, size = repo_ship.pack(root, url, branch or "HEAD", snap.sha, pinned=True,
                                             objects=snap.objects, parent=snap.head)
    finally:
        snap.remove()
    name = re.sub(r"[^A-Za-z0-9._-]", "-", root.name).lstrip(".-_")[:60] or "repo"
    return _Packed(name, parsed["url"], str(parsed["ref"]), snap.sha, cwd, private, snap.left_out, bundle, size)


def _bound_at(b: Any) -> str:
    """Where the binding *b*'s checkout is: the clone the product made of it, or the person's
    own checkout it names."""
    from core.ddd_bindings import binding_worktree
    try:
        return os.path.realpath(binding_worktree(b))
    except ValueError:                                # outside the bindings root: the person's own
        return os.path.realpath(os.path.expanduser(b.worktree or b.repo))


def _private(root: Path, url: str) -> tuple[str, ...]:
    """Why only a machine on the private network may have it: a Brain binds this repository
    ``kind: internal`` (what keeps a dispatched task off every other Hive, core/task_spec
    ``private_needs``), a project that binds it is kept at a level such a Hive does not take
    (core/content_level), or its code host is one of a deployment's own. When a Brain's bindings
    or the code host profiles cannot be read, that cannot be ruled out, so it holds too: this
    sends whatever checkout it is run in."""
    from config import get_swarmws
    from core import code_host_profiles, content_level
    from core.ddd_bindings import load_bindings
    ws = Path(get_swarmws())
    try:
        main = Path(repo_ship._git(root, "rev-parse", "--path-format=absolute", "--git-common-dir").strip()).parent
        mine = {os.path.realpath(root), os.path.realpath(main)}       # a linked worktree is its main checkout's
    except repo_ship.ShipError:
        mine = {os.path.realpath(root)}
    unknown: tuple[str, ...] = ()
    above: tuple[str, ...] = ()
    for f in sorted((ws / "Projects").glob("*/bindings.yaml")):
        try:
            bindings = load_bindings(f).bindings
        except Exception as exc:  # noqa: BLE001 -- the others may still say what it is
            logger.warning("swarm_exec: %s unreadable (%s)", f.parent.name, type(exc).__name__)
            unknown = (f"whether it is an internal repository is not known (Projects/{f.parent.name}/bindings.yaml "
                       "cannot be read)",)
            continue
        for b in bindings:
            if not (task_repos._same_repo(_without_credential(b.clone), url) or _bound_at(b) in mine):
                continue
            if b.kind == "internal":
                return ("it is an internal repository",)
            level = content_level.of_project(ws, f.parent.name)
            if not content_level.may_go(level, content_level.CLOUD):
                above = (f"it belongs to {f.parent.name}, which is {level}",)
    try:
        if code_host_profiles.for_origin(url) is not None:
            return ("its code host is a private one",)
    except code_host_profiles.ProfileError as exc:
        logger.warning("swarm_exec: code host profiles unreadable (%s)", type(exc).__name__)
        return ("whether its code host is a private one is not known (the code host profiles cannot be read)",)
    return above or unknown


#: a word of a command that says what it does: a subcommand, or a relative path of a file
_PLAIN_WORD = re.compile(r"[a-z][a-z:_-]{0,30}|[\w-][\w./-]{0,60}\.[A-Za-z]{1,5}")
#: a subcommand that is given a credential
_SIGNS_IN = re.compile(r"log-?in|sign|auth|pass|token|secret|key|cred", re.I)


def first_words(argv: list[str]) -> str:
    """The command's first words for the record: its program, then the subcommands and file
    paths that follow. It stops with ``…`` where a credential can come next: at an option
    without ``=`` and after a word like ``login``; an ``=`` keeps its name only."""
    program = argv[0].replace("\\", "/").rsplit("/", 1)[-1]
    out = [program if re.fullmatch(r"[\w.+-]{1,40}", program) else "…"]
    for w in argv[1:4]:
        name = re.match(r"(--?[A-Za-z][a-z-]{0,30}|[A-Za-z_]\w*)=", w)
        if name:
            out.append(name.group(1) + "=…")
        elif w.startswith("-"):
            # a long option by its name; of a short one the letter: -u<value>
            out += [w if re.fullmatch(r"--[a-z-]{0,30}", w) else w[:2], "…"]
            break
        elif not _PLAIN_WORD.fullmatch(w):
            out.append("…")
        elif _SIGNS_IN.search(w):
            out += [w, "…"]
            break
        else:
            out.append(w)
    return " ".join(out)


# ── where ────────────────────────────────────────────────────────────────────────────

_ELASTIC = ("Elastic Workers start a new machine without a clone for every run, which takes longer than one check: "
            "dispatch a task there instead")


def _unfit(o: Offer) -> Optional[str]:
    if o.tier == TIER_ELASTIC:
        return _ELASTIC
    if o.tier == TIER_COLD:
        return f"stopped (start it with `swarm_out start-hive --hive {o.name}`)"
    return None


def _refused(placement: Any, named: Optional[str], words: tuple, private: tuple = ()) -> swarm_out.SwarmOutError:
    why = "; ".join(f"{n}: {w}" for n, w in (*placement.tried, *words) if w != "not_named")
    if not why:
        why = f"{named} takes no work now" if named else "no machine of yours is running"
    only = f", and {private[0]}: only a machine on the private network may have it" if private else ""
    return swarm_out.SwarmOutError(f"no Hive can run this now ({why}{only}); nothing was run")


async def start(repo: str, argv: Any, hive: Optional[str], seconds: Any, fetch: list[str],
                session: Optional[str]) -> dict[str, Any]:
    """Send the checkout and start the command. SwarmOutError (safe to show) when it cannot;
    nothing runs then."""
    try:
        argv, seconds = wire.check_argv(argv), wire.check_seconds(seconds)
    except wire.ExecError as exc:
        raise swarm_out.SwarmOutError(str(exc)) from None
    if not os.path.isabs(repo):
        raise swarm_out.SwarmOutError("name the checkout by its absolute path")
    deadline = swarm_out._Deadline(swarm_out.DISPATCH_DEADLINE_S)
    exec_id = wire.new_id()
    try:
        packed = await asyncio.to_thread(_pack, Path(repo))
    except (repo_ship.ShipError, task_repos.TaskRepoError) as exc:
        raise swarm_out.SwarmOutError(f"{exc}; nothing was sent") from None
    try:
        try:
            wanted = wire.check_fetch([wire.from_dir(packed.cwd, p) for p in fetch])
        except wire.ExecError as exc:
            raise swarm_out.SwarmOutError(f"{exc}; nothing was sent") from None
        hive = await swarm_out._named_hive(hive)
        needs = Needs(private=packed.private, named=hive, repos=1)
        with swarm_out._Placed() as mark:
            handle, inst = await _open(needs, hive, deadline, mark, exec_id)
            await _send(inst, packed, deadline)
            row = {"id": exec_id, "at": time.time(), "hive": inst["name"], "alias": inst.get("alias") or None,
                   "location_id": handle.location_id, "carrier": handle.carrier, "repo": packed.name,
                   "command": first_words(argv), "session": session, "cap_s": seconds, "fetch": wanted,
                   "handle": handle.to_row(), "state": "preparing", "outcome": None, "exit_code": None,
                   "reason": None, "note": None, "seconds": None, "files": [], "ended_at": None,
                   "left_out": list(packed.left_out)[:50], "log": str(_dir(exec_id) / "output.log")}
            # recorded before the Hive is asked: a command that may run there is always one
            # --attach and --stop can name
            await asyncio.to_thread(_make, row)
            try:
                await _ask(inst, exec_id, packed, argv, seconds, wanted)
            except swarm_out.SwarmOutError:
                await asyncio.to_thread(shutil.rmtree, _dir(exec_id), True)      # refused: it does not run
                raise
            except BaseException:
                _follow_soon(row, handle)                                        # it may
                raise
        # nothing awaited between the placement's mark and this one: always counted, never twice
        _follow_soon(row, handle)
    finally:
        if packed.bundle is not None:
            await asyncio.to_thread(packed.bundle.unlink, missing_ok=True)
    return _shown(row)


async def _open(needs: Needs, named: Optional[str], deadline: Any, mark: Any,
                exec_id: str) -> tuple[RunHandle, dict[str, Any]]:
    from core.carriers.placement import open_with_failover
    from core.carriers.ssh import skipped_words
    if named:
        # opening a named machine that is stopped would start it; one command never does
        row, _acct = await swarm_out._row_and_account(named)
        if row.get("carrier") == AGENTCORE:
            raise swarm_out.SwarmOutError(f"{_ELASTIC}; nothing was run")
        if row.get("status") != "running":
            hint = (f"; start it with `swarm_out start-hive --hive {row.get('name')}`"
                    if row.get("status") == "stopped" else "")
            raise swarm_out.SwarmOutError(f"Hive {row.get('name')} is {row.get('status')}, not running{hint}; "
                                          "nothing was run")
    placement = await swarm_out._place(needs, deadline, _unfit)
    if placement.offer is None:
        raise _refused(placement, named, await skipped_words(placement.skipped), needs.private)
    try:
        handle, placement = await open_with_failover(
            placement, lambda o: swarm_out._open(o, exec_id, needs, deadline, mark, []), deadline.left)
    except LocationUnavailable as exc:
        placement = getattr(exc, "placement", placement)
        raise _refused(placement, named, await skipped_words(placement.skipped), needs.private) from None
    inst = await registry.carrier(handle.carrier).connect(handle)
    try:
        async with registry.client_for(inst, swarm_out.PROBE_TIMEOUT_S) as c:
            r = await c.get("/api/hive/exec")
        knows = r.status_code == 200 and r.json().get("exec") is True
    except (httpx.HTTPError, ValueError, AttributeError) as exc:
        raise swarm_out.SwarmOutError(f"Hive {inst['name']} did not answer ({type(exc).__name__}); nothing was sent") \
            from None
    if not knows:
        raise swarm_out.SwarmOutError(
            f"Hive {inst['name']}'s version cannot run a single command yet: update it with "
            f"`swarm_out update-hive --hive {inst['name']}`")
    return handle, inst


async def _send(inst: dict[str, Any], packed: _Packed, deadline: Any) -> None:
    if packed.bundle is None:
        return                                        # the remote has the commit: the Hive fetches it
    r = {"url": packed.url, "ref": packed.ref, "sha": packed.sha, "name": packed.name}
    status, detail = await swarm_out._within(
        deadline, f"sending {packed.name} to Hive {inst['name']}", swarm_out.SHIP_TIMEOUT_S,
        lambda: swarm_out._put_repo(inst, r, packed.bundle, packed.size))
    if status != 200:
        raise swarm_out.SwarmOutError(f"Hive {inst['name']} did not take {packed.name} ({status}: {detail}); "
                                      "nothing was run")


async def _ask(inst: dict[str, Any], exec_id: str, packed: _Packed, argv: list[str], seconds: int,
               fetch: list[str]) -> None:
    body = {"id": exec_id, "repo": {"name": packed.name, "url": packed.url, "ref": packed.ref, "sha": packed.sha},
            "argv": argv, "cwd": packed.cwd, "seconds": seconds, "fetch": fetch}
    try:
        async with registry.client_for(inst, swarm_out.HTTP_TIMEOUT_S) as c:
            r = await c.post("/api/hive/exec", json=body)
    except httpx.HTTPError as exc:
        # it may have started: following it says so, or that the Hive knows nothing of it
        logger.warning("swarm_exec: no answer to the start of %s (%s)", exec_id, type(exc).__name__)
        return
    if r.status_code >= 500:
        # what stands before the Hive (CloudFront, a tunnel) answers so too, after the Hive
        # took it: no refusal either
        logger.warning("swarm_exec: the start of %s was answered %s", exec_id, r.status_code)
        return
    if r.status_code != 200:
        detail = ""
        try:
            detail = _line((r.json() or {}).get("detail"), 300) or ""
        except (ValueError, AttributeError):
            pass
        raise swarm_out.SwarmOutError(f"Hive {inst['name']} did not start the command (HTTP {r.status_code}"
                                      f"{': ' + detail if detail else ''})")


# ── following it ─────────────────────────────────────────────────────────────────────

def _make(row: dict[str, Any]) -> None:
    _prune()
    d = _dir(row["id"])
    d.mkdir(parents=True)
    (d / "output.log").touch()
    _save(row)


def _save(row: dict[str, Any]) -> None:
    f = _dir(row["id"]) / "state.json"
    tmp = f.with_name(".state.tmp")
    tmp.write_text(json.dumps(row, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, f)


def _stored(exec_id: str) -> Optional[dict[str, Any]]:
    try:
        d = json.loads((_dir(exec_id) / "state.json").read_text(encoding="utf-8"))
        return d if isinstance(d, dict) else None
    except (OSError, ValueError):
        return None


def _prune() -> None:
    try:
        names = [n for n in os.listdir(_root()) if wire.EXEC_ID_RE.fullmatch(n)]
    except OSError:
        return
    for n in names:
        at = (_stored(n) or {}).get("ended_at")
        if isinstance(at, (int, float)) and time.time() - at > KEEP_S:
            shutil.rmtree(_root() / n, ignore_errors=True)


def _follow_soon(row: dict[str, Any], handle: RunHandle) -> None:
    _RUNNING[row["id"]], _NAMES[row["id"]], _ROWS[row["id"]] = handle, row["hive"], row
    task = asyncio.create_task(_follow(row, handle), name=f"swarm-exec-{row['id']}")
    _TASKS.add(task)
    task.add_done_callback(_TASKS.discard)


def resume() -> int:
    """Follow again what an earlier process of this daemon was following; how many. Called
    on the event loop."""
    n = 0
    try:
        names = [x for x in os.listdir(_root()) if wire.EXEC_ID_RE.fullmatch(x)]
    except OSError:
        return 0
    for name in names:
        row = _stored(name)
        if name in _RUNNING or row is None or row.get("state") == "ended":
            continue
        try:
            handle = RunHandle.from_row(row["handle"])
        except (KeyError, TypeError):
            continue
        _follow_soon(row, handle)
        n += 1
    return n


async def _follow(row: dict[str, Any], handle: RunHandle) -> None:
    log = Path(_dir(row["id"]) / "output.log")
    heard, tries = time.monotonic(), 0
    try:
        while True:
            try:
                async with registry.client_for(handle, wire.MAX_WAIT_S + 15) as c:
                    while True:
                        got = await _next(c, row, log)
                        heard, tries = time.monotonic(), 0
                        if got is not None:
                            await _take(c, row, got)
                            return
            except asyncio.CancelledError:
                raise
            except Exception as exc:  # noqa: BLE001 -- the tunnel, the Hive or its answer: asked again
                if time.monotonic() - heard > LOST_AFTER_S and time.time() > row["at"] + row["cap_s"]:
                    row.update(outcome=wire.LOST, reason="the Hive did not answer any more")
                    return
                if tries == 0:
                    logger.info("swarm_exec: %s: %s; asking again", row["id"], type(exc).__name__)
                await asyncio.sleep(_RETRY_S[min(tries, len(_RETRY_S) - 1)])
                tries += 1
    finally:
        if row["outcome"] is not None:
            await asyncio.shield(asyncio.to_thread(_ended, row))
        for m in (_RUNNING, _NAMES, _ROWS):
            m.pop(row["id"], None)


async def _next(c: httpx.AsyncClient, row: dict[str, Any], log: Path) -> Optional[dict[str, Any]]:
    """One answer of the Hive, its output appended to the log; the answer when the command
    ended and all of its output is here."""
    offset = log.stat().st_size
    if offset > 2 * wire.MAX_LOG_BYTES:               # a Hive ends the command long before
        return {"outcome": wire.FAILED, "reason": "the Hive sent more output than a command may write"}
    r = await c.get(f"/api/hive/exec/{row['id']}", params={"offset": offset, "wait": wire.MAX_WAIT_S})
    if r.status_code == 404:
        return {"outcome": wire.FAILED, "reason": "the Hive knows nothing of this command: it was not run there, "
                                                  "or its record is gone"}
    if r.status_code != 200:
        raise _Unanswered(str(r.status_code))
    body = r.json()
    data = base64.b64decode(body["data"], validate=True)
    if data:
        await asyncio.to_thread(_append, log, data)
    if row["state"] != body["state"] or row["note"] != body.get("note"):
        row["note"] = _line(body.get("note"), 300)
        if body["state"] == "running":
            row["state"] = "running"
        await asyncio.to_thread(_save, row)
    return body if body["state"] == "ended" and offset + len(data) >= int(body["size"]) else None


def _append(log: Path, data: bytes) -> None:
    with open(log, "ab") as f:
        f.write(data)


def _line(v: Any, cap: int) -> Optional[str]:
    """Text a Hive wrote, as one plain line."""
    if not isinstance(v, str) or not v:
        return None
    return " ".join("".join(ch if ch.isprintable() else " " for ch in v).split())[:cap]


async def _take(c: httpx.AsyncClient, row: dict[str, Any], got: dict[str, Any]) -> None:
    """How it ended, the files, and the Hive's record dropped."""
    outcome = got.get("outcome") if got.get("outcome") in wire.OUTCOMES else wire.FAILED
    code = got.get("exit_code")
    if outcome == wire.EXITED and not (isinstance(code, int) and not isinstance(code, bool) and 0 <= code <= 255):
        outcome = wire.FAILED
    ran = got.get("seconds")
    files = got.get("files") if isinstance(got.get("files"), list) else []
    row["files"] = [await _bring(c, row["id"], n, rel, files[n] if n < len(files) else None)
                    for n, rel in enumerate(row["fetch"])]
    try:
        await c.delete(f"/api/hive/exec/{row['id']}")
    except httpx.HTTPError:
        pass                                          # the Hive drops it by itself after a day
    row.update(outcome=outcome, exit_code=code if outcome == wire.EXITED else None,
               reason=_line(got.get("reason"), 600),
               seconds=float(ran) if isinstance(ran, (int, float)) and not isinstance(ran, bool) else None)


async def _bring(c: httpx.AsyncClient, exec_id: str, n: int, rel: str, said: Any) -> dict[str, Any]:
    """File *n*, written under this exec's ``files/`` at the path that was asked for."""
    if not isinstance(said, dict):
        return {"path": rel, "error": "the command did not get to the end"}
    if "bytes" not in said:
        return {"path": rel, "error": _line(said.get("error"), 200) or "not brought back"}
    dest = _dir(exec_id) / "files" / rel
    for attempt in range(_FILE_TRIES):
        try:
            await asyncio.to_thread(dest.parent.mkdir, parents=True, exist_ok=True)
            size = 0
            async with c.stream("GET", f"/api/hive/exec/{exec_id}/files/{n}") as r:
                if r.status_code != 200:
                    raise _Unanswered(str(r.status_code))
                f = await asyncio.to_thread(open, dest, "wb")
                try:
                    async for chunk in r.aiter_bytes():
                        size += len(chunk)
                        if size > wire.MAX_FETCH_BYTES:
                            break
                        await asyncio.to_thread(f.write, chunk)
                finally:
                    await asyncio.to_thread(f.close)
            if size == said["bytes"]:
                return {"path": rel, "saved": str(dest), "bytes": size}
        except (httpx.HTTPError, _Unanswered, OSError) as exc:
            logger.warning("swarm_exec: file %d of %s not copied (%s)", n, exec_id, type(exc).__name__)
        await asyncio.sleep(_RETRY_S[attempt])
    await asyncio.to_thread(dest.unlink, missing_ok=True)
    return {"path": rel, "error": "could not be copied from the Hive"}


def _ended(row: dict[str, Any]) -> None:
    row.update(state="ended", ended_at=time.time())
    _save(row)
    kept = {k: row[k] for k in ("id", "at", "ended_at", "hive", "location_id", "carrier", "repo", "command",
                                "session", "outcome", "exit_code", "seconds")}
    line = json.dumps(kept, ensure_ascii=False) + "\n"
    with open(_ended_path(), "a+b") as f:
        if f.tell():
            f.seek(-1, os.SEEK_END)
            if f.read(1) != b"\n":                    # a write cut short: its line stays its own
                line = "\n" + line
        f.write(line.encode("utf-8"))


def _ended_path() -> Path:
    return swarm_out._state_dir() / "execs.jsonl"


def ended_rows() -> list[dict[str, Any]]:
    """Every readable row of ``execs.jsonl``, its fields unchecked; [] when it cannot be read."""
    try:
        lines = _ended_path().read_text(encoding="utf-8", errors="replace").split("\n")
    except OSError:
        return []
    out = []
    for line in lines:
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if isinstance(row, dict):
            out.append(row)
    return out


# ── what the CLI asks ────────────────────────────────────────────────────────────────

def _shown(row: dict[str, Any]) -> dict[str, Any]:
    return {k: row.get(k) for k in ("id", "hive", "alias", "state", "outcome", "exit_code", "reason", "note",
                                    "seconds", "files", "left_out", "log", "cap_s")}


async def view(exec_id: str) -> dict[str, Any]:
    _dir(exec_id)
    row = _ROWS.get(exec_id) or await asyncio.to_thread(_stored, exec_id)
    if row is None:
        raise swarm_out.SwarmOutError(f"there is no exec {exec_id} on this machine")
    return row


async def output(exec_id: str, offset: int, wait_s: float) -> dict[str, Any]:
    """How the exec stands and its log past *offset* (``data``: base64), waiting up to
    *wait_s* for more."""
    await view(exec_id)
    data, size = await wire.read_log(_dir(exec_id) / "output.log", max(0, offset), wait_s,
                                     lambda: exec_id not in _RUNNING)
    return {**_shown(await view(exec_id)), "data": base64.b64encode(data).decode("ascii"), "size": size}


async def stop(exec_id: str) -> dict[str, Any]:
    """End the command on its Hive; the follower then sees how it ended."""
    row = await view(exec_id)
    handle = _RUNNING.get(exec_id)
    if handle is None:
        return _shown(row)
    try:
        async with registry.client_for(handle, swarm_out.HTTP_TIMEOUT_S) as c:
            r = await c.post(f"/api/hive/exec/{exec_id}/stop")
    except httpx.HTTPError as exc:
        raise swarm_out.SwarmOutError(f"Hive {row['hive']} did not answer ({type(exc).__name__}); the command may "
                                      "still run") from None
    if r.status_code not in (200, 404):
        raise swarm_out.SwarmOutError(f"Hive {row['hive']} did not stop it (HTTP {r.status_code})")
    return _shown(row)
