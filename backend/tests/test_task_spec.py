"""From an Intent to a dispatch under a Project Agent (design
docs/design/2026-10-28-project-agent-flow.md §7 ①–④, ⑥; core/task_spec, the
dispatch in core/swarm_out, routes and CLI).

Questions: does routing use the deterministic signals first and ask (with "not part
of any Brain") otherwise; does the spec take the mode and repositories from the
definition and what the Brain is from its DDD, and how the task runs (native or pipeline:<profile>) from the dispatch, never
from the Project Agent, refusing a choice that does not fit; does admission name each rule
it refuses on; does the project section tell the Hive how to reach the Brain's
knowledge and what done is; does a dispatch sync a Hive's out-of-date copy, pin the
session and record the spec; do the route and the CLI require a Brain.
"""
from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest

from tests import opened_dispatch
from tests import _hive_work_fake as _work
import yaml

from core import task_spec as ts

DEF = {
    "schema": 2,
    "status": "reviewed",
    "gates": {"enforce": ["no_git_push"]},
    "reserved_for_human": ["push", "open_pr", "publish_release", "send_external_message"],
    "placements": ["chat-tab", "hive"],
    "landing": {"approval": "human"},
    "modes": [
        {"id": "code-change", "when": "change the library code", "profile": "bugfix",
         "profile_rules": [{"when": "a public API change", "profile": "full"}],
         "placements": ["chat-tab", "hive"], "repos": ["lib"],
         "setup": [{"command": "uv sync", "source": "ci.yml", "repo": "lib"}],
         "validations": [{"id": "tests", "command": "pytest -q", "source": "ci.yml", "repo": "lib"}],
         "skills": ["s_lib-release", "s_lib-desk"], "delivery": "bundle"},
        {"id": "research", "when": "a question with no code change", "profile": "research"},
        {"id": "release", "when": "cut a release", "profile": "direct", "placements": ["chat-tab"]},
    ],
    "default_mode": "code-change",
}

BINDINGS = """\
bindings:
  - repo: lib
    kind: external
    clone: "https://github.com/acme/lib.git"
    delivery_contract: {remote_kind: github-pr, branch: main, review_path: github-pr, auto_send: manual-push}
"""


def _brain(ws: Path, name: str = "Lib", doc: dict | None = None, check: bool = True) -> Path:
    """A Brain with this definition. *check* is kept for older callers: nothing is
    confirmed any more (design 2026-11-01-project-agent-simple)."""
    b = ws / "Projects" / name
    for s, plat in (("s_lib-release", None), ("s_lib-desk", "desktop")):
        (b / "4-capabilities" / s).mkdir(parents=True, exist_ok=True)
        (b / "4-capabilities" / s / "SKILL.md").write_text(
            f"---\nname: {s}\n" + (f"platform: {plat}\n" if plat else "") + "---\nx\n")
    (b / "3-gates").mkdir(exist_ok=True)
    (b / "3-gates" / "no_git_push.py").write_text("import sys\nsys.exit(0)\n")
    (b / "2-understanding").mkdir(exist_ok=True)
    (b / "2-understanding" / "PRODUCT.md").write_text("# PRODUCT\n")
    (b / "bindings.yaml").write_text(BINDINGS)
    (b / ".project.json").write_text('{"name": "%s"}' % name)
    (b / "ci.yml").write_text("on: push\n")          # the setup / validations source
    (b / "project-agent.yaml").write_text(yaml.safe_dump(doc or DEF, allow_unicode=True))
    # what the Brain is (core/project_agent_ddd.identity): its AGENTS.md section
    (b / "AGENTS.md").write_text("# Lib\n\n## What this DDD is\nSigning library.\n")
    return b


@pytest.fixture
def ws(tmp_path, monkeypatch):
    import core.project_registry as pr
    w = tmp_path / "ws"
    (w / "Projects").mkdir(parents=True)
    lib = w / "Knowledge" / "Library"
    lib.mkdir(parents=True)
    general = {"schema": 2, "status": "reviewed", "identity": {"summary": "Runner"},
               "placements": ["chat-tab", "hive"], "landing": {"approval": "human"},
               "reserved_for_human": ["push", "open_pr", "publish_release", "send_external_message"],
               "modes": [{"id": "research", "when": "anything", "profile": "research"}],
               "default_mode": "research"}
    (lib / "project-agent.yaml").write_text(yaml.safe_dump(general))
    monkeypatch.setattr(pr, "get_swarmws", lambda: w)
    return w


# ── ① route ──────────────────────────────────────────────────────────────────

def test_a_named_or_detected_brain_is_used_without_asking(ws):
    _brain(ws)
    assert ts.route(ws, "anything", brain="Lib") == {"brain": "Lib", "signal": "named",
                                                      "certain": True, "choices": []}
    r = ts.route(ws, "fix the Lib signer")
    assert r["certain"] and r["brain"] == "Lib" and r["choices"] == []


def test_no_signal_or_several_asks_with_every_brain_and_the_runner(ws):
    _brain(ws)
    _brain(ws, "Other")
    for text in ("summarise this paper", "compare Lib and Other"):
        r = ts.route(ws, text)
        assert not r["certain"] and r["brain"] is None
        assert [c["brain"] for c in r["choices"]] == ["Lib", "Other", "General"]
        assert r["choices"][0]["identity"] == "Signing library."
        assert [m["id"] for m in r["choices"][0]["modes"]] == ["code-change", "research", "release"]
        assert "Runner Agent" in r["choices"][-1]["identity"]
    with pytest.raises(ts.SpecError):
        ts.route(ws, "x", brain="Nope")


# ── ② spec ───────────────────────────────────────────────────────────────────

def _build(*a, **k):
    """``task_spec.build`` with how the task runs and what comes back given (native,
    commits, unless the test says)."""
    return ts.build(*a, **{"execution": "native", "returns": "commits", **k})


def test_the_spec_comes_from_the_definition(ws):
    _brain(ws)
    s = _build(ws, "Lib", "fix it", "the signer test passes")
    # the definition names a profile (bugfix, a rule for full): it is not read
    assert (s["mode"], s["mode_chosen"], s["execution"], s["profile"]) == (
        "code-change", "the default mode", {"how": "native", "profile": None}, None)
    assert s["repos"] == [{"name": "lib", "url": "https://github.com/acme/lib.git", "ref": "main",
                           "sha": None, "dirty": None, "checkout": None, "error": None, "checkout_kind": "mirror",
                           "contract": {"remote_kind": "github-pr", "branch": "main", "review_path": "github-pr",
                                        "auto_send": "manual-push"},
                           "access": "write"}]
    # every repository of the Brain goes, whatever the mode (research declares none)
    assert [r["name"] for r in _build(ws, "Lib", "why", "an answer", mode="research", execution="pipeline:research")["repos"]] == ["lib"]
    assert "delivery" not in s and s["revision"] and not s["problems"]       # a bundle is the one delivery
    assert s["reserved"] == ["open_pr", "publish_release", "push", "send_external_message"]
    assert s["skills"] == ["s_lib-release"] and s["skills_not_here"] == ["s_lib-desk"]
    s = _build(ws, "Lib", "x", "y", mode="code-change", execution="pipeline:trivial",
               why="  touches the   signer API ")
    assert s["mode_chosen"] == "named" and s["execution"] == {"how": "pipeline", "profile": "trivial"}
    assert s["profile"] == "trivial" and s["execution_why"] == "touches the signer API"


def test_a_checkout_on_this_machine_gives_its_branch_and_commit(ws, tmp_path):
    import subprocess
    repo = tmp_path / "lib"
    subprocess.run(["git", "init", "-q", "-b", "work", str(repo)], check=True)
    (repo / "a.txt").write_text("a")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-qm", "a"], check=True)
    (repo / "a.txt").write_text("changed, not committed")
    sha = subprocess.run(["git", "-C", str(repo), "rev-parse", "HEAD"], capture_output=True, text=True).stdout.strip()
    b = _brain(ws)
    (b / "bindings.yaml").write_text(BINDINGS.replace("    kind: external\n", f"    kind: external\n    worktree: {repo}\n"))
    r = _build(ws, "Lib", "why", "an answer", mode="research", execution="pipeline:research")["repos"][0]
    assert (r["ref"], r["sha"], r["dirty"], r["checkout"]) == ("work", sha, 1, str(repo.resolve()))


def test_a_base_starts_the_task_at_that_commit_and_admission_guards_its_return(ws, tmp_path):
    """Swarm Run's ``base`` (design 2026-10-31-swarm-run §5.1): the repository row carries
    the commit the ref names (not HEAD) and no dirty count; commits that would build on a
    base off this machine's branch are refused at admission, except for a Swarm Run's
    child, whose commits never land here."""
    import subprocess

    def g(*a):
        return subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *a],
                              capture_output=True, text=True, check=True).stdout.strip()
    repo = tmp_path / "lib"
    subprocess.run(["git", "init", "-q", "-b", "work", str(repo)], check=True)
    (repo / "a.txt").write_text("a")
    g("add", ".")
    g("commit", "-qm", "a")
    first = g("rev-parse", "HEAD")
    (repo / "a.txt").write_text("b")
    g("commit", "-qam", "b")
    snap = g("commit-tree", g("write-tree"), "-p", "HEAD", "-m", "snapshot")
    g("update-ref", "refs/swarm/snapshots/run_x/l1", snap)
    (repo / "a.txt").write_text("dirty")
    b = _brain(ws)
    (b / "bindings.yaml").write_text(BINDINGS.replace("    kind: external\n", f"    kind: external\n    worktree: {repo}\n"))
    on = _build(ws, "Lib", "x", "done", base=[first])
    r = on["repos"][0]
    assert (r["sha"], r["base"], r["dirty"], r["base_on_branch"]) == (first, first, 0, True)
    assert ts.admit(on) == []
    assert _build(ws, "Lib", "x", "done", base=["lib=" + first])["repos"][0]["sha"] == first
    off = _build(ws, "Lib", "x", "done", base=["refs/swarm/snapshots/run_x/l1"])
    assert off["repos"][0]["sha"] == snap and off["repos"][0]["base_on_branch"] is False
    assert any("could not land here" in x for x in ts.admit(off))
    assert ts.admit(_build(ws, "Lib", "x", "done", base=["refs/swarm/snapshots/run_x/l1"],
                           parent_run="run_x")) == []
    assert ts.admit(_build(ws, "Lib", "x", "done", base=["refs/swarm/snapshots/run_x/l1"],
                           returns="document")) == []
    assert "no commit" in _build(ws, "Lib", "x", "done", base=["nope"])["repos"][0]["error"]
    for bad, match in ((["other=main"], "not a repository this Brain binds"),
                       (["main", "lib=main"], "name the repository"), (["lib="], "say <ref>")):
        with pytest.raises(ts.SpecError, match=match):
            _build(ws, "Lib", "x", "done", base=bad)


@pytest.mark.parametrize("kw,match", [
    ({"mode": "nope"}, "no mode 'nope'"),
    ({"execution": None}, "say how the task runs"),
    ({"execution": "pipeline:turbo"}, "say how the task runs"),
    ({"execution": "pipeline"}, "say how the task runs"),
    ({"execution": "background"}, "say how the task runs"),
])
def test_a_choice_the_definition_does_not_allow_is_refused(ws, kw, match):
    _brain(ws)
    with pytest.raises(ts.SpecError, match=match):
        _build(ws, "Lib", "x", "y", **kw)


# ── ③ admission ──────────────────────────────────────────────────────────────

def test_admission_names_each_rule(ws):
    _brain(ws)
    assert ts.admit(_build(ws, "Lib", "x", "done")) == []
    assert any("no acceptance" in r for r in ts.admit(_build(ws, "Lib", "x", "  ")))
    # nothing is confirmed (design 2026-11-01-project-agent-simple): a draft, a definition
    # without a record, one whose mode names only the chat tab or a branch-pr delivery
    # all go to a Hive like any other
    _brain(ws, "Draft", doc={**DEF, "status": "draft"})
    assert ts.admit(_build(ws, "Draft", "x", "y")) == []
    assert ts.admit(_build(ws, "Draft", "x", "y", mode="release")) == []
    pr = yaml.safe_load(yaml.safe_dump(DEF))
    pr["modes"][0]["delivery"] = "branch-pr"
    _brain(ws, "PR", doc=pr)
    assert ts.admit(_build(ws, "PR", "x", "y")) == []
    local = yaml.safe_load(yaml.safe_dump(DEF))
    b = _brain(ws, "Local", doc=local)
    (b / "bindings.yaml").write_text(BINDINGS.replace("https://github.com/acme/lib.git", "/Users/me/lib"))
    assert any("no remote a Hive can clone" in r for r in ts.admit(_build(ws, "Local", "x", "y")))
    # a command whose source is in neither the repository nor the Brain
    bad = _brain(ws, "NoSource")
    (bad / "ci.yml").unlink()
    refusals = ts.admit(_build(ws, "NoSource", "x", ""))
    assert any("source ci.yml not found" in r for r in refusals)
    assert refusals[-1].startswith("the task has no acceptance")       # the design's order
    # schema 1 never goes to a Hive (its repositories are not in a mode)
    v1 = {"default_profile": "bugfix", "landing": {"approval": "human"}}
    _brain(ws, "Old", doc=v1)
    assert any("schema 1" in r for r in ts.admit(_build(ws, "Old", "x", "y")))
    # a Brain named in another case is not the Brain on disk
    with pytest.raises(ts.SpecError):
        _build(ws, "lib", "x", "y")


# ── ⑥ the project section ────────────────────────────────────────────────────

def test_a_native_code_change_is_reviewed_before_it_commits(ws):
    """A native task that comes back as commits is reviewed on the Hive with the experts it
    needs (s_expert-review), so native is a reviewed way to run, not only an unreviewed one;
    a native answer or document has nothing to review, and a pipeline run reviews in its
    own REVIEW stage."""
    _brain(ws)
    code = ts.segment(_build(ws, "Lib", "x", "the signer test passes"))
    assert "s_expert-review" in code and "before you commit" in code
    answer = ts.segment(_build(ws, "Lib", "why", "an answer", mode="research", returns="answer"))
    assert "s_expert-review" not in answer
    piped = ts.segment(_build(ws, "Lib", "x", "the signer test passes", execution="pipeline:bugfix"))
    assert "s_expert-review" not in piped


def test_a_change_is_told_the_smallest_check_of_its_pages(ws):
    """In every task that changes a repository, in few words, and in no other."""
    from core.task_repos import AFTER_UPSTREAM
    _brain(ws)
    for execution in ("native", "pipeline:bugfix"):
        code = ts.segment(_build(ws, "Lib", "x", "the signer test passes", execution=execution))
        assert code.count(ts.PAGE_CHANGES) == 1
    for part in ("replay --affected", "once, after the last edit", "before and after", "at most four",
                 "unless the task names a case", "needs the question it answers"):
        assert part in ts.PAGE_CHANGES, part
    assert len(ts.PAGE_CHANGES) < 500
    assert "the one time they are replayed" in AFTER_UPSTREAM        # not before and again after it
    assert ts.PAGE_CHANGES not in ts.segment(_build(ws, "Lib", "why", "an answer", mode="research", returns="answer"))


def test_the_project_section_tells_the_hive_how_to_work(ws):
    _brain(ws)
    text = ts.segment(_build(ws, "Lib", "x", "the signer test passes"))
    assert "do the task in this session; no pipeline run" in text and "s_autonomous-pipeline" not in text
    piped = ts.segment(_build(ws, "Lib", "x", "the signer test passes", execution="pipeline:bugfix"))
    assert "profile `bugfix`" in piped and "use no other profile" in piped
    for part in ('knowledge find --project Lib', "`uv sync`", "tests: `pytest -q`",
                 "Signing library.", "s_lib-release", "do not push", "open_pr, publish_release, push, send_external_message",
                 "no_git_push", "Done when: the signer test passes"):
        assert part in text, part
    assert "s_lib-desk" not in text and text.endswith("## Task\n")
    runner = ts.segment(_build(ws, "General", "x", "y", returns="answer"))
    assert "knowledge find --in library" in runner and "do not push" not in runner
    assert "your answer, in your final reply" in runner
    research = ts.segment(_build(ws, "Lib", "why", "an answer", mode="research", execution="pipeline:research",
                                 returns="document"))
    assert "there to read" in research and "commit on" not in research and "outputs directory" in research
    # what comes back must fit how it runs (run-spec §2.1): decided here, not on the Hive
    assert any("lands code" in r for r in ts.admit(_build(ws, "Lib", "x", "y", execution="pipeline:bugfix",
                                                          returns="answer")))
    assert any("changes no code" in r for r in ts.admit(_build(ws, "Lib", "x", "y", execution="pipeline:research",
                                                               returns="commits")))
    assert any("binds no repository" in r for r in ts.admit(_build(ws, "General", "x", "y")))
    with pytest.raises(ts.SpecError, match="say what comes back"):
        _build(ws, "Lib", "x", "y", returns=None)
    assert {r["access"] for r in _build(ws, "Lib", "x", "y", returns="document")["repos"]} == {"read"}


# ── dispatch ─────────────────────────────────────────────────────────────────

def _fake_hive(monkeypatch, remote_digest, supported=True, current=None, sync_error=None):
    import core.swarm_out as so
    from core import brain_sync_host as host
    calls = {"sync": [], "dispatch": []}

    async def instance(ref):
        return {"id": ref, "name": ref}

    async def hive_brains(inst):
        return {"supported": supported, "brains": {"Lib": {"digest": remote_digest,
                                                           "current_digest": current or remote_digest,
                                                           "changed_files": 2}}}

    async def sync(inst, brain, ws=None, package=None):
        calls["sync"].append(brain)
        calls.setdefault("packages", []).append(package)
        if sync_error:
            raise sync_error

    async def dispatch(title, task, origin, repos, *, segment, agent, extra=None, dispatch_id=None,
                       deadline=None, checks=None, model=None):
        calls["dispatch"].append({"hive": deadline.opened.location_id, "task": task, "repos": repos, "segment": segment,
                                  "agent": agent, "extra": extra, "dispatch_id": dispatch_id,
                                  "checks": checks, "model": model})
        return {"dispatch_id": "so_1", **(extra or {})}
    monkeypatch.setattr(so, "_instance", instance)
    monkeypatch.setattr(host, "hive_brains", hive_brains)
    monkeypatch.setattr(host, "sync", sync)
    monkeypatch.setattr(so, "dispatch", dispatch)

    async def can_prepare(inst, needs=None):
        return None
    monkeypatch.setattr(so, "_require_work_orders", can_prepare)

    async def has_cap(inst, cap):        # an older Hive: no checks by id (a test sets True)
        return calls["caps"].get(cap, False)
    calls["caps"] = {}
    monkeypatch.setattr(so, "_has_cap", has_cap)

    async def has_caps(inst, *caps):     # one read of the admission state
        return {c: calls["caps"].get(c, False) for c in caps}
    monkeypatch.setattr(so, "_has_caps", has_caps)
    return calls


def test_a_dispatch_records_the_agent_session_that_follows_it(ws, monkeypatch):
    """design 2026-10-31-swarm-out-agent-owns-its-runs §2.1: the row names the
    dispatching session; a value that is not a session id is not kept."""
    import core.swarm_out as so
    from core.project_agent import revision
    rev = revision(_brain(ws))
    calls = _fake_hive(monkeypatch, "0" * 64)
    for given, kept in (("s-abc123", "s-abc123"), ("../x", None), (None, None)):
        asyncio.run(so.dispatch_spec("hive3", "t", "Lib", "fix it", "tests pass", execution="native",
                                     returns="commits", seen_revision=rev, dispatched_from=given,
                                     dispatched_by="agent" if given else "person"))
        assert calls["dispatch"][-1]["extra"]["dispatched_from"] == kept, given


def test_a_dispatch_syncs_an_out_of_date_brain_and_pins_the_session(ws, monkeypatch):
    import core.swarm_out as so
    from core import brain_sync_host as host
    from core.project_agent import revision
    b = _brain(ws)
    rev = revision(b)
    calls = _fake_hive(monkeypatch, "0" * 64)
    out = asyncio.run(so.dispatch_spec("hive3", "t", "Lib", "fix it", "tests pass", execution="native", returns="commits", seen_revision=rev, dispatched_by="person"))
    assert calls["sync"] == ["Lib"] and out["brain_sync"] == "synced"
    d = calls["dispatch"][0]
    # the binding's delivery contract goes with it, for the Hive's build workspace provider
    assert d["repos"] == [{"url": "https://github.com/acme/lib.git", "ref": "main", "name": "lib", "access": "write",
                           "contract": {"remote_kind": "github-pr", "branch": "main",
                                        "review_path": "github-pr", "auto_send": "manual-push"}}]
    assert d["agent"]["brain"] == "Lib" and d["agent"]["mode"] == "code-change" and d["agent"]["revision"]
    # how it runs is the dispatch's choice, recorded on the row (not the mode's profile: bugfix)
    assert (d["agent"]["execution"], d["agent"]["profile"], d["agent"]["execution_why"]) == ("native", None, "")
    assert d["agent"]["acceptance"] == "tests pass" and "## Project Agent: Lib" in d["segment"]
    assert so._pin_request(d["agent"]) == {"brain": "Lib", "mode": "code-change",
                                           "revision": d["agent"]["revision"], "execution": {"how": "native"}}
    assert "run_id" not in d["agent"] and d["dispatch_id"].startswith("so_")
    # a pipeline task: its run is named after the dispatch, in the section and the pin
    calls["dispatch"].clear()
    asyncio.run(so.dispatch_spec("hive3", "t", "Lib", "fix it", "tests pass", execution="pipeline:bugfix",
                                 returns="commits", seen_revision=rev, dispatched_by="person"))
    p = calls["dispatch"][0]
    run_id = so.pipeline_run_id(p["dispatch_id"])
    assert p["agent"]["run_id"] == run_id and f"pipeline run `{run_id}`" in p["segment"]
    assert so._pin_request(p["agent"], "fix it")["execution"] == {
        "how": "pipeline", "profile": "bugfix", "run_id": run_id, "requirement": "fix it"}
    # up to date: no sync
    digest = host.local_brain(ws, "Lib")["digest"]
    calls = _fake_hive(monkeypatch, digest)
    out = asyncio.run(so.dispatch_spec("hive3", "t", "Lib", "fix it", "tests pass", execution="native", returns="commits", seen_revision=rev, dispatched_by="person"))
    assert calls["sync"] == [] and len(calls["dispatch"]) == 1 and out["brain_sync"] == "up to date"
    # the same version, but the Hive changed files of it: restored
    calls = _fake_hive(monkeypatch, digest, current="1" * 64)
    out = asyncio.run(so.dispatch_spec("hive3", "t", "Lib", "fix it", "tests pass", execution="native", returns="commits", seen_revision=rev, dispatched_by="person"))
    assert calls["sync"] == ["Lib"] and out["brain_sync"].startswith("restored 2")
    # a definition changed since the person was shown it
    calls = _fake_hive(monkeypatch, digest)
    with pytest.raises(so.SwarmOutError, match="changed since spec returned it"):
        asyncio.run(so.dispatch_spec("hive3", "t", "Lib", "fix it", "tests pass", execution="native", returns="commits", seen_revision="0" * 64, dispatched_by="person"))
    assert calls["dispatch"] == []


def test_no_hive_named_picks_one_and_the_row_keeps_the_card_fields(ws, monkeypatch, tmp_path):
    import core.swarm_out as so
    from core.carriers import ec2
    from core.project_agent import revision
    from hive import accounts
    rev = revision(_brain(ws))
    calls = _fake_hive(monkeypatch, "0" * 64)
    monkeypatch.setattr(so, "_state_dir", lambda: tmp_path)

    # the Hives placement is offered (core/carriers/ec2): two running ones of this Host
    async def hive_rows():
        return [{"id": n, "name": n, "status": "running", "version": "2.5.2", "auth_method": "access_keys",
                 "account_id": None} for n in ("busy", "calm")]

    async def admission(hid):
        return {"streaming": 2 if hid == "busy" else 0, "saturated": False,
                "memory_percent": 10.0 if hid == "busy" else 50.0, "capable": True}
    monkeypatch.setattr(ec2, "_hive_rows", hive_rows)
    monkeypatch.setattr(so, "_admission", admission)
    monkeypatch.setattr(accounts, "swarmai_account", lambda: None)
    asyncio.run(so.dispatch_spec(None, "t", "Lib", "fix it", "tests pass", execution="native", returns="commits", seen_revision=rev,
                                 brief="  fix   the\nthing  ", dispatched_by="person"))
    d = calls["dispatch"][0]
    assert d["hive"] == "calm"
    assert d["extra"] == {"brief": "fix the thing", "hive_reason": "idle", "brain_sync": "synced",
                          "placement": {"location": "calm", "layer": 1, "reason": "idle", "tried": [], "skipped": []},
                          "dispatched_from": None,
                          "repo_notes": [{"name": d["extra"]["repo_notes"][0]["name"],
                                          "url": "https://github.com/acme/lib.git", "dirty": 0}]}
    calls = _fake_hive(monkeypatch, "0" * 64)
    asyncio.run(so.dispatch_spec("hive3", "t", "Lib", "fix it", "tests pass", execution="native", returns="commits", seen_revision=rev, dispatched_by="person"))
    assert calls["dispatch"][0]["hive"] == "hive3" and calls["dispatch"][0]["extra"]["hive_reason"] == "named"


def test_a_refused_spec_or_an_old_hive_sends_nothing(ws, monkeypatch):
    import core.swarm_out as so
    import httpx
    from core.project_agent import revision
    d = _brain(ws)
    (d / "ci.yml").unlink()                              # admission refuses it
    calls = _fake_hive(monkeypatch, None)
    with pytest.raises(so.SwarmOutError, match="source ci.yml not found"):
        asyncio.run(so.dispatch_spec("hive3", "t", "Lib", "x", "y", execution="native", returns="commits", seen_revision=revision(d), dispatched_by="person"))
    ok = _brain(ws, "Ok")
    calls = _fake_hive(monkeypatch, None, supported=False)
    with pytest.raises(so.SwarmOutError, match="update it once"):
        asyncio.run(so.dispatch_spec("hive3", "t", "Ok", "x", "y", execution="native", returns="commits", seen_revision=revision(ok), dispatched_by="person"))
    assert calls["dispatch"] == [] and calls["sync"] == []
    calls = _fake_hive(monkeypatch, None, sync_error=httpx.ReadTimeout("slow"))
    with pytest.raises(so.SwarmOutError, match="nothing was sent"):
        asyncio.run(so.dispatch_spec("hive3", "t", "Ok", "x", "y", execution="native", returns="commits", seen_revision=revision(ok), dispatched_by="person"))
    assert calls["dispatch"] == []


def test_the_hive_request_carries_the_pin_and_the_row_records_the_agent():
    import core.swarm_out as so
    agent = {"brain": "Lib", "mode": "m", "revision": "r" * 64, "profile": "bugfix",
             "delivery": "bundle", "acceptance": "a"}
    row = so._log_row({"id": "i1", "name": "h"}, "s1", "t", "swarm-out", [], agent)
    assert row["project_agent"] == agent
    assert "project_agent" not in so._log_row({"id": "i1", "name": "h"}, "s1", "t", "swarm-out")
    sent = {}

    class _Resp:
        status_code = 200

        async def aiter_lines(self):
            yield 'data: {"session_id": "s1"}'

    class _Stream:
        async def __aenter__(self):
            return _Resp()

        async def __aexit__(self, *a):
            return False

    class _Client:
        def stream(self, method, url, json=None, timeout=None):
            sent.update(json)
            return _Stream()
    assert asyncio.run(so._start_session(_Client(), "m", None, so._pin_request(agent))) == "s1"
    assert sent["project_agent"] == {"brain": "Lib", "mode": "m", "revision": "r" * 64}


def test_the_real_dispatch_posts_the_pin_and_the_project_section(monkeypatch, tmp_path):
    import core.swarm_out as so
    import httpx
    monkeypatch.setattr(so, "_state_dir", lambda: tmp_path)
    posted = {}

    def handler(request):
        if request.url.path.endswith("/admission-state"):
            return httpx.Response(200, json=_work.ADMISSION)
        if _work.answer(request) is not None:
            return _work.answer(request)
        posted.update(json.loads(request.content))
        if posted.get("project_agent", {}).get("revision") == "stale":
            return httpx.Response(400, json={"detail": "<b>hive text</b>"})
        return httpx.Response(200, text='data: {"session_id": "s1"}\n\n',
                              headers={"content-type": "text/event-stream"})

    async def instance(ref):
        return {"id": ref, "name": ref}
    monkeypatch.setattr(so, "_instance", instance)
    monkeypatch.setattr(so, "_client", lambda inst, timeout=30: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hive"))
    agent = {"brain": "Lib", "mode": "m", "revision": "r" * 64, "profile": "bugfix",
             "delivery": "bundle", "acceptance": "a"}
    row = asyncio.run(opened_dispatch.dispatch("h", "t", "the task", "swarm-out", [], segment="## Project Agent: Lib\n",
                                  agent=agent))
    assert row["session_id"] == "s1" and row["project_agent"] == agent
    assert posted["project_agent"] == {"brain": "Lib", "mode": "m", "revision": "r" * 64}
    assert "## Project Agent: Lib" in posted["message"] and posted["message"].endswith("the task")
    with pytest.raises(so.SwarmOutError, match="computes a different revision") as e:
        asyncio.run(opened_dispatch.dispatch("h", "t", "x", "swarm-out", [], segment="", agent={**agent, "revision": "stale"}))
    assert "hive text" not in str(e.value)
    # the Brain was synced just before: sending again would only repeat it (zero-touch F6)
    assert "send it again" not in str(e.value) and "update the Hive" in str(e.value)


def test_the_workspace_paragraph_says_what_the_task_returns(monkeypatch, tmp_path):
    """The dispatch tells the Hive's agent its workspace from the Task Spec's ``returns``
    (core/task_repos.task_text): a writable repository of an answer task is delivered from
    there and its commits do not come back; of a commits task they do."""
    import core.swarm_out as so
    import httpx
    monkeypatch.setattr(so, "_state_dir", lambda: tmp_path)
    posted = {}

    def handler(request):
        if request.url.path.endswith("/admission-state"):
            return httpx.Response(200, json=_work.ADMISSION)
        if _work.answer(request) is not None:
            return _work.answer(request)
        posted.update(json.loads(request.content))
        return httpx.Response(200, text='data: {"session_id": "s1"}\n\n',
                              headers={"content-type": "text/event-stream"})

    async def instance(ref):
        return {"id": ref, "name": ref}
    monkeypatch.setattr(so, "_instance", instance)
    monkeypatch.setattr(so, "_client", lambda inst, timeout=30: httpx.AsyncClient(
        transport=httpx.MockTransport(handler), base_url="http://hive"))
    repos = [{"url": "ssh://git.example.test/team/widget.git", "ref": "mainline", "name": "widget",
              "access": "write"}]
    agent = {"brain": "Lib", "mode": "m", "revision": "r" * 64, "profile": None, "acceptance": "a"}
    orders = []
    real_answer = _work.answer

    def recording(request):
        if request.url.path == "/api/hive/work":
            orders.append(json.loads(request.content))
        return real_answer(request)
    monkeypatch.setattr(_work, "answer", recording)
    asyncio.run(opened_dispatch.dispatch("h", "t", "the task", "swarm-out", repos, agent={**agent, "returns": "answer"}))
    assert "then deliver the change the way this repository delivers" in posted["message"]
    assert "except the commits" not in posted["message"]
    # the Hive's order marks the clone, so its SHIP passes over it (core/ship_ledger)
    assert orders[-1]["repos"][0]["in_place"] is True
    asyncio.run(opened_dispatch.dispatch("h", "t", "the task", "swarm-out", repos, agent={**agent, "returns": "commits"}))
    assert "then deliver the change" not in posted["message"]
    assert "except the commits on the branches above" in posted["message"]
    assert "in_place" not in orders[-1]["repos"][0]


def test_the_general_brain_revision_is_the_same_on_a_hive(ws, tmp_path):
    from core import brain_sync as bs
    from core.project_agent import revision
    lib = ws / "Knowledge" / "Library"
    (lib / "3-gates").mkdir()
    (lib / "3-gates" / "g.py").write_text("x\n")
    (lib / "note.md").write_text("# n\n")
    files = bs.collect(lib, general=True)
    hive = tmp_path / "hive"
    bs.install(hive, "General", files, bs.content_digest(files))
    assert revision(hive / "Knowledge" / "Library") == revision(lib)


# ── route and CLI ────────────────────────────────────────────────────────────

def test_the_dispatch_route_needs_a_brain(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routers.swarm_out import router
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    from tests.caller_helpers import with_caller
    app = FastAPI()
    app.include_router(router, prefix="/api/swarm-out")
    with_caller(app)                                        # the person
    c = TestClient(app)
    r = c.post("/api/swarm-out/dispatch", json={"hive": "h", "title": "t", "task": "x"})
    assert r.status_code == 400 and "route it first" in r.json()["detail"]
    r = c.post("/api/swarm-out/dispatch", json={"hive": "h", "title": "t", "task": "x", "brain": "Lib"})
    assert r.status_code == 400 and "run spec first" in r.json()["detail"]
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    for path in ("/route", "/spec", "/dispatch"):
        assert c.post("/api/swarm-out" + path, json={}).status_code in (403, 422)


def test_the_cli_sends_brain_mode_execution_and_acceptance(monkeypatch):
    import scripts.swarm_out as cli
    seen = []
    monkeypatch.setenv("SWARM_APP_SESSION_ID", "s-abc123")
    monkeypatch.setattr(cli, "_call", lambda m, p, b=None, timeout=120, **k: seen.append((m, p, b, timeout)) or 0)
    monkeypatch.setattr(cli, "_json", lambda *a, **k: {"plans": []})       # this session answers for no plan
    assert cli.main(["dispatch", "--hive", "h", "--title", "t", "--brain", "Lib", "--task", "x",
                     "--acceptance", "done", "--mode", "code-change", "--execution", "pipeline:bugfix",
                     "--why", "a defect with a repro", "--returns", "commits", "--revision", "abc"]) == 0
    assert seen[-1] == ("POST", "/dispatch", {"brain": "Lib", "task": "x", "acceptance": "done",
                                              "mode": "code-change", "execution": "pipeline:bugfix",
                                              "why": "a defect with a repro", "returns": "commits", "needs_private": "",
                                              "hive": "h", "title": "t", "brief": "", "revision": "abc",
                                              "session": "s-abc123"},
                        cli.DISPATCH_TIMEOUT_S)
    assert cli.DISPATCH_TIMEOUT_S > 2 * 120
    cli.main(["route", "--task", "fix it", "--bound-project", "Lib"])
    assert seen[-1][:3] == ("POST", "/route", {"text": "fix it", "brain": None, "editor_file_path": None,
                                               "session_bound_project": "Lib"})
    with pytest.raises(SystemExit):
        cli.main(["dispatch", "--hive", "h", "--title", "t", "--task", "x", "--acceptance", "a"])
    with pytest.raises(SystemExit):
        cli.main(["dispatch", "--hive", "h", "--title", "t", "--brain", "B", "--task", "x", "--acceptance", "a"])


def test_a_dispatch_the_cli_stops_waiting_for_says_it_may_be_running(monkeypatch, capsys):
    import urllib.request
    import scripts.swarm_out as cli

    def slow(req, timeout=None):
        raise TimeoutError("timed out")
    monkeypatch.setattr(urllib.request, "urlopen", slow)
    assert cli._call("POST", "/dispatch", {}, timeout=1) == 1
    out = json.loads(capsys.readouterr().out)
    assert out["maybe_sent"] is True and "may be running" in out["detail"]
    # the daemon's own "the Hive did not name the session" (504) says the same
    import io
    import urllib.error

    def no_session(req, timeout=None):
        raise urllib.error.HTTPError(req.full_url, 504, "x", {}, io.BytesIO(b'{"detail": "may be running there"}'))
    monkeypatch.setattr(urllib.request, "urlopen", no_session)
    assert cli._call("POST", "/dispatch", {}) == 1
    assert json.loads(capsys.readouterr().out)["maybe_sent"] is True
    assert cli._call("GET", "/runs") == 1 and "maybe_sent" not in json.loads(capsys.readouterr().out)


def test_the_dispatch_route_answers_504_when_the_task_may_be_running(monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    import core.swarm_out as so
    from routers.swarm_out import router
    monkeypatch.delenv("SWARMAI_MODE", raising=False)

    async def maybe(*a, **k):
        raise so.SwarmOutMaybeSent("the task may be running there")

    async def refused(*a, **k):
        raise so.SwarmOutError("a draft")
    from tests.caller_helpers import with_caller
    app = FastAPI()
    app.include_router(router, prefix="/api/swarm-out")
    with_caller(app)                                        # the person
    body = {"title": "t", "task": "x", "brain": "Lib", "revision": "r"}
    monkeypatch.setattr(so, "dispatch_spec", maybe)
    assert TestClient(app).post("/api/swarm-out/dispatch", json=body).status_code == 504
    monkeypatch.setattr(so, "dispatch_spec", refused)
    assert TestClient(app).post("/api/swarm-out/dispatch", json=body).status_code == 400


def test_a_linked_definition_has_no_revision_and_is_refused(ws, tmp_path):
    b = _brain(ws)
    real = tmp_path / "elsewhere.yaml"
    real.write_text((b / "project-agent.yaml").read_text())
    (b / "project-agent.yaml").unlink()
    (b / "project-agent.yaml").symlink_to(real)
    assert any("no revision" in r for r in ts.admit(_build(ws, "Lib", "x", "y")))


def test_the_route_endpoint_passes_the_deterministic_signals(ws, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routers.swarm_out import router
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    _brain(ws)
    _brain(ws, "Other")
    from tests.caller_helpers import with_caller
    app = FastAPI()
    app.include_router(router, prefix="/api/swarm-out")
    with_caller(app)                                        # the person
    r = TestClient(app).post("/api/swarm-out/route", json={"text": "fix the failing test",
                                                          "session_bound_project": "Other"})
    assert r.json()["brain"] == "Other" and r.json()["signal"] == "signal2_bound_repo"


def test_the_spec_shows_what_the_brain_already_decided_and_goes_on_without_it(ws, monkeypatch):
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from routers.swarm_out import router
    from tests.caller_helpers import with_caller
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    b = _brain(ws)
    entry = "- [decision] **Tokens are never signed offline, on purpose** — the key stays online."
    (b / "2-understanding" / "PROJECT.md").write_text(f"# PROJECT\n\n## Decisions\n\n{entry}\n")
    app = FastAPI()
    app.include_router(router, prefix="/api/swarm-out")
    with_caller(app)
    body = {"brain": "Lib", "task": "\n# Sign tokens offline too\nDetails.", "acceptance": "it works",
            "execution": "native", "returns": "commits"}
    out = TestClient(app).post("/api/swarm-out/spec", json=body).json()
    assert [d["text"] for d in out["decisions"]] == [entry]
    assert out["decisions"][0]["at"].endswith("2-understanding/PROJECT.md:5")
    from core import addressing

    # asked here whether the task is several: the skill that says so was read long before
    assert next(iter(out)) == "one_run" and "Count the problems" in out["one_run"]
    said = TestClient(app).post("/api/swarm-out/spec", json={**body, "returns": "answer", "execution": "native"})
    assert said.status_code == 200 and "one_run" not in said.json()

    # a mockup the task names goes with it (core/task_files): only what cannot is said here
    from core import task_files
    (b / "deliverables").mkdir()
    (b / "deliverables" / "mock.html").write_text("x" * 40)
    named = {**body, "task": "Build deliverables/mock.html"}
    assert "left_behind" not in TestClient(app).post("/api/swarm-out/spec", json=named).json()
    monkeypatch.setattr(task_files, "MAX_BYTES", 10)
    assert "deliverables/mock.html" in TestClient(app).post("/api/swarm-out/spec", json=named).json()["left_behind"]

    def broken(*_a, **_k):
        raise OSError("the DDD cannot be read")
    monkeypatch.setattr(addressing, "decisions_about", broken)
    again = TestClient(app).post("/api/swarm-out/spec", json=body)
    assert again.status_code == 200 and again.json()["decisions"] == []


def test_nothing_waits_for_a_confirmation(ws):
    """The Brain Hub's word and the dispatch agree: a valid definition is ready and
    goes, however it was written or changed (design 2026-11-01-project-agent-simple)."""
    from core.project_agent import load_project_agent, project_agent_status
    b = _brain(ws, doc={**DEF, "status": "draft"})
    assert project_agent_status(b) == "ready" and "confirmation" not in load_project_agent(b)
    assert not ts.admit(_build(ws, "Lib", "x", "y"))
    before = ts.build(ws, "Lib", "x", "y", None, "native", "", returns="answer")["revision"]
    (b / "4-capabilities" / "s_lib-release" / "SKILL.md").write_text("---\nname: s_lib-release\n---\nchanged\n")
    after = ts.build(ws, "Lib", "x", "y", None, "native", "", returns="answer")
    assert after["revision"] != before and not ts.admit(after)       # a new version, used as it is


def test_commits_are_not_sent_back_into_the_bind_managed_mirror(ws, tmp_path, monkeypatch):
    # fixing-spec 2026-11-02-new-brain-setup G1: a Hive's commits land on this machine's
    # checkout; when that is the mirror under ~/.swarm-ai/bindings they land where nobody
    # works, and a re-bind moves them aside
    import subprocess
    bindings_root = tmp_path / "bindings"
    mirror = bindings_root / "lib"
    subprocess.run(["git", "init", "-q", "-b", "main", str(mirror)], check=True)
    subprocess.run(["git", "-C", str(mirror), "-c", "user.email=t@e", "-c", "user.name=t",
                    "commit", "-q", "--allow-empty", "-m", "i"], check=True)
    monkeypatch.setattr("core.ddd_bindings._default_bindings_root", lambda: bindings_root)
    _brain(ws)
    refusals = ts.admit(_build(ws, "Lib", "x", "y"))
    assert any("managed mirror" in r and "--relocate lib" in r for r in refusals), refusals
    # a task that only reads is not refused for it
    assert not any("managed mirror" in r for r in ts.admit(_build(ws, "Lib", "x", "y", returns="answer")))


# ── a repository delivered from where the work is ───────────────────────────
#
# Question: a repository whose toolkit code host profile declares a command delivery (a
# code review sent from its checkout) is writable in a native task that returns an answer
# or a document, and the agent is told to commit and deliver it there, its commits not
# coming back; every other repository keeps the rule that only ``commits`` writes.

REVIEW_URL = "ssh://git.example.test/team/widget.git"
REVIEW_BINDING = f"""\
  - repo: widget
    kind: internal
    clone: "{REVIEW_URL}"
    delivery_contract: {{remote_kind: review-host, branch: mainline}}
"""


def _review_toolkit() -> None:
    """A toolkit profile for the made-up host git.example.test whose delivery is a
    command (the toolkit's own made-up programs)."""
    from core import internal_toolkit
    tk = internal_toolkit.toolkit_dir()
    (tk / "bin").mkdir(parents=True, exist_ok=True)
    for prog in ("deliver", "readback"):
        (tk / "bin" / prog).write_text("#!/bin/sh\nexit 0\n")
        (tk / "bin" / prog).chmod(0o755)
    (tk / "code-host-profiles").mkdir(exist_ok=True)
    (tk / "code-host-profiles" / "example.yaml").write_text(yaml.safe_dump({"profiles": [{
        "name": "example", "hosts": ["git.example.test"], "kind": "internal",
        "delivery_contract": {"remote_kind": "review-host"},
        "delivery": {"deliver": "bin/deliver", "readback": "bin/readback"}}]}))


def _review_brain(ws: Path) -> Path:
    b = _brain(ws)
    (b / "bindings.yaml").write_text(BINDINGS + REVIEW_BINDING)
    return b


def _access(spec) -> dict:
    return {r["name"]: r["access"] for r in spec["repos"]}


def test_a_repository_delivered_from_the_hive_is_writable_in_an_answer_task(ws):
    _review_toolkit()
    _review_brain(ws)
    for returns in ("answer", "document"):
        s = _build(ws, "Lib", "x", "y", returns=returns)
        assert _access(s) == {"lib": "read", "widget": "write"}, returns
        text = ts.segment(s)
        assert "A change to widget is delivered from here" in text and "do not push" in text
        assert "Its commits do not come back to the person's machine" in text
        assert "The other repositories are there to read." in text
        # a change delivered from the Hive is reviewed there first, as a returned one is
        assert "s_expert-review" in text
    # commits: every repository writes, and the text is the commits one
    s = _build(ws, "Lib", "x", "y")
    assert _access(s) == {"lib": "write", "widget": "write"}
    assert "the commits go back to the person's machine" in ts.segment(s)
    assert "delivered from here" not in ts.segment(s)
    # a pipeline that changes no code has nothing to deliver: it only reads
    s = _build(ws, "Lib", "why", "an answer", mode="research", execution="pipeline:research", returns="answer")
    assert _access(s) == {"lib": "read", "widget": "read"}
    assert "delivered from here" not in ts.segment(s) and "The repositories are there to read." in ts.segment(s)


def test_without_a_delivery_from_where_the_work_is_an_answer_task_only_reads(ws):
    # the same internal binding, no toolkit profile: nothing says it is delivered from a checkout
    _review_brain(ws)
    s = _build(ws, "Lib", "x", "y", returns="answer")
    assert _access(s) == {"lib": "read", "widget": "read"}
    assert "delivered from here" not in ts.segment(s)
    assert "Delivery: your answer, in your final reply. The repositories are there to read." in ts.segment(s)
    assert "s_expert-review" not in ts.segment(s)
    # a toolkit profile with no delivery: still read-only
    _review_toolkit()
    from core import internal_toolkit
    f = internal_toolkit.toolkit_dir() / "code-host-profiles" / "example.yaml"
    doc = yaml.safe_load(f.read_text())
    del doc["profiles"][0]["delivery"]
    f.write_text(yaml.safe_dump(doc))
    assert _access(_build(ws, "Lib", "x", "y", returns="answer")) == {"lib": "read", "widget": "read"}
    # a toolkit whose profiles cannot be read delivers nothing
    f.write_text("profiles: [not a profile]\n")
    assert _access(_build(ws, "Lib", "x", "y", returns="answer")) == {"lib": "read", "widget": "read"}


def test_a_checkout_here_is_read_as_ship_reads_its_delivery(ws, tmp_path, monkeypatch):
    """With a checkout on this machine, its delivery is SHIP's (core/ship_policy): the
    toolkit's command delivery makes it writable; a delivery the person set (a push, or
    their own commands) wins over the toolkit and it only reads."""
    import subprocess
    from core import ship_policy
    _review_toolkit()
    repo = tmp_path / "widget"
    subprocess.run(["git", "init", "-q", "-b", "mainline", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t",
                    "commit", "-q", "--allow-empty", "-m", "a"], check=True)
    subprocess.run(["git", "-C", str(repo), "remote", "add", "origin", REVIEW_URL], check=True)
    b = _brain(ws)
    (b / "bindings.yaml").write_text(BINDINGS + REVIEW_BINDING.replace(
        "    kind: internal\n", f"    kind: internal\n    worktree: {repo}\n"))
    s = _build(ws, "Lib", "x", "y", returns="answer")
    assert next(r for r in s["repos"] if r["name"] == "widget")["checkout"] == str(repo.resolve())
    assert _access(s) == {"lib": "read", "widget": "write"}
    # the checkout's own origin does not decide it (the agent's to change): the binding's
    # address, which the Hive clones, does
    subprocess.run(["git", "-C", str(repo), "remote", "set-url", "origin", "https://github.com/acme/w.git"],
                   check=True)
    assert _access(_build(ws, "Lib", "x", "y", returns="answer"))["widget"] == "write"
    monkeypatch.setattr(ship_policy, "delivery_source", lambda r: "person")
    assert _access(_build(ws, "Lib", "x", "y", returns="answer"))["widget"] == "read"
    monkeypatch.setattr(ship_policy, "delivery_source", lambda r: "toolkit")
    assert _access(_build(ws, "Lib", "x", "y", returns="answer"))["widget"] == "write"
    # an unreadable toolkit delivers nothing, with a checkout too
    from core import internal_toolkit
    (internal_toolkit.toolkit_dir() / "code-host-profiles" / "example.yaml").write_text("profiles: [x]\n")
    assert _access(_build(ws, "Lib", "x", "y", returns="answer"))["widget"] == "read"


def test_a_swarm_run_child_never_writes_in_place(ws):
    """A Swarm Run's lead run owns what is delivered: its child that returns an answer only
    reads, even in a repository delivered from where the work is."""
    _review_toolkit()
    _review_brain(ws)
    s = _build(ws, "Lib", "x", "y", returns="answer", parent_run="run_" + "a" * 8)
    assert _access(s) == {"lib": "read", "widget": "read"} and "delivered from here" not in ts.segment(s)


def test_a_repository_delivered_from_where_the_work_is_needs_the_private_network(ws):
    """The toolkit's delivery is only on an SSH machine that reaches the private network: a
    repository written in place counts as private for placement even when its binding says
    external; an internal one says so already, and a commits task is placed as before."""
    _review_toolkit()
    b = _brain(ws)
    (b / "bindings.yaml").write_text(BINDINGS + REVIEW_BINDING.replace("kind: internal", "kind: external")
                                     .replace("remote_kind: review-host", "remote_kind: self-hosted-main"))
    s = _build(ws, "Lib", "x", "y", returns="answer")
    assert _access(s)["widget"] == "write"
    assert any(r.startswith("widget is delivered from where the work is") for r in s["private"]), s["private"]
    assert not any("delivered from where the work is" in r for r in _build(ws, "Lib", "x", "y")["private"])
    (b / "bindings.yaml").write_text(BINDINGS + REVIEW_BINDING)
    assert _build(ws, "Lib", "x", "y", returns="answer")["private"] == ["widget is an internal repository"]


def test_an_older_hive_gets_a_repository_written_in_place_read_only(monkeypatch):
    """A Hive that does not say it keeps the work order's ``in_place`` mark would let its
    SHIP take the clone for the repository's own: the repository goes there read-only, as
    before, and the project section is written from that spec too."""
    import core.swarm_out as so
    spec = {"returns": "answer", "repos": [{"name": "widget", "access": "write"},
                                           {"name": "lib", "access": "read"}]}
    seen = []

    def caps(answer):
        async def has(inst, *names):
            seen.append(names)
            return answer
        return has
    deadline = so._Deadline(so.DISPATCH_DEADLINE_S)
    for answer, want in (({"in_place_orders": True}, "write"), ({"in_place_orders": False}, "read"),
                         (None, "read")):
        monkeypatch.setattr(so, "_has_caps", caps(answer))
        got = asyncio.run(so._in_place_on(deadline, {"name": "h"}, spec))
        assert [r["access"] for r in got["repos"]] == [want, "read"], answer
    assert seen[-1] == ("in_place_orders",)
    # a commits task, or one with nothing written, never asks
    seen.clear()
    commits = {"returns": "commits", "repos": [{"name": "widget", "access": "write"}]}
    assert asyncio.run(so._in_place_on(deadline, {"name": "h"}, commits)) is commits
    read = {"returns": "answer", "repos": [{"name": "lib", "access": "read"}]}
    assert asyncio.run(so._in_place_on(deadline, {"name": "h"}, read)) is read and seen == []


def test_a_dispatch_writes_in_place_only_on_a_hive_that_keeps_the_mark(ws, monkeypatch):
    """The whole dispatch: the repository written in place goes out writable, the project
    section saying so, only to a Hive whose admission state says ``in_place_orders``;
    elsewhere it goes read-only and the section says the repositories are there to read.
    (The private reason it carries is cleared here: placement is not under test.)"""
    import core.swarm_out as so
    from core.project_agent import revision
    _review_toolkit()
    rev = revision(_review_brain(ws))
    real_build = ts.build
    monkeypatch.setattr(ts, "build", lambda *a, **k: {**real_build(*a, **k), "private": []})
    calls = _fake_hive(monkeypatch, "0" * 64)
    for cap, want in ((False, "read"), (True, "write")):
        calls["caps"]["in_place_orders"] = cap
        asyncio.run(so.dispatch_spec("hive3", "t", "Lib", "answer it", "the answer says", execution="native",
                                     returns="answer", seen_revision=rev, dispatched_by="person"))
        d = calls["dispatch"][-1]
        assert {r["name"]: r["access"] for r in d["repos"]} == {"lib": "read", "widget": want}, cap
        assert ("A change to widget is delivered from here" in d["segment"]) is (want == "write")


def test_an_internal_project_runs_on_the_persons_machine_only_whatever_the_task_carries(ws):
    mixed = _brain(ws, "Mixed")
    (mixed / "bindings.yaml").write_text(BINDINGS + (
        "  - repo: svc\n    kind: internal\n    clone: \"ssh://git.example.com/pkg/svc\"\n"
        "    delivery_contract: {remote_kind: code-amazon-cr, branch: mainline, review_path: crux, auto_send: manual-push}\n"))
    (mixed / "deliverables").mkdir()
    (mixed / "deliverables" / "mock.html").write_text("x")
    _brain(ws, "Lib")
    # it carries the public repository only, and is internal all the same
    assert _build(ws, "Mixed", "x", "y", repos=["lib"])["private"] == ["svc is an internal repository"]
    # a public project's task that names an internal project's file
    assert _build(ws, "Lib", "like Projects/Mixed/deliverables/mock.html", "y")["private"] == [
        "the task names files of Mixed, an internal project"]
    assert _build(ws, "Lib", "like Projects/Lib/ci.yml", "y")["private"] == []
