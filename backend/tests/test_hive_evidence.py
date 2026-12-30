"""Acceptance screenshots are cleared 7 days after their change was accepted, and nothing else
is (core/hive_evidence; design docs/design/2026-10-26-artifacts-one-rule.md §2d).

Questions: (1) at the next placement, are the pictures of a change accepted more than 7 days ago
gone, and does Changes say so; (2) does every other run keep its pictures; (3) do the ones the
person starred, commented on or changed stay, and those that something in the folder names or may
show; (4) is no other file touched, and no link followed; (5) does it hold once the run's record is
gone, and after a crash; (6) can a pass that fails or runs out of time do no harm.

Methodology: the fixture of test_acceptance_screenshots (a real sealed record pulled by the real
host code into a throwaway workspace), the clock given to ``sweep`` or moved under it.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import shutil
import time
from types import SimpleNamespace

import pytest

from tests.test_acceptance_screenshots import HERE, OUT, PICTURES, _shown, run  # noqa: F401 — fixture
from tests.test_hive_records import DID, ROW, host, hive_ws  # noqa: F401 — fixtures

DAY = 86400
FOLDER = HERE.removesuffix(f"/{OUT}")
NOW = time.time()


def _iso(t):
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(t))


ACCEPTED = {"settled": {"at": _iso(NOW), "outcome": "passed", "code": "landed"}, "code_landed_at": _iso(NOW)}


def _judge(**rec):
    from core import swarm_out_settle
    p = swarm_out_settle._path(DID)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(rec))


@pytest.fixture
def back(run, monkeypatch):
    """``back(*names, **texts)``: an accepted run returned those files; *texts*: name -> bytes."""
    from tests import test_acceptance_screenshots as t
    texts: dict = {}

    def write(p, text):
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_bytes(texts.get(p.name, text.encode()))
        return str(p)
    monkeypatch.setattr(t, "_write", write)

    def bring(*names, files=None, **kw):
        texts.update(files or {})
        run.back(*names, *(files or {}), **kw)
        _judge(**ACCEPTED)
    return bring


def _here(run):
    return sorted(str(p.relative_to(run.ws / HERE)) for p in (run.ws / HERE).rglob("*") if p.is_file())


def _sweep(days):
    from core import hive_evidence
    return hive_evidence.sweep(now=NOW + days * DAY)[0]


def _place_another(run, monkeypatch, days):
    """Another run's file is placed *days* from now, by the real placement."""
    from core import hive_evidence, hive_files, hive_records as hr
    monkeypatch.setattr(hive_evidence, "time", SimpleNamespace(time=lambda: NOW + days * DAY, monotonic=time.monotonic))
    did = "so_" + "e" * 12
    d = hr.local_dir(did)
    d.mkdir(parents=True)
    hr._append_line(d, {"seq": 1, "kind": "file", "path": "Outputs/answer.md", "listed": "/h/answer.md", "sha256": "0" * 64, "size": 2})
    (d / hr._name(1, "file")).write_bytes(b"ok")
    hive_files.place_pending({**run.row, "dispatch_id": did}, d)
    assert (run.ws / f"Projects/P/deliverables/hive/2026-10-30-{did}/Outputs/answer.md").read_bytes() == b"ok"


def test_the_next_placement_clears_them_and_changes_says_so(run, back, monkeypatch, caplog):
    from core import swarm_out, swarm_out_results
    back(*PICTURES, "report.pdf", files={"film.mp4": b"\0\0\0\x1cftyp canvas-regular"})
    at = run.changes()["acceptance"][0]["at"]
    with caplog.at_level(logging.INFO, logger="core.hive_evidence"):
        _place_another(run, monkeypatch, 8)
    assert _here(run) == ["film.mp4", "report.pdf"]
    assert not (run.ws / HERE / "after").exists()                  # left empty
    assert [r.message for r in caplog.records if r.name == "core.hive_evidence"] == [
        "hive_evidence: cleared 2 acceptance screenshots, 0.0 MB"]
    (group,) = run.changes()["acceptance"]
    assert group == {"id": DID, "title": run.row["title"], "merged": True, "at": at, "pictures": [], "cleared": 2}
    assert run.artifacts() == ["film.mp4", "report.pdf"]
    files = [{"path": n, "local": f"{HERE}/{n}"} for n in (*PICTURES, "report.pdf")] + [{"path": "x.md"}]
    swarm_out_results.save({"dispatch_id": DID, "result": {"work": {"files": files}}})
    shown = asyncio.run(swarm_out.run_result(DID))["record"]["result"]["work"]["files"]       # the run's own page
    assert [f["path"] for f in shown] == ["report.pdf", "x.md"]


def test_it_is_seven_days_from_the_acceptance(run, back):
    back(*PICTURES)
    assert _sweep(6.99) == 0 and _here(run) == sorted(PICTURES)
    assert _sweep(7.01) == 2 and _here(run) == []


SETTLED = {"at": _iso(NOW), "code": "landed"}


@pytest.mark.parametrize("record", [
    {}, {"code_landed_at": _iso(NOW)}, {"settled": {**SETTLED, "outcome": "abandoned"}}, {"settled": {**SETTLED, "outcome": "reverted"}},
    {"settled": {**SETTLED, "outcome": "expired"}}, {"settled": {**SETTLED, "outcome": "gone"}},
    {"settled": {**SETTLED, "outcome": "passed", "code": "none"}}, {"settled": {**SETTLED, "outcome": "passed", "at": "yesterday"}},
    {"settled": {**SETTLED, "outcome": "handled"}, "handled": {"by": "run_end"}},
], ids=["open", "waiting for its judgment", "discarded", "reverted", "expired", "its Hive gone", "an answer accepted, no change",
        "a time nobody can read", "closed with its lead run"])
def test_every_other_run_keeps_its_pictures(run, back, record):
    back(*PICTURES)
    _judge(**record)
    assert _sweep(400) == 0 and _here(run) == sorted(PICTURES)
    assert run.changes()["acceptance"][0]["cleared"] == 0


def test_a_repository_whose_commits_were_rejected(run, back):
    from core import hive_return
    back(*PICTURES)
    hive_return._save(DID, "0" * 16, {"status": "rejected"})
    assert _sweep(8) == 0


@pytest.mark.parametrize("status, ended, days, gone", [("completed", 0, 8, 2), ("completed", 5, 8, 0), ("completed", 5, 13, 2), ("abandoned", 0, 90, 0)])
def test_a_part_of_a_larger_run_counts_from_when_that_run_completed(run, back, monkeypatch, status, ended, days, gone):
    from core import swarm_run
    monkeypatch.setattr(swarm_run, "lead", lambda rid: swarm_run.Lead(rid, "P", "chat-1", status, "") if rid else None)
    monkeypatch.setattr(swarm_run, "last_change", lambda rid: NOW + ended * DAY)
    back(*PICTURES)
    run.log(parent_run="run_0123abcd")
    _judge(settled={**SETTLED, "outcome": "handled"}, handled={"by": "lead"})
    assert _sweep(days) == gone


@pytest.mark.parametrize("returns", ["no commits", "document"])
def test_a_picture_that_was_asked_for_is_finished_work(run, back, returns):
    if returns == "document":
        run.log(project_agent={**ROW["project_agent"], "returns": "document"})
    back(*PICTURES, commits=returns == "document")
    assert _sweep(400) == 0 and _here(run) == sorted(PICTURES)
    assert not (run.ws / FOLDER / ".acceptance.json").exists()


def test_a_starred_a_commented_and_a_changed_picture_stay(run, back):
    from core import canvas_comments
    from core.product_registry import ProductRegistry
    back("starred.png", "here.png", "there.png", "drawn.png", "none.png")
    reg = ProductRegistry(run.ws)
    reg.register_batch([str(run.ws / HERE / "starred.png")])
    assert reg.set_starred(f"{HERE}/starred.png", True)
    canvas_comments.put("chat-1", str(run.ws / HERE / "here.png"), "darker", {"kind": "image"})
    canvas_comments.put("another-chat", f"{HERE}/there.png", "here too", {"kind": "image"})
    (run.ws / HERE / "drawn.png").write_bytes(b"drawn over")
    assert _sweep(8) == 1
    assert _here(run) == ["drawn.png", "here.png", "starred.png", "there.png"]
    (group,) = run.changes()["acceptance"]
    assert [p["path"] for p in group["pictures"]] == ["drawn.png", "here.png", "there.png"] and group["cleared"] == 1


@pytest.mark.parametrize("damaged", [".artifacts/products.json", "chat-9.comments.json"])
def test_what_the_person_marked_cannot_be_read_so_all_stay(run, back, tmp_path, damaged):
    back(*PICTURES)
    p = (run.ws if damaged.startswith(".") else tmp_path / "canvas") / damaged
    p.parent.mkdir(exist_ok=True)
    p.write_text('{"comments": [{"path": "' + HERE + '/after/x')
    assert _sweep(8) == 0 and _here(run) == sorted(PICTURES)


@pytest.mark.parametrize("name, text, stays", [
    ("page.html", b"<p>x</p>", ["shots/login.png", "shots/other.png"]),           # a page: all of them
    ("report.md", b"![x](shots/login.png)", ["shots/login.png"]),
    ("report.md", b"Saved as LOGIN.png.", ["shots/login.png"]),                   # a mention too
    ("paper.tex", b"\\includegraphics{shots/login}", ["shots/login.png"]),
    ("report.md", "图".encode() + b" ![x](shots/%6Cogin.png)", ["shots/login.png"]),
    ("report.md", b"nothing", []),
    ("notes.txt", "登录".encode("gbk"), ["shots/login.png", "shots/other.png"]),   # cannot be read
    ("notes.txt", "x".encode("utf-16"), ["shots/login.png", "shots/other.png"]),
    ("report.pdf", b"%PDF-1.7\n\0\xff shots/login.png", []),                      # not a text
])
def test_what_the_folder_names_or_may_show_stays(run, back, name, text, stays):
    back("shots/login.png", "shots/other.png", files={name: text})
    _sweep(8)
    assert _here(run) == sorted([name, *stays])


def test_a_text_too_large_to_read_keeps_them_all(run, back, monkeypatch):
    from core import hive_evidence
    monkeypatch.setattr(hive_evidence, "MAX_TEXT", 5)
    back(*PICTURES, "run.log")
    assert _sweep(8) == 0


def test_no_other_file_is_touched_and_no_link_followed(run, back, tmp_path):
    back(*PICTURES, "shots/x.png")
    hive = run.ws / "Projects/P/deliverables/hive"
    kept = [run.ws / HERE / "after/mine.png", hive / "2026-10-30-notes/after.png", hive / f"old-{DID}/a.png"]
    for p in kept:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text("bytes of after/canvas-regular.png")
    (run.ws / HERE / "shots").rename(tmp_path / "away")
    (run.ws / HERE / "shots").symlink_to(tmp_path / "away", target_is_directory=True)
    assert _sweep(8) == 2
    assert all(p.is_file() for p in kept) and (tmp_path / "away/x.png").is_file()


@pytest.mark.parametrize("where", ["Projects/P", "Projects/P/deliverables", FOLDER])
def test_a_folder_behind_a_link_is_left(run, back, tmp_path, where):
    back(*PICTURES)
    (run.ws / where).rename(tmp_path / "moved")
    (run.ws / where).symlink_to(tmp_path / "moved", target_is_directory=True)
    assert _sweep(8) == 0 and _here(run) == sorted(PICTURES)


def test_a_run_never_writes_its_own_note(run):
    from core import hive_files
    for name in (".acceptance.json", ".Acceptance.JSON", ".acceptance.json/x.png"):
        with pytest.raises(ValueError):
            hive_files._place_one(run.ws, run.row, run.ws / "x", name)


def test_forty_days_on_the_record_is_gone_and_all_of_it_still_works(run, back):
    from core import hive_evidence, hive_records as hr
    back(*PICTURES, "report.pdf")
    (run.ws / FOLDER / hive_evidence.NOTE).unlink()                # a folder from before the note
    d = hr.local_dir(DID)
    for p in d.iterdir():
        os.utime(p, (NOW - 31 * DAY, NOW - 31 * DAY))
    assert hr.sweep_host(NOW) == {"removed": 1, "tmp": 0} and not d.exists()
    assert run.artifacts() == ["report.pdf"]
    assert _shown(run.changes()) == [(run.row["title"], sorted(PICTURES))]
    assert _sweep(40) == 2 and not d.exists()
    assert run.artifacts() == ["report.pdf"] and run.changes()["acceptance"][0]["cleared"] == 2


def test_the_copy_that_came_last_counts_also_past_the_ninth_file(run, back):
    back("a.png", *(f"{i}.md" for i in range(8)), files={})
    back(files={"a.png": b"the second round"}, i="b")
    assert (run.ws / HERE / "a.png").read_bytes() == b"the second round"
    assert _sweep(8) == 1


def test_a_crash_costs_at_most_one_picture_and_the_next_pass_goes_on(run, back, monkeypatch):
    from core import brain_sync
    back("a.png", "b.png")

    def dies(*_a):
        raise KeyboardInterrupt                                    # the app is killed here
    with monkeypatch.context() as m:
        m.setattr(brain_sync, "_remove", dies)
        with pytest.raises(KeyboardInterrupt):
            _sweep(8)
    assert _sweep(8) == 1 and len(_here(run)) == 1
    (group,) = run.changes()["acceptance"]
    assert len(group["pictures"]) == 1 and group["cleared"] == 1


def test_what_the_person_brings_back_from_a_backup_stays(run, back, tmp_path):
    back(*PICTURES)
    shutil.copytree(run.ws / FOLDER, tmp_path / "backup")          # the note of then is in it
    assert _sweep(8) == 2
    shutil.rmtree(run.ws / FOLDER)
    shutil.copytree(tmp_path / "backup", run.ws / FOLDER)
    assert _sweep(30) == 0 and _here(run) == sorted(PICTURES)


def test_an_acceptance_record_that_cannot_be_read_just_then_is_not_written_over(run, back, monkeypatch):
    from core import swarm_out_settle
    back(*PICTURES)
    before = swarm_out_settle._path(DID).read_text()
    swarm_out_settle.look(DID)                                     # kept, so only the write reads it again
    with monkeypatch.context() as m:
        m.setattr(swarm_out_settle, "load", lambda _d: {})         # what it says of any read error
        assert _sweep(8) == 0
    assert swarm_out_settle._path(DID).read_text() == before and _here(run) == sorted(PICTURES)


def test_files_being_placed_right_now_wait(run, back):
    from core import hive_records as hr
    back(*PICTURES)
    with hr._Lock(hr.local_dir(DID), ".placed.lock"):
        assert _sweep(8) == 0
    assert _sweep(8) == 2


def test_a_pass_out_of_time_stops_after_a_folder(run, back, monkeypatch):
    from core import hive_evidence
    back(*PICTURES)
    looked = []
    monkeypatch.setattr(hive_evidence, "BUDGET_S", -1)
    monkeypatch.setattr(hive_evidence, "_clear", lambda f, *_a: looked.append(f) or ())
    monkeypatch.setattr(hive_evidence, "_folders", lambda: [run.ws / FOLDER] * 3)
    _sweep(8)
    assert len(looked) == 1


@pytest.mark.parametrize("broken", ["_folders", "_write_note", "_clear"])
def test_a_cleanup_that_fails_never_fails_the_placement(run, back, monkeypatch, broken):
    from core import hive_evidence
    back(*PICTURES)
    monkeypatch.setattr(hive_evidence, broken, lambda *_a: 1 / 0)
    _place_another(run, monkeypatch, 8)
