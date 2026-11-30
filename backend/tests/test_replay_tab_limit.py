"""A Feature Map replay's own backend reports a fixed tab limit; a normal daemon keeps
the RAM-derived one.

The replay launcher (``core.feature_map.sandbox.allowed_env``) sets
``FEATURE_MAP_MAX_TABS`` for the services it starts; ``core.resource_monitor.
replay_max_tabs`` honours it only inside that sandbox (its HOME and data dir), so the
chat-tab walks see the same tab limit on a loaded and a quiet host, and nothing in a
normal daemon's environment switches it on. Only the tab limit is fixed: whether a
session may start (spawn_budget) still follows the host's real memory.
"""
from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from core.feature_map.sandbox import REPLAY_MAX_TABS, allowed_env, make_env_files
from core.resource_monitor import ResourceMonitor, SystemMemory, replay_max_tabs

_REPLAY_KEYS = ("FEATURE_MAP_SANDBOX", "FEATURE_MAP_MAX_TABS", "HOME", "SWARM_DATA_DIR")
_TOTAL = 16 * 1024**3


def _memory(available_mb: float) -> SystemMemory:
    available = int(available_mb * 1024 * 1024)
    used = _TOTAL - available
    return SystemMemory(total=_TOTAL, available=available, used=used,
                        percent_used=round(used / _TOTAL * 100, 1))


LOW = _memory(2000)      # headroom to 90% < one spawn: the RAM formula gives the floor 3
HIGH = _memory(16000)    # a quiet host: the RAM formula gives the ceiling 5


def _limit(mem: SystemMemory) -> int:
    with patch.object(ResourceMonitor, "system_memory", return_value=mem):
        return ResourceMonitor().compute_max_tabs()


@pytest.fixture
def sandbox(tmp_path):
    box = tmp_path / "fm-sandbox"
    box.mkdir()
    make_env_files(box)
    return box


def _apply(monkeypatch, env: dict[str, str]) -> None:
    """The process environment *env* gives, for the four keys the override reads."""
    for key in _REPLAY_KEYS:
        if key in env:
            monkeypatch.setenv(key, env[key])
        else:
            monkeypatch.delenv(key, raising=False)


def _replay_env(sandbox: Path, **extra: str) -> dict[str, str]:
    """What the launcher gives the replay's backend: allowed_env plus the app target's
    data dir inside the sandbox (``SWARM_DATA_DIR: "{state_dir}/data"``)."""
    env = allowed_env(sandbox, Path.home(),
                      {"SWARM_DATA_DIR": str(sandbox / "state" / "home" / "data"), **extra})
    return env


# ── the launcher ─────────────────────────────────────────────────────

def test_launcher_sets_the_fixed_limit_after_the_target_env(sandbox):
    env = _replay_env(sandbox, FEATURE_MAP_MAX_TABS="3")   # a target cannot lower it
    assert REPLAY_MAX_TABS == ResourceMonitor._MAX_TABS_CEILING == 5   # the two move together
    assert env["FEATURE_MAP_MAX_TABS"] == str(REPLAY_MAX_TABS)
    assert env["FEATURE_MAP_SANDBOX"] == str(sandbox)


# ── the replay backend vs a normal backend ──────────────────────────

def test_replay_backend_fixed_limit_on_low_memory(sandbox, monkeypatch):
    _apply(monkeypatch, _replay_env(sandbox))
    assert replay_max_tabs() == REPLAY_MAX_TABS
    assert _limit(LOW) == REPLAY_MAX_TABS
    assert _limit(HIGH) == REPLAY_MAX_TABS


def test_normal_backend_follows_ram(tmp_path, monkeypatch):
    _apply(monkeypatch, {"HOME": str(tmp_path / "person"),
                         "SWARM_DATA_DIR": str(tmp_path / "person" / ".swarm-ai")})
    assert replay_max_tabs() is None
    assert _limit(LOW) == ResourceMonitor._MIN_TABS_FLOOR == 3
    assert _limit(HIGH) == ResourceMonitor._MAX_TABS_CEILING == 5


# ── a normal daemon cannot switch it on ─────────────────────────────

@pytest.mark.parametrize("case", ["no_sandbox_var", "sandbox_missing", "home_outside",
                                  "data_dir_outside"])
def test_override_ignored_outside_the_sandbox(case, sandbox, tmp_path, monkeypatch):
    env = _replay_env(sandbox)
    person = tmp_path / "person"
    if case == "no_sandbox_var":           # the variable alone, in a daemon's environment
        env = {"FEATURE_MAP_MAX_TABS": "5", "HOME": str(person),
               "SWARM_DATA_DIR": str(person / ".swarm-ai")}
    elif case == "sandbox_missing":
        env["FEATURE_MAP_SANDBOX"] = str(tmp_path / "gone")
    elif case == "home_outside":           # the person's HOME, both variables set
        env["HOME"] = str(person)
    elif case == "data_dir_outside":       # the person's data dir, both variables set
        env["SWARM_DATA_DIR"] = str(person / ".swarm-ai")
    _apply(monkeypatch, env)
    assert replay_max_tabs() is None
    assert _limit(LOW) == 3


def test_default_data_dir_of_the_sandbox_home_is_inside(sandbox, monkeypatch):
    """No SWARM_DATA_DIR: the data dir is ~/.swarm-ai of the sandbox's own HOME, inside
    the sandbox, so the override holds; the person's default (~/.swarm-ai of their real
    HOME) fails the HOME check (test_override_ignored_outside_the_sandbox)."""
    env = _replay_env(sandbox)
    del env["SWARM_DATA_DIR"]
    _apply(monkeypatch, env)
    assert replay_max_tabs() == REPLAY_MAX_TABS


def test_override_value_invalid_or_out_of_range(sandbox, monkeypatch):
    env = _replay_env(sandbox)
    _apply(monkeypatch, env)
    monkeypatch.setenv("FEATURE_MAP_MAX_TABS", "many")
    assert replay_max_tabs() is None and _limit(LOW) == 3
    monkeypatch.setenv("FEATURE_MAP_MAX_TABS", "99")
    assert _limit(LOW) == ResourceMonitor._MAX_TABS_CEILING
    monkeypatch.setenv("FEATURE_MAP_MAX_TABS", "1")
    assert _limit(HIGH) == ResourceMonitor._MIN_TABS_FLOOR


# ── only the tab limit follows it ───────────────────────────────────

def test_override_leaves_spawn_budget_and_pressure(sandbox, tmp_path, monkeypatch):
    def gates() -> tuple:
        rm = ResourceMonitor()
        with patch.object(ResourceMonitor, "system_memory", return_value=LOW):
            budget = rm.spawn_budget(alive_count=1)
            return rm.compute_max_tabs(), budget.can_spawn, rm.system_memory().pressure_level

    _apply(monkeypatch, {"HOME": str(tmp_path / "person")})
    normal = gates()
    _apply(monkeypatch, _replay_env(sandbox))
    replay = gates()
    assert normal[0] == 3 and replay[0] == REPLAY_MAX_TABS     # only the tab limit moves
    assert replay[1:] == normal[1:] == (False, LOW.pressure_level)   # the host still refuses


# ── the /max-tabs endpoint ──────────────────────────────────────────

@pytest.mark.asyncio
async def test_endpoint_reports_the_replay_limit(sandbox, monkeypatch):
    from routers.system import get_max_tabs

    _apply(monkeypatch, _replay_env(sandbox))
    with patch.object(ResourceMonitor, "system_memory", return_value=LOW):
        response = await get_max_tabs()
    assert (response.max_tabs, response.chat_max) == (REPLAY_MAX_TABS, REPLAY_MAX_TABS - 1)


@pytest.mark.asyncio
async def test_endpoint_fallback_reports_replay_value(sandbox, monkeypatch):
    from routers.system import get_max_tabs

    _apply(monkeypatch, _replay_env(sandbox))
    with patch("core.resource_monitor.resource_monitor") as mock_rm:
        mock_rm.invalidate_cache = MagicMock()
        mock_rm.system_memory.side_effect = RuntimeError("simulated failure")
        response = await get_max_tabs()
    assert (response.max_tabs, response.chat_max) == (REPLAY_MAX_TABS, REPLAY_MAX_TABS - 1)
    assert response.memory_pressure == "critical"


def test_unimportable_config_falls_back_to_ram(sandbox, monkeypatch):
    """The docstring promises 'never raises': config that cannot be imported (a tool
    loading resource_monitor without backend/ on sys.path) means the memory limit."""
    import sys
    _apply(monkeypatch, _replay_env(sandbox))
    monkeypatch.setitem(sys.modules, "config", None)     # import config -> ImportError
    assert replay_max_tabs() is None


# ── the replay's own person key ─────────────────────────────────────

_KEY = "Sandbox_Person-Key" + "0123456789" + "a" * 15   # 43 characters: every class of the key alphabet


def test_the_launcher_writes_a_key_of_every_character_class(tmp_path):
    """The key the launcher makes is drawn from the whole alphabet: one with capitals,
    digits, ``_`` and ``-`` reaches home/.curlrc whole."""
    make_env_files(tmp_path, _KEY)
    assert (tmp_path / "home" / ".curlrc").read_text() == f'header = "X-Swarm-Caller-Key: {_KEY}"\n'


def test_the_launcher_hands_the_person_key_after_the_target_env(sandbox):
    env = allowed_env(sandbox, Path.home(), {"FEATURE_MAP_PERSON_KEY": "x" * 30,
                                             "SWARM_CALLER_KEY": "y" * 30}, person_key=_KEY)
    assert env["FEATURE_MAP_PERSON_KEY"] == env["SWARM_CALLER_KEY"] == _KEY
    assert "FEATURE_MAP_PERSON_KEY" not in allowed_env(sandbox, Path.home())


def test_replay_person_key_only_inside_the_replay_backend(sandbox, tmp_path, monkeypatch):
    from core.resource_monitor import in_replay_backend, replay_person_key
    monkeypatch.delenv("FEATURE_MAP_PERSON_KEY", raising=False)
    # a normal daemon: the variable alone switches nothing on
    _apply(monkeypatch, {"HOME": str(tmp_path / "person"),
                         "SWARM_DATA_DIR": str(tmp_path / "person" / ".swarm-ai")})
    monkeypatch.setenv("FEATURE_MAP_PERSON_KEY", _KEY)
    assert in_replay_backend() is False and replay_person_key() is None
    # the replay's own backend
    _apply(monkeypatch, _replay_env(sandbox))
    assert in_replay_backend() is True and replay_person_key() == _KEY
    for bad in ("short", "x" * 257, "has space and is long enough", "quote\"is-long-enough-xx"):
        monkeypatch.setenv("FEATURE_MAP_PERSON_KEY", bad)
        assert replay_person_key() is None
    monkeypatch.delenv("FEATURE_MAP_PERSON_KEY")
    assert replay_person_key() is None


@pytest.mark.parametrize("case", ["sandbox_missing", "home_outside", "data_dir_outside"])
def test_replay_person_key_ignored_outside_the_sandbox(case, sandbox, tmp_path, monkeypatch):
    from core.resource_monitor import replay_person_key
    env = _replay_env(sandbox)
    person = tmp_path / "person"
    if case == "sandbox_missing":
        env["FEATURE_MAP_SANDBOX"] = str(tmp_path / "gone")
    elif case == "home_outside":
        env["HOME"] = str(person)
    else:
        env["SWARM_DATA_DIR"] = str(person / ".swarm-ai")
    _apply(monkeypatch, env)
    monkeypatch.setenv("FEATURE_MAP_PERSON_KEY", _KEY)
    assert replay_person_key() is None
