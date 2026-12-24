"""File and database work that used to run on the event loop runs on a pool thread, and the
calls that were safe only because the loop ran them one at a time still are.

Questions, one section per call path the starvation log named:
1. the DailyActivity summary's reads (open problem titles, earlier rows, the transcript parse);
2. the lifecycle loop's hook context (a turn that starts while it is built is not killed) and
   its other reads;
3. the toolkit check before a process start and the skill projection: off the loop, one at a
   time, the later skill list wins, and a process start waits for a refresh in progress;
4. an SSH machine's row: no thread is started from the loop;
5. the skill scan: off the loop, one scan for callers at the same time, and an invalidation
   during a scan is never lost;
6. a Bot's input check: off the loop, and one due check is made once.
Plus what keeps the repeats cheap: a day's files are read again only when they changed.

Method: a blocking callee is wrapped to record ``threading.get_ident()``; the test runs the real
async entry point and asserts that no recorded thread is the loop's. Real files in tmp_path;
no network, no model.
"""
from __future__ import annotations

import asyncio
import json
import os
import sqlite3
import threading
import time
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest


def spy(monkeypatch, owner, name: str, seen: list, *, static: bool = False):
    """Wrap ``owner.name`` to record the thread it runs in."""
    real = getattr(owner, name)

    def wrapped(*a, **k):
        seen.append(threading.get_ident())
        return real(*a, **k)
    monkeypatch.setattr(owner, name, staticmethod(wrapped) if static else wrapped)


def off_loop(seen: list) -> bool:
    return bool(seen) and threading.get_ident() not in seen


# ── 1. DailyActivity ─────────────────────────────────────────────────────────

def _day(ws: Path, day: str, *signals: tuple[str, str], sid: str = "s-1") -> Path:
    da = ws / "Knowledge" / "DailyActivity"
    da.mkdir(parents=True, exist_ok=True)
    (da / f"{day}.md").write_text(f"---\ndate: {day}\n---\n", encoding="utf-8")
    path = da / f"{day}.jsonl"
    path.write_text("".join(json.dumps({"session_id": sid, "title": "t", "coe_signal": s, "coe_topic": t}) + "\n"
                            for s, t in signals), encoding="utf-8")
    return path


async def test_the_summary_reads_the_workspace_and_the_transcript_off_the_loop(tmp_path, monkeypatch):
    from core import coe_threads
    from core.session_hooks import HookContext
    from hooks import daily_activity_hook as H
    today = date.today()
    _day(tmp_path, (today - timedelta(days=1)).isoformat(), ("candidate", "the stream froze"))
    titles, rows, parse = [], [], []
    spy(monkeypatch, coe_threads, "open_coe_titles", titles)
    spy(monkeypatch, H, "current_row", rows)
    spy(monkeypatch, H, "_bash_call_windows", parse)
    spy(monkeypatch, H, "commit_subjects", parse)
    told = {}

    class Pipeline:
        async def summarize(self, messages, **kwargs):
            told.update(kwargs)
            return SimpleNamespace(files_modified=[], enriched=True, summary_sentence="s", git_commits=[])
    ctx = HookContext(session_id="s-1", agent_id="default", message_count=1,
                      session_start_time="2026-01-01T00:00:00", session_title="t")
    await H.summarize_session_day(Pipeline(), ctx, [{"role": "user", "content": "x"}], day=today,
                                  workspace=tmp_path, open_todos=[])
    assert told["open_problems"] == ["the stream froze"]
    assert told["earlier"]["title"] == "t"
    assert off_loop(titles) and off_loop(rows) and off_loop(parse)


async def test_the_day_row_is_read_off_the_loop(tmp_path, monkeypatch):
    from core.session_hooks import HookContext
    from hooks import daily_activity_hook as H
    seen: list = []
    spy(monkeypatch, H, "current_row", seen)
    hook = H.DailyActivityExtractionHook(MagicMock(parts=lambda m: []), MagicMock())
    ctx = HookContext(session_id="s-1", agent_id="default", message_count=1,
                      session_start_time="", session_title="t")
    assert await hook._summarize_day(ctx, date.today(), [{"role": "user"}], tmp_path) is False
    assert off_loop(seen)


def test_a_day_is_read_again_only_when_its_files_changed(tmp_path, monkeypatch):
    from core import coe_threads, daily_activity_writer as W
    for n in range(1, 6):
        _day(tmp_path, f"2026-10-0{n}", ("candidate", f"problem {n}"))
    reads: list = []
    real = Path.read_text

    def read_text(self, *a, **k):
        reads.append(self.name)
        return real(self, *a, **k)
    monkeypatch.setattr(Path, "read_text", read_text)
    sidecars: list = []
    real_sidecar = W.read_jsonl_sidecar_whole
    monkeypatch.setattr(W, "read_jsonl_sidecar_whole", lambda p: sidecars.append(p.name) or real_sidecar(p))
    first = coe_threads.open_coe_titles(tmp_path)
    assert len(first) == 5 and len(sidecars) == 5
    reads.clear(), sidecars.clear()
    assert coe_threads.open_coe_titles(tmp_path) == first
    assert sidecars == [] and [r for r in reads if r.startswith("2026")] == []
    # one day changes: that day alone is read, and its new signal counts
    _day(tmp_path, "2026-10-03", ("resolution", "problem 1"), ("candidate", "a longer new problem"))
    now = coe_threads.open_coe_titles(tmp_path)
    assert sidecars == ["2026-10-03.jsonl"]
    assert "problem 1" not in now and "a longer new problem" in now and "problem 3" not in now
    # a day marked distilled leaves the delta, a deleted one too
    md = tmp_path / "Knowledge" / "DailyActivity" / "2026-10-03.md"
    md.write_text("---\ndate: 2026-10-03\ndistilled: true\n---\n", encoding="utf-8")
    (md.parent / "2026-10-02.jsonl").unlink()
    assert sorted(coe_threads.open_coe_titles(tmp_path)) == ["problem 1", "problem 4", "problem 5"]
    assert not [p for p in coe_threads._days if p.name == "2026-10-02.jsonl"]


def test_a_failed_read_is_not_kept(tmp_path, monkeypatch):
    from core import coe_threads
    path = _day(tmp_path, "2026-10-01", ("candidate", "still open"))
    import builtins
    real = builtins.open

    def failing(file, *a, **k):
        if str(file) == str(path):
            raise OSError(24, "too many open files")
        return real(file, *a, **k)
    monkeypatch.setattr(builtins, "open", failing)
    assert coe_threads.open_coe_titles(tmp_path) == []
    monkeypatch.setattr(builtins, "open", real)
    assert coe_threads.open_coe_titles(tmp_path) == ["still open"]


# ── 2. the lifecycle loop ────────────────────────────────────────────────────

@pytest.fixture
def lifecycle(monkeypatch):
    from core import session_manager as sm
    from core.lifecycle_manager import LifecycleManager
    from database import db
    monkeypatch.setattr(type(db.messages), "count_by_session", AsyncMock(return_value=3))
    monkeypatch.setattr(sm.session_manager, "get_session", AsyncMock(return_value=None))
    router = MagicMock()
    router.list_units.return_value = []
    fired: list = []
    mgr = LifecycleManager(router, hook_executor=SimpleNamespace(fire=fired.append))
    return mgr, router, fired


async def test_the_idle_hooks_read_the_input_ids_off_the_loop(lifecycle, monkeypatch):
    from core import session_inputs
    from core.session_unit import SessionState
    mgr, router, fired = lifecycle
    seen: list = []

    def ids(session_id):
        seen.append(threading.get_ident())
        return (f"input:{session_id}",)
    monkeypatch.setattr(session_inputs, "session_input_ids", ids)
    units = [SimpleNamespace(session_id=f"sess-{n}", agent_id="default", state=SessionState.IDLE,
                             _hooks_enqueued=False, last_used=-1e9, has_background_work=False,
                             _sdk_session_id=None) for n in range(3)]
    router.list_units.return_value = units
    await mgr._fire_idle_hooks()
    assert [c.input_event_ids for c in fired] == [(f"input:sess-{n}",) for n in range(3)]
    assert off_loop(seen) and all(u._hooks_enqueued for u in units)


async def test_the_lifecycle_loops_other_reads_run_off_the_loop(lifecycle, monkeypatch):
    import routers.settings as settings
    from core import backup_manager
    mgr, _router, _fired = lifecycle
    tabs, backup, mcps = [], [], []
    spy(monkeypatch, settings, "owned_session_ids", tabs)
    await mgr._check_orphan_sessions()
    monkeypatch.setattr(backup_manager.BackupManager, "get_status",
                        lambda self: backup.append(threading.get_ident()) or {"enabled": False})
    await mgr._run_daily_backup()
    monkeypatch.setattr(mgr, "_reap_by_pattern", AsyncMock(return_value=0))
    monkeypatch.setattr(mgr, "_get_mcp_server_patterns", lambda: mcps.append(threading.get_ident()) or [])
    await mgr._reap_orphans_impl()
    assert off_loop(tabs) and off_loop(backup) and off_loop(mcps)


@pytest.mark.parametrize("sweep", ["_check_ttl", "_check_orphan_sessions"])
async def test_a_turn_that_starts_while_the_hook_context_is_built_is_not_killed(lifecycle, monkeypatch, sweep):
    import routers.settings as settings
    from core import session_inputs
    from core.session_unit import SessionState
    mgr, router, fired = lifecycle
    monkeypatch.setattr(settings, "owned_session_ids", lambda: set())
    unit = SimpleNamespace(session_id="sess-1", agent_id="default", state=SessionState.IDLE, _hooks_enqueued=False,
                           last_used=-1e9, has_background_work=False, is_channel_session=False,
                           _sdk_session_id=None, _peak_tree_rss_bytes=0, kill=AsyncMock())
    router.list_units.return_value = [unit]

    def ids(session_id):
        unit.state = SessionState.STREAMING          # the person sends just now
        return ()
    monkeypatch.setattr(session_inputs, "session_input_ids", ids)
    await getattr(mgr, sweep)()
    assert len(fired) == 1 and unit.kill.await_count == 0
    # still idle after it: reclaimed as before
    unit.state, unit._hooks_enqueued = SessionState.IDLE, False
    monkeypatch.setattr(session_inputs, "session_input_ids", lambda sid: ())
    await getattr(mgr, sweep)()
    assert unit.kill.await_count == 1


async def test_a_turn_that_starts_during_the_compact_is_not_killed(lifecycle, monkeypatch):
    from core.session_healing import RecoveryVerdict
    from core.session_unit import SessionState, SessionUnit
    mgr, _router, _fired = lifecycle
    monkeypatch.setattr(SessionUnit, "PROACTIVE_RSS_THRESHOLD", 0)
    from core.resource_monitor import resource_monitor
    monkeypatch.setattr(resource_monitor, "process_tree_rss", lambda pid: 10)
    decision = SimpleNamespace(verdict=RecoveryVerdict.PROCEED_KILL)
    for step in ("compact", "_arm_recovery_checkpoint", None):
        unit = SimpleNamespace(session_id="sess-1", state=SessionState.IDLE, pid=1, has_background_work=False,
                               _hooks_enqueued=True, _last_proactive_restart=0.0, _heal_checkpoint=None,
                               _recovery_coordinator=SimpleNamespace(decide_rss=lambda **k: decision),
                               compact=AsyncMock(), _arm_recovery_checkpoint=AsyncMock(), kill=AsyncMock())
        if step:
            async def turn_starts(*a, u=unit):
                u.state, u._heal_checkpoint = SessionState.STREAMING, "armed for the kill"
            setattr(unit, step, turn_starts)
        await mgr._proactive_rss_restart([unit])
        assert unit.kill.await_count == (0 if step else 1), step
        if step == "_arm_recovery_checkpoint":
            assert unit._heal_checkpoint is None


async def test_a_cancelled_context_build_leaves_the_hooks_to_a_later_pass(lifecycle, monkeypatch):
    from core import session_inputs
    mgr, _router, fired = lifecycle
    reached, release = threading.Event(), threading.Event()
    monkeypatch.setattr(session_inputs, "session_input_ids", lambda sid: (reached.set(), release.wait(5), ())[2])
    unit = SimpleNamespace(session_id="sess-1", agent_id="default", _hooks_enqueued=False, _sdk_session_id=None)
    task = asyncio.create_task(mgr.enqueue_hooks_for_unit(unit))
    while not reached.is_set():
        await asyncio.sleep(0.001)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    release.set()
    assert unit._hooks_enqueued is False and fired == []


@pytest.mark.parametrize("meanwhile, killed", [("STREAMING", "second"), ("DEAD", "first"), ("COLD", "first")])
async def test_an_eviction_after_the_hook_context_of_its_first_choice(meanwhile, killed):
    """A turn started on it: the next session is taken. It ended (another path's kill): its
    slot is free, so no second session is killed and the caller hears that one was freed."""
    from core.session_router import SessionRouter
    from core.session_unit import SessionState
    router = SessionRouter(prompt_builder=MagicMock(), config=MagicMock())
    units = {sid: SimpleNamespace(session_id=sid, state=SessionState.IDLE, is_channel_session=True, last_used=n,
                                  has_background_work=False, _hooks_enqueued=False, kill=AsyncMock())
             for n, sid in enumerate(("first", "second"))}
    router._units = units

    async def enqueue(unit):
        if unit.session_id == "first":
            unit.state = SessionState[meanwhile]
    router._lifecycle_manager = SimpleNamespace(enqueue_hooks_for_unit=enqueue)
    assert await router._evict_idle(exclude=None, channel_only=True) is True
    assert [sid for sid, u in units.items() if u.kill.await_count] == [killed]


# ── 3 and 5. skills ──────────────────────────────────────────────────────────

def _skill(root: Path, name: str, text: str = "x") -> Path:
    d = root / name
    d.mkdir(parents=True, exist_ok=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: d\n---\n{text}\n", encoding="utf-8")
    return d


@pytest.fixture
def skills(tmp_path, monkeypatch):
    from core import projection_layer
    from core.skill_manager import SkillManager
    for n in range(4):
        _skill(tmp_path / "builtin", f"s_core-{n}")
    ws = tmp_path / "ws"
    (ws / "Projects").mkdir(parents=True)
    sm = SkillManager(builtin_path=tmp_path / "builtin", user_skills_path=tmp_path / "user",
                      plugin_skills_path=tmp_path / "plugin", workspace_root=ws,
                      toolkit_skills_path=tmp_path / "none")
    monkeypatch.setattr("core.skill_manager.skill_manager", sm)
    monkeypatch.setattr(projection_layer, "_refresh_lock", None)
    return SimpleNamespace(sm=sm, ws=ws, builtin=tmp_path / "builtin", user=tmp_path / "user",
                           out=ws / ".claude" / "skills")


async def test_a_toolkit_update_is_applied_off_the_loop(skills, monkeypatch):
    from core import ddd_skill_registry, internal_toolkit_refresh as itr, projection_layer as pl
    monkeypatch.setattr(itr, "_lock", None)
    monkeypatch.setattr(itr, "toolkit_digest", lambda: "d1")
    seen: dict[str, list] = {k: [] for k in ("applied", "provision", "manifest", "fresh", "copy", "clean")}
    spy(monkeypatch, itr, "_applied", seen["applied"])
    spy(monkeypatch, itr, "_provision_internal_brains", seen["provision"])
    spy(monkeypatch, ddd_skill_registry, "build_manifest", seen["manifest"])
    spy(monkeypatch, pl.shutil, "copytree", seen["copy"])
    spy(monkeypatch, pl.ProjectionLayer, "_cleanup_stale_entries", seen["clean"])
    assert await itr.ensure_current(skills.ws) is True
    spy(monkeypatch, pl, "_is_skill_fresh", seen["fresh"])
    await pl.refresh_workspace_skills(skills.ws, why="again")
    assert (skills.out / "s_core-0" / "SKILL.md").is_file()
    assert {k: off_loop(v) for k, v in seen.items()} == dict.fromkeys(seen, True)
    assert await itr.ensure_current(skills.ws) is False


async def test_process_starts_at_the_same_time_refresh_once(skills, monkeypatch):
    from core import internal_toolkit_refresh as itr
    monkeypatch.setattr(itr, "_lock", None)
    monkeypatch.setattr(itr, "toolkit_digest", lambda: "d1")
    runs: list = []
    monkeypatch.setattr(itr, "_provision_internal_brains", lambda ws: runs.append(ws) or [])
    got = await asyncio.gather(*(itr.ensure_current(skills.ws) for _ in range(5)))
    assert sorted(got) == [False] * 4 + [True] and len(runs) == 1


async def test_projections_never_overlap_and_the_later_skill_list_wins(skills, monkeypatch):
    """Two projections at once: were they to interleave, one would delete what the other just
    copied (a stale entry of the older list)."""
    from core import projection_layer as pl
    layer = pl.ProjectionLayer(skills.sm)
    events: list = []
    roots, clean, copytree = layer._tier_roots, layer._cleanup_stale_entries, pl.shutil.copytree
    monkeypatch.setattr(layer, "_tier_roots", lambda: events.append("in") or roots())
    monkeypatch.setattr(layer, "_cleanup_stale_entries", lambda *a: (clean(*a), events.append("out"))[0])
    monkeypatch.setattr(pl.shutil, "copytree", lambda *a, **k: (time.sleep(0.005), copytree(*a, **k))[1])
    await skills.sm.get_cache()
    first = asyncio.create_task(layer.project_skills(skills.ws, allow_all=True))
    await asyncio.sleep(0)
    _skill(skills.user, "s_late")                 # a skill installed while the first one runs
    skills.sm.invalidate_cache()
    second = asyncio.create_task(layer.project_skills(skills.ws, allow_all=True))
    third = asyncio.create_task(layer.project_skills(skills.ws, allow_all=True))
    await asyncio.gather(first, second, third)
    assert events == ["in", "out"] * 3
    assert (skills.out / "s_late" / "SKILL.md").is_file()
    assert {f"s_core-{n}" for n in range(4)} < {p.name for p in skills.out.iterdir()}


async def test_a_projection_whose_caller_was_cancelled_finishes_before_the_next(skills, monkeypatch):
    from core import projection_layer as pl
    layer = pl.ProjectionLayer(skills.sm)
    started, release, events = threading.Event(), threading.Event(), []
    real = pl.project_experts

    def held(ws, *a, **k):
        events.append("in")
        started.set()
        release.wait(5)
        events.append("out")
        return real(ws, *a, **k)
    monkeypatch.setattr(pl, "project_experts", held)
    task = asyncio.create_task(layer.project_skills(skills.ws, allow_all=True))
    while not started.is_set():
        await asyncio.sleep(0.005)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    again = asyncio.create_task(layer.project_skills(skills.ws, allow_all=True))
    await asyncio.sleep(0.05)
    assert events == ["in"]
    release.set()
    await again
    assert events == ["in", "out", "in", "out"]


@pytest.mark.parametrize("during", ["manifest", "scan", "copy"])
async def test_a_process_start_waits_for_a_whole_refresh_in_progress(skills, monkeypatch, during):
    """At boot, or after a Brain install: the CLI reads ``.claude/skills`` when it starts, so
    the check every process start runs ends only after the copies are complete, whichever of
    the refresh's steps it arrives in (also with no toolkit installed)."""
    from core import ddd_skill_registry, internal_toolkit_refresh as itr, projection_layer as pl
    monkeypatch.setattr(itr, "_lock", None)
    monkeypatch.setattr(itr, "toolkit_digest", lambda: None)
    owner, name = {"manifest": (ddd_skill_registry, "build_manifest"), "scan": (skills.sm, "_scan_tiers"),
                   "copy": (pl, "project_experts")}[during]
    real, reached = getattr(owner, name), threading.Event()

    def slow(*a, **k):
        reached.set()
        time.sleep(0.05)
        return real(*a, **k)
    monkeypatch.setattr(owner, name, slow)
    refresh = asyncio.create_task(pl.refresh_workspace_skills(skills.ws, why="a Brain install"))
    while not reached.is_set():
        await asyncio.sleep(0.001)
    assert await itr.ensure_current(skills.ws) is False
    assert all((skills.out / f"s_core-{n}" / "SKILL.md").is_file() for n in range(4))
    assert (skills.ws / ".claude" / "experts").is_dir()
    await refresh


async def test_the_boot_refresh_is_one_refresh_too(skills, monkeypatch):
    from core import initialization_manager as im, internal_toolkit_refresh as itr
    monkeypatch.setattr(itr, "_lock", None)
    monkeypatch.setattr(itr, "toolkit_digest", lambda: None)
    monkeypatch.setattr(im, "get_swarmws", lambda: skills.ws, raising=False)
    monkeypatch.setenv("SWARM_WORKSPACE", str(skills.ws))
    monkeypatch.setattr(im, "refresh_context_files", lambda ws: [])
    real, reached = skills.sm._scan_tiers, threading.Event()
    monkeypatch.setattr(skills.sm, "_scan_tiers", lambda: (reached.set(), time.sleep(0.05), real())[2])
    boot = asyncio.create_task(im.InitializationManager().refresh_builtin_defaults())
    while not reached.is_set() and not boot.done():
        await asyncio.sleep(0.001)
    await itr.ensure_current(skills.ws)
    assert all((skills.out / f"s_core-{n}" / "SKILL.md").is_file() for n in range(4))
    await boot


async def test_the_skill_scan_runs_off_the_loop_and_once_for_callers_at_the_same_time(skills, monkeypatch):
    from core import skill_manager as mod
    threads, parsed = [], []
    real = mod.parse_skill_md

    def parse(*a, **k):
        threads.append(threading.get_ident())
        parsed.append(k.get("folder_name") or a[1])
        return real(*a, **k)
    monkeypatch.setattr(mod, "parse_skill_md", parse)
    got = await asyncio.gather(*(skills.sm.get_cache() for _ in range(6)))
    assert off_loop(threads)
    assert {f"s_core-{n}" for n in range(4)} <= set(parsed) and max(Counter(parsed).values()) == 1
    assert all(g is got[0] for g in got)


async def test_an_invalidation_during_a_scan_is_not_lost(skills, monkeypatch):
    """A Brain is installed while a scan that has already passed its folder runs: whoever
    invalidated the cache gets the new skill, and so does everyone after."""
    real, reached, release = skills.sm._scan_tiers, threading.Event(), threading.Event()

    def held():
        found = real()
        reached.set()
        release.wait(5)
        return found
    monkeypatch.setattr(skills.sm, "_scan_tiers", held)
    early = asyncio.create_task(skills.sm.get_cache())
    while not reached.is_set():
        await asyncio.sleep(0.005)
    _skill(skills.user, "s_late")
    skills.sm.invalidate_cache()
    late = asyncio.create_task(skills.sm.get_cache())
    await asyncio.sleep(0)
    release.set()
    assert "s_late" in await late and "s_late" in await early
    assert "s_late" in await skills.sm.get_cache()


async def test_a_cancelled_scan_leaves_the_cache_usable(skills, monkeypatch):
    real, reached, release = skills.sm._scan_tiers, threading.Event(), threading.Event()
    monkeypatch.setattr(skills.sm, "_scan_tiers", lambda: (reached.set(), release.wait(5), real())[2])
    task = asyncio.create_task(skills.sm.get_cache())
    while not reached.is_set():
        await asyncio.sleep(0.005)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task
    release.set()
    assert {f"s_core-{n}" for n in range(4)} <= set(await skills.sm.get_cache())


def test_the_freshness_walk_answers_as_before_for_links_and_skipped_dirs(tmp_path):
    from core.projection_layer import _skill_fingerprint
    d = _skill(tmp_path, "s_x")
    (d / "sub" / "deep").mkdir(parents=True)
    (d / "sub" / "deep" / "a.py").write_text("x")
    for skipped in ("node_modules", "sub/__pycache__", ".git"):
        (d / skipped).mkdir()
        (d / skipped / "f.js").write_text("x")
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "o.txt").write_text("o")
    os.symlink(outside, d / "linked-dir")
    os.symlink(outside / "o.txt", d / "linked-file")
    os.symlink(tmp_path / "missing", d / "dangling")
    os.utime(d / "sub" / "deep" / "a.py", (4e9, 4e9))
    paths, newest = _skill_fingerprint(d)
    assert paths == {"SKILL.md", os.path.join("sub", "deep", "a.py"), "linked-file"} and newest == 4e9
    assert _skill_fingerprint(tmp_path / "missing") == (frozenset(), -1.0)


# ── 4. an SSH machine's row ──────────────────────────────────────────────────

@pytest.fixture
def machines(tmp_path, monkeypatch):
    from core.carriers import ssh_tunnel
    from tests import _ssh_machine_store as store
    db = store.make(tmp_path, monkeypatch)
    for n in range(8):
        store.add(db, f"s{n}", f"box-{n}", carrier="ssh", carrier_config=store.ssh_config(28411 + n))
    monkeypatch.setattr(ssh_tunnel, "ensure", AsyncMock(return_value="http://127.0.0.1"))
    return db


async def test_a_machines_row_is_read_without_starting_a_thread_from_the_loop(machines, monkeypatch):
    """The SQL was in aiosqlite's own thread already; what held the loop was starting one per
    call (``Thread.start`` returns once the new thread has run, which waits for the GIL)."""
    from core.carriers import ssh
    starts, connects = [], []
    spy(monkeypatch, sqlite3, "connect", connects)
    real = threading.Thread.start
    monkeypatch.setattr(threading.Thread, "start",
                        lambda self: starts.append(threading.get_ident()) or real(self))
    for n in range(20):
        rec = await ssh.SshLocation(f"s{n % 8}").hive()
        assert rec["name"] == f"box-{n % 8}" and rec["_account"]["id"] == "swarmai"
        assert len(await ssh._rows()) == 8
    assert off_loop(connects)
    # the pool's own workers at most, once; never one per read
    assert starts.count(threading.get_ident()) <= 2


async def test_machine_rows_read_at_the_same_time_are_each_their_own(machines):
    from core import swarm_out
    from core.carriers import ssh
    got = await asyncio.gather(*(ssh.SshLocation(f"s{n % 8}").hive() for n in range(24)))
    assert [r["id"] for r in got] == [f"s{n % 8}" for n in range(24)]
    with pytest.raises(swarm_out.SwarmOutError, match="no single Hive"):
        await swarm_out._row_and_account("nobody")


# ── 6. a Bot's input check ───────────────────────────────────────────────────

@pytest.fixture
def bot(tmp_path, monkeypatch):
    from core.bots import inputs, triggers
    from tests import bots_fixtures as bf
    for name, value in {"_checked": {}, "_reconnected": {}, "_held": {}, "_running": {}, "_again": {},
                        "_state": {"running": False, "ready": False, "holds": False}}.items():
        monkeypatch.setattr(triggers, name, value)
    monkeypatch.setattr(inputs, "_HEALTH", {})
    ws = bf.make_workspace(tmp_path, monkeypatch)
    bf.ready_bot(ws)
    seen: list = []

    class Adapter(bf.FakeAdapter):
        asked = 0

        def configured(self):
            seen.append(threading.get_ident())
            return True

        async def outstanding(self, bot_id, cursor):
            Adapter.asked += 1
            return 0
    adapter = bf.install_adapter(monkeypatch, Adapter())
    return SimpleNamespace(adapter=adapter, seen=seen, Adapter=Adapter)


async def test_an_input_is_asked_whether_it_is_set_up_off_the_loop(bot):
    from core.bots import inputs, triggers
    assert await triggers.check(now=1000.0) == {} and bot.Adapter.asked == 1
    assert off_loop(bot.seen)
    bot.seen.clear()
    assert await triggers.connect_inputs() == ["inbox"]
    assert off_loop(bot.seen)
    bot.seen.clear()
    inputs.report_health("inbox", "", False, why="x")
    await triggers._reconnect(1000.0, False)
    assert off_loop(bot.seen) and inputs.unhealthy() == []


async def test_two_checks_at_the_same_time_make_a_due_check_once(bot, monkeypatch):
    """Both find it due before either has marked it: the second one to come back leaves it."""
    from core.bots import triggers
    both = threading.Barrier(2)
    monkeypatch.setattr(bot.Adapter, "configured", lambda self: both.wait(5) >= 0)
    await asyncio.gather(*(triggers.check(now=1000.0) for _ in range(2)))
    assert bot.Adapter.asked == 1


async def test_the_review_sources_are_asked_off_the_loop(monkeypatch):
    from core.bots import inputs
    seen: list = []

    class Source:
        def __init__(self, ready):
            self.ready, self.calls = ready, []

        def configured(self):
            seen.append(threading.get_ident())
            return self.ready

        async def connect(self):
            self.calls.append("connect")

        async def outstanding(self, bot_id, done, follow=None):
            self.calls.append("outstanding")
            return 2

        async def pending(self, bot_id, cursor):
            self.calls.append("pending")
            return [], cursor
    here, away = Source(True), Source(False)
    monkeypatch.setattr(inputs, "_REVIEW_SOURCES", {"github": here, "other": away})
    monkeypatch.setattr(inputs, "_HEALTH", {})
    sources = inputs.ReviewSources()
    await sources.connect()
    assert await sources.outstanding("b", None) == 2
    await sources.pending("b", None)
    assert here.calls == ["connect", "outstanding", "pending"] and away.calls == []
    assert off_loop(seen)


async def test_a_reviews_fetched_files_are_written_off_the_loop(tmp_path, monkeypatch):
    from core.bots.review_sources.github import GitHubReviewSource
    from tests import test_bots_review_github as gh
    seen: list = []
    spy(monkeypatch, GitHubReviewSource, "_put", seen, static=True)
    world, extra = gh._fetch_world()
    into = tmp_path / "review"
    written = await gh._source(world.fake(extra), tmp_path).fetch(gh._thread(), into)
    assert len(written) == len(seen) > 2 and all((into / w).is_file() for w in written)
    assert off_loop(seen)
