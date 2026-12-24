"""EVOLUTION grows by class, not by block (design docs/design/2026-11-30-every-turn-weight.md
§1.3 ① ② ③, invariants I1-I7 of §1.4, I7 as reversed by its note of 2026-12-24: a
standalone correction takes a fold too).

Questions:
- I1: does a declaration copied with the listing's path or marks resolve (for same / adds /
  repeats and for overrides, by one rule); does the right id with another first line stay
  not_found; is an entry with an empty or short first line never matched by any
  declaration; does a class entry still resolve by its old id and its whole heading after
  a fold changed its id; is the copyable line free of decoration?
- I2: does an ``adds`` to a class entry or a standalone correction add only one line and one number to EVOLUTION.md,
  keep the unit verbatim in the month's archive shard, and stay findable there?
- I3: after a crash between the archive and the target step, does recovery leave the unit
  once in each file?
- I4: is the next number above every number in the shards and the Holds lines?
- I5: does withdrawing a folded unit remove only its line and number, and mark its shard
  entry withdrawn?
  Does withdrawing the entry itself take its folded lines with it, their text kept in the
  shard; is an override declared from a listing older than the fold refused?
- I6: is a unit resting on less than its class entry, or than its standalone target,
  written as its own block?
- I7: does a standalone correction gain its Holds list on the first fold and nothing else;
  is a block whose marker is not on its last line, or a competence, still never folded into?
- ③: does the review's prompt ask for adds / same / repeats for an existing class, adds
  only for a new tell, with the EVOLUTION entry as the target and the signal in the title;
  is a correction shown every EVOLUTION correction, however unlike it?
"""
from __future__ import annotations

import json
import os
import sqlite3
from pathlib import Path

import pytest

from tests.test_cdf_refactor import SAID, _cog, _row, user_check_agrees  # noqa: F401
from tests.test_cdf_v2_e2e import cdf_env  # noqa: F401  (fixture)

CLASS_CAND = "cand-aaaaaaaaaaaaaaaaaaaaaaaa.unit"
PLAIN_CAND = "cand-bbbbbbbbbbbbbbbbbbbbbbbb.unit"
UNIT = "cand-dddddddddddddddddddddddd.unit"
SECTION = "Corrections Captured"
EVOLUTION = ".context/EVOLUTION.md"
CLASS_ANCHOR = f"{EVOLUTION}#{SECTION}#cand:{CLASS_CAND}"
PLAIN_ANCHOR = f"{EVOLUTION}#{SECTION}#cand:{PLAIN_CAND}"
UNIT_ANCHOR = f"{EVOLUTION}#{SECTION}#cand:{UNIT}"
CLASS_HEAD = "### C081 | 2026-10-31 · Reply in the user's language"
TITLE = "Keep replying in the user's language after a continuation prompt"
WHAT = ("After an automatic English continuation prompt I wrote the delivery report in English "
        "although the user had been writing in Chinese.")

EVOLUTION_TEXT = f"""# Evolution

## {SECTION}

{CLASS_HEAD}
- **Correction**: **Reply in the language of the user's last message** A mixed message is a Chinese message. **Holds:** C079, C081.
<!-- cand:{CLASS_CAND} -->

### C090 | 2026-10-31
- **Correction**: **Two review rounds, then stop** A fifth round is not a fix.
<!-- cand:{PLAIN_CAND} -->

## Competence Learned

### K003 | 2026-10-30
- **Competence**: **Read the live source** before asserting.
<!-- cand:cand-cccccccccccccccccccccccc.unit -->
"""


def _today() -> str:
    from core.ingestion import writer
    return writer._now().date().isoformat()


def _shard(ws: Path) -> Path:
    from core.ingestion import writer
    return ws / ".context" / f"EVOLUTION-archive-{writer._now().strftime('%Y-%m')}.md"


@pytest.fixture
def env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    """A workspace with one class entry (C081, Holds C079 and C081) and one plain block
    (C090), and the CDF store with the current schema."""
    data, ws = tmp_path / "data", tmp_path / "SwarmWS"
    data.mkdir()
    (ws / ".context").mkdir(parents=True)
    monkeypatch.setenv("SWARM_DATA_DIR", str(data))
    monkeypatch.setenv("SWARM_WORKSPACE", str(ws))
    (ws / ".context" / "EVOLUTION.md").write_text(EVOLUTION_TEXT, encoding="utf-8")
    from core.ingestion.store import connect_rw
    conn = connect_rw()
    conn.row_factory = sqlite3.Row
    conn.execute("INSERT OR REPLACE INTO ingestion_owner(id,epoch,pid,started_at) VALUES (1,1,?,?)",
                 (os.getpid(), "2026-11-30T00:00:00+00:00"))
    conn.execute(
        """INSERT INTO ingestion_inbox
        (id,idem_key,source,source_ref,lane,payload,payload_schema,content_hash,
         envelope,project_snapshot,created_at)
        VALUES ('candidate','idem','S7','ref','session','{}','v2','hash','{}','{}',?)""",
        ("2026-11-30T00:00:00+00:00",))
    conn.execute("INSERT INTO unit_basis(unit_id,basis,recorded_at) VALUES (?,?,?)",
                 (CLASS_CAND, "user", "2026-10-31T00:00:00+00:00"))
    conn.commit()
    yield {"ws": ws, "conn": conn, "evolution": ws / ".context" / "EVOLUTION.md"}
    conn.close()


def _unit_row(conn, unit_id: str = UNIT, *, title: str = TITLE, what: str = WHAT):
    conn.execute(
        "INSERT INTO ingestion_units (unit_id,candidate_id,claim_group,state,owner_epoch,updated_at) "
        "VALUES (?,?,?,?,1,?)",
        (unit_id, "candidate", json.dumps({"kind": "cognition", "type": "correction",
                                           "title": title, "what": what}),
         "judged", "2026-11-30T00:00:00+00:00"))
    conn.commit()
    return conn.execute("SELECT * FROM ingestion_units WHERE unit_id=?", (unit_id,)).fetchone()


def _decision(unit_id: str = UNIT, *, fold: str | None = CLASS_ANCHOR, adds: str = CLASS_ANCHOR,
              basis: str = "user") -> dict:
    vector = {"basis": basis,
              "relation_hints": [{"predicate": "derived_from", "object_anchor": adds}]}
    if fold:
        vector["fold"] = fold
    return {"unit_id": unit_id, "decision": "write", "action": "add", "reason": "adds",
            "destination": {"store": "EVOLUTION", "relative_path": EVOLUTION, "section": SECTION},
            "card1": {"entry_type": "correction", "claims": [TITLE], "agent_kind": "correction"},
            "version_vector": vector}


def _folded_text(number: int = 91) -> str:
    """EVOLUTION_TEXT after the unit is folded into C081 as C<number>."""
    line = f"- C{number:03d} ({_today()}): {TITLE} <!-- cand:{UNIT} -->"
    return EVOLUTION_TEXT.replace(
        "**Holds:** C079, C081.", f"**Holds:** C079, C081, C{number:03d}.").replace(
        f"<!-- cand:{CLASS_CAND} -->", f"{line}\n<!-- cand:{CLASS_CAND} -->")


def _folded_plain(*folds: tuple[int, str, str]) -> str:
    """EVOLUTION_TEXT after each (number, title, unit id) is folded into the standalone C090."""
    numbers = ", ".join(f"C{number:03d}" for number, _t, _u in folds)
    lines = "".join(f"- C{number:03d} ({_today()}): {title} <!-- cand:{unit} -->\n"
                    for number, title, unit in folds)
    return EVOLUTION_TEXT.replace(
        "A fifth round is not a fix.", f"A fifth round is not a fix. **Holds:** C090, {numbers}").replace(
        f"<!-- cand:{PLAIN_CAND} -->", f"{lines}<!-- cand:{PLAIN_CAND} -->")


def _block(number: int = 91) -> str:
    """The unit's block in today's format (writer._render_block, EVOLUTION)."""
    return (f"### C{number:03d} | {_today()}\n- **Correction**: **{TITLE}** {WHAT}\n"
            f"<!-- cand:{UNIT} -->")


# ── I1: resolve ──────────────────────────────────────────────────────────────

def _entry(text: str, *, path: str = ".context/MEMORY.md", section: str = "Guidelines", ident: str = "x"):
    from core.ddd_entry_lifecycle import unit_id
    from core.ingestion.relations_v2 import Entry
    return Entry(unit_id(text), f"{path}#{section}#{ident}", path, section, text)


SUFFIXES = ["  (.context/MEMORY.md)", " (this session)", " (open gap)",
            "  (.context/MEMORY.md) (this session) (open gap)"]


@pytest.mark.parametrize("suffix", SUFFIXES)
def test_i1_suffixed_declarations_resolve(suffix):
    from core.ingestion.relations_v2 import resolve
    entry = _entry("- [guideline] **Verify current state before editing** always, every file.")
    other = _entry("- [guideline] **Ask before deleting a branch** never assume.", ident="y")
    got, why = resolve(f"{entry.id} | {entry.head}{suffix}", [other, entry])
    assert (got, why) == (entry, "")


_OLD = ("- [decision] **Open a Hive session in the browser** The Hive session opens in a browser "
        "tab. **Why:** simplest. <!-- cand:cand-0123456789abcdef01234567.unit -->\n")


@pytest.mark.parametrize("suffix", ["  (Projects/P/2-understanding/PROJECT.md)", " (this session)"])
def test_i1_suffixed_overrides_declaration_resolves(cdf_env, suffix):
    """overrides.check matches a declared first line by the same rule as resolve."""
    from core import addressing
    from core.ingestion import overrides
    from core.ingestion.api import connect_rw
    path = cdf_env["workspace"] / "Projects/P/2-understanding/PROJECT.md"
    path.write_text("# Project\n\n## Recent Decisions\n\n" + _OLD, encoding="utf-8")
    uid = next(u.id for u in addressing.ddd_units("P").units if "browser" in u.text)
    head = _OLD.split(" <!--")[0]                    # the first line as the listing shows it
    ref = f"{uid} | {head}{suffix}"
    conn = connect_rw()
    try:
        got = overrides.check(conn, workspace=cdf_env["workspace"], project="P", source="S7",
                              declared=[ref], new_root_ids=(), cited_origin="own", home="P")
    finally:
        conn.close()
    assert (got.targets, got.refused) == ([
        "Projects/P/2-understanding/PROJECT.md#Recent Decisions#cand:cand-0123456789abcdef01234567.unit"], [])


def test_i1_right_id_wrong_head_not_found():
    from core.ingestion.relations_v2 import resolve
    entry = _entry("- [guideline] **Verify current state before editing** always, every file.")
    assert resolve(f"{entry.id} | - [guideline] **Ask before deleting a branch**", [entry]) == (None, "not_found")


@pytest.mark.parametrize("text", ["", "<!-- cand:cand-1.unit -->", "- ok"])
def test_i1_short_head_entry_never_matched(text):
    from core.ingestion.relations_v2 import resolve
    short = _entry(text, path=".context/EVOLUTION.md", section="withdrawn:withdrawn")
    declared = f"{short.id} | {short.head} and then any first line long enough to pass"
    assert resolve(declared, [short])[0] is None


def test_i1_class_resolves_by_old_id_after_fold():
    from core.ingestion.relations_v2 import resolve
    path, ident = EVOLUTION, f"cand:{CLASS_CAND}"
    before = (f"{CLASS_HEAD}\n- **Correction**: **Reply in the language** a mixed message. "
              f"**Holds:** C079, C081.\n<!-- cand:{CLASS_CAND} -->")
    after = before.replace("C081.\n", "C081, C091.\n- C091 (2026-11-30): Keep replying <!-- cand:x -->\n")
    old, new = _entry(before, path=path, section=SECTION, ident=ident), \
        _entry(after, path=path, section=SECTION, ident=ident)
    assert old.id != new.id                          # a fold changes the content id
    got, why = resolve(f"{old.id} | {CLASS_HEAD}", [new])
    assert (got, why) == (new, "")
    # a block no unit can be folded into (no marker of its own) is matched by its id, never
    # by its heading alone
    plain_before = "### C090 | 2026-10-31 · Two review rounds\n- **Correction**: a fifth round."
    plain = _entry(plain_before + " More.", path=path, section=SECTION, ident="cand:p")
    assert resolve(f"{_entry(plain_before).id} | ### C090 | 2026-10-31 · Two review rounds",
                   [plain]) == (None, "not_found")
    # nor an entry elsewhere that merely says "**Holds:**"
    other = _entry(after, path=".context/MEMORY.md", section="Guidelines", ident=ident)
    assert resolve(f"{old.id} | {CLASS_HEAD}", [other]) == (None, "not_found")


def test_i1_listing_keeps_decoration_off_copyable_line():
    from core.ingestion.sources import s7_review
    entry = _entry("- [guideline] **Verify current state before editing** first.\n  always, every file.",
                   ident="cand:m1")
    unit = type("U", (), {"kind": "cognition", "type": "correction", "title": "t", "what": "w"})()
    lines = s7_review.relation_prompt([unit], [[entry]], {entry.anchor}).splitlines()
    i = lines.index(f"- {entry.shown()}")                 # the line a declaration copies, alone
    assert lines[i + 1].strip() == f"({entry.path}) (this session)"
    assert lines[i + 2].strip() == "always, every file."


# ── I2-I5, I7: the writer ───────────────────────────────────────────────────

def test_i2_adds_to_class_folds_and_archives_verbatim(env):
    from core import cognition
    from core.ingestion.writer import apply_unit
    conn = env["conn"]
    assert apply_unit(_decision(), _unit_row(conn), conn) == "done"
    assert env["evolution"].read_text(encoding="utf-8") == _folded_text()
    shard = _shard(env["ws"]).read_text(encoding="utf-8")
    assert shard.count(_block()) == 1
    hits = cognition.find_store("evolution", "continuation prompt delivery report English").units
    assert any(UNIT in u.text and u.path.endswith(_shard(env["ws"]).name) for u in hits)
    # one op per unit; the adds is recorded and no relation was skipped
    assert conn.execute("SELECT COUNT(*) FROM ingestion_writes WHERE unit_id=?", (UNIT,)).fetchone()[0] == 1
    rel = conn.execute("SELECT subject_anchor, predicate, object_anchor FROM ingestion_relations").fetchall()
    assert [tuple(r) for r in rel] == [(UNIT_ANCHOR, "derived_from", CLASS_ANCHOR)]
    assert conn.execute("SELECT COUNT(*) FROM ingestion_events WHERE kind='relation_skipped'").fetchone()[0] == 0


@pytest.mark.parametrize("target, folded", [
    (CLASS_ANCHOR, lambda: _folded_text()),
    (PLAIN_ANCHOR, lambda: _folded_plain((91, TITLE, UNIT))),
], ids=["class", "standalone"])
def test_i3_crash_between_archive_and_target_recovers_once(env, monkeypatch, target, folded):
    from core.ingestion import writer
    conn = env["conn"]
    real = writer.get_materializer()

    class Dies:
        def __getattr__(self, name):
            return getattr(real, name)

        def write_bytes(self, path, data, *, op_id):
            if Path(path).name == "EVOLUTION.md":
                raise OSError("process died")
            return real.write_bytes(path, data, op_id=op_id)

    monkeypatch.setattr(writer, "get_materializer", lambda: Dies())
    with pytest.raises(OSError):
        writer.apply_unit(_decision(fold=target, adds=target), _unit_row(conn), conn)
    assert UNIT in _shard(env["ws"]).read_text(encoding="utf-8")
    assert env["evolution"].read_text(encoding="utf-8") == EVOLUTION_TEXT
    monkeypatch.setattr(writer, "get_materializer", lambda: real)
    counts = writer.recover(conn)
    assert counts["recovered"] == 1
    assert env["evolution"].read_text(encoding="utf-8") == folded()
    assert _shard(env["ws"]).read_text(encoding="utf-8").count(f"cand:{UNIT}") == 1
    assert conn.execute("SELECT state FROM ingestion_units WHERE unit_id=?", (UNIT,)).fetchone()[0] == "written"


def test_i4_next_number_beyond_shards_and_holds(env):
    from core.ingestion.writer import apply_unit
    conn = env["conn"]
    (env["ws"] / ".context" / "EVOLUTION-archive-2026-08.md").write_text(
        "# EVOLUTION Archive\n\n## Corrections Captured\n\n### C150 | 2026-08-01\n- **Correction**: old.\n",
        encoding="utf-8")
    env["evolution"].write_text(EVOLUTION_TEXT.replace("**Holds:** C079, C081.", "**Holds:** C079, C081, C160."),
                                encoding="utf-8")
    # a new block (no fold) and a fold both take the number after every one recorded
    assert apply_unit(_decision(fold=None, adds=PLAIN_ANCHOR), _unit_row(conn), conn) == "done"
    assert f"### C161 | {_today()}" in env["evolution"].read_text(encoding="utf-8")
    second = "cand-eeeeeeeeeeeeeeeeeeeeeeee.unit"
    assert apply_unit(_decision(second), _unit_row(conn, second, title="Another one",
                                                   what="Answered in English again."), conn) == "done"
    assert "**Holds:** C079, C081, C160, C162." in env["evolution"].read_text(encoding="utf-8")


def test_i5_withdraw_folded_unit_removes_only_its_line(env):
    from core.ingestion import governed_edit, withdrawn
    from core.ingestion.writer import apply_unit
    conn = env["conn"]
    assert apply_unit(_decision(), _unit_row(conn), conn) == "done"
    governed_edit.withdraw(UNIT_ANCHOR, "not a language slip", actor="user", status="withdrawn")
    assert env["evolution"].read_text(encoding="utf-8") == EVOLUTION_TEXT
    # its text leaves the shard too (recall and Brain sync read it); its number stays
    shard = _shard(env["ws"]).read_text(encoding="utf-8")
    assert f"cand:{UNIT}" not in shard and WHAT not in shard and TITLE not in shard
    assert f"### C091 | withdrawn {_today()}" in shard
    from core import cognition
    hits = cognition.find_store("evolution", "continuation prompt delivery report English").units
    assert not any("continuation prompt" in u.text for u in hits)
    (record,) = withdrawn.records(conn)
    assert record.status == "withdrawn" and WHAT in record.text   # a restatement is refused later
    from core.ingestion.writer import _evolution_shards, _next_evolution_id, _withdrawn_evolution_texts
    assert _next_evolution_id(EVOLUTION_TEXT, SECTION, "C", _withdrawn_evolution_texts(),
                              _evolution_shards(env["evolution"])) == 92


def _active(conn) -> set[tuple[str, str]]:
    return {(r[0], r[1]) for r in conn.execute(
        "SELECT subject_anchor, object_anchor FROM ingestion_relations WHERE inactive=0")}


def test_a_governed_edit_keeps_the_relations_of_a_folded_unit(env):
    """A folded unit is still in the file, as its fold line: an edit elsewhere in the file, or
    the merge by hand that folds a block, ends no relation of it (184 were ended by one)."""
    from core.ingestion import governed_edit
    from core.ingestion.writer import apply_unit
    conn, target = env["conn"], env["evolution"]
    plain = f"{EVOLUTION}#{SECTION}#cand:{PLAIN_CAND}"
    assert apply_unit(_decision(), _unit_row(conn), conn) == "done"
    conn.execute("INSERT INTO ingestion_relations(subject_anchor,predicate,object_anchor,created) "
                 "VALUES (?,'derived_from',?,'2026-11-30T00:00:00+00:00')", (plain, UNIT_ANCHOR))
    conn.commit()
    before = _active(conn)
    assert {(UNIT_ANCHOR, CLASS_ANCHOR), (plain, UNIT_ANCHOR)} <= before

    def edit(old: str, new: str) -> None:
        text = target.read_text(encoding="utf-8")
        assert text.count(old) == 1
        governed_edit.apply_user_edit(target, text.replace(old, new).encode("utf-8"),
                                      expected_revision=governed_edit.revision_of(target), actor="agent:test")
    edit("A fifth round is not a fix.", "A fifth round is never a fix.")
    assert _active(conn) == before
    # the plain block becomes a fold line of the class, by hand
    block = (f"### C090 | 2026-10-31\n- **Correction**: **Two review rounds, then stop** "
             f"A fifth round is never a fix.\n<!-- cand:{PLAIN_CAND} -->\n")
    text = target.read_text(encoding="utf-8")
    line = f"- C090 (2026-10-31): Two review rounds, then stop <!-- cand:{PLAIN_CAND} -->\n"
    merged = text.replace(block, "").replace(
        f"<!-- cand:{CLASS_CAND} -->", f"{line}<!-- cand:{CLASS_CAND} -->")
    governed_edit.apply_user_edit(target, merged.encode("utf-8"),
                                  expected_revision=governed_edit.revision_of(target), actor="agent:test")
    assert _active(conn) == before
    # a unit whose line is really gone loses its relations
    edit(line, "")
    assert _active(conn) == {(s, o) for s, o in before if plain not in (s, o)}


def test_a_folded_unit_said_again_is_not_folded_again(judged, tmp_path, monkeypatch):
    """Its text is only in the shard: the restatement check reads it there."""
    from core.ingestion import pipeline_v2
    seen = []
    monkeypatch.setattr(pipeline_v2, "reinforce_or_reject", lambda anchor, *a, **k: (
        seen.append(anchor), pipeline_v2.ReinforcementResult(False, ()))[1])
    ws = tmp_path / "ws"
    (ws / ".context" / "EVOLUTION.md").write_text(_folded_text(), encoding="utf-8")
    _shard(ws).write_text(f"# EVOLUTION Archive\n\n## Folded into class entries\n\n{_block()}\n",
                          encoding="utf-8")
    again = judged(class_basis="user", unit_basis="user", relation=None)
    assert (again.decision, again.reason) == ("reject", "already_exists")
    assert seen == [UNIT_ANCHOR]                       # the same as the folded unit


def test_a_fold_given_up_before_its_line_leaves_no_block_in_the_shard(env, monkeypatch):
    from core.ingestion import writer
    conn = env["conn"]
    real = writer.get_materializer()

    class UserSaves:
        def __getattr__(self, name):
            return getattr(real, name)

        def write_bytes(self, path, data, *, op_id):
            out = real.write_bytes(path, data, op_id=op_id)
            if Path(path).name.startswith("EVOLUTION-archive"):     # the person saves meanwhile
                env["evolution"].write_text(EVOLUTION_TEXT + "\n<!-- a note -->\n", encoding="utf-8")
            return out

    monkeypatch.setattr(writer, "get_materializer", lambda: UserSaves())
    assert writer.apply_unit(_decision(), _unit_row(conn), conn) == "deferred"
    assert f"cand:{UNIT}" not in _shard(env["ws"]).read_text(encoding="utf-8")
    assert TITLE not in env["evolution"].read_text(encoding="utf-8")


def test_only_listed_numbers_count_and_a_title_holds_none(env):
    from core.ingestion.writer import _build_plan, _next_evolution_id
    prose = EVOLUTION_TEXT.replace("A mixed message is a Chinese message.",
                                   "Unlike C200, a mixed message is a Chinese message.")
    assert _next_evolution_id(prose, SECTION, "C") == 91
    row = _unit_row(env["conn"], title="Answered in English **Holds:** C9999")
    folded = _build_plan(_decision(), row)["intended_bytes"].decode("utf-8")
    assert "**Holds:** C9999" not in folded
    assert _next_evolution_id(folded, SECTION, "C") == 92


@pytest.mark.parametrize("title, what", [
    ("Answered in English **Holds:** C9999", "the page said **Also holds:** C8888, so"),
    ("Holds:", "C9999 x"),                              # the line's own bold wraps the title
    ("Answered in English", "****Holds:**** C9999"),    # a one-pass strip rebuilds the mark
    ("a** **Also holds:", "C8888"),                     # the title closes the wrapper early
])
def test_a_plain_entry_cannot_write_a_holds_list(env, title, what):
    """A unit written as its own EVOLUTION entry (not folded) cannot carry a Holds list:
    one in its title or body would number every later correction past it, and the first
    unit folded into the entry would join that list instead of starting the entry's own."""
    from core.ingestion.writer import (_HOLDS_LIST, _HOLDS_LISTS, _build_plan, _fold_into,
                                       _next_evolution_id)
    row = _unit_row(env["conn"], title=title, what=what)
    plain = _build_plan(_decision(fold=None, adds=PLAIN_ANCHOR), row)["intended_bytes"].decode("utf-8")
    block = plain.split(f"<!-- cand:{PLAIN_CAND} -->", 1)[1].strip()
    assert _HOLDS_LISTS.findall(block) == [] and _HOLDS_LIST.search(block) is None
    assert _next_evolution_id(plain, SECTION, "C") == 92
    assert _HOLDS_LISTS.findall(_fold_into(block, "- C092 (2026-12-24): t <!-- cand:u -->", "C092")) == [
        "C091, C092"]


def test_i7_standalone_target_becomes_a_class_on_its_first_fold(env):
    """One line and the Holds list with both numbers, nothing else, in the main file; the
    unit verbatim in the shard; a second unit folds into the same block after it."""
    from core.ingestion.writer import _evolution_shards, _next_evolution_id, apply_unit
    conn, evolution = env["conn"], env["evolution"]
    decision = _decision(fold=PLAIN_ANCHOR, adds=PLAIN_ANCHOR)
    assert apply_unit(decision, _unit_row(conn), conn) == "done"
    text = evolution.read_text(encoding="utf-8")
    assert text == _folded_plain((91, TITLE, UNIT))
    assert text.count("\n### C") == EVOLUTION_TEXT.count("\n### C")          # still one block
    assert text.count("\n") == EVOLUTION_TEXT.count("\n") + 1                # one more line
    assert _shard(env["ws"]).read_text(encoding="utf-8").count(_block()) == 1
    assert _next_evolution_id(text, SECTION, "C", [], _evolution_shards(evolution)) == 92
    second = "cand-eeeeeeeeeeeeeeeeeeeeeeee.unit"
    assert apply_unit(_decision(second, fold=PLAIN_ANCHOR, adds=PLAIN_ANCHOR),
                      _unit_row(conn, second, title="Another round", what="A sixth round."), conn) == "done"
    assert evolution.read_text(encoding="utf-8") == _folded_plain(
        (91, TITLE, UNIT), (92, "Another round", second))


def test_i7_withdrawing_a_unit_folded_into_a_standalone_correction(env):
    """Its line, its number and its archived text leave; the entry keeps its rule and its
    own number, and takes the next fold."""
    from core.ingestion import governed_edit
    from core.ingestion.writer import apply_unit
    conn = env["conn"]
    assert apply_unit(_decision(fold=PLAIN_ANCHOR, adds=PLAIN_ANCHOR), _unit_row(conn), conn) == "done"
    governed_edit.withdraw(UNIT_ANCHOR, "not this kind", actor="user", status="withdrawn")
    assert env["evolution"].read_text(encoding="utf-8") == EVOLUTION_TEXT.replace(
        "A fifth round is not a fix.", "A fifth round is not a fix. **Holds:** C090")
    shard = _shard(env["ws"]).read_text(encoding="utf-8")
    assert WHAT not in shard and f"### C091 | withdrawn {_today()}" in shard
    second = "cand-eeeeeeeeeeeeeeeeeeeeeeee.unit"
    assert apply_unit(_decision(second, fold=PLAIN_ANCHOR, adds=PLAIN_ANCHOR),
                      _unit_row(conn, second, title="Another round", what="A sixth round."), conn) == "done"
    assert env["evolution"].read_text(encoding="utf-8") == _folded_plain((92, "Another round", second))


def test_i7_withdrawing_the_entry_takes_its_folded_lines_and_keeps_their_text(env):
    """Once folded into, it is one entry: withdrawn, it leaves whole, like any class entry;
    the folded unit's text stays in the shard and no number is given again."""
    from core.ingestion import governed_edit, withdrawn
    from core.ingestion.writer import (_evolution_shards, _next_evolution_id, _withdrawn_evolution_texts,
                                       apply_unit)
    conn = env["conn"]
    assert apply_unit(_decision(fold=PLAIN_ANCHOR, adds=PLAIN_ANCHOR), _unit_row(conn), conn) == "done"
    governed_edit.withdraw(PLAIN_ANCHOR, "the rule no longer holds", actor="user", status="withdrawn")
    text = env["evolution"].read_text(encoding="utf-8")
    assert "C090" not in text and TITLE not in text and CLASS_HEAD in text
    assert _block() in _shard(env["ws"]).read_text(encoding="utf-8")
    (record,) = withdrawn.records(conn)
    assert TITLE in record.text and "**Holds:** C090, C091" in record.text      # the record holds both
    assert _next_evolution_id(text, SECTION, "C", _withdrawn_evolution_texts(),
                              _evolution_shards(env["evolution"])) == 92


def test_i7_an_override_from_a_listing_older_than_the_fold_is_refused(env):
    """The deciding context never saw the folded line, so its override does not take it
    out; declared again from the entry as it is now, it stands."""
    from core.ingestion import overrides, relations_v2
    from core.ingestion.writer import apply_unit
    conn = env["conn"]

    def ref() -> str:
        return next(e for e in relations_v2.pool(env["ws"], None) if e.anchor == PLAIN_ANCHOR).shown()

    def targets(declared: str) -> list[str]:
        return overrides.check(conn, workspace=env["ws"], project=None, source="S7", declared=[declared],
                               new_root_ids=(), cited_origin="own", destination_store="EVOLUTION",
                               destination_path=EVOLUTION, basis="user").targets

    before = ref()
    assert targets(before) == [PLAIN_ANCHOR]
    assert apply_unit(_decision(fold=PLAIN_ANCHOR, adds=PLAIN_ANCHOR), _unit_row(conn), conn) == "done"
    assert targets(before) == [] and targets(ref()) == [PLAIN_ANCHOR]


@pytest.mark.parametrize("old, new, number", [
    (f"<!-- cand:{PLAIN_CAND} -->\n", f"<!-- cand:{PLAIN_CAND} -->\nA line written by hand.\n", 91),
    ("### C090 | 2026-10-31", "### K090 | 2026-10-31", 82),       # C081 is the last correction then
], ids=["marker_not_last", "competence"])
def test_i7_a_block_that_takes_no_fold_is_left_as_it_is(env, old, new, number):
    from core.ingestion.writer import _build_plan
    text = EVOLUTION_TEXT.replace(old, new)
    assert text != EVOLUTION_TEXT
    env["evolution"].write_text(text, encoding="utf-8")
    row = _unit_row(env["conn"])
    plain = _build_plan(_decision(fold=None, adds=PLAIN_ANCHOR), row)
    marked = _build_plan(_decision(fold=PLAIN_ANCHOR, adds=PLAIN_ANCHOR), row)
    assert _block(number) in plain["intended_bytes"].decode("utf-8")               # its own block
    assert marked["intended_bytes"] == plain["intended_bytes"] and not marked["archive_path"]


def test_i7_a_correction_heading_outside_the_corrections_section_takes_no_fold():
    from core.ingestion.writer import foldable
    block = f"### C090 | 2026-10-31\n- **Correction**: **Two rounds** then stop.\n<!-- cand:{PLAIN_CAND} -->"
    assert foldable(block, SECTION) and not foldable(block, "Competence Learned")


# ── I6 and the decision: pipeline_v2 ────────────────────────────────────────

@pytest.fixture
def judged(tmp_path, monkeypatch):
    """run_unit_v2 over a workspace holding EVOLUTION_TEXT, with the target entry's basis
    set by the test."""
    from core.ingestion import pipeline_v2, relations_v2
    from tests.test_cdf_refactor import _ws
    (tmp_path / "ws").mkdir()
    ws = _ws(tmp_path / "ws")
    (ws / ".context" / "EVOLUTION.md").write_text(EVOLUTION_TEXT, encoding="utf-8")
    monkeypatch.setenv("SWARM_DATA_DIR", str(tmp_path / "data"))
    (tmp_path / "data").mkdir()
    from core.ingestion.store import connect_rw
    connect_rw().close()
    monkeypatch.setattr(pipeline_v2, "_user_texts", lambda unit, row: [SAID])
    entries = {e.anchor: e for e in relations_v2.pool(ws, None)}

    def run(*, class_basis: str, unit_basis: str, target: str = CLASS_ANCHOR, relation: str | None = "adds"):
        conn = connect_rw()
        conn.execute("INSERT OR REPLACE INTO unit_basis(unit_id,basis,recorded_at) VALUES (?,?,?)",
                     (target.rsplit("#cand:", 1)[1], class_basis, "t"))
        conn.commit()
        conn.close()
        entry = entries[target]
        words = {"user_quote": "verify first, always"} if unit_basis == "user" else {"user_quote": None}
        unit = _cog(scope="agent", type="correction", title=TITLE, what=WHAT,
                    **({relation: f"{entry.id} | {entry.head}"} if relation else {}), **words)
        row = _row(unit, strength="user_explicit" if unit_basis == "user" else "measured",
                   cited_external=False)
        return pipeline_v2.run_unit_v2(row, ws)
    return run


def test_i6_weaker_basis_not_folded(judged):
    weaker = judged(class_basis="user", unit_basis="measured")
    assert weaker.decision == "write" and weaker.version_vector["basis"] == "measured"
    assert "fold" not in weaker.version_vector                     # its own block, as today
    assert judged(class_basis="measured", unit_basis="measured").version_vector.get("fold") == CLASS_ANCHOR
    assert judged(class_basis="user", unit_basis="user").version_vector.get("fold") == CLASS_ANCHOR


class _QueryFails:
    def execute(self, *a, **k):
        raise sqlite3.OperationalError("no such table: unit_basis")

    def close(self):
        pass


def _store_cannot_open():
    raise sqlite3.OperationalError("unable to open database file")


@pytest.mark.parametrize("connect", [_store_cannot_open, _QueryFails], ids=["open_fails", "query_fails"])
def test_class_basis_logs_an_unreadable_store(monkeypatch, caplog, connect):
    """A store that cannot be opened or read counts as the strongest basis, ``user``
    (nothing is folded on a guess), and says so in the log: the failure is not swallowed."""
    import logging

    from core.ingestion import api, pipeline_v2

    monkeypatch.setattr(api, "connect_ro", connect)
    with caplog.at_level(logging.WARNING, logger=pipeline_v2.logger.name):
        assert pipeline_v2._class_basis("EVOLUTION.md#cand:abc") == "user"
    logged = [r for r in caplog.records if r.levelno == logging.WARNING and r.name == pipeline_v2.logger.name]
    assert logged and "EVOLUTION.md#cand:abc" in logged[0].getMessage()
    assert logged[0].exc_info and logged[0].exc_info[0] is sqlite3.OperationalError


def test_i7_adds_to_a_standalone_correction_is_folded(judged):
    folded = judged(class_basis="user", unit_basis="user", target=PLAIN_ANCHOR)
    assert folded.decision == "write" and folded.version_vector.get("fold") == PLAIN_ANCHOR
    assert judged(class_basis="user", unit_basis="user").version_vector.get("fold") == CLASS_ANCHOR


def test_i6_weaker_basis_not_folded_into_a_standalone_correction(judged):
    weaker = judged(class_basis="user", unit_basis="measured", target=PLAIN_ANCHOR)
    assert weaker.decision == "write" and "fold" not in weaker.version_vector      # its own block
    level = judged(class_basis="measured", unit_basis="measured", target=PLAIN_ANCHOR)
    assert level.version_vector.get("fold") == PLAIN_ANCHOR


# ── ③: the review's prompt ──────────────────────────────────────────────────

def test_prompt_asks_adds_same_repeats_for_existing_class():
    from core.ingestion.sources import s7_review
    unit = type("U", (), {"kind": "cognition", "type": "correction", "title": "t", "what": "w"})()
    text = " ".join(s7_review.relation_prompt([unit], [[]]).split())
    assert '"adds" to it when it says something more' in text
    assert '"same" when it says nothing more' in text
    assert "a mistake made again also declares repeats" in text
    assert "declare overrides only when the entry's rule itself is wrong" in text
    assert "the whole current statement of that kind that overrides the entry" not in text


def test_prompt_adds_only_for_a_new_tell_and_targets_the_evolution_entry():
    from core.ingestion.sources import s7_review
    unit = type("U", (), {"kind": "cognition", "type": "correction", "title": "t", "what": "w"})()
    text = " ".join(s7_review.relation_prompt([unit], [[]]).split())
    assert "For a correction, something more is only a new tell" in text
    assert 'The same error again with no new tell is "same", however different the incident, ' \
           "and still declares repeats" in text
    assert "a new tell or instance" not in text
    assert "When an entry of .context/EVOLUTION.md already states the kind of a correction, that entry is the target" in text
    first = " ".join(s7_review.build_prompt(("cognition",), {}, "", "").split())
    assert "A correction's title states both, the rule and the signal seen just before the mistake" in first


def test_a_correction_is_shown_every_evolution_correction(tmp_path):
    """The class least like the unit (not one word in common) is shown, whole; the General
    Brain's corrections stay cut to the closest."""
    from core.ingestion import relations_v2
    from core.ingestion.contracts_v2 import SOURCE_UNIT
    from core.ingestion.sources import s7_review
    from tests.test_cdf_refactor import _ws
    ws = _ws(tmp_path)
    near = "\n\n".join(
        f"### C{n} | 2026-11-01\n- **Correction**: **{TITLE}** {WHAT} Case {n}.\n<!-- cand:cand-{n}.unit -->"
        for n in range(100, 130))
    far = ("### C130 | 2026-11-02\n- **Correction**: **Zebra quartz** violin plankton. **Holds:** C099, C130\n"
           "- C099 (2026-11-02): Obsidian walrus <!-- cand:cand-99.unit -->\n<!-- cand:cand-130.unit -->")
    (ws / ".context" / "EVOLUTION.md").write_text(f"# Evolution\n\n## {SECTION}\n\n{near}\n\n{far}\n",
                                                  encoding="utf-8")
    library = ws / "Knowledge" / "Library"
    library.mkdir(parents=True, exist_ok=True)
    (library / "Agent self-knowledge.md").write_text(
        "---\ningestion_candidate: n/a (multi-unit)\n---\n\n## What Failed\n\n" + "\n".join(
            f"- [correction] **{TITLE}** {WHAT} General {n}. <!-- cand:cand-g{n}.unit -->" for n in range(40)),
        encoding="utf-8")
    recorded = relations_v2.corrections(relations_v2.pool(ws, None))
    evolution = [e for e in recorded if e.path == EVOLUTION]
    general = [e for e in recorded if e.path != EVOLUTION]
    assert len(evolution) == 31 and len(general) == 40
    unit = SOURCE_UNIT.validate_python(_cog(scope="agent", type="correction", title=TITLE, what=WHAT))
    (shown,) = s7_review._candidates([unit], ws, None, [])
    assert {e.anchor for e in evolution} <= {e.anchor for e in shown}
    assert len([e for e in shown if e in general]) < len(general)
    assert "violin plankton" in s7_review.relation_prompt([unit], [shown])
    # any other unit keeps the similarity cut
    lesson = SOURCE_UNIT.validate_python(_cog(scope="agent", title=TITLE, what=WHAT))
    (other,) = s7_review._candidates([lesson], ws, None, [])
    assert not any("Zebra" in e.text for e in other)
