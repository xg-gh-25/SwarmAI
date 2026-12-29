"""Packages that change the same paths are named before they go out (core/dispatch_plan.overlaps,
core/swarm_out_plans.overlaps; the answers of ``plan write``, ``plan dispatch``, ``dispatch-many``).

Questions: are only packages compared that would run at the same time, return commits and work on
one repository (also bound by two Brains under two URL forms); is a folder a prefix by path parts;
is one sentence asking for ``files`` given when they are missing, and only when a plan is written;
do ``files`` survive a later wave and stay free to change; does nothing ever refuse a send; and
does each command's answer carry it?
"""
from __future__ import annotations

import asyncio
import json

import pytest

from core import dispatch_plan as dp, swarm_out, swarm_out_plans as sp
from tests.test_swarm_out_plans import SID, _as, host  # noqa: F401 — the fixture
from tests.test_task_spec import BINDINGS, _brain, ws  # noqa: F401 — the fixture


def _item(wp, files=(), after=(), state="ready", **kw):
    return {"wp": wp, "after": list(after), "returns": "commits", "files": list(files), "state": state, **kw}


def _found(items, going=None, repos=lambda i: ["r"]):
    got = dp.overlaps(items, repos, going)
    return {o["path"]: o["packages"] for o in got["overlaps"]}, got.get("files_wanted")


# ── what is compared ─────────────────────────────────────────────────────────

def test_shared_paths_and_folders_by_their_parts():
    items = [_item("W1", ["src/page.tsx", "docs"]), _item("W2", ["src/page.tsx", "docs/a/b.md"]),
             _item("W3", ["src", "docs2"])]
    assert _found(items) == ({"src/page.tsx": ["W1", "W2", "W3"], "docs/a/b.md": ["W1", "W2"]}, None)
    assert _found([_item("W1", ["src/a"]), _item("W2", ["src/ab"])]) == ({}, None)
    assert "advice" in dp.overlaps(items, lambda i: ["r"])["overlap_advice"]


def test_packages_that_wait_for_one_another_do_not_run_at_the_same_time():
    chain = [_item("W1", ["a"]), _item("W2", (), ["W1"], "waiting", returns="document"),
             _item("W3", ["a"], ["W2"], "waiting"), _item("W4", ["a"])]
    assert _found(chain)[0] == {"a": ["W1", "W3", "W4"]}                 # W4 with each, W1 never with W3
    assert _found(chain[:3])[0] == {}                                    # the wait passes through a document
    # sent before its upstream ended: they do run together
    assert _found([_item("W1", ["a"], state="sent"), _item("W3", ["a"], ["W1"], "waiting")], ["W3"])[0] == {
        "a": ["W1", "W3"]}


def test_over_packages_are_out_and_running_ones_in():
    running = _item("W1", ["a"], state="sent")
    over = [_item("W2", ["a"], state="done"), _item("W3", ["a"], state="closed"),
            _item("W4", ["a"], state="upstream_closed", dropped=True)]
    assert _found([running, *over, _item("W5", ["a"])])[0] == {"a": ["W1", "W5"]}
    assert _found([running, _item("W6", ["a"], state="sent")])[0] == {}  # both out already: too late to say
    # a dispatch compares what it sends with each other and with what runs, not with what stays
    assert _found([running, _item("W5", ["a"]), _item("W7", ["a"])], ["W5"])[0] == {"a": ["W1", "W5"]}
    assert _found([_item("W5", ["a"]), _item("W7", ["a"])], ["W5", "W7"])[0] == {"a": ["W5", "W7"]}
    assert _found([running, over[1]], ["W3"])[0] == {"a": ["W1", "W3"]}  # a new attempt at a closed one


def test_only_commits_to_one_repository_are_compared():
    items = [_item("W1", ["README.md"], r="x"), _item("W2", ["README.md"], r="x"), _item("W3", ["README.md"], r="y"),
             _item("W4", ["README.md"], r="y"), _item("W5", returns="document", r="x")]
    got = dp.overlaps(items, lambda i: [i["r"]])
    assert [(o["path"], o["packages"]) for o in got["overlaps"]] == [
        ("README.md", ["W1", "W2"]), ("README.md", ["W3", "W4"])]
    assert "files_wanted" not in got
    # packages that share several repositories are one entry, not one per repository
    of = {"W1": ["r1", "r2"], "W2": ["r1", "r2"], "W3": ["r2"]}
    got = dp.overlaps([_item(w, ["a"]) for w in of], lambda i: of[i["wp"]])
    assert got["overlaps"] == [{"path": "a", "packages": ["W1", "W2", "W3"]}]


def test_missing_files_are_asked_for_once_when_the_plan_is_written():
    items = [_item("W1"), _item("W2"), _item("W3")]
    found, asked = _found(items)
    assert found == {} and asked.startswith("W1, W2, W3: ") and '"files"' in asked
    assert _found(items, ["W1", "W2"])[1] is None                        # the write asked already
    assert _found([_item("W1")])[1] is None                              # one package alone
    assert _found(items, repos=lambda i: [i["wp"]])[1] is None           # each its own repository
    assert _found([_item("W1", ["a"]), _item("W2")])[1].startswith("W2: ")


# ── the format ───────────────────────────────────────────────────────────────

def _pkg(wp, files=None, **kw):
    return {"wp": wp, "title": wp, "brain": "Lib", "task": f"do {wp}", "acceptance": "ok", "execution": "native",
            "returns": "commits", **({"files": files} if files is not None else {}), **kw}


def test_files_are_kept_as_plain_paths_and_bad_ones_refused():
    [c] = dp.validate([_pkg("W1", ["./src/a.py", "docs/", "desktop/src/**", "docs", "a [x]/*"])], session=True)
    assert c["files"] == ["src/a.py", "docs", "desktop/src", "a [x]"]
    [a, b] = dp.validate([_pkg("W1", ["src/*.py", "docs/**/x.md"]), _pkg("W2", ["src/a.py"])], session=True)
    assert a["files"] == ["src", "docs"]                                 # a pattern: the folder above it
    assert _found([{**a, "state": "ready"}, {**b, "state": "ready"}])[0] == {"src/a.py": ["W1", "W2"]}
    for bad in ("src/a.py", ["*.py"], [1], [""], ["/etc/x"], ["../x"], ["a/../b"], ["."], ["**"], ["a//b"], ["x" * 301],
                [f"f{i}" for i in range(101)]):
        with pytest.raises(dp.PlanError, match="W1: files"):
            dp.validate([_pkg("W1", bad)], session=True)
    with pytest.raises(dp.PlanError, match="returns document"):
        dp.validate([_pkg("W1", ["a"], returns="document")], session=True)
    with pytest.raises(dp.PlanError, match="unknown field"):             # a lead run's plan has none
        dp.validate([{k: v for k, v in _pkg("W1", ["a"]).items() if k != "brain"}])


# ── the plan on the Host, through the route ──────────────────────────────────

@pytest.fixture
def write(host, monkeypatch):  # noqa: F811
    from routers import swarm_out as routes
    ws, log = host
    _brain(ws)
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    monkeypatch.setattr(swarm_out, "_person_of", lambda sid: "")

    def go(packages, plan=None):
        return asyncio.run(routes.plan_write(routes.PlanBody(session=SID, title="t", packages=packages, plan=plan),
                                             _as(SID)))
    return go, ws, log


def test_a_written_plan_answers_its_overlaps_and_keeps_files_across_waves(write):
    from scripts import swarm_out as cli
    go, _ws, log = write
    out = go([_pkg("W1", ["src/a.py"]), _pkg("W2", ["src/"])])
    assert out["overlaps"] == [{"path": "src/a.py", "packages": ["W1", "W2"]}] and out["overlap_advice"]
    pid = out["plan"]["plan"]
    log.append({"plan": pid, "wp": "W1", "dispatch_id": "so_000000000001", "sent_at": "2026-12-28T00:00:00Z"})
    # the next wave: what the CLI writes back is the view's packages, files included
    kept = cli._kept(sp.plan_view(pid))
    assert [c["files"] for c in kept] == [["src/a.py"], ["src"]]
    out = go([kept[0], {**kept[1], "after": ["W1"]}, _pkg("W3", ["src/a.py"], after=["W2"])], pid)
    assert out["overlaps"] == [] and "overlap_advice" not in out
    # files of a package that went out may still be corrected: they are no part of its work
    out = go([{**kept[0], "files": ["lib"]}, kept[1], _pkg("W4", ["lib/x"])], pid)
    assert out["overlaps"] == [{"path": "lib/x", "packages": ["W1", "W4"]}]


def test_two_brains_that_bind_one_repository_are_compared(write):
    go, ws, _log = write
    other = _brain(ws, "Twin")
    (other / "bindings.yaml").write_text(BINDINGS.replace("https://github.com/acme/lib.git", "git@github.com:acme/lib")
                                         .replace("repo: lib", "repo: theirs"))
    out = go([_pkg("W1", ["a"]), _pkg("W2", ["a"], brain="Twin"), _pkg("W3", ["a"], brain="Twin", repos=["gone"])])
    assert out["overlaps"] == [{"path": "a", "packages": ["W1", "W2"]}]
    (other / "bindings.yaml").write_text(BINDINGS.replace("acme/lib", "acme/other"))
    assert go([_pkg("W1", ["a"]), _pkg("W2", ["a"], brain="Twin")], out["plan"]["plan"])["overlaps"] == []


def test_a_plan_asks_whether_a_package_is_several_until_it_went_out(write):
    from core import task_spec
    go, _ws, log = write
    code, words = _pkg("W1", ["a"]), _pkg("W2", returns="answer")
    out = go([code, words])
    assert out["one_run"] == task_spec.ONE_RUN
    assert "one_run" not in go([words])                                  # nothing comes back as commits
    pid = out["plan"]["plan"]
    log.append({"plan": pid, "wp": "W1", "dispatch_id": "so_000000000001", "sent_at": "2026-12-28T00:00:00Z"})
    assert "one_run" not in go([code, words], pid)                       # it is out: too late to split


# ── the commands ─────────────────────────────────────────────────────────────

@pytest.fixture
def cli(write, monkeypatch):
    """The CLI against the real plan routes; a dispatch is answered as sent."""
    from core.knowledge_cli import RESTRICTED_ENV
    from routers import swarm_out as routes
    from scripts import swarm_out as cli
    go, _ws, _log = write
    monkeypatch.delenv(RESTRICTED_ENV, raising=False)
    monkeypatch.setenv("SWARM_APP_SESSION_ID", SID)
    batches = []

    def fake(method, path, body=None, timeout=120, api="swarm-out"):
        if path == "/spec":
            return {"spec": {"revision": "r"}, "refusals": []}
        if path == "/plans":
            return go(body["packages"], body.get("plan"))
        if path.startswith("/plans?"):
            k, v = path.split("?")[1].split("=")
            return asyncio.run(routes.plans(**{k: v}))
        batches.append(body)
        assert not any("files" in i for i in body["items"])              # no dispatch takes them
        return {"results": [{"index": k, "ok": True, "dispatch_id": f"so_{k:012x}"} for k in range(len(body["items"]))]}
    monkeypatch.setattr(cli, "_json", fake)
    monkeypatch.setattr(cli, "_call", lambda method, path, body=None, reply=None, **k: reply(fake(method, path, body)))
    return cli, batches


def _file(tmp_path, data):
    f = tmp_path / "in.json"
    f.write_text(json.dumps(data))
    return str(f)


def test_plan_write_then_plan_dispatch_name_them_and_send_all_the_same(cli, tmp_path, capsys):
    main, batches = cli[0].main, cli[1]
    packages = [_pkg("W1", ["src/a.py"]), _pkg("W2", ["src/a.py"]), _pkg("W3", ["other"])]
    assert main(["plan", "write", "--new", "--file", _file(tmp_path, {"title": "t", "packages": packages})]) == 0
    text = capsys.readouterr().out
    assert "\noverlaps:\n  src/a.py: W1, W2\n" in text and "wait for" in text
    assert "Count the problems in the task" in text
    assert main(["plan", "dispatch", "W1", "W3"]) == 0
    assert "overlaps" not in json.loads(capsys.readouterr().out.partition("\n\n")[0])
    assert main(["plan", "dispatch", "W1", "W2"]) == 0
    out = json.loads(capsys.readouterr().out.partition("\n\n")[0])
    assert out["ok"] and out["overlaps"] == [{"path": "src/a.py", "packages": ["W1", "W2"]}] and out["overlap_advice"]
    assert [len(b["items"]) for b in batches] == [2, 2]


def test_dispatch_many_names_them_or_asks_for_files_and_sends_all_the_same(cli, tmp_path, capsys):
    main, batches = cli[0].main, cli[1]

    def many(*files):
        items = [{k: v for k, v in _pkg(f"W{n}", f).items() if k != "wp"} for n, f in enumerate(files, 1)]
        assert main(["dispatch-many", "--new", "--title", "t", "--file", _file(tmp_path, items)]) == 0
        return json.loads(capsys.readouterr().out.partition("\n\n")[0])
    out = many(["src"], ["src/a.py"])
    assert out["overlaps"] == [{"path": "src/a.py", "packages": ["W1", "W2"]}] and "files_wanted" not in out
    out = many(None, None)
    assert "overlaps" not in out and out["files_wanted"].startswith("W1, W2: ")
    out = many(["a"], ["b"])
    assert not {"overlaps", "overlap_advice", "files_wanted"} & set(out)
    assert [len(b["items"]) for b in batches] == [2, 2, 2]
