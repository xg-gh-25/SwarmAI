"""core.internal_toolkit: SwarmAI reads its internal capabilities from one private toolkit
directory, and behaves as a public install without one.

Questions answered:
- without a toolkit directory, nothing is read from one: no manifest, no skill names, only
  the shipped code host profiles, no toolkit skill in a session;
- the person's ``internal_toolkit_dir`` config entry names the directory (absolute or ``~``;
  anything else falls back to the default), and ``PUT /api/settings`` cannot set it;
- with a toolkit, code host profiles and session skills come from it; a toolkit skill wins
  over the person's older copy and over an old copy left among the built-in skills, is
  projected into a session, and cannot be changed or deleted through the skill routes;
- a manifest skill must carry the private prefix: the name alone decides what stays home;
- the shipped gate templates: the neutral no_git_push gate is tracked, ``add`` copies it and
  its test into a Brain once, and a definition enforcing it without the copy is told how.

Every name here is made up (example.test hosts, s_example-* skills; a private skill name is
assembled from ``PRIVATE_SKILL_PREFIX`` at run time).
"""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import HTTPException

from core import internal_toolkit as tk

BACKEND = Path(__file__).resolve().parents[1]
PRIVATE = tk.PRIVATE_SKILL_PREFIX


def _skill(root: Path, name: str, body: str = "") -> Path:
    d = root / name
    d.mkdir(parents=True)
    (d / "SKILL.md").write_text(f"---\nname: {name}\ndescription: {name} {body}\n---\n# {name}\n",
                                encoding="utf-8")
    return d


def _manager(tmp_path: Path):
    from core.skill_manager import SkillManager
    return SkillManager(builtin_path=tmp_path / "builtin", user_skills_path=tmp_path / "user",
                        plugin_skills_path=tmp_path / "plugin")


# ── no toolkit ────────────────────────────────────────────────────────────────

async def test_without_a_toolkit_nothing_is_read_from_one(tmp_path):
    from core import code_host_profiles as chp
    assert not tk.installed()
    assert tk.toolkit_dir().name == "internal"
    assert tk.manifest() is None
    assert not tk.is_internal_skill("s_example-build")
    assert tk.is_internal_skill(PRIVATE + "example")         # the private prefix still holds
    assert list(chp.load_profiles()) == list(chp.PUBLIC_PROFILES)
    assert chp.match("git@git.example.test:team/x.git").name == "default"
    _skill(tmp_path / "user", "s_example-mine")
    skills = await _manager(tmp_path).scan_all()
    assert skills["s_example-mine"].path == tmp_path / "user" / "s_example-mine"
    assert not [s for s in skills.values() if s.path.is_relative_to(tk.toolkit_dir())]


# ── where the toolkit is ──────────────────────────────────────────────────────

def test_the_config_entry_names_the_toolkit(tmp_path, monkeypatch):
    from core.app_config_manager import AppConfigManager
    mgr = AppConfigManager(config_path=tmp_path / "cfg" / "config.json")
    monkeypatch.setattr(AppConfigManager, "_instance", mgr)
    # conftest pins every test to the default; read this test's own config instead
    monkeypatch.setattr(tk, "_configured", lambda: tk._configured_from(AppConfigManager.instance()))
    assert mgr.get(tk.CONFIG_KEY) == ""                       # the default: <data dir>/internal
    default = tk.toolkit_dir()
    kit = tmp_path / "kit"
    mgr.update({tk.CONFIG_KEY: str(kit)})
    assert tk.toolkit_dir() == kit and not tk.installed()
    kit.mkdir()
    assert tk.installed() and tk.skills_dir() == kit / "skills"
    mgr.update({tk.CONFIG_KEY: "~/kit-example"})
    assert tk.toolkit_dir() == Path.home() / "kit-example"
    mgr.update({tk.CONFIG_KEY: "relative/kit"})               # not absolute: not used
    assert tk.toolkit_dir() == default


def test_an_agent_cannot_set_the_entry_through_the_settings_route():
    from core.app_config_manager import DEFAULT_CONFIG
    from routers.settings import WRITABLE_KEYS
    assert tk.CONFIG_KEY in DEFAULT_CONFIG and tk.CONFIG_KEY not in WRITABLE_KEYS


# ── with a toolkit ────────────────────────────────────────────────────────────

def test_code_host_profiles_come_from_the_toolkit():
    from core import code_host_profiles as chp
    d = tk.profiles_dir()
    d.mkdir(parents=True)
    (d / "example.yaml").write_text("""profiles:
  - name: example-internal
    hosts: ["git.example.test"]
    kind: internal
    delivery_contract: {remote_kind: self-hosted-main, review_path: example-review, auto_send: manual-push}
""", encoding="utf-8")
    p = chp.match("git@git.example.test:team/x.git")
    assert p.name == "example-internal" and p.kind == "internal"
    assert chp.match("https://github.com/o/x.git").name == "github"


async def test_session_skills_come_from_the_toolkit(tmp_path):
    from core.projection_layer import ProjectionLayer
    kit = _skill(tk.skills_dir(), "s_example-tool", "from the toolkit")
    _skill(tmp_path / "user", "s_example-tool", "an older personal copy")
    _skill(tmp_path / "user", "s_example-mine")
    sm = _manager(tmp_path)
    skills = await sm.scan_all()
    assert {"s_example-tool", "s_example-mine"} <= set(skills)
    tool = skills["s_example-tool"]
    assert tool.source_tier == "user" and tool.path == kit and "from the toolkit" in tool.description
    assert ProjectionLayer(sm)._validate_skill_source(tool.path)
    with pytest.raises(HTTPException) as e:
        await sm.update_skill("s_example-tool", description="changed")
    assert e.value.status_code == 403
    with pytest.raises(HTTPException) as e:
        await sm.delete_skill("s_example-tool")
    assert e.value.status_code == 403
    assert (kit / "SKILL.md").is_file() and "from the toolkit" in (kit / "SKILL.md").read_text()
    await sm.update_skill("s_example-mine", description="still mine to edit")


async def test_toolkit_skills_are_projected_into_a_session(tmp_path):
    from core.projection_layer import ProjectionLayer
    _skill(tk.skills_dir(), "s_example-tool")
    ws = tmp_path / "ws"
    ws.mkdir()
    await ProjectionLayer(_manager(tmp_path)).project_skills(ws, allow_all=True)
    assert (ws / ".claude" / "skills" / "s_example-tool" / "SKILL.md").is_file()


def test_the_manifest_lists_private_skills_and_gates():
    listed = PRIVATE + "example-listed"
    tk.toolkit_dir().mkdir(parents=True)
    f = tk.toolkit_dir() / "toolkit.toml"
    f.write_text(f'[internal_brain]\nskills = ["{listed}"]\ngates = ["no_git_push"]\n', encoding="utf-8")
    assert tk.manifest() == tk.Manifest(skills=(listed,), gates=("no_git_push",))
    f.write_text('[internal_brain]\nskills = ["s_example-public"]\n', encoding="utf-8")
    with pytest.raises(tk.ToolkitError, match="must be named"):
        tk.manifest()
    f.write_text("[internal_brain\n", encoding="utf-8")
    with pytest.raises(tk.ToolkitError, match="not valid TOML"):
        tk.manifest()


async def test_an_old_builtin_copy_never_shadows_the_toolkits(tmp_path):
    name = PRIVATE + "example-tool"
    _skill(tmp_path / "builtin", name, "an old copy among the built-in skills")
    _skill(tmp_path / "builtin", "s_example-shipped")
    kit = _skill(tk.skills_dir(), name, "from the toolkit")
    skills = await _manager(tmp_path).scan_all()
    assert skills[name].path == kit and skills[name].source_tier == "user"
    assert skills["s_example-shipped"].source_tier == "built-in"


def test_a_toolkit_gate_wins_over_the_shipped_template():
    from core.gate_templates import template
    assert tk.gate_source("no_git_push") == template("no_git_push")
    tk.gates_dir().mkdir(parents=True)
    (tk.gates_dir() / "no_git_push.py").write_text("# the toolkit's own\n", encoding="utf-8")
    assert tk.gate_source("no_git_push") == tk.gates_dir() / "no_git_push.py"
    assert tk.gate_source("example_missing") is None


# ── gate templates ────────────────────────────────────────────────────────────

def _brain(tmp_path: Path) -> Path:
    d = tmp_path / "ws" / "Projects" / "Example"
    (d / "2-understanding").mkdir(parents=True)
    return d


def test_the_neutral_no_git_push_template_is_tracked_and_added_once(tmp_path):
    from core import gate_templates as gt
    assert "no_git_push" in gt.names()
    tracked = subprocess.run(["git", "ls-files", "templates/gate-templates"], cwd=BACKEND,
                             capture_output=True, text=True, check=True).stdout.split()
    assert {"templates/gate-templates/no_git_push.py",
            "templates/gate-templates/test_no_git_push.py"} <= set(tracked)
    d = _brain(tmp_path)
    assert gt.install(d, "no_git_push") == ["3-gates/no_git_push.py", "3-gates/test_no_git_push.py"]
    (d / "3-gates" / "no_git_push.py").write_text("# edited by the person\n", encoding="utf-8")
    assert gt.install(d, "no_git_push") == []
    assert (d / "3-gates" / "no_git_push.py").read_text() == "# edited by the person\n"
    with pytest.raises(ValueError, match="no gate template"):
        gt.install(d, "example_missing")
    # a link in 3-gates/ is never written through, even one that leads nowhere yet
    target = tmp_path / "outside" / "hook"
    (d / "3-gates" / "test_no_git_push.py").unlink()
    (d / "3-gates" / "test_no_git_push.py").symlink_to(target)
    assert gt.install(d, "no_git_push") == [] and not target.exists()
    e = _brain(tmp_path / "e")
    (tmp_path / "elsewhere").mkdir()
    (e / "3-gates").symlink_to(tmp_path / "elsewhere", target_is_directory=True)
    with pytest.raises(ValueError, match="not a directory of the Brain"):
        gt.install(e, "no_git_push")
    assert list((tmp_path / "elsewhere").iterdir()) == []
    (d / "3-gates" / "test_no_git_push.py").unlink()
    from core.project_agent import gate_files
    assert set(gate_files(d)) == {"no_git_push"}               # its test is not a gate


def test_the_add_command_copies_a_template_into_a_brain(tmp_path):
    d = _brain(tmp_path)
    p = subprocess.run([sys.executable, "-m", "core.gate_templates", "add", str(d), "no_git_push"],
                       cwd=BACKEND, capture_output=True, text=True, timeout=60)
    assert p.returncode == 0, p.stderr
    assert json.loads(p.stdout)["copied"] == ["3-gates/no_git_push.py", "3-gates/test_no_git_push.py"]
    p = subprocess.run([sys.executable, "-m", "core.gate_templates", "list"], cwd=BACKEND,
                       capture_output=True, text=True, timeout=60)
    assert "no_git_push" in json.loads(p.stdout)["templates"]


def test_enforcing_a_template_the_brain_lacks_says_how_to_add_it(tmp_path):
    from core.project_agent import validate
    d = _brain(tmp_path)
    doc = {"schema": 2, "gates": {"enforce": ["no_git_push"]},
           "modes": [{"id": "research", "when": "x", "skills": [], "repos": []}]}
    joined = " | ".join(validate(doc, d))
    assert "gates that do not exist: ['no_git_push']" in joined
    assert "core.gate_templates add Example no_git_push" in joined
    from core.gate_templates import install
    install(d, "no_git_push")
    assert "no_git_push" not in " | ".join(validate(doc, d))


def test_the_template_refuses_a_push_as_a_brain_gate_runs_it(tmp_path):
    from core.gate_templates import template
    from core.project_agent_session import _run_one
    body = template("no_git_push").read_bytes()
    push = json.dumps({"tool_name": "Bash", "tool_input": {"command": "cd x && git push"}}).encode()
    status = json.dumps({"tool_name": "Bash", "tool_input": {"command": "git status"}}).encode()
    reason = _run_one("no_git_push", body, push)
    assert reason and reason.startswith("Brain gate no_git_push refused this:")
    assert _run_one("no_git_push", body, status) is None


def test_a_test_never_reads_the_persons_configured_toolkit(tmp_path, monkeypatch):
    """conftest pins every test to <its data dir>/internal: a test writes and deletes there,
    so a toolkit the person's config names must never be the one it touches."""
    from config import get_app_data_dir
    from core.app_config_manager import AppConfigManager
    mgr = AppConfigManager(config_path=tmp_path / "cfg" / "config.json")
    mgr.update({tk.CONFIG_KEY: str(tmp_path / "the-persons-toolkit")})
    monkeypatch.setattr(AppConfigManager, "_instance", mgr)
    assert tk.toolkit_dir() == Path(get_app_data_dir()) / "internal"
