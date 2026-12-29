"""The changed pages of an application looked at after a replay (core/feature_map/look).

What is tested: which files are UI files and which walks show them, from the map alone; one look
a page, beside the last pictures from before this change; a page that did not change is not looked
at; what no walk shows, what was not replayed and what was edited after its look say so; a look
that fails leaves the replay's result, its exit code and the run's TEST as they are; the run's
facts, REPORT and a chat turn's line read the same record; the sweep keeps the earlier pictures.

Methodology: the CLI's own ``main`` with a stand-in for the browser (``cli.replay`` writes
pictures as a replay does) and for the model.
"""
from __future__ import annotations

import json
import os
import time

import pytest

from core import first_look, look_facts, turn_look
from core.feature_map import files, ledger, look, pipeline
from scripts import feature_map as cli
from tests.feature_map_fixtures import app_data, git, make_repo  # noqa: F401 — fixture
from tests.test_first_look import SID, answer, model, png  # noqa: F401 — fixture

FEATURES = """
schema: 2
features:
  - {id: list-a1, title: The list, target: web, owns: [site/list/], spec: specs/list.spec.ts}
  - {id: item-b2, title: One item, target: web, owns: [site/item/], spec: specs/item.spec.ts}
  - {id: tool-c3, title: A command, target: tool, run: ["true"]}
"""
TARGET = """id: web
kind: web
root: site/
paths: [server/]
ignore: ["site/words/**"]
base_url: "http://127.0.0.1:1/"
"""
FILES = {"site/list/a.txt": "1", "site/item/b.txt": "1", "site/words/en.txt": "1", "site/shell.txt": "1",
         "server/s.txt": "1", ".swarmai/features/targets/tool.yaml": "id: tool\nkind: command\nroot: tool/\n"}


@pytest.fixture()
def repo(tmp_path, app_data, monkeypatch, model):  # noqa: F811
    """A repository with two pages; ``repo.replay(...)`` runs the CLI, ``repo.shade[feature]``
    is what a walk's end picture shows."""
    root = make_repo(tmp_path / "r", specs={"list.spec.ts": "x", "item.spec.ts": "x"}, features=FEATURES,
                     target=TARGET, extra=FILES).resolve()
    monkeypatch.setenv("SWARM_APP_SESSION_ID", SID)

    class Repo:
        shade = {"list-a1": 1, "item-b2": 2}
        result = "pass"
        small = True            # the walks are about the window's size: a change runs both windows

        def edit(self, rel, text="2", commit=False):
            (root / rel).write_text(text)
            if commit:
                git(root, "commit", "-qam", "c")

        def replay(self, *args, capsys):
            code = cli.main(["replay", "--repo-root", str(root), "--project", "B", "--repo", "app", *args])
            return code, json.loads(capsys.readouterr().out.strip().splitlines()[-1])

    r = Repo()
    r.root = root
    n = iter(range(10_000))

    def replay(fmap, _root, sel, **_k):
        sb = tmp_path / f"sb{next(n)}"
        out = []
        for f in sel.features:
            for i, project in enumerate(("regular", "compact")[:2 if sel.every_window or r.small else 1]):
                p = sb / f.id / f"{project}.png"
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_bytes(png(r.shade.get(f.id, 0) + 100 * i))
                out.append({"feature": f.id, "walk": f"opens {f.id}", "project": project, "result": r.result,
                            "reason": "", "error": "", "duration_s": 1.0, "evidence": [str(p)]})
        return out, sb
    monkeypatch.setattr(cli, "replay", replay)
    return r


def test_ui_files_and_their_walks_come_from_the_map(repo):
    fmap = files.load_folder(repo.root / files.REPO_FOLDER)
    ui = look.ui_files(fmap, ["site/list/a.txt", "site/words/en.txt", "server/s.txt", "README.md", "site/shell.txt",
                              ".swarmai/features/features.yaml"])
    assert ui == ["site/list/a.txt", "site/shell.txt"]
    shown, unshown = look.plan(fmap, ui, repo.root)
    assert [f.id for f in shown] == ["list-a1"] and unshown == ["site/shell.txt"]


def test_a_changed_page_is_looked_at_beside_its_earlier_picture(repo, model, capsys):  # noqa: F811
    assert repo.replay(capsys=capsys)[1].get("look") is None, "nothing changed: no page is looked at"
    repo.edit("site/list/a.txt")
    repo.shade["list-a1"] = 5
    model.says = [answer("FL7")]
    code, out = repo.replay("--affected", capsys=capsys)
    assert code == 0 and out["look"]["line"] == "Interface review: looked at 1 page, 1 serious, none fixed"
    assert "blocks nothing" in out["look"]["note"]
    assert "FL7 is wrong" in out["look"]["findings"] and "<untrusted-entry" in out["look"]["findings"]
    call, = model.calls
    assert [label for label, _ in call["images"]] == ["EARLIER, state 1, large window:", "EARLIER, state 1, small window:",
                                                      "NOW, state 1, large window:", "NOW, state 1, small window:"]
    assert [d for _, d in call["images"]] == [png(1), png(101), png(5), png(105)]
    assert "The list" not in call["prompt"] and "opens list" not in json.dumps([x for x, _ in call["images"]]), \
        "a walk's title says what the page means to show"
    # replayed again for the same change: before is still the page from before it
    repo.shade["list-a1"] = 6
    model.says = [answer()]
    out = repo.replay("--affected", capsys=capsys)[1]
    assert [d for _, d in model.calls[-1]["images"]][:2] == [png(1), png(101)]
    assert out["look"]["line"] == "Interface review: looked at 1 page, 0 serious"
    row = look_facts.merged(look_facts.read(look_facts.session_owner(SID)))
    assert (row[0]["page"], row[0]["serious"], row[0]["fixed"]) == ("The list", 1, 1)


def test_a_commit_of_the_change_is_not_before_it(repo, model, capsys):  # noqa: F811
    base = git(repo.root, "rev-parse", "HEAD")
    repo.replay(capsys=capsys)
    repo.edit("site/list/a.txt", commit=True)
    repo.shade["list-a1"] = 5
    repo.replay("list-a1", "--base", base, capsys=capsys)
    repo.edit("site/list/a.txt", "3", commit=True)
    repo.shade["list-a1"] = 6
    repo.replay("list-a1", "--base", base, capsys=capsys)
    assert [d for _, d in model.calls[-1]["images"]][:1] == [png(1)]


def test_what_was_not_looked_at_says_why(repo, model, capsys):  # noqa: F811
    repo.replay(capsys=capsys)
    repo.edit("site/shell.txt")
    out = repo.replay("--affected", capsys=capsys)[1]
    assert out["look"]["line"] == "Interface review: not looked at: no walk shows this page" and model.calls == []
    assert "note" not in out["look"], "nobody saw a picture"
    repo.edit("site/list/a.txt")            # its picture is what it was: the change does not show
    out = repo.replay("--affected", capsys=capsys)[1]
    assert model.calls == [] and "no walk" in out["look"]["line"]
    assert "the change does not show in its walks' pictures" in out["look"]["line"]
    repo.shade["list-a1"], repo.result = 9, "fail"
    code, out = repo.replay("--affected", capsys=capsys)
    assert code == 1 and "its walk did not run to its end" in out["look"]["line"] and model.calls == []
    row = {"feature": "list-a1", "result": "not_run", "reason": "runtime unavailable", "error": "no systemd"}
    assert look._job([row], None, "", "") == first_look.not_looked("cannot_replay", "no systemd")


@pytest.mark.parametrize("broken", ["plan", "after_replay"])
def test_a_look_that_breaks_leaves_the_replays_result(repo, capsys, monkeypatch, broken):
    repo.edit("site/list/a.txt")

    def boom(*a, **k):
        raise KeyboardInterrupt("signal 14") if broken == "after_replay" else RuntimeError("boom")
    monkeypatch.setattr(look, broken, boom)
    code, out = repo.replay("--affected", capsys=capsys)
    assert code == 0 and out["ok"] and out["counts"]["pass"] == 2 and set(out["look"]) == {"error"}
    assert len(ledger.read("B", "app")) == 2


def test_the_runs_facts_report_and_test_check(repo, model, capsys, monkeypatch):  # noqa: F811
    from core.run_protocol.checks import _feature_check
    base = git(repo.root, "rev-parse", "HEAD")
    changed = ["site/list/a.txt"]
    repo.edit(changed[0])

    def facts(tree):
        return pipeline.facts(project_dir=None, project="B", repo="app", root=repo.root, base=base, code_tree=tree,
                              run_id="run_x", changed=changed)
    assert [p["reason"] for p in facts("a" * 40)["look"]] == ["not_replayed"]
    monkeypatch.setattr(cli, "_run_facts", lambda run, r: {
        "repo": "app", "project": "B", "project_dir": "", "code_tree": "a" * 40, "base": base, "changed": changed,
        "since": None, "requirement": "a list I can use"})
    model.says = [answer("FL1")]
    repo.replay("--affected", "--run", "run_x", capsys=capsys)
    assert "a list I can use" in model.calls[0]["prompt"]
    got = facts("a" * 40)
    assert (got["look"][0]["serious"], got["look"][0]["looked"]) == (1, True)
    assert pipeline.failures(got) == [] and pipeline.unreplayed(got) == []
    text = "\n".join(pipeline.report_lines([got]))
    assert "- Interface review: looked at 1 page, 1 serious, none fixed" in text and "FL1 is wrong" in text
    assert facts("b" * 40)["look"][0]["changed_since"] is True
    changed.append("site/item/b.txt")
    assert [(p["page"], p["looked"]) for p in facts("a" * 40)["look"]] == [("The list", True), ("One item", False)]
    # the check of TEST reads counts only: a serious finding keeps nothing red
    event = {"kind": "feature_checks", "payload": {"repo": "app", "code_tree": "a" * 40, "n_fail": 0, "n_unreplayed": 0,
                                                   "report_json": json.dumps(got)}}
    ctx = type("C", (), {"run": {"code_trees": {"app": "a" * 40}}, "events": [event]})()
    assert _feature_check(ctx)[0] is True


def test_a_page_written_into_the_report_brings_no_markup(repo):
    row = {"id": "x", "page": "<img src=x>", "looked": True, "findings": [
        {"check": "FL1", "severity": "HIGH", "place": "[a](http://x)", "what": "# <script>", "fix": ""}]}
    text = "\n".join(pipeline.report_lines([{"repo": "app", "rows": [], "missing": [], "look": look_facts.merged([row])}]))
    assert "<img" not in text and "<script>" not in text and "[a](http" not in text


def _row(repo, rel, **k):
    return {"path": rel, "absolutePath": str(repo.root / rel), **k}


@pytest.fixture()
def roots():
    from core import canvas_session
    canvas_session._ROOT_OF.clear()
    yield
    canvas_session._ROOT_OF.clear()


def _said(code, rows, session=()):
    return [(p["page"], p["looked"], p.get("reason")) for p in look_facts.merged(look.of_turn(code, rows, session))]


def test_a_chat_turns_changes_answer_page_by_page(repo, roots, model, capsys):  # noqa: F811
    owner = look_facts.session_owner(SID)
    lst, item = _row(repo, "site/list/a.txt"), _row(repo, "site/item/b.txt")
    assert _said([lst], []) == [("The list", False, "not_replayed")]
    assert _said([_row(repo, "site/shell.txt")], []) == [("site/shell.txt", False, "no_walk")]
    assert _said([_row(repo, "server/s.txt"), _row(repo, "README.md")], []) == []
    repo.edit("site/list/a.txt")
    repo.edit("site/item/b.txt")
    out = repo.replay("list-a1", capsys=capsys)[1]              # one of the two changed pages
    assert out["look"]["line"] == ("Interface review: looked at 1 page, 0 serious; 1 not looked at: its walks were "
                                   "not replayed after the change")
    rows = look_facts.read(owner)
    assert _said([lst, item], rows) == [("The list", True, None), ("One item", False, "not_replayed")]
    out = repo.replay("item-b2", capsys=capsys)[1]
    assert out["look"]["line"] == "Interface review: looked at 2 pages, 0 serious"
    # a later turn that only lands it: what an earlier turn saw answers for it
    landed = _row(repo, "site/list/a.txt", landed=True)
    later = time.time() + 5
    os.utime(repo.root / "site/list/a.txt", (later, later))
    assert _said([landed], [], look_facts.read(owner)) == [("The list", True, None)]
    page, = look_facts.merged(look.of_turn([lst], [], look_facts.read(owner)))
    assert page["changed_since"] is True, "edited after its look"


def test_a_page_put_back_as_it_was_closes_what_was_found(repo, roots, model, capsys):  # noqa: F811
    repo.replay(capsys=capsys)
    repo.edit("site/list/a.txt")
    repo.shade["list-a1"] = 5
    model.says = [answer("FL2")]
    repo.replay("--affected", capsys=capsys)
    repo.shade["list-a1"] = 1
    repo.edit("site/list/a.txt", "3")
    repo.replay("--affected", capsys=capsys)
    page, = look_facts.merged(look_facts.read(look_facts.session_owner(SID)))
    assert (page["serious"], page["fixed"], page.get("changed_since")) == (1, 1, None) and len(model.calls) == 1


async def test_the_reply_carries_both_kinds_in_one_block(repo, roots, monkeypatch, tmp_path):
    monkeypatch.setattr("core.project_registry.get_swarmws", lambda: tmp_path / "ws")
    changes = {"type": "turn_changes", "files": [
        {"path": "site/shell.txt", "absolutePath": str(repo.root / "site/shell.txt"), "status": "modified"}]}
    got = await turn_look.block(SID, {"_turn_started_wall": time.time()}, [], changes)
    assert got == {"type": "turn_look", "page_for": None, "pages": [
        {"page": "site/shell.txt", "looked": False, "reason": "no_walk", "detail": ""}]}
    assert await turn_look.block(SID, None, [], changes) is None


async def test_the_persons_words_are_kept_for_the_replays_own_process(repo):
    from core.feature_map.notice import create_commit_notice_hooks
    pre, _post = create_commit_notice_hooks({"sdk_session_id": SID, "_turn_request": "bigger rows"})
    await pre({"tool_input": {"command": "ls"}, "cwd": "/"}, "t1", None)
    assert look_facts.meta(look_facts.session_owner(SID)) == {}
    await pre({"tool_input": {"command": '"$B" py -m scripts.feature_map replay list-a1'}, "cwd": "/"}, "t1", None)
    assert look_facts.meta(look_facts.session_owner(SID)) == {"request": "bigger rows"}


def test_the_earlier_picture_outlives_the_ledgers_sweep_for_the_next_look(repo, model, capsys):  # noqa: F811
    import shutil
    repo.replay(capsys=capsys)
    repo.edit("site/list/a.txt")
    repo.shade["list-a1"] = 5
    repo.replay("--affected", capsys=capsys)
    shutil.rmtree(ledger.ledger_dir("B", "app") / "evidence")       # what the sweep does to an old one
    repo.shade["list-a1"] = 6
    repo.replay("--affected", capsys=capsys)
    labels = [label for label, _ in model.calls[-1]["images"]]
    assert labels[:2] == ["EARLIER, state 1, large window:", "EARLIER, state 1, small window:"] and len(labels) == 4


def test_a_page_whose_small_window_was_not_run_is_looked_at_in_the_large_one(repo, model, capsys):  # noqa: F811
    import shutil
    repo.replay(capsys=capsys)
    repo.edit("site/list/a.txt")
    repo.shade["list-a1"] = 5
    repo.replay("--affected", capsys=capsys)
    # the same page, replayed in one window: beside its earlier large picture only, which is read
    # from the last look once the ledger's was swept
    repo.small = False
    shutil.rmtree(ledger.ledger_dir("B", "app") / "evidence")
    repo.shade["list-a1"] = 6
    out = repo.replay("--affected", capsys=capsys)[1]
    assert [label for label, _ in model.calls[-1]["images"]] == ["EARLIER, state 1, large window:",
                                                                 "NOW, state 1, large window:"]
    assert "looked at 1 page" in out["look"]["line"]


def test_what_was_found_in_the_small_window_is_open_until_it_is_looked_at_there(repo, model, capsys):  # noqa: F811
    def said(shade, small, *says):
        """What the session's record (a reply, a run's REPORT) says after a replay."""
        repo.shade["list-a1"], repo.small = shade, small
        model.says = list(says) or [answer()]
        repo.replay("--affected", capsys=capsys)
        return look_facts.line(look_facts.merged(look_facts.read(look_facts.session_owner(SID))))
    repo.replay(capsys=capsys)
    repo.edit("site/list/a.txt")
    assert said(5, True, answer("FL7")).endswith("1 serious, none fixed")
    assert said(6, False).endswith("1 serious, none fixed"), "the large window only: nothing is known of the small one"
    assert said(1, False).endswith("1 serious, none fixed"), "put back as it was, as far as it was looked at"
    assert said(7, True).endswith("1 serious, fixed")
    assert said(8, False).endswith("1 serious, fixed"), "closed once it was looked at there, and stays so"
    assert said(1, True).endswith("1 serious, fixed")


@pytest.mark.parametrize("last", ["looked", "same_picture"])
def test_a_finding_is_closed_by_a_look_that_saw_the_same(last):
    def row(saw, *checks, **more):
        return {"id": "p", "page": "p", "looked": True, "pictures": [], **({"saw": saw} if saw else {}), **more,
                "findings": [{"check": c, "severity": "HIGH"} for c in checks]}

    def said(*rows):
        page, = look_facts.merged(rows)
        return page["serious"], page["fixed"], sorted(f["check"] for f in page["findings"] if not f.get("fixed"))
    clean = {} if last == "looked" else {"looked": False, "reason": "same_picture"}
    assert said(row("ab", "FL1"), row("a", **clean)) == (1, 0, ["FL1"])
    assert said(row("ab", "FL1"), row("ab", **clean), row("a", **clean)) == (1, 1, [])
    # seen again in one window only: the other one's is still open after a clean look at the first
    assert said(row("ab", "FL1"), row("a", "FL1"), row("a", **clean)) == (1, 0, ["FL1"])
    # an HTML page, and a row from before this was kept: the whole page was looked at
    assert said(row("", "FL1"), row("", **clean)) == (1, 1, [])
    assert said(row("ab", "FL1"), row("", **clean)) == (1, 1, [])
    assert said(row("ab", "FL1"), row("a", "FL2"), row("ab", **clean)) == (2, 2, [])


def test_the_small_picture_is_of_the_walk_that_ran_there(monkeypatch):
    seen = []
    monkeypatch.setattr(look, "_end_picture", lambda r: r["evidence_files"][0].encode())
    monkeypatch.setattr(first_look, "look", lambda now, **_k: seen.append([(p.label, p.data) for p in now]) or {})
    rows = [{"walk": w, "project": p, "key": f"{w}{p}", "result": "pass", "evidence_files": [f]} for w, p, f in (
        ("opens", "regular", "a"), ("fits", "regular", "b"), ("fits", "compact", "c"))]
    before = look.Before([], [], run=None, session=None, checkout="", commits=[])
    assert look._job(rows, before, "", "")()["saw"] == ["opensregular", "fitsregular", "fitscompact"]
    assert seen == [[("state 1, large window", b"a"), ("state 2, large window", b"b"), ("state 2, small window", b"c")]]
    # a walk that failed in the large window: its small picture is never called the large one
    assert look._job([{**rows[1], "result": "fail"}, rows[2]], before, "", "")()["saw"] == ["fitscompact"]
    assert seen[1] == [("state 1, small window", b"c")]


def test_page_for_goes_from_the_plan_to_the_hives_request():
    from core import dispatch_plan, swarm_out, task_spec
    who = "a buyer who asks what is due and what happens if it is late"
    pkg = {"wp": "W1", "title": "t", "task": "x", "acceptance": "a", "execution": "native", "returns": "commits",
           "brain": "B", "page_for": who}
    checked, = dispatch_plan.validate({"packages": [pkg]}, session=True)
    assert dispatch_plan._body(checked, "B", "")["page_for"] == who and "page_for" in dispatch_plan.SESSION_SENT_KEYS
    for bad in (3, "x" * 1001):
        with pytest.raises(dispatch_plan.PlanError):
            dispatch_plan.validate({"packages": [{**pkg, "page_for": bad}]}, session=True)
    spec = {"brain": "B", "mode": "m", "execution": {"how": "native"}, "returns": "commits", "repos": [],
            "setup": [], "validations": [], "policies": [], "gates": [], "skills": [], "identity": "", "profile": None,
            "reserved": [], "acceptance": "a", "page_for": who, "private": [], "skills_not_here": []}
    assert f"The page is for: {who}" in task_spec.segment(spec)
    assert "The page is for" not in task_spec.segment({**spec, "page_for": ""})
    agent = {"brain": "B", "mode": "m", "revision": "r", "execution": "native", "page_for": who}
    assert swarm_out._pin_request(agent)["page_for"] == who
    assert "page_for" not in swarm_out._pin_request({**agent, "page_for": ""})


def test_a_file_nobody_owns_is_looked_at_with_the_core(repo):
    y = repo.root / ".swarmai/features/features.yaml"
    y.write_text(y.read_text().replace("owns: [site/list/]", 'owns: ["**", site/list/]'))
    fmap = files.load_folder(y.parent)
    walks, unshown = look.plan(fmap, ["site/shell.txt"], repo.root)
    assert ([f.id for f in walks], unshown) == (["list-a1"], [])
    walks, unshown = look.plan(fmap, ["site/item/b.txt"], repo.root)
    assert ([f.id for f in walks], unshown) == (["item-b2"], [])
    core, item = fmap.features[0], fmap.features[1]
    at = time.time() - 60
    assert look._edited_since(fmap, core, ["site/shell.txt"], repo.root, at)
    assert not look._edited_since(fmap, item, ["site/shell.txt"], repo.root, at)
    assert not look._edited_since(fmap, core, ["site/item/b.txt"], repo.root, at)
