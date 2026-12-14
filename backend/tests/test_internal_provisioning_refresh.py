"""An internal Brain's copies of the internal toolkit's skills and gates follow the toolkit
(core.internal_provisioning, through swarm_workspace_manager._provision_internal).

Each copy's content hash is recorded when it is made, outside the copy. On every sync:

1. a copy still equal to its record whose toolkit source changed is replaced by the
   toolkit's, the old copy moved under the Brain's ``.artifacts/`` first;
2. a copy that differs from its record (edited in the Brain) is kept and reported;
3. a copy with no record is recorded when it equals the toolkit, else kept and reported;
4. a skill or gate the manifest no longer lists is left alone and reported;
5. with no toolkit nothing changes.

A temp toolkit (the test's own data dir) with made-up names only.
"""
import json
import os
from pathlib import Path

import pytest

from core import internal_provisioning as ip
from core import internal_toolkit as tk
from core import swarm_workspace_manager as swm

SKILL = tk.PRIVATE_SKILL_PREFIX + "example-build"
OTHER = tk.PRIVATE_SKILL_PREFIX + "example-review"
GATE = "example_gate"


def _toolkit(skills=(SKILL, OTHER), gates=(GATE,)) -> Path:
    root = tk.toolkit_dir()
    for name in skills:
        d = root / "skills" / name
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(f"---\nname: {name}\n---\nv1\n", encoding="utf-8")
        (d / "scripts").mkdir(exist_ok=True)
        (d / "scripts" / "run.py").write_text("print('v1')\n", encoding="utf-8")
    (root / "gates").mkdir(parents=True, exist_ok=True)
    for g in gates:
        (root / "gates" / f"{g}.py").write_text("# gate v1\n", encoding="utf-8")
        (root / "gates" / f"test_{g}.py").write_text("# test v1\n", encoding="utf-8")
    _manifest(skills, gates)
    return root


def _manifest(skills, gates) -> None:
    (tk.toolkit_dir() / "toolkit.toml").write_text(
        "[internal_brain]\n"
        f"skills = {json.dumps(list(skills))}\n"
        f"gates = {json.dumps(list(gates))}\n", encoding="utf-8")


def _brain(tmp_path: Path) -> Path:
    d = tmp_path / "ws" / "Projects" / "Corp"
    (d / "4-capabilities").mkdir(parents=True)
    (d / "3-gates").mkdir()
    return d


def _sync(d: Path) -> list[str]:
    return swm._provision_internal(d, d / "4-capabilities")


def _record(d: Path) -> dict:
    return json.loads((d / ip.RECORD).read_text(encoding="utf-8"))


def _files(root: Path) -> dict[str, bytes]:
    return {p.relative_to(root).as_posix(): p.read_bytes()
            for p in sorted(root.rglob("*")) if p.is_file()}


def _change_toolkit_skill(name: str = SKILL) -> None:
    (tk.skills_dir() / name / "SKILL.md").write_text(f"---\nname: {name}\n---\nv2\n",
                                                     encoding="utf-8")


def _with(items: list[str], word: str) -> list[str]:
    return [i for i in items if word in i]


# ── first copy: provenance recorded, copy byte-identical ─────────────────────

def test_a_first_copy_records_its_hash_outside_the_copy(tmp_path):
    _toolkit()
    (tk.skills_dir() / SKILL / "__pycache__").mkdir()
    (tk.skills_dir() / SKILL / "__pycache__" / "x.pyc").write_bytes(b"x")
    d = _brain(tmp_path)
    out = _sync(d)
    assert f"4-capabilities/{SKILL}/ (internal)" in out
    copy = d / "4-capabilities" / SKILL
    src = tk.skills_dir() / SKILL
    # byte-identical to the source (byte caches excluded), nothing of ours inside it
    assert _files(copy) == {k: v for k, v in _files(src).items() if "__pycache__" not in k}
    rec = _record(d)
    assert rec["skills"][SKILL]["hash"] == ip.tree_hash(copy) == ip.tree_hash(src)
    assert rec["skills"][SKILL]["at"]
    assert rec["gates"][GATE]["hash"]
    # nothing else written beside the record: no temp file left
    assert sorted(p.name for p in (d / ".artifacts").iterdir()
                  if not p.is_dir()) == ["internal-provisioning.json"]
    # a second sync with nothing changed reports nothing and changes nothing
    before = _files(d)
    assert _sync(d) == []
    assert _files(d) == before


def test_the_tree_hash_ignores_caches_and_lock_sidecars(tmp_path):
    a = tmp_path / "a"
    (a / "sub").mkdir(parents=True)
    (a / "SKILL.md").write_text("x", encoding="utf-8")
    h = ip.tree_hash(a)
    (a / "__pycache__").mkdir()
    (a / "__pycache__" / "m.cpython.pyc").write_bytes(b"1")
    (a / "sub" / "m.pyc").write_bytes(b"1")
    (a / ".DS_Store").write_bytes(b"1")
    (a / "SKILL.md.lock").write_bytes(b"")
    assert ip.tree_hash(a) == h
    (a / "sub" / "new.md").write_text("y", encoding="utf-8")
    assert ip.tree_hash(a) != h          # a new file is content
    (a / "sub" / "new.md").unlink()
    (a / "SKILL.md").write_text("z", encoding="utf-8")
    assert ip.tree_hash(a) != h          # so are the bytes


def test_a_copy_that_stops_part_way_leaves_no_partial_skill(tmp_path, monkeypatch):
    import shutil
    _toolkit()
    d = _brain(tmp_path)
    real = shutil.copytree

    def half(src, dst, *a, **k):
        Path(dst).mkdir(parents=True)
        (Path(dst) / "SKILL.md").write_text("half", encoding="utf-8")
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(ip.shutil, "copytree", half)
    out = _sync(d)
    assert f"4-capabilities/{SKILL}/ (internal, not checked: Input/output error)" in out
    assert not os.path.lexists(d / "4-capabilities" / SKILL)
    assert not list((d / ip.STORE).glob("staging/*"))
    monkeypatch.setattr(ip.shutil, "copytree", real)
    assert f"4-capabilities/{SKILL}/ (internal)" in _sync(d)     # the next sync copies it
    assert _record(d)["skills"][SKILL]["hash"] == ip.tree_hash(tk.skills_dir() / SKILL)


# ── refresh: an unmodified copy follows the toolkit, the old copy preserved ──

def test_an_unmodified_copy_is_refreshed_and_the_old_copy_preserved(tmp_path):
    _toolkit()
    d = _brain(tmp_path)
    _sync(d)
    old = _files(d / "4-capabilities" / SKILL)
    old_hash = _record(d)["skills"][SKILL]["hash"]
    _change_toolkit_skill()
    out = _sync(d)
    (line,) = _with(out, "refreshed")
    assert line.startswith(f"4-capabilities/{SKILL}/ ")
    copy = d / "4-capabilities" / SKILL
    assert _files(copy) == _files(tk.skills_dir() / SKILL)
    rec = _record(d)["skills"][SKILL]
    assert rec["hash"] == ip.tree_hash(copy) != old_hash
    # the old copy is kept whole under .artifacts/, and the report says where
    (kept,) = list((d / ip.STORE / "replaced").glob(f"*/4-capabilities/{SKILL}"))
    assert _files(kept) == old
    assert kept.relative_to(d).as_posix() in line
    # no staging left behind; the other skill was untouched and not reported
    assert not list((d / ip.STORE).glob("staging/*"))
    assert not _with(out, OTHER)


# ── an edited copy is kept and reported ──────────────────────────────────────

def test_a_copy_edited_in_the_brain_is_kept_and_reported(tmp_path):
    _toolkit()
    d = _brain(tmp_path)
    _sync(d)
    mine = d / "4-capabilities" / SKILL / "SKILL.md"
    mine.write_text("our own wording\n", encoding="utf-8")
    recorded = _record(d)["skills"][SKILL]["hash"]
    _change_toolkit_skill()
    out = _sync(d)
    assert f"4-capabilities/{SKILL}/ (internal, kept: edited in this Brain)" in out
    assert mine.read_text(encoding="utf-8") == "our own wording\n"
    assert _record(d)["skills"][SKILL]["hash"] == recorded
    assert not (d / ip.STORE / "replaced").exists()
    # still reported the next time, still kept
    assert f"4-capabilities/{SKILL}/ (internal, kept: edited in this Brain)" in _sync(d)
    assert mine.read_text(encoding="utf-8") == "our own wording\n"


def test_an_edited_copy_the_toolkit_now_matches_is_recorded_again(tmp_path):
    """A copy equal to the toolkit is up to date whatever its record says (a person
    took the toolkit's version by hand, or a sync stopped before it wrote the record)."""
    _toolkit()
    d = _brain(tmp_path)
    _sync(d)
    _change_toolkit_skill()
    (d / "4-capabilities" / SKILL / "SKILL.md").write_bytes(
        (tk.skills_dir() / SKILL / "SKILL.md").read_bytes())
    assert _sync(d) == []
    assert _record(d)["skills"][SKILL]["hash"] == ip.tree_hash(tk.skills_dir() / SKILL)


# ── a copy made before provenance existed ────────────────────────────────────

def test_a_copy_without_a_record_is_adopted_only_when_it_equals_the_toolkit(tmp_path):
    import shutil
    _toolkit()
    d = _brain(tmp_path)
    for name in (SKILL, OTHER):         # copies an earlier release made: no record
        shutil.copytree(tk.skills_dir() / name, d / "4-capabilities" / name)
    (d / "4-capabilities" / OTHER / "SKILL.md").write_text("older\n", encoding="utf-8")
    out = _sync(d)
    rec = _record(d)["skills"]
    assert rec[SKILL]["hash"] == ip.tree_hash(tk.skills_dir() / SKILL)
    assert not _with(out, SKILL)
    assert OTHER not in rec
    assert f"4-capabilities/{OTHER}/ (internal, kept: no provenance)" in out
    assert (d / "4-capabilities" / OTHER / "SKILL.md").read_text(encoding="utf-8") == "older\n"
    # never guessed unmodified later either
    assert f"4-capabilities/{OTHER}/ (internal, kept: no provenance)" in _sync(d)
    assert (d / "4-capabilities" / OTHER / "SKILL.md").read_text(encoding="utf-8") == "older\n"


# ── the record is written atomically ─────────────────────────────────────────

def test_a_failed_record_write_leaves_the_old_record_whole(tmp_path, monkeypatch):
    _toolkit()
    d = _brain(tmp_path)
    _sync(d)
    record = d / ip.RECORD
    before = record.read_bytes()
    _change_toolkit_skill()
    real = os.replace

    def failing(src, dst, *a, **k):
        if Path(dst) == record:
            raise OSError(28, "No space left on device")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(ip.os, "replace", failing)
    out = _sync(d)
    assert record.read_bytes() == before
    assert not [p for p in record.parent.iterdir() if p.name.startswith(f".{record.name}")]
    assert _with(out, "provenance not recorded")
    # the copy was still refreshed; the next sync finds it equal to the toolkit and records it
    monkeypatch.setattr(ip.os, "replace", real)
    assert _sync(d) == []
    assert _record(d)["skills"][SKILL]["hash"] == ip.tree_hash(tk.skills_dir() / SKILL)


def test_an_unreadable_record_is_set_aside_and_nothing_is_overwritten(tmp_path):
    _toolkit()
    d = _brain(tmp_path)
    _sync(d)
    (d / ip.RECORD).write_text("{not json", encoding="utf-8")
    _change_toolkit_skill()
    out = _sync(d)
    # no record to trust: the copy is kept, the broken record kept beside
    assert f"4-capabilities/{SKILL}/ (internal, kept: no provenance)" in out
    assert "v1" in (d / "4-capabilities" / SKILL / "SKILL.md").read_text(encoding="utf-8")
    assert list((d / ".artifacts").glob("internal-provisioning.json.corrupt-*"))


# ── skills the manifest no longer lists ──────────────────────────────────────

def test_a_skill_the_manifest_dropped_is_left_alone_and_reported(tmp_path):
    _toolkit()
    d = _brain(tmp_path)
    _sync(d)
    before = _files(d / "4-capabilities" / OTHER)
    _manifest([SKILL], [])
    out = _sync(d)
    assert f"4-capabilities/{OTHER}/ (internal, no longer in the toolkit; left as it is)" in out
    assert f"3-gates/{GATE}.py (internal, no longer in the toolkit; left as it is)" in out
    assert _files(d / "4-capabilities" / OTHER) == before
    assert (d / "3-gates" / f"{GATE}.py").is_file()
    # its own source changing does not touch it either
    _change_toolkit_skill(OTHER)
    _sync(d)
    assert _files(d / "4-capabilities" / OTHER) == before


# ── a public install: no toolkit, nothing changes ────────────────────────────

def test_without_a_toolkit_nothing_changes(tmp_path):
    assert not tk.installed()
    d = _brain(tmp_path)
    (d / "4-capabilities" / SKILL).mkdir()
    (d / "4-capabilities" / SKILL / "SKILL.md").write_text("mine\n", encoding="utf-8")
    before = _files(d)
    assert _sync(d) == []
    assert _files(d) == before
    assert not (d / ".artifacts").exists()


# ── gates follow the same rules ──────────────────────────────────────────────

def test_an_unmodified_gate_is_refreshed_and_the_old_one_preserved(tmp_path):
    _toolkit()
    d = _brain(tmp_path)
    out = _sync(d)
    assert f"3-gates/{GATE}.py (internal)" in out
    assert f"3-gates/test_{GATE}.py (internal)" in out
    (tk.gates_dir() / f"{GATE}.py").write_text("# gate v2\n", encoding="utf-8")
    out = _sync(d)
    (line,) = _with(out, "refreshed")
    assert line.startswith(f"3-gates/{GATE}.py ")
    assert (d / "3-gates" / f"{GATE}.py").read_text(encoding="utf-8") == "# gate v2\n"
    assert (d / "3-gates" / f"test_{GATE}.py").read_text(encoding="utf-8") == "# test v1\n"
    (old,) = list((d / ip.STORE / "replaced").glob(f"*/3-gates/{GATE}.py"))
    assert old.read_text(encoding="utf-8") == "# gate v1\n"
    assert _record(d)["gates"][GATE]["hash"] == ip.gate_hash(tk.gates_dir(), GATE)
    # nothing but the gate files in 3-gates/ (no temp file, no backup there)
    assert sorted(p.name for p in (d / "3-gates").iterdir()) == [f"{GATE}.py", f"test_{GATE}.py"]


def test_a_gate_edited_in_the_brain_is_kept_and_reported(tmp_path):
    _toolkit()
    d = _brain(tmp_path)
    _sync(d)
    (d / "3-gates" / f"test_{GATE}.py").write_text("# our test\n", encoding="utf-8")
    (tk.gates_dir() / f"{GATE}.py").write_text("# gate v2\n", encoding="utf-8")
    out = _sync(d)
    assert f"3-gates/{GATE}.py (internal, kept: edited in this Brain)" in out
    assert (d / "3-gates" / f"{GATE}.py").read_text(encoding="utf-8") == "# gate v1\n"
    assert (d / "3-gates" / f"test_{GATE}.py").read_text(encoding="utf-8") == "# our test\n"


def test_a_gate_without_a_record_is_adopted_only_when_it_equals_the_source(tmp_path):
    _toolkit(gates=(GATE, "other_gate"))
    d = _brain(tmp_path)
    for g, body in ((GATE, "# gate v1\n"), ("other_gate", "# older\n")):
        (d / "3-gates" / f"{g}.py").write_text(body, encoding="utf-8")
        (d / "3-gates" / f"test_{g}.py").write_text("# test v1\n", encoding="utf-8")
    out = _sync(d)
    rec = _record(d)["gates"]
    assert rec[GATE]["hash"] == ip.gate_hash(tk.gates_dir(), GATE)
    assert "other_gate" not in rec
    assert "3-gates/other_gate.py (internal, kept: no provenance)" in out
    assert (d / "3-gates" / "other_gate.py").read_text(encoding="utf-8") == "# older\n"


def test_a_shipped_template_gate_is_refreshed_from_the_template(tmp_path, monkeypatch):
    """A gate the toolkit does not carry comes from the shipped template, and follows it."""
    from core import gate_templates
    _toolkit(gates=())
    _manifest([SKILL], ["no_git_push"])
    d = _brain(tmp_path)
    _sync(d)
    tpl = gate_templates.template("no_git_push")
    assert (d / "3-gates" / "no_git_push.py").read_bytes() == tpl.read_bytes()
    newer = tmp_path / "tpl"
    newer.mkdir()
    (newer / "no_git_push.py").write_bytes(tpl.read_bytes() + b"\n# newer\n")
    (newer / "test_no_git_push.py").write_bytes(tpl.with_name("test_no_git_push.py").read_bytes())
    monkeypatch.setattr(gate_templates, "templates_dir", lambda: newer)
    out = _sync(d)
    assert _with(out, "3-gates/no_git_push.py (internal, refreshed")
    assert (d / "3-gates" / "no_git_push.py").read_bytes().endswith(b"# newer\n")


# ── links are never written through ──────────────────────────────────────────

def test_a_linked_copy_is_never_replaced(tmp_path):
    _toolkit()
    d = _brain(tmp_path)
    elsewhere = tmp_path / "elsewhere"
    elsewhere.mkdir()
    (elsewhere / "SKILL.md").write_text("theirs\n", encoding="utf-8")
    (d / "4-capabilities" / SKILL).symlink_to(elsewhere, target_is_directory=True)
    out = _sync(d)
    assert f"4-capabilities/{SKILL}/ (internal, kept: a link, not a copy)" in out
    assert (elsewhere / "SKILL.md").read_text(encoding="utf-8") == "theirs\n"
    assert (d / "4-capabilities" / SKILL).is_symlink()


# ── the bind path goes through the same rules ────────────────────────────────

@pytest.mark.asyncio
async def test_sync_internal_provisioning_refreshes_on_every_sync(tmp_path):
    from unittest.mock import patch
    _toolkit()
    d = _brain(tmp_path)
    manager = swm.SwarmWorkspaceManager()
    with patch("core.ddd_bindings.classify_project", return_value="internal"):
        await manager.sync_internal_provisioning("Corp", workspace_path=str(tmp_path / "ws"))
        _change_toolkit_skill()
        out = await manager.sync_internal_provisioning("Corp", workspace_path=str(tmp_path / "ws"))
    assert _with(out["provisioned"], f"4-capabilities/{SKILL}/ (internal, refreshed")
    assert _files(d / "4-capabilities" / SKILL) == _files(tk.skills_dir() / SKILL)


# ── a refresh that fails part way leaves the copy as its record names ────────

def test_a_gate_refresh_failing_part_way_puts_the_old_gate_back(tmp_path, monkeypatch):
    _toolkit()
    d = _brain(tmp_path)
    _sync(d)
    for f, body in ((f"{GATE}.py", "# gate v2\n"), (f"test_{GATE}.py", "# test v2\n")):
        (tk.gates_dir() / f).write_text(body, encoding="utf-8")
    real = os.replace

    def second_fails(src, dst, *a, **k):
        if Path(dst).name == f"test_{GATE}.py":
            raise OSError(28, "No space left on device")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(ip.os, "replace", second_fails)
    out = _sync(d)
    assert f"3-gates/{GATE}.py (internal, not checked: No space left on device)" in out
    assert (d / "3-gates" / f"{GATE}.py").read_text(encoding="utf-8") == "# gate v1\n"
    assert (d / "3-gates" / f"test_{GATE}.py").read_text(encoding="utf-8") == "# test v1\n"
    assert not list((d / ip.STORE).glob("staging/*"))
    # never mistaken for an edit: the next sync refreshes it whole
    monkeypatch.setattr(ip.os, "replace", real)
    assert _with(_sync(d), f"3-gates/{GATE}.py (internal, refreshed")
    assert (d / "3-gates" / f"test_{GATE}.py").read_text(encoding="utf-8") == "# test v2\n"


def test_a_skill_refresh_whose_copy_stops_part_way_leaves_no_staging(tmp_path, monkeypatch):
    import shutil
    _toolkit()
    d = _brain(tmp_path)
    _sync(d)
    before = _files(d / "4-capabilities" / SKILL)
    _change_toolkit_skill()
    real = shutil.copytree

    def half(src, dst, *a, **k):
        Path(dst).mkdir(parents=True)
        (Path(dst) / "SKILL.md").write_text("half", encoding="utf-8")
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(ip.shutil, "copytree", half)
    out = _sync(d)
    assert f"4-capabilities/{SKILL}/ (internal, not checked: Input/output error)" in out
    assert _files(d / "4-capabilities" / SKILL) == before
    assert not list((d / ip.STORE).glob("staging/*"))
    monkeypatch.setattr(ip.shutil, "copytree", real)
    assert _with(_sync(d), f"4-capabilities/{SKILL}/ (internal, refreshed")


def test_a_skill_refresh_whose_move_in_fails_moves_the_old_copy_back(tmp_path, monkeypatch):
    import shutil
    _toolkit()
    d = _brain(tmp_path)
    _sync(d)
    before = _files(d / "4-capabilities" / SKILL)
    _change_toolkit_skill()
    real = shutil.move

    def move_in_fails(src, dst, *a, **k):
        if "staging" in Path(src).parts:
            raise OSError(13, "Permission denied")
        return real(src, dst, *a, **k)

    monkeypatch.setattr(ip.shutil, "move", move_in_fails)
    out = _sync(d)
    assert f"4-capabilities/{SKILL}/ (internal, not checked: Permission denied)" in out
    assert _files(d / "4-capabilities" / SKILL) == before
    monkeypatch.setattr(ip.shutil, "move", real)
    assert _with(_sync(d), f"4-capabilities/{SKILL}/ (internal, refreshed")


# ── gate links and a gates folder outside the Brain ──────────────────────────

def test_a_linked_gate_file_is_never_written_through(tmp_path):
    _toolkit()
    d = _brain(tmp_path)
    _sync(d)
    theirs = tmp_path / "theirs.py"
    theirs.write_text("# theirs\n", encoding="utf-8")
    (d / "3-gates" / f"test_{GATE}.py").unlink()
    (d / "3-gates" / f"test_{GATE}.py").symlink_to(theirs)
    (tk.gates_dir() / f"{GATE}.py").write_text("# gate v2\n", encoding="utf-8")
    out = _sync(d)
    assert f"3-gates/{GATE}.py (internal, kept: a link, not a copy)" in out
    assert theirs.read_text(encoding="utf-8") == "# theirs\n"
    assert (d / "3-gates" / f"{GATE}.py").read_text(encoding="utf-8") == "# gate v1\n"


def test_a_gates_folder_that_leads_outside_the_brain_is_refused(tmp_path):
    _toolkit(skills=())
    d = _brain(tmp_path)
    (d / "3-gates").rmdir()
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / f"{GATE}.py").write_text("# old\n", encoding="utf-8")
    (d / "3-gates").symlink_to(outside, target_is_directory=True)
    with pytest.raises(ValueError):
        _sync(d)
    assert sorted(p.name for p in outside.iterdir()) == [f"{GATE}.py"]
    assert (outside / f"{GATE}.py").read_text(encoding="utf-8") == "# old\n"


# ── one sync of a Brain at a time ────────────────────────────────────────────

def test_a_sync_waits_for_the_one_already_running(tmp_path):
    import threading
    from core.run_lock import run_lock
    _toolkit()
    d = _brain(tmp_path)
    held, release, done = threading.Event(), threading.Event(), threading.Event()

    def holder():
        with run_lock(d / ip.STORE):
            held.set()
            release.wait(10)

    t = threading.Thread(target=holder)
    t.start()
    assert held.wait(10)
    result: list = []
    s = threading.Thread(target=lambda: (result.append(_sync(d)), done.set()))
    s.start()
    assert not done.wait(0.5)                 # blocked while the other sync holds the lock
    assert not (d / "4-capabilities" / SKILL).exists()
    release.set()
    assert done.wait(10)
    t.join(10)
    s.join(10)
    assert f"4-capabilities/{SKILL}/ (internal)" in result[0]


# ── the bind says when a copy could not be checked or refreshed ──────────────

def test_the_bind_warns_when_a_copy_could_not_be_refreshed(tmp_path, monkeypatch, capsys):
    from core import local_binding
    d = _brain(tmp_path)
    line = f"4-capabilities/{SKILL}/ (internal, not checked: Permission denied)"
    monkeypatch.setattr(swm.swarm_workspace_manager, "sync_internal_provisioning_blocking",
                        lambda *a, **k: {"classification": "internal", "provisioned": [line]})
    monkeypatch.setattr(swm, "internal_toolchain_missing", lambda _d: [])
    out = local_binding.provision(d)
    assert out["provisioned"] == [line]
    err = capsys.readouterr().err
    assert '"warning"' in err and "Permission denied" in err
    assert ip.failures([line, f"4-capabilities/{OTHER}/ (internal, kept: edited in this Brain)"]) == [line]
