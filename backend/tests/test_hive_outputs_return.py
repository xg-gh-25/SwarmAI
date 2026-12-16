"""Every file a Hive run leaves in its order's ``Outputs/<work_id>/`` comes back, however
it was written (core/hive_files ``outputs_block``, core/hive_records ``seal_turn``).

Measured: two research runs on an SSH machine Hive wrote their report into
``Outputs/<id>/`` with a Python script and with ``cp src dir/``. No ``turn_deliverables``
block listed it (the session only sees Write/Edit paths and the Bash targets its parser
reads), so nothing was sealed, the result said "answer" only, nothing held the settle, and
the release deleted the directory with the only copy.

Questions: (1) is a file no turn lists, written into the order's outputs, sealed with its
bytes and listed in the turn entry; (2) does the host's summary then say ``files`` and
hold the release until the file is placed in the Brain, and place it; (3) is an unchanged
file left alone by a later turn and a changed one sealed again, is every changed file
sealed when the entry lists only some, and do the outputs stay within their share of the
run record so its turn entries always come back whole; (4) does a session with no order, a linked
outputs directory, a link or a fifo in it add nothing; (5) is a listed file sealed once;
(6) is the release logged with what it removed.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os

from tests.test_hive_files import _files, _host_ws, _rows_listing, _write
from tests.test_hive_records import DID, ROW, SID, _turn_rows, host, hive_ws  # noqa: F401 — fixtures

WID = DID                      # the dispatch id is the order's work id


def _order(work_id: str = WID, session_id: str = SID) -> None:
    from core import hive_workspace as hw
    d = hw._state() / "orders"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{work_id}.json").write_text(json.dumps({"work_id": work_id, "session_id": session_id,
                                                    "repos": []}))


def _entry_rows(ws, seq: int) -> dict:
    from core import hive_records as hr
    fd, size = hr.open_entry(ws, SID, seq)
    try:
        return json.loads(os.read(fd, size))
    finally:
        os.close(fd)


def _listed(body: dict) -> list[str]:
    return [f["absolutePath"] for r in body["rows"] for b in r["content"]
            if b.get("type") == "turn_deliverables" for f in b["files"]]


def test_a_file_a_bash_command_wrote_into_the_orders_outputs_comes_back(hive_ws, monkeypatch):
    from core import hive_records as hr
    _order()
    out = hive_ws / "Outputs" / WID
    inv = _write(out / "backend-cleanup-inventory.md", "# inventory")     # by a script: no turn lists it
    nested = _write(out / "parts" / "d1.md", "part")
    big = _write(out / "big.bin", "x" * 5000)
    monkeypatch.setitem(hr.MAX_BYTES, "file", 3000)
    rows = _turn_rows("done")
    hr.seal_turn(hive_ws, SID, rows)
    got = {e["path"]: e for e in _files(hive_ws)}
    assert sorted(got) == [f"Outputs/{WID}/backend-cleanup-inventory.md", f"Outputs/{WID}/parts/d1.md"]
    fd, size = hr.open_entry(hive_ws, SID, got[f"Outputs/{WID}/backend-cleanup-inventory.md"]["seq"])
    try:
        assert os.read(fd, size) == b"# inventory"
    finally:
        os.close(fd)
    (turn,) = [e for e in hr.entries(hive_ws, SID)["entries"] if e["kind"] == "turn"]
    body = _entry_rows(hive_ws, turn["seq"])
    assert sorted(_listed(body)) == sorted([big, inv, nested])
    assert body["not_sealed"] == [{"listed": big, "why": "too_large", "path": f"Outputs/{WID}/big.bin"}]
    assert [r["id"] for r in body["rows"]] == [r["id"] for r in rows]   # every id kept
    assert not any(b.get("type") == "turn_deliverables" for r in rows for b in r["content"])  # rows untouched


def test_the_host_lists_the_file_and_holds_the_release_until_it_is_placed(host, hive_ws, tmp_path, monkeypatch):
    from core import hive_files, hive_records as hr, swarm_out_results as sor, swarm_out_settle as settle
    ws = _host_ws(tmp_path, monkeypatch)
    _order()
    inv = _write(hive_ws / "Outputs" / WID / "backend-cleanup-inventory.md", "# inventory")
    hr.seal_turn(hive_ws, SID, _turn_rows("done"))
    (turn,) = [e for e in hr.entries(hive_ws, SID)["entries"] if e["kind"] == "turn"]
    res = sor.summarize(_entry_rows(hive_ws, turn["seq"])["rows"], False, None)
    assert "files" in res["kinds"] and "answer" not in res["kinds"]
    assert [f.get("abs") for f in res["work"]["files"]] == [inv]
    assert settle._files_missing(DID, res) == [inv]                        # not here yet: held
    row = {**ROW, "sent_at": "2026-12-15T17:20:00Z"}
    assert asyncio.run(hr.pull(row, {"id": "h"}))["error"] is None
    here = f"Projects/P/deliverables/hive/2026-12-15-{DID}/Outputs/{WID}/backend-cleanup-inventory.md"
    assert (ws / here).read_text() == "# inventory"
    assert settle._files_missing(DID, sor.summarize(hr.turn_rows(DID)[0], False, None)) == []
    assert hive_files.placed(DID)[0]["listed"] == inv


def test_an_unchanged_file_is_not_sealed_again_a_changed_one_is(hive_ws, monkeypatch):
    from core import hive_files, hive_records as hr
    _order()
    out = hive_ws / "Outputs" / WID
    _write(out / "a.md", "a")
    _write(out / "b.md", "b")
    hr.seal_turn(hive_ws, SID, _turn_rows("one", i="a"))
    assert len(_files(hive_ws)) == 2
    hr.seal_turn(hive_ws, SID, _turn_rows("two", i="b"))                   # nothing changed
    assert len(_files(hive_ws)) == 2
    _write(out / "b.md", "b, longer now")
    hr.seal_turn(hive_ws, SID, _turn_rows("three", i="c"))
    assert [e["path"] for e in _files(hive_ws)][2:] == [f"Outputs/{WID}/b.md"]
    # more changed files than one turn entry lists: every one is sealed, the list counts the rest
    monkeypatch.setattr(hive_files, "MAX_OUTPUT_FILES", 2)
    for n in range(3):
        _write(out / f"many-{n}.md", str(n))
    hr.seal_turn(hive_ws, SID, _turn_rows("four", i="d"))
    turn = [e for e in hr.entries(hive_ws, SID)["entries"] if e["kind"] == "turn"][-1]
    blocks = [b for r in _entry_rows(hive_ws, turn["seq"])["rows"] for b in r["content"]
              if b.get("type") == "turn_deliverables"]
    assert [len(blocks[0]["files"]), blocks[0]["omitted"]] == [2, 1]
    assert sorted(e["path"] for e in _files(hive_ws))[-3:] == [f"Outputs/{WID}/many-{n}.md" for n in range(3)]
    hr.seal_turn(hive_ws, SID, _turn_rows("five", i="e"))
    assert len(_files(hive_ws)) == 6


def test_a_file_that_cannot_come_back_is_named_once_and_never_starves_the_others(hive_ws, monkeypatch):
    """Questions: is a file that cannot be sealed (too large, a secret name) named with its
    reason first, so its reason holds the release, and then left alone while unchanged; does
    it never keep a sealable file from coming back; are a clone's .git internals and
    installed packages never taken?"""
    from core import hive_files, hive_records as hr
    _order()
    out = hive_ws / "Outputs" / WID
    monkeypatch.setitem(hr.MAX_BYTES, "file", 100)
    monkeypatch.setattr(hive_files, "MAX_OUTPUT_FILES", 2)
    bigs = [_write(out / f"a{n}.bin", "x" * 500) for n in range(3)] + [_write(out / "-a.bin", "x" * 500)]
    env = _write(out / ".env", "KEY=1")
    report = _write(out / "0-report.md", "# report")   # after "-a.bin" and ".env": more than the cap
    _write(out / "repo" / ".git" / "config", "[remote \"origin\"]\n\turl = a remote URL that may carry a token")
    _write(out / "site" / "node_modules" / "x" / "index.js", "x")
    hr.seal_turn(hive_ws, SID, _turn_rows("one", i="a"))
    assert [e["path"] for e in _files(hive_ws)] == [f"Outputs/{WID}/0-report.md"]
    (turn,) = [e for e in hr.entries(hive_ws, SID)["entries"] if e["kind"] == "turn"]
    body = _entry_rows(hive_ws, turn["seq"])
    assert {n["listed"]: n["why"] for n in body["not_sealed"]} == {
        **{b: "too_large" for b in bigs}, env: "secret"}
    listed = _listed(body)
    assert len(listed) == 2 and set(listed) <= {*bigs, env} and report not in listed
    assert not any(".git" in x or "node_modules" in x for x in listed + [n["listed"] for n in body["not_sealed"]])
    hr.seal_turn(hive_ws, SID, _turn_rows("two", i="b"))                   # nothing changed: nothing named
    turn = [e for e in hr.entries(hive_ws, SID)["entries"] if e["kind"] == "turn"][-1]
    body = _entry_rows(hive_ws, turn["seq"])
    assert _listed(body) == [] and "not_sealed" not in body
    assert len(_files(hive_ws)) == 1


def test_no_order_a_linked_directory_or_a_link_seals_nothing_extra(hive_ws, tmp_path):
    from core import hive_records as hr
    out = hive_ws / "Outputs" / WID
    _write(out / "r.md", "no order names this session")
    hr.seal_turn(hive_ws, SID, _turn_rows("a", i="a"))
    assert _files(hive_ws) == []
    _order(session_id="another-session-id")                                # another session's order
    hr.seal_turn(hive_ws, SID, _turn_rows("b", i="b"))
    assert _files(hive_ws) == []
    _order()
    secret = _write(tmp_path / "outside" / "secret.md", "not yours")
    os.remove(out / "r.md")
    os.symlink(secret, out / "link.md")
    os.mkfifo(out / "pipe")
    (out / "dir").symlink_to(tmp_path / "outside", target_is_directory=True)
    hr.seal_turn(hive_ws, SID, _turn_rows("c", i="c"))                     # returns: never opens the pipe
    assert _files(hive_ws) == []
    turn = [e for e in hr.entries(hive_ws, SID)["entries"] if e["kind"] == "turn"][-1]
    assert _listed(_entry_rows(hive_ws, turn["seq"])) == []
    # the outputs directory itself a link: nothing under it is taken
    other = "so_" + "e" * 12
    _order(work_id=other)
    (hive_ws / "Outputs" / WID / "link.md").unlink()
    (hive_ws / "Outputs" / other).symlink_to(tmp_path / "outside", target_is_directory=True)
    os.remove(hive_ws / "Outputs" / WID / "pipe")
    (hive_ws / "Outputs" / WID / "dir").unlink()
    (hive_ws / "Outputs" / WID).rmdir()
    from core import hive_workspace as hw
    (hw._state() / "orders" / f"{WID}.json").unlink()
    hr.seal_turn(hive_ws, SID, _turn_rows("d", i="d"))
    assert _files(hive_ws) == []
    turn = [e for e in hr.entries(hive_ws, SID)["entries"] if e["kind"] == "turn"][-1]
    body = _entry_rows(hive_ws, turn["seq"])
    assert _listed(body) == [] and "not_sealed" not in body           # not listed, so nothing held


def test_a_file_the_turn_lists_is_sealed_once(hive_ws):
    from core import hive_records as hr
    _order()
    listed = _write(hive_ws / "Outputs" / WID / "report.md", "# report")
    hr.seal_turn(hive_ws, SID, _rows_listing(listed))
    assert [e["path"] for e in _files(hive_ws)] == [f"Outputs/{WID}/report.md"]
    (turn,) = [e for e in hr.entries(hive_ws, SID)["entries"] if e["kind"] == "turn"]
    assert _listed(_entry_rows(hive_ws, turn["seq"])) == [listed]
    hr.seal_turn(hive_ws, SID, _turn_rows("later", i="b"))                 # unchanged: not again
    assert len(_files(hive_ws)) == 1


def test_the_release_is_logged_with_what_it_removed(hive_ws, caplog):
    from core import hive_workspace as hw
    _order()
    _write(hive_ws / "Outputs" / WID / "a.md")
    _write(hive_ws / "Outputs" / WID / "sub" / "b.md")
    with caplog.at_level(logging.INFO, logger="core.hive_workspace"):
        assert hw.release(hive_ws, WID, lambda sid: False) is True
    assert not (hive_ws / "Outputs" / WID).exists()
    assert f"hive work: released {WID} (session {SID}, 2 files in Outputs/{WID})" in caplog.text


def test_a_file_not_read_now_is_tried_again_next_turn(hive_ws):
    from core import hive_records as hr
    _order()
    locked = hive_ws / "Outputs" / WID / "locked.md"
    _write(locked, "later")
    locked.chmod(0)
    try:
        hr.seal_turn(hive_ws, SID, _turn_rows("one", i="a"))
        hr.seal_turn(hive_ws, SID, _turn_rows("two", i="b"))
        turns = [e for e in hr.entries(hive_ws, SID)["entries"] if e["kind"] == "turn"]
        for t in turns:                                                    # named by both turns
            assert _entry_rows(hive_ws, t["seq"])["not_sealed"] == [
                {"listed": str(locked), "why": "unreadable", "path": f"Outputs/{WID}/locked.md"}]
    finally:
        locked.chmod(0o644)
    hr.seal_turn(hive_ws, SID, _turn_rows("three", i="c"))                 # readable now: sealed
    assert [e["path"] for e in _files(hive_ws)] == [f"Outputs/{WID}/locked.md"]


def test_the_outputs_stay_within_their_share_so_every_turn_comes_back_whole(host, hive_ws, tmp_path, monkeypatch):
    from core import hive_files, hive_records as hr
    _host_ws(tmp_path, monkeypatch)
    _order()
    out = hive_ws / "Outputs" / WID
    monkeypatch.setattr(hr, "MAX_KEPT_BYTES", 40_000)                   # the record's half: 20,000
    log = out / "run.log"
    _write(log, "x" * 6000)
    hr.seal_turn(hive_ws, SID, _turn_rows("one", i="a"))
    _write(log, "x" * 7000)                                               # rewritten every turn
    hr.seal_turn(hive_ws, SID, _turn_rows("two", i="b"))
    turns = sum(e["size"] for e in hr.entries(hive_ws, SID)["entries"] if e["kind"] == "turn")
    assert turns > 100
    _write(log, "x" * (7000 - turns // 2))      # fits beside the files alone, not beside the turns too
    hr.seal_turn(hive_ws, SID, _turn_rows("three", i="c"))
    assert [e["size"] for e in _files(hive_ws)] == [6000, 7000]
    turn = [e for e in hr.entries(hive_ws, SID)["entries"] if e["kind"] == "turn"][-1]
    body = _entry_rows(hive_ws, turn["seq"])
    assert body["not_sealed"] == [{"listed": str(log), "why": "over_budget", "path": f"Outputs/{WID}/run.log"}]
    assert _listed(body) == [str(log)]                                    # named: it holds the release
    hr.seal_turn(hive_ws, SID, _turn_rows("four", i="d"))                 # unchanged: not named again
    turn = [e for e in hr.entries(hive_ws, SID)["entries"] if e["kind"] == "turn"][-1]
    assert "not_sealed" not in _entry_rows(hive_ws, turn["seq"])
    assert asyncio.run(hr.pull(ROW, {"id": "h"}))["error"] is None
    assert not [e for e in hr.local_entries(DID) if e.get("skipped")]     # every turn kept whole
    assert [r["id"] for r in hr.turn_rows(DID)[0] if r["role"] == "user"] == ["ua", "ub", "uc", "ud"]
    assert hive_files.not_sealed(DID) == {str(log): "over_budget"}
    # what the turn itself lists counts too: a listed file that fills the half leaves no room
    monkeypatch.setattr(hr, "MAX_KEPT_BYTES", 10**9)
    monkeypatch.setattr(hr, "MAX_KEPT_ENTRIES", 2 * (len(hr.entries(hive_ws, SID)["entries"]) + 4))
    big = _write(hive_ws / "Knowledge" / "Reports" / "r.md", "listed")    # the turn's own file
    for n in range(3):
        _write(out / f"f{n}.md", str(n))
    hr.seal_turn(hive_ws, SID, _rows_listing(big, i="e"))                 # room: 4 - itself - its file
    assert [e["path"] for e in _files(hive_ws)][2:] == ["Knowledge/Reports/r.md", f"Outputs/{WID}/f0.md",
                                                        f"Outputs/{WID}/f1.md"]
    turn = [e for e in hr.entries(hive_ws, SID)["entries"] if e["kind"] == "turn"][-1]
    assert [n["path"] for n in _entry_rows(hive_ws, turn["seq"])["not_sealed"]] == [f"Outputs/{WID}/f2.md"]


def test_a_reason_the_result_list_does_not_carry_still_holds_the_release(host, hive_ws, tmp_path, monkeypatch):
    """The host's result lists a run's first files only (MAX_DELIVERABLES): a file under
    Outputs/<id>/ the Hive named not sealed holds the release by its reason alone."""
    from core import hive_records as hr, swarm_out_results as sor, swarm_out_settle as settle
    _host_ws(tmp_path, monkeypatch)
    _order()
    monkeypatch.setitem(hr.MAX_BYTES, "file", 100)
    big = _write(hive_ws / "Outputs" / WID / "big.bin", "x" * 500)
    hr.seal_turn(hive_ws, SID, _turn_rows("done"))
    assert asyncio.run(hr.pull(ROW, {"id": "h"}))["error"] is None
    res = sor.summarize(hr.turn_rows(DID)[0], False, None)
    res["work"]["files"] = []                                            # past the list's cap
    assert settle._files_missing(DID, res) == [big]
    assert settle._files_missing(DID, res, frozenset({big})) == []       # settled without it


def test_a_cut_keeps_every_reason_that_holds_and_a_newer_reason_holds_past_a_placed_copy(
        host, hive_ws, tmp_path, monkeypatch):
    """Questions: when a turn has more reasons than its entry carries, are the reasons that
    hold the release kept before the ones that hold nothing (gone); and does a reason newer
    than a placed copy hold the release though the result's list does not carry the file?"""
    from core import hive_files, hive_records as hr, swarm_out_results as sor, swarm_out_settle as settle
    _host_ws(tmp_path, monkeypatch)
    _order()
    out = hive_ws / "Outputs" / WID
    log = _write(out / "run.log", "first")
    hr.seal_turn(hive_ws, SID, _turn_rows("one", i="a"))                  # sealed, then placed
    assert asyncio.run(hr.pull(ROW, {"id": "h"}))["error"] is None
    assert [p["path"] for p in hive_files.placed(DID) if p.get("local")] == [f"Outputs/{WID}/run.log"]
    monkeypatch.setattr(hive_files, "MAX_NOT_SEALED", 2)
    monkeypatch.setattr(hr, "MAX_KEPT_BYTES", 10)                       # the share is used up
    _write(out / "run.log", "rewritten, now longer")
    gone = [str(out / f"gone-{n}.md") for n in range(2)]                  # listed, deleted before the end
    secret = _write(out / "late" / ".env", "KEY=1")                       # listed after them, held
    hr.seal_turn(hive_ws, SID, _rows_listing(*gone, secret, i="b"))
    turn = [e for e in hr.entries(hive_ws, SID)["entries"] if e["kind"] == "turn"][-1]
    assert [n["why"] for n in _entry_rows(hive_ws, turn["seq"])["not_sealed"]] == ["secret", "over_budget"]
    monkeypatch.setattr(hr, "MAX_KEPT_BYTES", 300 * 1024 * 1024)
    assert asyncio.run(hr.pull(ROW, {"id": "h"}))["error"] is None
    res = sor.summarize(hr.turn_rows(DID)[0], False, None)
    res["work"]["files"] = []                                            # past the list's cap
    assert sorted(settle._files_missing(DID, res)) == sorted([log, secret])   # their bytes are only there


def test_the_share_counts_the_newest_bundle_of_each_repository(hive_ws, monkeypatch):
    from core import hive_records as hr
    _order()
    monkeypatch.setattr(hr, "MAX_KEPT_BYTES", 40_000)                   # half: 20,000
    key = "0123456789abcdef"
    hr.append(hive_ws, SID, "bundle", data=b"b" * 25_000, key=key)      # the repository's commits
    _write(hive_ws / "Outputs" / WID / "r.md", "report")
    hr.seal_turn(hive_ws, SID, _turn_rows("one", i="a"))
    assert _files(hive_ws) == []                                         # the bundle fills the half
    hr.append(hive_ws, SID, "bundle", data=b"b" * 100, key=key)         # a newer bundle replaces it
    _write(hive_ws / "Outputs" / WID / "r.md", "report, rewritten")
    hr.seal_turn(hive_ws, SID, _turn_rows("two", i="b"))
    assert [e["path"] for e in _files(hive_ws)] == [f"Outputs/{WID}/r.md"]


def test_more_files_over_the_share_than_one_entry_names_are_named_by_the_next_turns(hive_ws, monkeypatch):
    from core import hive_files, hive_records as hr
    _order()
    monkeypatch.setattr(hive_files, "MAX_NOT_SEALED", 2)
    monkeypatch.setattr(hr, "MAX_KEPT_ENTRIES", 2)                       # half: 1, no room left
    for n in range(3):
        _write(hive_ws / "Outputs" / WID / f"f{n}.md", str(n))
    named = []
    for i in "abc":
        hr.seal_turn(hive_ws, SID, _turn_rows(i, i=i))
        turn = [e for e in hr.entries(hive_ws, SID)["entries"] if e["kind"] == "turn"][-1]
        named.append([n["path"] for n in _entry_rows(hive_ws, turn["seq"]).get("not_sealed", [])])
    assert named == [[f"Outputs/{WID}/f0.md", f"Outputs/{WID}/f1.md"], [f"Outputs/{WID}/f2.md"], []]
    assert _files(hive_ws) == []


def test_a_cut_keeps_the_reasons_for_the_released_directory_first(host, hive_ws, tmp_path, monkeypatch):
    """Only a reason for a file under Outputs/<id>/ holds the release: when a turn has more
    reasons than its entry carries, those come before reasons for files elsewhere."""
    from core import hive_files, hive_records as hr, swarm_out_results as sor, swarm_out_settle as settle
    _host_ws(tmp_path, monkeypatch)
    _order()
    monkeypatch.setattr(hive_files, "MAX_NOT_SEALED", 2)
    monkeypatch.setattr(hr, "MAX_KEPT_ENTRIES", 2)                       # no room for outputs
    elsewhere = [_write(hive_ws / "Knowledge" / n / ".env", "KEY=1") for n in ("a", "b")]
    report = _write(hive_ws / "Outputs" / WID / "report.md", "# report")
    hr.seal_turn(hive_ws, SID, _rows_listing(*elsewhere))
    (turn,) = [e for e in hr.entries(hive_ws, SID)["entries"] if e["kind"] == "turn"]
    assert [n["listed"] for n in _entry_rows(hive_ws, turn["seq"])["not_sealed"]] == [report, elsewhere[0]]
    monkeypatch.setattr(hr, "MAX_KEPT_ENTRIES", 2000)
    assert asyncio.run(hr.pull(ROW, {"id": "h"}))["error"] is None
    res = sor.summarize(hr.turn_rows(DID)[0], False, None)
    res["work"]["files"] = []                                            # past the list's cap
    assert settle._files_missing(DID, res) == [report]
