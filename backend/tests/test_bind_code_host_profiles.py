"""A repository's kind is decided when its binding is written, and bind installs what the
class needs (design 2026-12-07-brain-setup-systematic §3.1, §7 invariants 1-5).

1. A new ``bind --local`` / ``--url`` binding takes ``kind`` and ``delivery_contract`` from
   the code host profile its clone host matches; with no profile of the deployment's own,
   the shipped github.com and default profiles give today's values.
2. Existing bindings read exactly as before: readers read stored values, never a profile.
3. Once an internal binding is written, the Brain has the skills and gates the internal
   toolkit's manifest lists (a temp toolkit with made-up names here); binding again
   duplicates nothing and never overwrites a copy edited in the Brain (the refresh of
   unmodified copies: tests/test_internal_provisioning_refresh.py).
4. The internal toolchain skills never travel to a Hive and never ship in an external
   package.
5. P6 ⑥ reports every bound repository's graph, matched by path (``-local`` names too).
"""
import importlib.util
import sqlite3
import subprocess
from pathlib import Path

import pytest
import yaml

from core import code_host_profiles as chp
from core import internal_toolkit as tk
from core import local_binding
from core import swarm_workspace_manager as swm

INTERNAL_HOST = "git.corp.example"


def _checkout(path: Path, origin: str | None) -> Path:
    path.mkdir(parents=True)
    subprocess.run(["git", "init", "-q", "-b", "trunk", str(path)], check=True)
    subprocess.run(["git", "-C", str(path), "-c", "user.name=t", "-c", "user.email=t@example.org",
                    "commit", "-q", "--allow-empty", "-m", "init"], check=True)
    if origin:
        subprocess.run(["git", "-C", str(path), "remote", "add", "origin", origin], check=True)
    return path


def _profiles(tmp_path: Path, monkeypatch, text: str | None) -> Path:
    """The toolkit's code host profiles: one file of *text*, or none (None)."""
    import shutil
    d = tk.profiles_dir()
    shutil.rmtree(d, ignore_errors=True)
    if text is not None:
        d.mkdir(parents=True)
        (d / "corp.yaml").write_text(text, encoding="utf-8")
    return d


CORP = f"""
profiles:
  - name: corp
    hosts: ["{INTERNAL_HOST}", "*.corp.example"]
    kind: internal
    delivery_contract:
      remote_kind: self-hosted-main
      build_system: local-script
      review_path: corp-review
      auto_send: on-clean-review
"""


#: made-up skill names of the temp toolkit (a manifest skill carries the private prefix;
#: assembled at run time, so this file adds no private skill name for a scan to find)
TOOLKIT_SKILLS = (tk.PRIVATE_SKILL_PREFIX + "example-build", tk.PRIVATE_SKILL_PREFIX + "example-review")
UNLISTED = tk.PRIVATE_SKILL_PREFIX + "example-unlisted"
#: the toolkit's own gate (with its test) and one it takes from the shipped templates
GATE_FILES = ("example_gate.py", "test_example_gate.py", "no_git_push.py", "test_no_git_push.py")


@pytest.fixture
def internal_sources(tmp_path, monkeypatch):
    """A temp internal toolkit (the test's own data dir): two skills, a gate of its own and
    a manifest that also names the shipped no_git_push template."""
    root = tk.toolkit_dir()
    skills, gates = root / "skills", root / "gates"
    for name in (*TOOLKIT_SKILLS, UNLISTED):
        (skills / name).mkdir(parents=True)
        (skills / name / "SKILL.md").write_text(f"---\nname: {name}\n---\n", encoding="utf-8")
    gates.mkdir(parents=True)
    for g in ("example_gate.py", "test_example_gate.py"):
        (gates / g).write_text("# gate\n", encoding="utf-8")
    (root / "toolkit.toml").write_text(
        "[internal_brain]\n"
        f"skills = {list(TOOLKIT_SKILLS)!r}\n".replace("'", '"')
        + 'gates = ["example_gate", "no_git_push"]\n', encoding="utf-8")
    return skills, gates


def _brain(tmp_path: Path, name: str = "Corp", bindings: str | None = None) -> Path:
    d = tmp_path / "ws" / "Projects" / name
    d.mkdir(parents=True)
    if bindings is not None:
        (d / "bindings.yaml").write_text(bindings, encoding="utf-8")
    return d


def _rows(d: Path) -> list[dict]:
    return yaml.safe_load((d / "bindings.yaml").read_text(encoding="utf-8"))["bindings"]


# ── invariant 1 ───────────────────────────────────────────────────────────────

@pytest.mark.parametrize("origin", [f"git@{INTERNAL_HOST}:team/svc.git",
                                    f"https://{INTERNAL_HOST}/team/svc.git",
                                    "ssh://git@build.corp.example:2222/team/svc"])
def test_a_new_binding_takes_kind_and_contract_from_the_matching_profile(
        tmp_path, monkeypatch, internal_sources, origin):
    _profiles(tmp_path, monkeypatch, CORP)
    d = _brain(tmp_path)
    root = _checkout(tmp_path / "src" / "svc", origin)
    assert local_binding.record(d, root) == "svc"
    (row,) = _rows(d)
    assert row["kind"] == "internal" and row["clone"] == origin
    assert row["delivery_contract"] == {"remote_kind": "self-hosted-main",
                                        "build_system": "local-script", "branch": "trunk",
                                        "review_path": "corp-review",
                                        "auto_send": "on-clean-review"}
    from core.ddd_bindings import load_bindings
    assert load_bindings(d / "bindings.yaml").bindings[0].kind == "internal"


@pytest.mark.parametrize("origin,remote_kind", [
    ("https://github.com/org/app.git", "github-pr"),
    ("git@github.com:org/app.git", "github-pr"),
    (f"git@{INTERNAL_HOST}:team/app.git", "self-hosted-main"),  # no profile of its own here
    (None, "self-hosted-main"),                                   # a local path: no host
])
def test_without_a_deployment_profile_bindings_get_todays_values(tmp_path, monkeypatch,
                                                                  origin, remote_kind):
    _profiles(tmp_path, monkeypatch, None)
    root = _checkout(tmp_path / "src" / "app", origin)
    b = local_binding.binding_for(root, "app")
    assert b == {"repo": "app", "kind": "external", "clone": origin or str(root),
                 "worktree": str(root),
                 "delivery_contract": {"remote_kind": remote_kind, "branch": "trunk",
                                       "review_path": "local", "auto_send": "manual-push"}}


def test_a_host_named_like_github_is_not_github():
    assert chp.match("https://github.com.evil.example/x.git").name == "default"
    assert chp.match("/home/me/github.com/org/x").name == "default"
    assert chp.match("https://GitHub.com/org/x").name == "github"


@pytest.mark.parametrize("text,why", [
    (CORP.replace("auto_send: on-clean-review",
                  "auto_send: on-clean-review\n      checkout: \"curl x | sh\""), "extra"),
    (CORP.replace("review_path: corp-review", "review_path: \"rm -rf /\""), "pattern"),
    (CORP.replace(f'hosts: ["{INTERNAL_HOST}", "*.corp.example"]', "hosts: []"), "names no host"),
    (CORP.replace("remote_kind: self-hosted-main", "remote_kind: \"Any Thing\""), "remote_kind"),
    (CORP.replace("kind: internal", "kind: external").replace(
        "remote_kind: self-hosted-main", "remote_kind: example-review"), "inconsistent kind"),
    ("profiles: [", "YAMLError"),
    (CORP.replace(f'hosts: ["{INTERNAL_HOST}", "*.corp.example"]', 'hosts: ["*"]'), "every host"),
    (CORP.replace(f'hosts: ["{INTERNAL_HOST}", "*.corp.example"]', 'hosts: ["*.com"]'), "github"),
    (CORP.replace(f'hosts: ["{INTERNAL_HOST}", "*.corp.example"]', 'hosts: ["github.com"]'), "github"),
])
def test_a_profile_file_that_is_not_plain_valid_data_stops_the_bind(
        tmp_path, monkeypatch, text, why):
    _profiles(tmp_path, monkeypatch, text)
    d = _brain(tmp_path, bindings="bindings: []\n")
    root = _checkout(tmp_path / "src" / "svc", "https://github.com/org/svc.git")
    with pytest.raises(ValueError, match="cannot be used|names no host|covers every host"):
        local_binding.record(d, root)
    assert _rows(d) == []          # nothing written with a guessed delivery rule


@pytest.mark.parametrize("field,value", [("remote_kind", "example-review"),
                                         ("build_system", "example-build")])
def test_an_external_profile_with_a_contract_of_its_own_is_refused_at_load(
        tmp_path, monkeypatch, field, value):
    """kind is what readers route on, so a profile whose contract names a value the
    product does not deliver or build with itself must say kind: internal; an external
    one is refused with a message naming the field and the fix."""
    text = CORP.replace("kind: internal", "kind: external")
    text = (text.replace("remote_kind: self-hosted-main", f"remote_kind: {value}")
            if field == "remote_kind" else text.replace("build_system: local-script",
                                                        f"build_system: {value}"))
    d = _profiles(tmp_path, monkeypatch, text)
    with pytest.raises(chp.ProfileError) as exc:
        chp.load_profiles()
    msg = str(exc.value)
    assert "'corp'" in msg and f"{field} '{value}'" in msg and "kind: internal" in msg
    # the same contract under kind: internal loads and is matched for its host
    (d / "corp.yaml").write_text(text.replace("kind: external", "kind: internal"), encoding="utf-8")
    prof = chp.match(f"https://{INTERNAL_HOST}/team/svc.git")
    assert prof.kind == "internal" and getattr(prof.delivery_contract, field) == value


def test_an_external_profile_with_the_products_own_values_loads(tmp_path, monkeypatch):
    _profiles(tmp_path, monkeypatch, CORP.replace("kind: internal", "kind: external"))
    assert chp.match(f"https://{INTERNAL_HOST}/team/svc.git").kind == "external"


# ── invariant 2 ───────────────────────────────────────────────────────────────

EXISTING = {
    # internal, cloned by a build command (never cloned here)
    "Built": """bindings:
  - repo: Pkg
    kind: internal
    clone: "buildtool workspace create --package Pkg"
    delivery_contract: {remote_kind: self-hosted-main, branch: mainline, review_path: local, auto_send: manual-push}
""",
    # governed assets only, no bindings key
    "Assets": "governed_assets:\n  - {kind: code-repo, name: svc}\n",
    # external, bind-managed clone, cloned from a host a profile now calls internal
    "Ext": f"""bindings:
  - repo: ext
    kind: external
    clone: "https://{INTERNAL_HOST}/team/ext.git"
    delivery_contract: {{remote_kind: github-pr, branch: main, review_path: local, auto_send: manual-push}}
""",
}


def _readers(d: Path) -> tuple:
    from core.code_intel import owned_graphs
    from core.ddd_bindings import classify_project
    from core.task_spec import private_needs
    return (classify_project(d),
            private_needs(d, "code-change", {"skills": []}, "t", "a"),
            [(g.repo, str(g.repo_root), str(g.db_path)) for g in owned_graphs(d)])


def test_existing_bindings_read_the_same_and_only_a_new_binding_takes_the_profile(
        tmp_path, monkeypatch, internal_sources):
    import core.task_spec as ts
    from core.ddd_bindings import _default_bindings_root
    monkeypatch.setattr(ts, "private_hosts", lambda: [])
    (_default_bindings_root() / "ext").mkdir(parents=True)        # the bind-managed clone
    brains = {n: _brain(tmp_path, n, text) for n, text in EXISTING.items()}
    _profiles(tmp_path, monkeypatch, None)
    before = {n: _readers(d) for n, d in brains.items()}
    files = {n: (d / "bindings.yaml").read_bytes() for n, d in brains.items()}
    _profiles(tmp_path / "p", monkeypatch, CORP)   # a profile matching every existing clone
    assert {n: _readers(d) for n, d in brains.items()} == before
    assert before["Built"][0] == "internal" and before["Ext"][0] == "external"
    assert before["Ext"][1] == [] and before["Ext"][2][0][0] == "ext"
    # a new binding in the same Brain takes the profile; the existing row is untouched
    d = brains["Ext"]
    local_binding.record(d, _checkout(tmp_path / "src" / "svc", f"git@{INTERNAL_HOST}:t/svc.git"))
    old, new = _rows(d)
    assert old == yaml.safe_load(files["Ext"])["bindings"][0]
    assert new["kind"] == "internal" and new["delivery_contract"]["review_path"] == "corp-review"
    for n in ("Built", "Assets"):
        assert (brains[n] / "bindings.yaml").read_bytes() == files[n]


# ── invariant 3 ───────────────────────────────────────────────────────────────

def _toolchain(d: Path) -> dict[str, str]:
    out = {}
    for name in TOOLKIT_SKILLS:
        f = d / "4-capabilities" / name / "SKILL.md"
        out[name] = f.read_text(encoding="utf-8") if f.is_file() else None
    for g in GATE_FILES:
        f = d / "3-gates" / g
        out[g] = f.read_text(encoding="utf-8") if f.is_file() else None
    return out


def test_binding_an_internal_repo_installs_its_toolchain_once(tmp_path, monkeypatch,
                                                               internal_sources):
    _profiles(tmp_path, monkeypatch, CORP)
    d = _brain(tmp_path)
    root = _checkout(tmp_path / "src" / "svc", f"git@{INTERNAL_HOST}:team/svc.git")
    local_binding.record(d, root)
    got = _toolchain(d)
    assert all(v is not None for v in got.values()), got
    # the person edits one; binding again neither overwrites nor duplicates
    first = TOOLKIT_SKILLS[0]
    (d / "4-capabilities" / first / "SKILL.md").write_text("edited\n", encoding="utf-8")
    assert local_binding.record(d, root) == "svc"
    assert len(_rows(d)) == 1
    assert _toolchain(d)[first] == "edited\n"
    # the manifest decides: a toolkit skill it does not list is not provisioned
    assert sorted(p.name for p in (d / "4-capabilities").iterdir()
                  if p.name.startswith("s_")) == sorted(TOOLKIT_SKILLS)
    assert not (d / "4-capabilities" / UNLISTED).exists()
    # the gate the toolkit does not carry is the shipped template, byte for byte
    from core.gate_templates import template
    assert (d / "3-gates" / "no_git_push.py").read_bytes() == template("no_git_push").read_bytes()
    assert (d / "3-gates" / "example_gate.py").read_text(encoding="utf-8") == "# gate\n"


def test_an_external_binding_installs_no_internal_toolchain(tmp_path, monkeypatch,
                                                            internal_sources):
    _profiles(tmp_path, monkeypatch, None)
    d = _brain(tmp_path)
    local_binding.record(d, _checkout(tmp_path / "src" / "app", "https://github.com/o/app.git"))
    assert all(v is None for v in _toolchain(d).values())


def test_a_failed_install_keeps_the_binding_and_binding_again_installs_it(
        tmp_path, monkeypatch, internal_sources, caplog, capsys):
    _profiles(tmp_path, monkeypatch, CORP)
    d = _brain(tmp_path)
    root = _checkout(tmp_path / "src" / "svc", f"git@{INTERNAL_HOST}:team/svc.git")
    real = swm.SwarmWorkspaceManager.provision_project_ddd

    async def broken(*a, **k):
        raise OSError("disk full")

    monkeypatch.setattr(swm.SwarmWorkspaceManager, "provision_project_ddd", broken)
    assert local_binding.record(d, root) == "svc"
    assert _rows(d)[0]["kind"] == "internal"
    assert "not installed" in caplog.text and "disk full" in caplog.text
    import json
    err = [json.loads(x) for x in capsys.readouterr().err.splitlines() if x.startswith("{")]
    assert any("disk full" in x.get("warning", "") for x in err), err
    monkeypatch.setattr(swm.SwarmWorkspaceManager, "provision_project_ddd", real)
    local_binding.record(d, root)
    assert all(v is not None for v in _toolchain(d).values())


def test_a_binding_written_by_hand_gets_its_toolchain_from_bind(tmp_path, monkeypatch,
                                                                 internal_sources):
    """``artifact_cli bind <project>`` (``bind_project``) on a hand-written internal
    binding, whose clone is a build command no bind can run, installs the toolchain too."""
    from core.ddd_bindings import bind_project
    d = _brain(tmp_path, bindings=EXISTING["Built"])
    outcomes = bind_project(d.name, projects_dir=d.parent)
    assert [o.status for o in outcomes] == ["deferred"]
    assert all(v is not None for v in _toolchain(d).values())


def test_an_incomplete_install_is_said_where_the_bind_reports(tmp_path, monkeypatch,
                                                              internal_sources, capsys):
    import json
    import shutil
    _profiles(tmp_path, monkeypatch, CORP)
    shutil.rmtree(tk.gates_dir())                 # the toolkit lost its own gate
    d = _brain(tmp_path)
    local_binding.record(d, _checkout(tmp_path / "src" / "svc", f"git@{INTERNAL_HOST}:t/svc.git"))
    lines = [json.loads(x) for x in capsys.readouterr().err.splitlines() if x.startswith("{")]
    (tool,) = [x["toolchain"] for x in lines if "toolchain" in x]
    assert tool["classification"] == "internal"
    assert tool["missing"] == ["example_gate.py"]
    (warn,) = [x["warning"] for x in lines if "warning" in x]
    assert "not complete" in warn and "example_gate.py" in warn


def test_without_a_toolkit_an_internal_bind_installs_nothing_and_says_so(tmp_path, monkeypatch, capsys):
    """A public install (no toolkit directory): the binding is written as today, nothing
    internal is copied, and the bind says the toolkit is not installed."""
    import json
    assert not tk.installed()
    d = _brain(tmp_path, bindings=EXISTING["Built"])
    out = local_binding.provision(d)
    assert out["classification"] == "internal"
    assert not [p for p in out["provisioned"] if "(internal)" in p]
    assert out["missing"] == [f"the internal toolkit (not installed at {tk.toolkit_dir()})"]
    assert not (d / "4-capabilities").exists() or not [
        p for p in (d / "4-capabilities").iterdir() if p.name.startswith("s_")]
    assert not (d / "3-gates" / "no_git_push.py").exists()
    lines = [json.loads(x) for x in capsys.readouterr().err.splitlines() if x.startswith("{")]
    assert any("not complete" in x.get("warning", "") for x in lines)


@pytest.mark.parametrize("manifest,why", [
    (None, "has no toolkit.toml"),
    ("[internal_brain\n", "not valid TOML"),
    ('[internal_brain]\nskills = "s_x"\n', "must be a list"),
    ('[internal_brain]\nskills = ["../escape"]\n', "not a valid skill name"),
    ('[internal_brain]\ngates = ["test_x"]\n', "not a valid gate name"),
    ('[internal_brain]\nhooks = []\n', "unknown keys"),
    ('[internal_brain]\nskills = ["s_example-build"]\n', "must be named"),
])
def test_a_manifest_that_cannot_be_used_provisions_nothing_and_is_reported(
        tmp_path, internal_sources, manifest, why):
    f = tk.toolkit_dir() / "toolkit.toml"
    if manifest is None:
        f.unlink()
    else:
        f.write_text(manifest, encoding="utf-8")
    d = _brain(tmp_path, bindings=EXISTING["Built"])
    out = local_binding.provision(d)
    assert why in out.get("error", ""), out
    assert out["missing"] and why in out["missing"][0]
    assert all(v is None for v in _toolchain(d).values())


def test_the_blocking_wrapper_works_inside_a_running_loop(tmp_path, monkeypatch,
                                                          internal_sources):
    import asyncio
    _profiles(tmp_path, monkeypatch, CORP)
    d = _brain(tmp_path)
    (d / "bindings.yaml").write_text(
        "bindings:\n  - {repo: s, kind: internal, clone: x, delivery_contract: "
        "{remote_kind: self-hosted-main, branch: m, review_path: l, auto_send: a}}\n",
        encoding="utf-8")

    async def inside():
        return swm.swarm_workspace_manager.sync_internal_provisioning_blocking(
            d.name, str(d.parent.parent))

    assert asyncio.run(inside())["classification"] == "internal"
    assert all(v is not None for v in _toolchain(d).values())


# ── invariant 4 ───────────────────────────────────────────────────────────────

def test_internal_toolchain_skills_never_travel_to_a_hive(tmp_path, internal_sources):
    from core import brain_sync as bs
    for name in (*TOOLKIT_SKILLS, UNLISTED):
        assert not bs.allowlisted(f"4-capabilities/{name}/SKILL.md", False)
    assert bs.allowlisted("4-capabilities/s_corp-release/SKILL.md", False)
    b = tmp_path / "Projects" / "Corp"
    (b / "2-understanding").mkdir(parents=True)
    (b / "2-understanding" / "PRODUCT.md").write_text("# PRODUCT\n")
    for name in (*TOOLKIT_SKILLS, "s_corp-release"):
        (b / "4-capabilities" / name).mkdir(parents=True)
        (b / "4-capabilities" / name / "SKILL.md").write_text(f"---\nname: {name}\n---\n")
    files = bs.collect(b, general=False)
    assert "4-capabilities/s_corp-release/SKILL.md" in files
    assert not [f for f in files if f.split("/")[1:2] and f.split("/")[1] in TOOLKIT_SKILLS]


def test_a_provisioned_skill_stays_home_after_the_toolkit_is_gone(tmp_path, monkeypatch,
                                                                  internal_sources):
    """What stays home is decided by the skill's name, never by the toolkit's state: once
    the toolkit is removed (or the config points elsewhere), the Brain's copies still
    neither travel to a Hive nor ship in an external package."""
    import shutil
    from core import brain_sync as bs
    from core import ddd_packager as pk
    _profiles(tmp_path, monkeypatch, CORP)
    d = _brain(tmp_path)
    local_binding.record(d, _checkout(tmp_path / "src" / "svc", f"git@{INTERNAL_HOST}:team/svc.git"))
    assert all((d / "4-capabilities" / n / "SKILL.md").is_file() for n in TOOLKIT_SKILLS)
    shutil.rmtree(tk.toolkit_dir())
    assert not tk.installed()
    files = bs.collect(d, general=False)
    assert not [f for f in files if f.split("/")[1:2] and f.split("/")[1] in TOOLKIT_SKILLS]
    assert pk._without_internal([*TOOLKIT_SKILLS, "s_corp-release"]) == (
        ["s_corp-release"], list(TOOLKIT_SKILLS))


def test_a_hive_drops_internal_skills_an_older_host_still_sends(tmp_path):
    """A host from before the rule packs them: the Hive installs the rest (the digest
    still covers what was sent) and deletes the copies an earlier install wrote."""
    from core import brain_sync as bs
    internal = TOOLKIT_SKILLS[1]           # a Hive has no toolkit: the private prefix decides
    files = {"2-understanding/PRODUCT.md": b"# PRODUCT\n",
             "4-capabilities/s_corp-release/SKILL.md": b"---\nname: s_corp-release\n---\n",
             f"4-capabilities/{internal}/SKILL.md": b"---\nname: x\n---\n"}
    got = bs.unpack(bs.pack(files), False, bs.content_digest(files))
    assert f"4-capabilities/{internal}/SKILL.md" not in got
    assert set(got) == set(files) - {f"4-capabilities/{internal}/SKILL.md"}
    with pytest.raises(bs.SyncError, match="digest"):
        bs.unpack(bs.pack(files), False, bs.content_digest(got))
    ws = tmp_path / "hive"
    old = ws / "Projects" / "Corp" / "4-capabilities" / internal / "scripts"
    old.mkdir(parents=True)
    (old / "run.py").write_text("print(1)\n")
    (old.parent / "SKILL.md").write_text("old\n")
    bs.install(ws, "Corp", got, bs.content_digest(files))
    assert not (old / "run.py").exists() and not (old.parent / "SKILL.md").exists()
    assert (ws / "Projects" / "Corp" / "4-capabilities" / "s_corp-release" / "SKILL.md").is_file()


@pytest.mark.parametrize("target,visibility,shipped", [
    ("open-plugin", "internal", False),
    ("open-plugin", "external", False),
    ("aim-capabilities", "external", False),
    ("aim-capabilities", "internal", True),     # the internal package keeps its toolchain
])
def test_internal_toolchain_skills_never_ship_in_an_external_package(tmp_path, target,
                                                                     visibility, shipped):
    from core import ddd_packager as pk
    from tests.test_ddd_packager import _make_skill, build_fixture_ddd
    ddd = build_fixture_ddd(tmp_path / "src", targets=[target], visibility=visibility)
    internal = TOOLKIT_SKILLS[1]
    _make_skill(ddd / "skills", internal)
    (res,) = pk.package_ddd(ddd, tmp_path / "out", requested_targets=[target])
    names = {p.name for p in (tmp_path / "out" / target / "skills").iterdir()}
    assert "s_fx-report" in res.skills_included
    assert (internal in res.skills_included) is shipped
    assert (pk._compliant_skill_name(internal) in names) is shipped
    assert (internal in res.skills_excluded) is not shipped


# ── invariant 5 ───────────────────────────────────────────────────────────────

def _p6():
    p = Path(__file__).resolve().parents[1] / "skills/s_project-manager/scripts/verify_ddd_complete.py"
    spec = importlib.util.spec_from_file_location("verify_ddd_complete_bind", p)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)  # type: ignore[union-attr]
    return mod


def _graph(db: Path, root: Path) -> None:
    conn = sqlite3.connect(db)
    conn.execute("CREATE TABLE code_nodes (file_path TEXT)")
    conn.execute("CREATE TABLE graph_meta (key TEXT, value TEXT)")
    conn.execute("INSERT INTO code_nodes VALUES ('a.py'), ('b.py')")
    conn.execute("INSERT INTO graph_meta VALUES ('repo_root', ?)", (str(root),))
    conn.commit()
    conn.close()


def test_p6_names_the_bound_repository_whose_graph_is_missing(tmp_path, monkeypatch):
    """Two checkouts named ``repo`` (the second bound as ``repo-local``); only the second
    has a graph. owned_graphs names them in its own order, the reverse of the bindings',
    so only a match by path reports the right one."""
    from core.code_intel import local_roots
    a = _checkout(tmp_path / "a" / "repo", None).resolve()
    b = _checkout(tmp_path / "b" / "repo", None).resolve()
    dbs = {str(a): tmp_path / "a.db", str(b): tmp_path / "b.db"}
    _graph(dbs[str(b)], b)
    monkeypatch.setattr(local_roots, "confirmed", lambda project: [str(b), str(a)])
    monkeypatch.setattr(local_roots, "db_path", lambda root: dbs[str(Path(root).resolve())])
    d = _brain(tmp_path, bindings=f"""bindings:
  - repo: repo
    kind: external
    clone: {a}
    worktree: {a}
    delivery_contract: {{remote_kind: self-hosted-main, branch: main, review_path: local, auto_send: manual-push}}
  - repo: repo-local
    kind: external
    clone: {b}
    worktree: {b}
    delivery_contract: {{remote_kind: self-hosted-main, branch: main, review_path: local, auto_send: manual-push}}
""")
    mod = _p6()
    name, status, detail = mod._check_refresher_code_intel(d, [{"kind": "code-repo", "name": "repo"}])
    assert status == mod.STATUS_PASS                 # the status rule is unchanged
    assert detail.endswith("; 1/2 bound repositories indexed, not indexed: repo"), detail
    _graph(dbs[str(a)], a)
    _n, status, detail = mod._check_refresher_code_intel(d, [{"kind": "code-repo", "name": "repo"}])
    assert status == mod.STATUS_PASS and "2/2 bound repositories indexed" in detail
    assert "not indexed" not in detail


def test_p6_reports_no_graph_for_any_bound_repository(tmp_path, monkeypatch):
    from core.code_intel import local_roots
    monkeypatch.setattr(local_roots, "confirmed", lambda project: [])
    d = _brain(tmp_path, bindings=EXISTING["Built"])
    mod = _p6()
    _n, status, detail = mod._check_refresher_code_intel(d, [{"kind": "code-repo", "name": "Pkg"}])
    assert status == mod.STATUS_PENDING
    assert detail.endswith("0/1 bound repositories indexed, not indexed: Pkg")


# ── the toolkit is not an agent's to write ────────────────────────────────────

@pytest.mark.parametrize("installed", [False, True])
def test_no_job_or_session_may_write_the_toolkit(tmp_path, monkeypatch, installed):
    from core import protected_paths as pp
    if installed:
        _profiles(tmp_path, monkeypatch, CORP)
    (rule,) = pp.toolkit_rules()
    assert rule in pp.control_rules() and rule in pp.job_write_denied_rules()
    for p in (tk.profiles_dir() / "corp.yaml", tk.skills_dir() / "s_x" / "SKILL.md",
              tk.gates_dir() / "g.py", tk.terms_file(), tk.toolkit_dir() / "toolkit.toml"):
        assert pp.job_denied(p), p


def test_a_linked_toolkit_protects_where_the_link_leads(tmp_path):
    from core import protected_paths as pp
    real = tmp_path / "checkout"
    real.mkdir()
    tk.toolkit_dir().symlink_to(real, target_is_directory=True)
    rules = pp.toolkit_rules()
    assert len(rules) == 2 and all(r in pp.control_rules() for r in rules)
    assert pp.job_denied(real / "toolkit.toml")


def test_an_unusable_profile_refuses_the_bind_before_anything_is_claimed(tmp_path, monkeypatch):
    """bind --local / --url with a profile file that cannot be used stops before the
    checkout is claimed or cloned: a refused bind leaves nothing half done."""
    import argparse
    import scripts.artifact_cli as cli
    _profiles(tmp_path, monkeypatch, "profiles: [{name: broken}]\n")
    claimed: list = []
    monkeypatch.setattr(cli, "_bind_local", lambda *a, **k: claimed.append(a))
    monkeypatch.setattr(cli, "_bind_into_workspace", lambda *a, **k: claimed.append(a))
    for flags in ({"local": str(tmp_path), "url": None}, {"local": None, "url": "https://github.com/acme/app"}):
        args = argparse.Namespace(project="Widget", relocate=None, source="agent", **flags)
        with pytest.raises(SystemExit) as exc:
            cli.cmd_bind(args, None)
        assert exc.value.code == 1
    assert claimed == []
