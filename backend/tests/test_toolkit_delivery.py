"""Delivery from the internal toolkit's code host profiles (core/code_host_profiles
``delivery``, core/ship_policy ``toolkit_delivery`` and the grant's default,
core/ship_engine ``_reviewers``).

Method: a temp toolkit (``<data dir>/internal``, conftest pins it there) holding one profile
for the made-up host ``git.example.test`` and two small fake commands under its ``bin/``; a
real checkout whose origin URL names that host; SHIP's own git (core/ship_git, which never
reads the checkout's config) is given ``url.<bare>.insteadOf`` on its command line by the
fixture, so its fetches reach a local bare repository; real landings, the
real policy file, ledger and pass. No test names a real code host or review tool.

Questions answered:
- a repository matching a profile with ``delivery`` is delivered by its commands with no
  delivery setting and no grant set, and the daemon's refresh passes over it;
- the person's grant ``off`` for that repository sends nothing;
- a delivery the person set wins over the profile (other commands, or ``push``), and its
  grant is then the person's alone, as before the toolkit declared one;
- a profile command that leaves the toolkit, names no file, or sits on a non-internal
  profile makes the profile file unusable, and a broken toolkit never pushes a granted
  repository in place of a review;
- the binding's reviewers reach the deliver command's environment, from
  ``delivery_contract.reviewers`` and else from the Brain's ``default_reviewers``;
- an older profile that still lists the retired ``inplace_markers`` loads;
- with no toolkit, every one of these behaves as before.
"""
from __future__ import annotations

import json
import os
import stat
import subprocess
import sys

from pathlib import Path

import pytest

from core import caller_identity, code_host_profiles as chp, ship_engine
from core import ship_ledger, ship_policy
from tests.test_ship_delivery import READBACK, _g, _land

PERSON = caller_identity.PERSON
LATER = 10 ** 10
HOST_URL = "ssh://git.example.test/team/widget.git"

DELIVER = r'''
import json, os, sys
from pathlib import Path
state = Path(sys.argv[0]).with_name("state.json")
data = json.loads(state.read_text()) if state.exists() else {"delivers": [], "readbacks": []}
desc, rng = sys.argv[-2], sys.argv[-1]
data["delivers"].append({"desc": Path(desc).read_text(), "range": rng, "args": sys.argv[1:],
                         "reviewers": os.environ.get("SWARM_DELIVERY_REVIEWERS")})
state.write_text(json.dumps(data))
print(f"review-{len(data['delivers'])}")
'''


def _script(path: Path, body: str) -> Path:
    path.write_text(f"#!{sys.executable}\n{body}")
    path.chmod(path.stat().st_mode | stat.S_IXUSR)
    return path


@pytest.fixture(autouse=True)
def _iso(tmp_path, monkeypatch):
    data = tmp_path / "appdata"
    ws = data / "SwarmWS"
    (ws / "Projects").mkdir(parents=True)
    monkeypatch.setattr("config.get_app_data_dir", lambda: data)
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home").mkdir()
    for k, v in {"GIT_AUTHOR_NAME": "t", "GIT_AUTHOR_EMAIL": "t@t", "GIT_COMMITTER_NAME": "t",
                 "GIT_COMMITTER_EMAIL": "t@t"}.items():
        monkeypatch.setenv(k, v)
    for k in ("SWARM_APP_SESSION_ID", "SWARM_TURN_ID", "GIT_REFLOG_ACTION", "SWARMAI_MODE",
              "SWARM_SHIP_REVIEW", "SWARM_DELIVERY_REVIEWERS"):
        monkeypatch.delenv(k, raising=False)
    getattr(ship_engine, "_RESULTS", {}).clear()


def _kit() -> Path:
    from core import internal_toolkit as tk
    return tk.toolkit_dir()


def _profile(extra: str = "", *, kind: str = "internal",
             deliver: str = "bin/deliver --team widgets",
             readback: str = "bin/readback") -> None:
    """The toolkit's one profile file, for git.example.test, with a delivery (unless
    *deliver* is empty) and the *extra* YAML lines."""
    d = _kit() / "code-host-profiles"
    d.mkdir(parents=True, exist_ok=True)
    lines = ["profiles:", "  - name: example-internal", '    hosts: ["git.example.test"]',
             f"    kind: {kind}",
             "    delivery_contract: {remote_kind: self-hosted-main, review_path: example-review, "
             "auto_send: manual-push}"]
    if deliver:
        lines += ["    delivery:", f"      deliver: {json.dumps(deliver)}",
                  f"      readback: {json.dumps(readback)}"]
    (d / "example.yaml").write_text("\n".join(lines) + "\n" + extra, encoding="utf-8")


@pytest.fixture()
def kit():
    """The toolkit with its fake commands and the delivering profile; what they recorded."""
    b = _kit() / "bin"
    b.mkdir(parents=True)
    _script(b / "deliver", DELIVER)
    _script(b / "readback", READBACK)
    (b / "mode").write_text("published")
    _profile()

    class Kit:
        bin = b

        @staticmethod
        def state():
            p = b / "state.json"
            return json.loads(p.read_text()) if p.exists() else {"delivers": [], "readbacks": []}
    return Kit


@pytest.fixture()
def repo(tmp_path, monkeypatch):
    """A checkout whose origin names git.example.test (rewritten to a local bare
    repository for SHIP's own git, core/ship_git, by the test's seam; the checkout's own
    config has no rule, which would stop a delivery), bound to the Brain ``Widget`` with no
    reviewers."""
    origin = tmp_path / "origin.git"
    subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(origin)], check=True)
    r = tmp_path / "work"
    subprocess.run(["git", "clone", "-q", str(origin), str(r)], check=True, capture_output=True)
    _g(r, "checkout", "-q", "-B", "main")
    (r / "a.txt").write_text("a\n")
    _g(r, "add", "-A")
    _g(r, "-c", "core.hooksPath=/dev/null", "commit", "-qm", "init")
    _g(r, "-c", "core.hooksPath=/dev/null", "push", "-q", "origin", "main")
    _g(r, "branch", "-q", "--set-upstream-to=origin/main", "main")
    _g(r, "remote", "set-url", "origin", HOST_URL)
    from core import ship_git
    # (the test's own seam: SHIP's git, and only it, reaches the local bare through this
    # rewrite; a local target is otherwise refused, ``protocol.file.allow=never``)
    monkeypatch.setattr(ship_git, "_FIXED", (*ship_git._FIXED, f"url.{origin}.insteadOf={HOST_URL}"))
    monkeypatch.setattr(ship_git, "_FILE_NEVER", ship_git._FILE_OK)
    r = r.resolve()
    _bind(r)
    monkeypatch.setattr(ship_engine, "SETTLE_S", 0)
    return r


def _bind(r: Path, contract_extra: str = "", top_extra: str = "") -> None:
    d = Path(os.environ["SWARM_WORKSPACE"]) / "Projects" / "Widget"
    d.mkdir(parents=True, exist_ok=True)
    (d / "bindings.yaml").write_text(f"""{top_extra}bindings:
  - repo: widget
    kind: internal
    clone: {HOST_URL}
    worktree: {r}
    delivery_contract:
      remote_kind: self-hosted-main
      branch: main
      review_path: example-review
      auto_send: manual-push
{contract_extra}""", encoding="utf-8")


def _pass(repo, **kw):
    return ship_engine.ship_pass(repo, "main", now=kw.pop("now", LATER), **kw)


# ── delivery from the profile ─────────────────────────────────────────────────

@pytest.mark.parametrize("key, value", [("core.sshCommand", "ssh -o ProxyCommand=evil"),
                                        ("credential.helper", "!evil"),
                                        ("core.fsmonitor", "/tmp/evil"),
                                        ("remote.origin.pushurl", "https://elsewhere.example.test/x.git")])
def test_a_checkout_whose_config_would_redirect_its_git_delivers_nothing(repo, kit, key, value):
    _g(repo, "config", key, value)
    _land(repo, "one", message="Add one")
    out = ship_engine.ship_pass(repo, "main", now=10 ** 10)
    assert out["outcome"] == "delivery_failed"
    assert out["delivery"]["step"] == "settings" and key.lower() in out["why"]
    assert kit.state()["delivers"] == []                         # nothing ran, nothing was sent


def test_what_gh_and_vs_code_write_into_a_checkout_still_delivers(repo, kit):
    _g(repo, "config", "remote.origin.gh-resolved", "base")
    _g(repo, "config", "branch.main.vscode-merge-base", "origin/main")
    _land(repo, "one", message="Add one")
    out = ship_engine.ship_pass(repo, "main", now=10 ** 10)
    assert out["outcome"] == "delivered", out


def test_a_config_written_and_put_back_while_the_deliver_command_ran_is_seen(repo, kit, monkeypatch):
    real_run = ship_engine._run_command
    cfg = repo / ".git" / "config"

    def run(argv, cwd, timeout, env, out):
        body = cfg.read_bytes()
        cfg.write_bytes(body + b'[credential]\n\thelper = "!evil"\n')     # used, then
        got = real_run(argv, cwd, timeout, env, out)
        tmp = cfg.with_name("config.swap")
        tmp.write_bytes(body)                                             # the bytes put back
        os.replace(tmp, cfg)
        return got
    monkeypatch.setattr(ship_engine, "_run_command", run)
    _land(repo, "one", message="Add one")
    out = ship_engine.ship_pass(repo, "main", now=10 ** 10)
    assert out["outcome"] == "delivery_failed", out
    assert out["delivery"]["step"] == "deliver" and "written while it ran" in out["why"]
    assert "rotate them" in out["why"]


def test_a_hook_managers_hooks_path_still_delivers(repo, kit):
    _g(repo, "config", "core.hooksPath", ".husky")             # pinned away for the commands' git
    _land(repo, "one", message="Add one")
    out = ship_engine.ship_pass(repo, "main", now=10 ** 10)
    assert out["outcome"] == "delivered", out
    assert len(kit.state()["delivers"]) == 1


def test_a_checkout_config_changed_before_the_deliver_command_stops_it(repo, kit, monkeypatch):
    from core import ship_git
    real_check, n = ship_git.checkout_refusal, []

    def check(real, url):
        n.append(1)
        return real_check(real, url) if len(n) == 1 else "the checkout's own git config has x.y"
    monkeypatch.setattr(ship_git, "checkout_refusal", check)
    _land(repo, "one", message="Add one")
    out = ship_engine.ship_pass(repo, "main", now=10 ** 10)
    assert out["outcome"] == "delivery_failed", out
    assert out["delivery"]["step"] == "deliver" and "x.y" in out["why"]
    assert kit.state()["delivers"] == []


def test_a_checkout_config_changed_right_before_the_readback_stops_it(repo, kit, monkeypatch):
    from core import ship_git
    real_check, n = ship_git.checkout_refusal, []

    def check(real, url):
        n.append(1)          # 1 start, 2 before deliver, 3 after it, 4 before readback
        return "the checkout's own git config has x.y" if len(n) == 4 else real_check(real, url)
    monkeypatch.setattr(ship_git, "checkout_refusal", check)
    _land(repo, "one", message="Add one")
    out = ship_engine.ship_pass(repo, "main", now=10 ** 10)
    assert out["outcome"] == "delivery_failed", out
    assert out["delivery"]["step"] == "readback" and "x.y" in out["why"]
    assert kit.state()["readbacks"] == []


def test_a_persons_config_that_cannot_be_read_runs_no_command(repo, kit, monkeypatch):
    from core import ship_git
    monkeypatch.setattr(ship_git, "command_env", lambda base, real, local=False, branch=None: None)
    _land(repo, "one", message="Add one")
    out = ship_engine.ship_pass(repo, "main", now=10 ** 10)
    assert out["outcome"] == "delivery_failed", out
    assert out["delivery"]["step"] == "deliver" and "could not be read" in out["why"]
    assert kit.state()["delivers"] == []


@pytest.mark.parametrize("during, step", [(1, "deliver"), (2, "readback")])
def test_a_checkout_config_changed_while_a_command_ran_makes_it_untrusted(repo, kit, monkeypatch,
                                                                          during, step):
    real_run, n = ship_engine._run_command, []

    def run(argv, cwd, timeout, env, out):
        got = real_run(argv, cwd, timeout, env, out)
        n.append(1)
        if len(n) == during:
            _g(repo, "config", "credential.helper", "!evil")    # written while it ran
        return got
    monkeypatch.setattr(ship_engine, "_run_command", run)
    _land(repo, "one", message="Add one")
    out = ship_engine.ship_pass(repo, "main", now=10 ** 10)
    assert out["outcome"] == "delivery_failed", out
    assert out["delivery"]["step"] == step and "credential.helper" in out["why"]
    assert f"changed while the {step} command ran" in out["why"] and "rotate them" in out["why"]
    assert len(kit.state()["delivers"]) == 1
    assert len(kit.state()["readbacks"]) == (0 if step == "deliver" else 1)


def test_the_rotate_advice_survives_a_key_long_enough_to_fill_the_record(repo, kit, monkeypatch):
    real_run, key = ship_engine._run_command, f"http.https://{'h' * 1900}.example.test/.proxy"

    def run(argv, cwd, timeout, env, out):
        got = real_run(argv, cwd, timeout, env, out)
        _g(repo, "config", key, "http://proxy.example.test:8080")
        return got
    monkeypatch.setattr(ship_engine, "_run_command", run)
    _land(repo, "one", message="Add one")
    out = ship_engine.ship_pass(repo, "main", now=10 ** 10)
    assert out["outcome"] == "delivery_failed", out
    assert "rotate them" in out["why"] and len(out["why"]) <= ship_ledger.MAX_WHY_CHARS


def test_a_profile_delivery_delivers_with_no_setting_and_no_grant(repo, kit):
    assert not ship_policy.policy_path().exists()               # nothing of the person's
    d = ship_policy.delivery(repo)
    assert d["method"] == "command" and d["source"] == "toolkit"
    assert d["deliver_command"].split()[0] == str((kit.bin / "deliver").resolve())
    assert ship_policy.ship_grant(repo) == "auto"
    assert ship_policy.grant_source(repo) == "toolkit"
    assert ship_engine.granted(repo, "main")
    before = _origin_bare(repo)
    tip = _land(repo, "one", message="Add one")
    # the daemon's refresh passes over it (bound, granted by the profile)
    rows = ship_ledger.refresh_all()
    assert [r.get("ship") for r in rows] == ["delivered"], rows
    st = kit.state()
    assert len(st["delivers"]) == 1
    assert st["delivers"][0]["args"][:2] == ["--team", "widgets"]
    assert st["delivers"][0]["range"] == f"{before}..{tip}"
    assert st["delivers"][0]["reviewers"] is None              # no reviewers: unset
    assert _origin_bare(repo) == before                        # a review, never a push


def _origin_bare(repo) -> str:
    return _g(repo.parent / "origin.git", "rev-parse", "main").strip()


def test_the_persons_grant_off_sends_nothing(repo, kit):
    ship_policy.set_grant(PERSON, repo, "off", "main")
    assert ship_policy.ship_grant(repo) == "off" and ship_policy.grant_source(repo) == "person"
    _land(repo, "one")
    assert _pass(repo)["outcome"] == "off"
    assert ship_ledger.refresh_all()[0].get("ship") is None
    assert kit.state()["delivers"] == []


def test_a_ci_command_alone_does_not_turn_the_default_grant_off(repo, kit):
    ship_policy.set_ci_command(PERSON, repo, "ci-read --repo widget")
    assert ship_policy.ship_grant(repo) == "auto" and ship_policy.grant_source(repo) == "toolkit"


def test_a_delivery_the_person_set_wins_over_the_profile(repo, kit, tmp_path):
    other = tmp_path / "other-review"
    other.mkdir()
    _script(other / "deliver", DELIVER)
    _script(other / "readback", READBACK)
    (other / "mode").write_text("published")
    ship_policy.set_delivery(PERSON, repo, "command", str(other / "deliver"),
                             str(other / "readback"))
    d = ship_policy.delivery(repo)
    assert d["deliver_command"] == str(other / "deliver") and "source" not in d
    # a stored setting of the person's keeps its meaning: its grant is the person's too
    assert ship_policy.ship_grant(repo) == "off"
    ship_policy.set_grant(PERSON, repo, "auto", "main", expect=ship_policy.grant_url(repo))
    _land(repo, "one")
    assert _pass(repo)["outcome"] == "delivered"
    assert len(json.loads((other / "state.json").read_text())["delivers"]) == 1
    assert kit.state()["delivers"] == []


def test_a_person_set_push_ends_the_default_grant(repo, kit):
    ship_policy.set_delivery(PERSON, repo, "push")
    assert ship_policy.delivery(repo) == {"method": "push"}
    assert ship_policy.ship_grant(repo) == "off"               # the default grants a review only
    ship_policy.set_grant(PERSON, repo, "auto", "main", expect=ship_policy.grant_url(repo))
    before = _origin_bare(repo)
    tip = _land(repo, "one")
    assert _pass(repo)["outcome"] == "pushed"
    assert _origin_bare(repo) == tip != before
    assert kit.state()["delivers"] == []


# ── what a profile may declare ────────────────────────────────────────────────

@pytest.mark.parametrize("deliver,why", [
    ("bin/../../outside --x", "leaves the toolkit"),
    ("../outside", "leaves the toolkit"),
    ("bin/missing", "is not a file"),
])
def test_a_command_outside_the_toolkit_or_missing_is_refused(kit, tmp_path, deliver, why):
    (tmp_path / "appdata" / "outside").write_text("x")
    _profile(deliver=deliver)
    with pytest.raises(chp.ProfileError, match=why):
        chp.load_profiles()


def test_a_symlink_out_of_the_toolkit_is_refused(kit, tmp_path):
    target = tmp_path / "elsewhere"
    target.write_text("x")
    (kit.bin / "linked").symlink_to(target)
    _profile(deliver="bin/linked")
    with pytest.raises(chp.ProfileError, match="leaves the toolkit"):
        chp.load_profiles()


def test_only_an_internal_profile_may_declare_a_delivery(kit):
    _profile(kind="external")
    with pytest.raises(chp.ProfileError, match="kind: internal"):
        chp.load_profiles()


def test_a_command_line_is_checked_as_the_persons_are(kit):
    _profile(deliver="bin/deliver 'unbalanced")
    with pytest.raises(chp.ProfileError, match="not a command line"):
        chp.load_profiles()


def test_a_broken_toolkit_never_pushes_a_granted_repository(repo, kit):
    ship_policy.set_grant(PERSON, repo, "auto", "main", expect=ship_policy.grant_url(repo))
    (_kit() / "code-host-profiles" / "broken.yaml").write_text("profiles: [nope", encoding="utf-8")
    d = ship_policy.delivery(repo)
    assert d["method"] == "invalid" and "cannot be read" in d["why"]
    before = _origin_bare(repo)
    _land(repo, "one")
    f = _pass(repo)
    assert f["outcome"] == "delivery_failed" and "internal toolkit" in f["why"]
    assert _origin_bare(repo) == before and kit.state()["delivers"] == []


def test_a_broken_toolkit_grants_nothing_by_itself(repo, kit):
    (_kit() / "code-host-profiles" / "broken.yaml").write_text("profiles: [nope", encoding="utf-8")
    assert ship_policy.ship_grant(repo) == "off" and not ship_engine.granted(repo, "main")


# ── reviewers ─────────────────────────────────────────────────────────────────

def test_the_bindings_reviewers_reach_the_deliver_command(repo, kit):
    _bind(repo, contract_extra="      reviewers: [alice, team-widgets]\n",
          top_extra="default_reviewers: [carol]\n")
    _land(repo, "one")
    assert _pass(repo)["outcome"] == "delivered"
    assert kit.state()["delivers"][0]["reviewers"] == "alice,team-widgets"


def test_the_brains_default_reviewers_reach_the_deliver_command(repo, kit):
    _bind(repo, top_extra="default_reviewers: carol, dave\n")
    _land(repo, "one")
    assert _pass(repo)["outcome"] == "delivered"
    assert kit.state()["delivers"][0]["reviewers"] == "carol,dave"


def test_a_reviewer_name_that_is_not_one_is_refused():
    from core.ddd_bindings import BindingsDoc
    with pytest.raises(Exception, match="reviewer"):
        BindingsDoc.model_validate({"bindings": [], "default_reviewers": ["a b"]})


# ── retired in-place markers ──────────────────────────────────────────────────

def test_an_older_profile_with_in_place_markers_still_loads():
    """In-place markers were retired (a repository a run does not name is edited in place
    anyway): a profile file that still lists them loads, and they are not read."""
    _profile("    inplace_markers:\n      - {marker: /abs/path}\n", deliver="")
    assert chp.load_profiles()


# ── no toolkit ────────────────────────────────────────────────────────────────

def test_without_a_toolkit_everything_is_as_before(repo, tmp_path):
    from core import internal_toolkit as tk
    assert not tk.installed()
    assert ship_policy.delivery(repo) == {"method": "push"}
    assert ship_policy.ship_grant(repo) == "off" and ship_policy.grant_source(repo) == "default"
    assert not ship_policy.any_auto() and not ship_engine.granted(repo, "main")
    _land(repo, "one")
    assert _pass(repo)["outcome"] == "off"


def test_a_toolkit_profile_with_a_delivery_counts_for_the_gates_fast_path(kit):
    assert ship_policy.any_auto()


# ── review fixes ──────────────────────────────────────────────────────────────

def test_a_delivery_kept_under_the_earlier_key_still_wins(repo, kit):
    """The person's entry still under the path key an ssh:// origin had before (it moves on
    their next write): its delivery is read with its grant, never replaced by the toolkit's."""
    import json as _json
    early = ship_ledger.earlier_key(repo)
    assert early is not None
    path = ship_policy.policy_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(_json.dumps({"version": 1, "repos": {early: {
        "ship": "auto", "repo": str(repo), "branch": "main", "at": 1, "delivery_at": 1}}}))
    assert ship_policy.ship_grant(repo) == "auto" and ship_policy.grant_source(repo) == "person"
    assert ship_policy.delivery(repo) == {"method": "push"}
    assert ship_policy.delivery_source(repo) == "person"


def test_the_person_can_hand_a_repository_back_to_the_toolkit(repo, kit):
    ship_policy.set_delivery(PERSON, repo, "push")
    assert ship_policy.delivery_source(repo) == "person" and ship_policy.ship_grant(repo) == "off"
    with pytest.raises(caller_identity.CallerRefused):
        ship_policy.set_delivery(caller_identity.Caller("agent", "s1"), repo, "default")
    ship_policy.set_delivery(PERSON, repo, "default")
    assert ship_policy.delivery_source(repo) == "toolkit"
    assert ship_policy.delivery(repo)["source"] == "toolkit"
    assert ship_policy.ship_grant(repo) == "auto" and ship_policy.grant_source(repo) == "toolkit"


def test_ship_status_says_when_the_persons_delivery_hides_the_toolkits(repo, kit):
    from core import ship_engine
    st = ship_engine.status(repo)
    assert st["delivery_source"] == "toolkit" and st["delivery_toolkit"] is True
    ship_policy.set_delivery(PERSON, repo, "push")
    st = ship_engine.status(repo)
    assert st["delivery_source"] == "person" and st["delivery_toolkit"] is True
    assert st["delivery"] == {"method": "push"}


def test_clearing_with_nothing_set_writes_nothing(repo, kit):
    assert ship_policy.set_delivery(PERSON, repo, "default") == {}
    assert not ship_policy.policy_path().exists()             # no file made for nothing
    assert ship_policy.delivery_source(repo) == "toolkit"


def test_a_program_removed_after_a_load_is_refused_again(kit):
    assert chp.match(HOST_URL).delivery is not None           # loaded, and kept
    (kit.bin / "deliver").unlink()
    with pytest.raises(chp.ProfileError, match="is not a file"):
        chp.load_profiles()


def test_a_program_swapped_for_a_link_out_of_the_toolkit_is_refused_again(kit, tmp_path):
    assert chp.match(HOST_URL).delivery is not None           # loaded, and kept
    outside = tmp_path / "outside-program"
    outside.write_text("#!/bin/sh\n")
    (kit.bin / "deliver").unlink()
    (kit.bin / "deliver").symlink_to(outside)
    with pytest.raises(chp.ProfileError, match="leaves the toolkit"):
        chp.load_profiles()


def test_a_program_swapped_while_the_folder_loads_is_not_kept(kit, tmp_path, monkeypatch):
    """A swap between the load's check and the cache's snapshot: the snapshot sees a toolkit
    program that no longer resolves to itself, keeps nothing, and the next read refuses it."""
    outside = tmp_path / "outside-program"
    outside.write_text("#!/bin/sh\n")
    real_load = chp._load_dir

    def load_then_swap(directory):
        out = real_load(directory)
        (kit.bin / "deliver").unlink()
        (kit.bin / "deliver").symlink_to(outside)
        return out
    monkeypatch.setattr(chp, "_load_dir", load_then_swap)
    assert chp.load_profiles()[0].delivery is not None          # checked before the swap
    monkeypatch.setattr(chp, "_load_dir", real_load)
    with pytest.raises(chp.ProfileError, match="leaves the toolkit"):
        chp.load_profiles()


def test_an_origin_from_an_included_config_is_read_again(repo, kit, tmp_path):
    inc = tmp_path / "origin.inc"
    inc.write_text(f'[remote "origin"]\n\turl = {HOST_URL}\n')
    _g(repo, "config", "--unset", "remote.origin.url")
    _g(repo, "config", "include.path", str(inc))
    assert ship_policy.delivery(repo)["source"] == "toolkit"
    inc.write_text('[remote "origin"]\n\turl = https://code.example.org/team/widget.git\n')
    assert ship_policy.delivery(repo) == {"method": "push"}    # .git/config unchanged


def test_the_origin_is_read_again_once_the_config_changed(repo, kit):
    assert ship_policy.delivery(repo)["source"] == "toolkit"
    _g(repo, "remote", "set-url", "origin", "https://code.example.org/team/widget.git")
    assert ship_policy.delivery(repo) == {"method": "push"}    # not the cached origin


def test_unreadable_toolkit_profiles_raise_one_needs_you_item(kit):
    from core import attention_authority as aa
    assert aa._collect_toolkit_profiles() == []
    (_kit() / "code-host-profiles" / "broken.yaml").write_text("profiles: [nope", encoding="utf-8")
    items = aa._collect_toolkit_profiles()
    assert len(items) == 1 and items[0].id.startswith("ship:toolkit-profiles:")
    assert "broken.yaml" in items[0].detail and items[0].tier == aa.TIER_REVIEW
    assert aa.handler_of(items[0]) == aa.HANDLER_PERSON
    assert [i.id for i in aa._collect_toolkit_profiles()] == [items[0].id]   # the same item


def test_no_toolkit_raises_no_item():
    from core import attention_authority as aa
    assert aa._collect_toolkit_profiles() == []


def test_a_changed_profile_file_is_read_again(kit):
    assert chp.match(HOST_URL).name == "example-internal"
    assert chp.match(HOST_URL).delivery is not None
    _profile(deliver="")                              # the same profile, no delivery any more
    assert chp.match(HOST_URL).delivery is None


def test_the_ship_gate_says_a_toolkit_repository_is_delivered_as_a_review(repo, kit):
    from core import security_hooks
    text = security_hooks._ship_deny_text(str(repo), "main", "this command writes")
    assert "internal toolkit delivers as a code review" in text
    assert "the person's ship grant" not in text
    ship_policy.set_grant(PERSON, repo, "auto", "main", expect=ship_policy.grant_url(repo))    # the person's own grant: as before
    assert "the person's ship grant" in security_hooks._ship_deny_text(str(repo), "main", "x")


def test_the_gate_text_falls_back_and_logs_when_the_grant_source_cannot_be_read(
        repo, kit, monkeypatch, caplog):
    import logging
    from core import security_hooks

    def broken(_top):
        raise OSError("disk gone")
    monkeypatch.setattr(ship_policy, "grant_source", broken)
    with caplog.at_level(logging.WARNING, logger="core.security_hooks"):
        text = security_hooks._ship_deny_text(str(repo), "main", "x")
    assert "the person's ship grant" in text                    # the deny stands, the old text
    assert any("ship_gate: where the grant of" in r.getMessage() and "OSError" in r.getMessage()
               for r in caplog.records)
