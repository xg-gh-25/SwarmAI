"""The worktree base (design docs/design/2026-12-14-build-workspace-provider.md §4.2, §6
test 6): worktrees live under ``<base>/worktrees`` and ``<base>/session-worktrees``, the
base in effect for each root is the one its pointer in the app data dir names, and each
moves only at daemon start once its own old root is empty.

What is tested, one question per test:
- does each validation rule refuse its bad base, and pass a good one and the missing
  default?
- does each root's pointer stay while its own old root holds a run dir or a session
  worktree (a folder that is no git worktree does not count), while the other root
  switches, also when the base was set by a hand edit of config.json, and the page say why?
- does the next start switch once the old roots are empty, and a new install switch at its
  first start to ``~/SwarmAI``?
- after the switch, do ``wt_path()`` and ``session_worktree.root()`` hold no hidden folder,
  and are both roots in ``additional_dirs()`` and the sessions' ``allowed_directories``?
- does the daemon start run the switch, and do the env overrides still win? (The
  setting's check on write: tests/test_settings_router.py TestWorktreeBase.)
Methodology: the real functions on a temp HOME and app data dir.
"""
from __future__ import annotations

import inspect
import json
import os
import subprocess
from pathlib import Path

import pytest

from core import worktree_base as wb


@pytest.fixture
def home(tmp_path, monkeypatch):
    h = tmp_path / "home"
    h.mkdir()
    monkeypatch.setenv("HOME", str(h))
    data = h / ".swarm-ai"
    data.mkdir()
    monkeypatch.setenv("SWARM_DATA_DIR", str(data))
    monkeypatch.setenv("SWARM_WORKSPACE", str(data / "SwarmWS"))
    monkeypatch.delenv("SWARM_WORKTREE_ROOT", raising=False)
    monkeypatch.delenv("SWARM_SESSION_WORKTREE_ROOT", raising=False)
    return h


def test_each_rule_refuses_its_bad_base(home, tmp_path):
    good = home / "work"
    good.mkdir()
    repo = home / "repo"
    (repo / "sub").mkdir(parents=True)
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    hidden = home / ".hidden"
    hidden.mkdir()
    (home / "link").symlink_to(hidden)
    cases = {
        "work": "absolute",                                   # relative
        str(home / "x" / ".dot" / "y"): "hidden folder",
        str(home / "link"): "hidden folder",                  # a link into a hidden folder
        str(home / "with space"): "spaces or control",
        str(home / "tab\there"): "spaces or control",
        str(repo / "sub"): "git repository",
        str(home / ".swarm-ai" / "SwarmWS" / "w"): "hidden folder",
        str(home / "missing"): "does not exist",
    }
    for value, why in cases.items():
        got = wb.refusal(value)
        assert got and why in got, (value, got)
    assert wb.refusal(str(good)) is None
    assert wb.refusal("~/SwarmAI") is None                    # the default may be missing
    assert wb.refusal("") is None                              # empty = the default


def test_inside_swarmws_or_app_data_is_refused_even_without_a_hidden_folder(tmp_path, monkeypatch):
    data = tmp_path / "appdata"
    ws = tmp_path / "workspace"
    (data / "x").mkdir(parents=True)
    (ws / "x").mkdir(parents=True)
    monkeypatch.setenv("SWARM_DATA_DIR", str(data))
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    assert "app data" in wb.refusal(str(data / "x"))
    assert "SwarmWS" in wb.refusal(str(ws / "x"))


def test_each_pointer_stays_while_its_own_old_root_holds_a_worktree(home, monkeypatch):
    data = home / ".swarm-ai"
    run_dir = data / "worktrees" / "run_abc"
    run_dir.mkdir(parents=True)
    st = wb.switch_at_start("~/SwarmAI")
    # the run root is held; the session root, empty, switches on its own
    assert not wb.pointer_file(wb.RUN_DIR).exists() and wb.effective_base() is None
    assert wb.effective_base(wb.SESSION_DIR) == home / "SwarmAI"
    assert st["active"] is False and st["pending"] == [str(run_dir)]
    run_dir.rmdir()
    assert wb.switch_at_start("~/SwarmAI")["active"] is True


def test_a_left_session_worktree_holds_only_the_session_root(home):
    data = home / ".swarm-ai"
    left = data / "session-worktrees" / "n1" / "repo"
    left.mkdir(parents=True)
    (left / ".git").write_text("gitdir: /elsewhere\n", encoding="utf-8")
    logs = data / "session-worktrees" / "n2" / "logs"     # a session's logs: no worktree
    logs.mkdir(parents=True)
    st = wb.switch_at_start("~/SwarmAI")
    assert wb.effective_base(wb.RUN_DIR) == home / "SwarmAI"
    assert wb.run_root() == home / "SwarmAI" / "worktrees"
    assert wb.effective_base(wb.SESSION_DIR) is None
    assert wb.session_root() == data / "session-worktrees"
    assert st["active"] is False and st["pending"] == [str(left)]
    (left / ".git").unlink()
    left.rmdir()
    st = wb.switch_at_start("~/SwarmAI")
    assert st["active"] is True and wb.session_root() == home / "SwarmAI" / "session-worktrees"


def test_a_hand_edited_config_is_judged_like_the_setting(home, monkeypatch):
    data = home / ".swarm-ai"
    (data / "worktrees" / "run_abc").mkdir(parents=True)
    (home / "mine").mkdir()
    cfg = data / "SwarmWS" / "config.json"
    cfg.parent.mkdir(parents=True)
    cfg.write_text(json.dumps({"worktree_base": str(home / "mine")}), encoding="utf-8")
    from core.app_config_manager import AppConfigManager
    manager = AppConfigManager(config_path=cfg)
    manager.load()
    monkeypatch.setattr(AppConfigManager, "instance", classmethod(lambda cls: manager))
    st = wb.switch_at_start()
    assert st["configured"] == str(home / "mine") and not wb.pointer_file().exists()
    # the old run root empty: the next start switches it too
    (data / "worktrees" / "run_abc").rmdir()
    st = wb.switch_at_start()
    assert st["active"] is True and wb.effective_base() == home / "mine"
    assert (home / "mine" / "worktrees").is_dir() and (home / "mine" / "session-worktrees").is_dir()


def test_a_refused_base_never_moves_the_pointer(home):
    st = wb.switch_at_start(str(home / "absent"))
    assert not wb.pointer_file().exists() and "does not exist" in st["problem"]


def test_a_new_install_switches_at_its_first_start(home):
    st = wb.switch_at_start(None)
    assert st["active"] is True and wb.effective_base() == home / "SwarmAI"
    assert (home / "SwarmAI").is_dir()


def test_after_the_switch_no_derived_path_is_hidden_and_both_roots_are_granted(home):
    from core import prompt_builder
    from core.run_worktree import wt_path, wt_root
    from scripts.session_worktree import root
    wb.switch_at_start(None)
    run_path, session = wt_path("run_abc", "repo"), root()
    assert run_path == home / "SwarmAI" / "worktrees" / "run_abc" / "repo"
    assert session == home / "SwarmAI" / "session-worktrees"
    for p in (run_path, session):
        assert not any(part.startswith(".") for part in p.parts[1:]), p
    dirs = prompt_builder.additional_dirs({})
    assert str(wt_root()) in dirs and str(session) in dirs
    allowed = prompt_builder.owner_allowed_directories("/ws", {"allowed_directories": ["/x"]})
    assert allowed == ["/ws", "/x", str(wt_root()), str(session)]
    src = inspect.getsource(prompt_builder.PromptBuilder.build_options)
    assert "owner_allowed_directories(working_directory, agent_config)" in src


def test_a_base_whose_roots_are_not_swarmais_is_refused(home):
    mine = home / "code"
    (mine / "worktrees" / "feature-x").mkdir(parents=True)        # the person's own folders
    assert "SwarmAI did not put there" in wb.refusal(str(mine))
    assert not wb.switch_at_start(str(mine))["active"] and not wb.pointer_file().exists()
    linked = home / "linked"
    linked.mkdir()
    (linked / "session-worktrees").symlink_to(home)
    assert "is a link" in wb.refusal(str(linked))
    (home / "file-base").mkdir()
    (home / "file-base" / "worktrees").write_text("x", encoding="utf-8")
    assert "not a folder" in wb.refusal(str(home / "file-base"))
    wb.switch_at_start(None)                           # SwarmAI's own roots: taken again
    (home / "SwarmAI" / "worktrees" / "run_abc").mkdir()
    assert wb.refusal("~/SwarmAI") is None


def test_a_pointer_naming_a_refused_base_is_ignored(home):
    data = home / ".swarm-ai"
    wb.pointer_file().write_text(str(home / ".elsewhere") + "\n", encoding="utf-8")
    assert wb.effective_base() is None and wb.run_root() == data / "worktrees"
    (home / "ok").mkdir()
    for sub in (wb.RUN_DIR, wb.SESSION_DIR):
        wb.pointer_file(sub).write_text(str(home / "ok") + "\n", encoding="utf-8")
    assert wb.effective_base() == home / "ok"
    (home / "ok" / "worktrees").symlink_to(home)       # a root that became a link
    assert wb.run_root() == data / "worktrees" and wb.session_root() == home / "ok" / "session-worktrees"
    away = home / "volume" / "base"                    # an unmounted volume: still the base
    wb.pointer_file().write_text(str(away) + "\n", encoding="utf-8")
    assert wb.effective_base() == away


def test_a_base_swapped_for_a_link_after_it_was_taken_is_not_followed(home):
    data = home / ".swarm-ai"
    code = home / "code"
    (code / "worktrees" / "feature-x").mkdir(parents=True)          # the person's own folders
    base = home / "x"
    wb.pointer_file().write_text(str(base) + "\n", encoding="utf-8")  # missing: accepted
    assert wb.effective_base() == base and wb.run_root() == base / "worktrees"
    base.symlink_to(code)                              # then swapped for a link
    assert wb.run_root() == data / "worktrees" and wb.session_root() == data / "session-worktrees"
    st = wb.switch_at_start(str(base))                 # a start with the setting still ~/x
    assert not (code / "worktrees" / wb.ROOT_MARKER).exists()      # nothing written there
    assert st["active"] is False and st["effective"] == str(data) and st["problem"]
    assert wb.refusal(str(code))                       # so ~/code stays refused


def test_before_the_switch_the_roots_are_the_app_data_dirs_and_env_wins(home, monkeypatch, tmp_path):
    from core.run_worktree import wt_root
    from scripts.session_worktree import root
    data = home / ".swarm-ai"
    assert wt_root() == data / "worktrees" and root() == data / "session-worktrees"
    wb.switch_at_start(None)
    monkeypatch.setenv("SWARM_WORKTREE_ROOT", str(tmp_path / "w"))
    monkeypatch.setenv("SWARM_SESSION_WORKTREE_ROOT", str(tmp_path / "s"))
    assert wt_root() == Path(os.path.realpath(tmp_path / "w"))
    assert root() == Path(os.path.realpath(tmp_path / "s"))


def test_the_daemon_start_runs_the_switch():
    import main
    assert "switch_at_start" in inspect.getsource(main.lifespan)
