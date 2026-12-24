"""A dispatch says what its task needs of the machine it runs on, and placement chooses only
a machine that offers it (design docs/design/2026-12-24-todo-admission-and-close-judge.md
§6): an internal sign-in or review tool only on an SSH machine that reaches the private
network, a browser or this machine's data on none; a repository the task must change has
to be one it carries."""
from __future__ import annotations

import pytest

from core.carriers.base import TIER_ELASTIC, TIER_WARM, Needs, Offer, offer_capabilities
from core.carriers.placement import place


def _offer(name, *, tier=TIER_WARM, private=False, carrier="ssh"):
    return Offer(carrier=carrier, location_id=name, name=name, tier=tier, reaches_private=private)


def test_placement_leaves_out_machine_without_capability():
    elastic = _offer("elastic", tier=TIER_ELASTIC, carrier="agentcore")
    ec2 = _offer("ec2-1", carrier="ec2")
    desk = _offer("desk-1", private=True)
    offers = [elastic, ec2, desk]
    assert place(Needs(), offers).offer.name == "elastic"            # nothing needed: elastic first
    chosen = place(Needs(capabilities=("internal_login",)), offers)
    assert chosen.offer.name == "desk-1"
    assert ("elastic", "capability:internal_login") in chosen.skipped
    assert ("ec2-1", "capability:internal_login") in chosen.skipped
    nobody = place(Needs(capabilities=("browser",)), offers)
    assert nobody.offer is None and {s[1] for s in nobody.skipped} == {"capability:browser"}
    named = place(Needs(capabilities=("review_tool",), named="ec2-1"), offers)
    assert named.offer is None                                         # a named machine still lacks it
    assert offer_capabilities(desk) == {"internal_login", "review_tool"}
    assert offer_capabilities(ec2) == frozenset()


def test_needs_are_parsed_and_admitted():
    from core import task_spec
    assert task_spec.parse_needs(["browser", "repo:swarmai", "internal_login", "browser"]) == (
        ["browser", "internal_login"], ["swarmai"])
    with pytest.raises(task_spec.SpecError):
        task_spec.parse_needs(["a_gpu"])
    spec = {"problems": [], "revision": "r", "repos": [{"name": "swarmai", "url": "https://x/y.git"}],
            "repos_bound": ["swarmai", "tools"], "placement": "hive", "returns": "commits",
            "execution": {"profile": None}, "needs": ["local_data"], "needs_repos": ["tools"],
            "brain": "B", "acceptance": "a", "private": []}
    refusals = task_spec.admit(spec)
    assert any("local data" in r and "keep it on this machine" in r for r in refusals)
    assert any("tools" in r and "--repos" in r for r in refusals)
    ok = {**spec, "needs": ["internal_login"], "needs_repos": ["swarmai"]}
    assert not any("needs" in r or "--repos" in r for r in task_spec.admit(ok))
    assert task_spec.needs_check(ok, private_reach=False)["unmet"] == ["internal_login"]
    assert task_spec.needs_check(ok, private_reach=True)["unmet"] == []


def test_the_cli_sends_needs_and_links_a_followup():
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "scripts" / "swarm_out.py"
    spec = importlib.util.spec_from_file_location("swarm_out_cli_under_test", path)
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    args = cli._parser().parse_args(["dispatch", "--title", "t", "--task", "x", "--brain", "B",
                                     "--acceptance", "a", "--execution", "native", "--returns", "answer",
                                     "--revision", "r", "--needs", "internal_login, repo:swarmai",
                                     "--followup", "fu_0123456789ab"])
    assert args.needs == ["internal_login", "repo:swarmai"] and args.followup == "fu_0123456789ab"
    with pytest.raises(SystemExit):
        cli._parser().parse_args(["dispatch", "--title", "t", "--task", "x", "--brain", "B",
                                  "--acceptance", "a", "--execution", "native", "--returns", "answer",
                                  "--revision", "r", "--followup", "not-a-followup"])


def test_every_dispatch_of_a_plan_records_the_followup(monkeypatch, capsys, tmp_path):
    """dispatch-many, plan dispatch and dispatch --plan take --followup like dispatch, and
    every dispatch of the batch that went out is recorded on the follow-up; a refused one
    is not."""
    import importlib.util
    import json
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "scripts" / "swarm_out.py"
    spec = importlib.util.spec_from_file_location("swarm_out_cli_followup", path)
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)
    linked: list = []

    def fake_json(method, route, body=None, **kw):
        if "/followups/" in route:
            linked.append((route.split("/")[2], body["dispatch_id"]))
            return {"ok": True, "level": 3}
        raise AssertionError(route)
    monkeypatch.setattr(cli, "_json", fake_json)
    results = [{"ok": True, "dispatch_id": "so_aaaaaaaaaaaa"}, {"ok": False, "detail": "refused"},
               {"ok": True, "dispatch_id": "so_bbbbbbbbbbbb"}]
    got = cli._link_sent("fu_0123456789ab", results)
    assert linked == [("fu_0123456789ab", "so_aaaaaaaaaaaa"), ("fu_0123456789ab", "so_bbbbbbbbbbbb")]
    assert [g["ok"] for g in got] == [True, True]
    assert cli._link_sent(None, results) is None
    tasks = tmp_path / "tasks.json"
    tasks.write_text("[]")
    for argv in (["dispatch-many", "--title", "t", "--file", str(tasks), "--followup", "fu_0123456789ab"],
                 ["plan", "dispatch", "W1", "--followup", "fu_0123456789ab"]):
        assert cli._parser().parse_args(argv).followup == "fu_0123456789ab"


def _cli_with(monkeypatch, linked: list, plans: list | None = None):
    import importlib.util
    from pathlib import Path
    path = Path(__file__).resolve().parents[1] / "scripts" / "swarm_out.py"
    spec = importlib.util.spec_from_file_location("swarm_out_cli_followup_paths", path)
    cli = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(cli)

    def fake_json(method, route, body=None, **kw):
        if "/followups/" in route:
            linked.append(body["dispatch_id"])
            return {"ok": True, "level": 3}
        if route.startswith("/plans?"):
            return {"plans": plans or []}
        if route == "/plans":
            return {"plan": {"plan": "pl_00000001", "packages": [
                {"wp": p["wp"], "state": "ready"} for p in body["packages"]]}}
        raise AssertionError(route)
    monkeypatch.setattr(cli, "_json", fake_json)
    monkeypatch.setattr(cli, "_plan_text", lambda session, pid: "")
    return cli


def test_plan_dispatch_and_dispatch_in_a_plan_record_the_followup(monkeypatch, capsys):
    import argparse
    import json
    from core import dispatch_plan
    linked: list = []
    plan = {"plan": "pl_00000001", "packages": [{"wp": "W1", "state": "ready"}, {"wp": "W2", "state": "ready"}]}
    cli = _cli_with(monkeypatch, linked, [plan])
    monkeypatch.setattr(dispatch_plan, "send_batch", lambda *a, **k: [
        {"wp": "W1", "ok": True, "dispatch_id": "so_aaaaaaaaaaaa"}, {"wp": "W2", "ok": False, "detail": "no"}])
    args = argparse.Namespace(plan=None, wp=["W1", "W2"], again="", note_file="", todo=None,
                              followup="fu_0123456789ab")
    cli._plan_dispatch(args, "sess")
    out = json.loads(capsys.readouterr().out.split("\n\n")[0])
    assert linked == ["so_aaaaaaaaaaaa"] and out["followup"][0]["ok"] is True
    # dispatch --new: a plan of one package, sent in one batch
    monkeypatch.setattr(dispatch_plan, "send_specced", lambda *a, **k: [
        {"wp": "W1", "ok": True, "dispatch_id": "so_cccccccccccc"}])
    one = argparse.Namespace(title="t", brief="", hive=None, revision="r", todo=None, new=True,
                             followup="fu_0123456789ab")
    body = {"brain": "B", "task": "x", "acceptance": "a", "execution": "native", "returns": "answer"}
    cli._dispatch_in_plan(one, "sess", body, None)
    assert linked == ["so_aaaaaaaaaaaa", "so_cccccccccccc"]


def test_dispatch_many_records_the_followup_on_each_dispatch(monkeypatch, capsys, tmp_path):
    import argparse
    import json
    from core import dispatch_plan
    linked: list = []
    cli = _cli_with(monkeypatch, linked)
    monkeypatch.setattr(cli, "_session", lambda: "sess")
    monkeypatch.setattr(dispatch_plan, "spec_all", lambda http, items, **k: [
        {"body": {}, "revision": "r"} for _ in items])
    monkeypatch.setattr(dispatch_plan, "send_specced", lambda http, items, specced, **k: [
        {"wp": c["wp"], "ok": True, "dispatch_id": f"so_{n:012x}"} for n, c in enumerate(items)])
    item = {"title": "t", "brief": "b", "brain": "B", "task": "x", "acceptance": "a",
            "execution": "native", "why": "w", "returns": "answer"}
    tasks = tmp_path / "tasks.json"
    tasks.write_text(json.dumps([item, {**item, "title": "t2"}]))
    args = argparse.Namespace(title="Piece", file=str(tasks), plan=None, new=True, todo=None,
                              followup="fu_0123456789ab")
    assert cli._dispatch_many(args) == 0, capsys.readouterr().out
    assert linked == ["so_000000000000", "so_000000000001"]
