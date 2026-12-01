"""The backend executable is named SwarmAI-Agent, and everything that finds or recognises it
by file name accepts the name builds before the rename used, python-backend (design
docs/design/2026-11-30-macos-backend-identity.md §4: macOS lists a bare executable's privacy
grants under its file name).

What is tested:
- ``utils.backend_bin``: the one Python lookup (``backend_exe_in``, either name, the new one
  first) and the one program-word check (``is_backend_program``, either name, ``.exe``,
  any case);
- ``core.caller_claim`` never takes SwarmAI-Agent for the app (it treats ``swarmai`` as the
  app's name);
- the command recognisers (``core.pipeline_command``, ``core.run_owner_gate``,
  ``core.security_hooks``) treat a call the same whether its program word is
  ``$SWARM_BACKEND_BIN`` (whatever the variable names), a SwarmAI-Agent path or a
  python-backend path;
- the deprecated Python dev deploy (``channels/install_backend_daemon``) and
  ``scripts/verify_build.py`` read either name.
"""
from __future__ import annotations

import sys
from pathlib import Path

import pytest

from utils import backend_bin as bb

ROOT = Path(__file__).resolve().parents[2]


# ── the one lookup ──────────────────────────────────────────────────────────────────


def test_the_names():
    assert bb.EXE_NAME == "SwarmAI-Agent"
    assert bb.LEGACY_EXE_NAME == "python-backend"
    assert bb.EXE_NAMES == ("SwarmAI-Agent", "python-backend")


def test_backend_exe_in_finds_either_name_and_prefers_the_new_one(tmp_path):
    assert bb.backend_exe_in(tmp_path) is None
    (tmp_path / "python-backend").write_text("old")
    assert bb.backend_exe_in(tmp_path) == tmp_path / "python-backend"
    (tmp_path / "SwarmAI-Agent").write_text("new")
    assert bb.backend_exe_in(tmp_path) == tmp_path / "SwarmAI-Agent"
    win = tmp_path / "win"
    win.mkdir()
    (win / "SwarmAI-Agent.exe").write_text("exe")
    assert bb.backend_exe_in(win) == win / "SwarmAI-Agent.exe"
    d = tmp_path / "dir"
    (d / "SwarmAI-Agent").mkdir(parents=True)              # a directory is no executable
    assert bb.backend_exe_in(d) is None
    assert bb.backend_exe_in(tmp_path / "missing") is None


@pytest.mark.parametrize("word", [
    "SwarmAI-Agent", "/Users/a/.swarm-ai/runtime/active/SwarmAI-Agent", "SwarmAI-Agent.exe",
    r"C:\Users\a\AppData\Local\SwarmAI\runtime\2.7.0\SwarmAI-Agent.exe", "swarmai-agent",
    "python-backend", "/x/runtime/2.4.0/python-backend", "python-backend.exe",
    "/repo/backend/bin/python-backend",
])
def test_is_backend_program_accepts_both_names(word):
    assert bb.is_backend_program(word)


@pytest.mark.parametrize("word", [
    "swarmai", "SwarmAI", "SwarmAI.exe", "python", "python3", "backend", "SwarmAI-Agent-x",
    "python-backend-aarch64-apple-darwin", "/x/SwarmAI-Agent/other", "", "$SWARM_BACKEND_BIN",
])
def test_is_backend_program_refuses_other_words(word):
    assert not bb.is_backend_program(word)


# ── the person-key claim: SwarmAI-Agent is not the app ────────────────────────────────


@pytest.mark.parametrize("path", [
    "SwarmAI-Agent", "SwarmAI-Agent.exe", "/Users/a/.swarm-ai/runtime/active/SwarmAI-Agent",
    r"C:\x\SwarmAI-Agent.exe",
])
def test_swarmai_agent_is_not_the_app(path):
    from core import caller_claim
    assert caller_claim._norm_name(path) != caller_claim.APP_EXE_NAME
    assert caller_claim._norm_name(bb.EXE_NAME) != caller_claim.APP_EXE_NAME


def test_a_daemon_parent_named_swarmai_agent_is_not_recorded_as_the_app(monkeypatch):
    from core import caller_claim

    class _Proc:
        def __init__(self, _pid):
            pass

        def exe(self):
            return "/opt/swarmai/runtime/active/SwarmAI-Agent"

    monkeypatch.setattr(caller_claim.psutil, "Process", _Proc)
    assert caller_claim.record_launch_parent(123) is None


# ── the command recognisers: the same call for every form of the program word ──────────

_FORMS = [
    '"$SWARM_BACKEND_BIN"',
    "${SWARM_BACKEND_BIN}",
    "/Users/a/.swarm-ai/runtime/active/SwarmAI-Agent",
    "/Users/a/.swarm-ai/runtime/active/python-backend",
    "/opt/x/SwarmAI-Agent.exe",
    "/repo/backend/bin/python-backend",
]
_STRIP = ("program",)                       # the word itself is reported back as given


def _calls(command):
    from core import pipeline_command
    calls, single = pipeline_command.calls(command)
    return [{k: v for k, v in c.items() if k not in _STRIP} for c in calls], single


@pytest.mark.parametrize("env_value", ["/Users/a/.swarm-ai/runtime/active/SwarmAI-Agent",
                                       "/Users/a/.swarm-ai/runtime/active/python-backend"])
def test_pipeline_command_same_for_both_names(monkeypatch, env_value):
    monkeypatch.setenv("SWARM_BACKEND_BIN", env_value)
    tail = " pipeline-v1 land --project P --run-id run_1"
    want = _calls('"$SWARM_BACKEND_BIN"' + tail)
    assert want[0] and want[0][0]["tool"] == "pipeline_v1" and want[0][0]["sub"] == "land"
    for form in _FORMS:
        assert _calls(form + tail) == want, form
    from core import pipeline_command
    for form in _FORMS:
        assert pipeline_command.is_land(form + tail), form
        assert pipeline_command.is_create(form + " pipeline-v1 create --requirement x"), form


def test_run_owner_gate_parses_both_names_the_same(monkeypatch):
    from core import run_owner_gate
    tail = " pipeline-v1 stage-complete --project P --run-id run_1"
    for env_value in ("/a/SwarmAI-Agent", "/a/python-backend"):
        monkeypatch.setenv("SWARM_BACKEND_BIN", env_value)
        want, _ = run_owner_gate.parse_cli_calls('"$SWARM_BACKEND_BIN"' + tail)
        assert want and want[0]["run_id"] == "run_1" and want[0]["sub"] == "stage-complete"
        for form in _FORMS:
            got, _ = run_owner_gate.parse_cli_calls(form + tail)
            assert [{k: v for k, v in c.items() if k not in _STRIP} for c in got] == \
                [{k: v for k, v in c.items() if k not in _STRIP} for c in want], form


@pytest.mark.parametrize("program", ["/a/runtime/active/SwarmAI-Agent", "/a/python-backend",
                                     "/a/SWARMAI-AGENT"])
def test_run_owner_gate_rule_and_withdraw_clis_seen_under_both_names(program):
    from core import run_owner_gate
    assert run_owner_gate._RULE_CLI_RE.search(f"{program} /x/scripts/project_agent_rule.py add")
    assert run_owner_gate._WITHDRAW_CLI_RE.search(f"{program} /x/scripts/knowledge_withdraw.py k")
    assert not run_owner_gate._RULE_CLI_RE.search(f"cat {program}/project_agent_rules.py")


@pytest.mark.parametrize("program", ["/a/SwarmAI-Agent", "/a/python-backend", "/a/swarmai-agent.exe"])
def test_security_hooks_see_the_backend_program_under_both_names(program):
    from core import security_hooks as sh
    assert sh._is_link_reader_program([program, "pipeline-v1", "status"])
    assert sh._is_link_reader_program([program, "py", "-c", "x"])
    assert sh.knowledge_command_denial(f"{program} cognition find --query q")
    assert not sh._is_link_reader_program(["/a/SwarmAI", "status"])


# ── the Python readers of a deployed backend ─────────────────────────────────────────


@pytest.mark.skipif(sys.platform == "win32", reason="rsync")
@pytest.mark.parametrize("src_name", ["SwarmAI-Agent", "python-backend"])
def test_install_backend_daemon_deploys_either_name(tmp_path, src_name):
    import shutil
    if not shutil.which("rsync"):
        pytest.skip("rsync")
    from channels import install_backend_daemon as ibd
    src = tmp_path / "bundle"
    (src / "_internal").mkdir(parents=True)
    (src / src_name).write_text("build")
    daemon = tmp_path / "runtime" / "active"
    assert ibd._deploy_daemon_binary(sources=[src], daemon_dir=daemon) is True
    assert (daemon / src_name).read_text() == "build"
    # the same build again: already up to date, under whichever name it has
    assert ibd._deploy_daemon_binary(sources=[src], daemon_dir=daemon) is True


def test_install_backend_daemon_one_file_copy_drops_the_other_name(tmp_path):
    import os
    from channels import install_backend_daemon as ibd
    one_file = tmp_path / "MacOS" / "python-backend"     # the legacy one-file app binary
    one_file.parent.mkdir()
    one_file.write_text("one-file build")
    daemon = tmp_path / "active"
    daemon.mkdir()
    (daemon / "SwarmAI-Agent").write_text("older onedir")
    os.utime(daemon / "SwarmAI-Agent", (1_700_000_000, 1_700_000_000))
    assert ibd._deploy_daemon_binary(sources=[one_file], daemon_dir=daemon) is True
    assert bb.backend_exe_in(daemon) == daemon / "python-backend"
    assert not (daemon / "SwarmAI-Agent").exists()


def test_verify_build_defaults_to_the_deployed_backend_under_either_name(tmp_path, monkeypatch):
    sys.path.insert(0, str(ROOT / "backend" / "scripts"))
    import importlib
    vb = importlib.import_module("verify_build")
    seen = {}
    monkeypatch.setattr(vb, "verify_binary", lambda b: (seen.setdefault("b", b), ([], [], []))[1])
    active = tmp_path / "active"
    active.mkdir()
    (active / "python-backend").write_text("old build")
    monkeypatch.setattr("utils.runtime_paths.current_backend_dir", lambda: active)
    monkeypatch.setattr(sys, "argv", ["verify_build.py"])
    with pytest.raises(SystemExit):
        vb.main()
    assert seen["b"] == str(active / "python-backend")
