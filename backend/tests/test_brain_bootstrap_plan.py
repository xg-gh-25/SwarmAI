"""bootstrap-plan: a deterministic reading plan for a new Brain's first entries.

Design 2026-12-07-brain-setup-systematic §3.3, invariant 9 (§7): the same survey gives
the same plan, and every section a reader writes has exactly one owning shard. Readers
left to divide the material wrote one section from different documents and the brain
was born with hundreds of duplicates; a section with one owner cannot be written twice
by two readers.
"""
from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path

import pytest

from core.brain_bootstrap import apply as ap
from core.brain_bootstrap import plan as pl
from core.brain_bootstrap import survey
from core.ddd_skeleton import SECTION_TYPES


def _doc(path: str, tier: int, signals: list[str], size: int = 1000, *,
         included: bool = False, text: str | None = None) -> dict:
    d = {"path": path, "tier": tier, "signals": signals, "bytes": size, "included": included}
    if text is not None:
        d["text"] = text
    return d


def _repo(tmp_path: Path, name: str, docs: list[dict], files: dict[str, str] | None = None) -> dict:
    root = tmp_path / "repos" / name
    root.mkdir(parents=True, exist_ok=True)
    for rel, text in (files or {}).items():
        (root / rel).parent.mkdir(parents=True, exist_ok=True)
        (root / rel).write_text(text, encoding="utf-8")
    return {"repo": name, "root": str(root.resolve()), "docs": docs,
            "code_shape": {"structure": {"modules": [name]}}, "commands": [],
            "history": {"hotspots": [], "changelog": None},
            "conventions": {"configs": [], "guides": []}, "packages": [], "api_contracts": []}


@pytest.fixture
def three(tmp_path: Path, monkeypatch) -> Path:
    """A brain owning three repos whose documents fall into every shard kind."""
    proj = tmp_path / "Projects" / "Fleet"
    proj.mkdir(parents=True)
    repos = [
        _repo(tmp_path, "gateway", [
            _doc("README.md", 1, ["root-readme"], included=True, text="# Gateway\nRoutes calls."),
            _doc("AGENTS.md", 1, ["root-agent-guide"], included=True, text="Run make test."),
            _doc("ARCHITECTURE.md", 1, ["architecture-doc"]),
            _doc("docs/adr/0001-use-grpc.md", 2, ["design-record-dir", "numbered-adr"]),
            _doc("CONTRIBUTING.md", 3, ["contributing"]),
            _doc("docs/blog/old.md", 4, []),
        ], files={"ARCHITECTURE.md": "The gateway calls billing and ledger over gRPC.\n",
                  "docs/adr/0001-use-grpc.md": "# Use gRPC\nStatus: accepted\n"}),
        _repo(tmp_path, "billing", [
            _doc("README.md", 1, ["root-readme"], included=True, text="# Billing"),
            _doc("docs/design/invoices.md", 2, ["design-record-dir"]),
            _doc("SECURITY.md", 3, ["security"]),
        ], files={"docs/design/invoices.md": "Invoices are immutable.\n"}),
        _repo(tmp_path, "ledger", [
            _doc("README.md", 1, ["root-readme"], 200_000),     # over the inline budget
            _doc("decisions/keep-double-entry.md", 2, ["design-record-dir"]),
        ], files={"decisions/keep-double-entry.md": "Double entry stays.\n"}),
    ]
    survey.write_survey(proj, {"schema": survey.SCHEMA, "version": survey.VERSION,
                               "generated_at": "2026-12-07T00:00:00+00:00",
                               "project": "Fleet", "repos": repos})
    monkeypatch.setattr(survey, "owned_repos", lambda d: [
        {"name": r["repo"], "root": r["root"], "db_path": None} for r in repos])
    return proj


def _owners(plan: dict) -> dict[tuple[str, str], list[tuple[str, str]]]:
    """(doc, section) → [(subject, shard)] from the shards themselves (not ``owners``)."""
    out: dict[tuple[str, str], list[tuple[str, str]]] = {}
    for s in plan["shards"]:
        for o in s["owns"]:
            out.setdefault((o["doc"], o["section"]), []).append((o["subject"], s["id"]))
    return out


def _assert_one_owner_each(plan: dict, repos: list[str]) -> None:
    owners = _owners(plan)
    assert set(owners) == set(SECTION_TYPES), "every section a reader writes has an owner"
    slots = Counter((d, s, subj) for (d, s), rows in owners.items() for subj, _ in rows)
    assert all(n == 1 for n in slots.values()), [k for k, n in slots.items() if n > 1]
    for place, rows in owners.items():
        subjects = sorted(subj for subj, _ in rows)
        if place in pl.REPO_SECTIONS and repos:
            assert subjects == sorted(repos), place          # one owner per repo
        else:
            assert subjects == [pl.BRAIN], place             # one owner for the brain
    assert plan["owners"] == sorted(
        ({"doc": d, "section": s, "subject": subj, "shard": sid}
         for (d, s), rows in owners.items() for subj, sid in rows),
        key=lambda o: (o["doc"], o["section"], o["subject"]))


# ── invariant 9: same survey, same plan; each section exactly one shard ────────

def test_the_same_survey_gives_the_same_plan(three: Path) -> None:
    first = pl.write_plan(three)["path"].read_bytes()
    second = pl.write_plan(three)["path"].read_bytes()
    assert first == second
    assert json.loads(first) == pl.make_plan(three)


def test_every_section_has_exactly_one_owning_shard(three: Path) -> None:
    plan = pl.make_plan(three)
    _assert_one_owner_each(plan, ["gateway", "billing", "ledger"])
    by = {(o["doc"], o["section"], o["subject"]): o["shard"] for o in plan["owners"]}
    assert by[("PRODUCT.md", "Vision", "brain")] == "product"
    assert by[("TECH.md", "Architecture", "brain")] == "design"
    assert by[("PROJECT.md", "Recent Decisions", "brain")] == "decisions"
    assert by[("TECH.md", "Key Subsystems", "billing")] == "repo-billing"
    assert by[("IMPROVEMENT.md", "What Failed", "ledger")] == "repo-ledger"


def test_each_document_to_read_is_an_input_of_exactly_one_shard(three: Path) -> None:
    plan = pl.make_plan(three)
    read = Counter((i["repo"], i["path"]) for s in plan["shards"] for i in s["inputs"]
                   if i["kind"] == "doc")
    data = survey.read_survey(three)
    expected = {(d["repo"], d["path"]) for d in ap._read_whole(data)} | {
        (r["repo"], d["path"]) for r in data["repos"] for d in r["docs"]
        if d["tier"] == 1 and d["included"]}
    assert set(read) == expected and all(n == 1 for n in read.values())
    assert ("gateway", "docs/blog/old.md") not in read          # tier 4: not read at birth
    shard_of = {(i["repo"], i["path"]): s["id"] for s in plan["shards"] for i in s["inputs"]
                if i["kind"] == "doc"}
    assert shard_of[("ledger", "README.md")] == "product"
    assert shard_of[("gateway", "ARCHITECTURE.md")] == "design"
    assert shard_of[("billing", "docs/design/invoices.md")] == "design"
    assert shard_of[("gateway", "docs/adr/0001-use-grpc.md")] == "decisions"
    assert shard_of[("ledger", "decisions/keep-double-entry.md")] == "decisions"
    assert shard_of[("gateway", "AGENTS.md")] == "repo-gateway"
    assert shard_of[("billing", "SECURITY.md")] == "repo-billing"
    surveyed = [i["repo"] for s in plan["shards"] for i in s["inputs"] if i["kind"] == "survey"]
    assert sorted(surveyed) == ["billing", "gateway", "ledger"]


def test_the_section_groups_cover_the_skeleton_once() -> None:
    groups = [pl.PRODUCT_SECTIONS, pl.DESIGN_SECTIONS, pl.DECISION_SECTIONS, pl.REPO_SECTIONS]
    flat = [p for g in groups for p in g]
    assert len(flat) == len(set(flat)) and set(flat) == set(SECTION_TYPES)


def test_a_spec_that_describes_other_repos_lists_them_for_checking(three: Path) -> None:
    plan = pl.make_plan(three)
    arch = next(i for s in plan["shards"] for i in s["inputs"] if i.get("path") == "ARCHITECTURE.md")
    assert [c["repo"] for c in arch["check_against"]] == ["billing", "ledger"]
    assert all(Path(c["root"]).is_dir() for c in arch["check_against"])
    invoices = next(i for s in plan["shards"] for i in s["inputs"]
                    if i.get("path") == "docs/design/invoices.md")
    assert "check_against" not in invoices


def test_an_empty_shard_hands_its_sections_to_the_first_shard_with_input(tmp_path, monkeypatch) -> None:
    proj = tmp_path / "Projects" / "Solo"
    proj.mkdir(parents=True)
    repo = _repo(tmp_path, "solo", [_doc("README.md", 1, ["root-readme"], included=True, text="x")])
    survey.write_survey(proj, {"schema": survey.SCHEMA, "version": survey.VERSION,
                               "project": "Solo", "repos": [repo]})
    monkeypatch.setattr(survey, "owned_repos",
                        lambda d: [{"name": "solo", "root": repo["root"], "db_path": None}])
    plan = pl.make_plan(proj)
    assert [s["id"] for s in plan["shards"]] == ["product", "repo-solo"]
    _assert_one_owner_each(plan, ["solo"])
    by = {(o["section"]): o["shard"] for o in plan["owners"] if o["subject"] == "brain"}
    assert by["Architecture"] == by["Recent Decisions"] == "product"


def test_a_pure_knowledge_brain_gets_one_shard_with_its_materials(tmp_path, monkeypatch) -> None:
    proj = tmp_path / "Projects" / "Notes"
    proj.mkdir(parents=True)
    monkeypatch.setattr(survey, "owned_repos", lambda d: [])
    plan = pl.make_plan(proj)                       # no survey, no repo, no material
    assert [s["id"] for s in plan["shards"]] == ["product"] and plan["shards"][0]["inputs"] == []
    _assert_one_owner_each(plan, [])
    b, a = tmp_path / "b.md", tmp_path / "a.md"
    b.write_text("bb")
    a.write_text("a")
    plan = pl.make_plan(proj, [str(b), str(a), str(b)])
    assert [(i["path"], i["chars"]) for i in plan["shards"][0]["inputs"]] == [
        (str(a), 1), (str(b), 2)]                   # sorted, once each
    with pytest.raises(pl.PlanError, match="absolute"):
        pl.make_plan(proj, ["a.md"])
    (tmp_path / ".env").write_text("K=v")
    (tmp_path / ".aws").mkdir()
    (tmp_path / ".aws" / "config").write_text("[default]")
    (tmp_path / "id.pem").write_text("-----BEGIN")
    (tmp_path / "harmless.md").symlink_to(tmp_path / "id.pem")
    for secret in (".env", ".aws/config", "harmless.md"):       # name, directory, link target
        with pytest.raises(pl.PlanError, match="non-secret"):
            pl.make_plan(proj, [str(tmp_path / secret)])


def test_a_shard_over_budget_is_split_and_each_part_owns_its_own_inputs(three: Path) -> None:
    plan = pl.make_plan(three, budget=1500)
    product = [s for s in plan["shards"] if s["group"] == "product"]
    assert [s["id"] for s in product] == ["product.1", "product.2", "product.3"]
    big = next(s for s in product if any(i.get("repo") == "ledger" for i in s["inputs"]))
    assert big["over_budget"] and len(big["inputs"]) == 1   # one document is never cut
    assert all(s["chars"] <= 1500 for s in product if s is not big)
    slots = Counter((o["doc"], o["section"], o["subject"]) for o in plan["owners"])
    assert all(n == 1 for n in slots.values())
    assert {o["subject"] for s in product for o in s["owns"]} == {"brain#1", "brain#2", "brain#3"}
    read = Counter((i["repo"], i["path"]) for s in plan["shards"] for i in s["inputs"]
                   if i["kind"] == "doc")
    assert all(n == 1 for n in read.values())
    assert len({s["output"] for s in plan["shards"]}) == len(plan["shards"])


def test_a_stale_or_missing_survey_is_refused(three: Path, monkeypatch) -> None:
    owned = survey.owned_repos(three)
    monkeypatch.setattr(survey, "owned_repos", lambda d: owned + [
        {"name": "newcomer", "root": "/nowhere", "db_path": None}])
    with pytest.raises(pl.PlanError, match="newcomer"):
        pl.make_plan(three)
    survey.survey_path(three).unlink()
    with pytest.raises(pl.PlanError, match="no survey.json"):
        pl.make_plan(three)


def test_a_repo_no_longer_owned_is_left_out(three: Path, monkeypatch) -> None:
    owned = [r for r in survey.owned_repos(three) if r["name"] != "ledger"]
    monkeypatch.setattr(survey, "owned_repos", lambda d: owned)
    plan = pl.make_plan(three)
    assert not any(i.get("repo") == "ledger" for s in plan["shards"] for i in s["inputs"])
    _assert_one_owner_each(plan, ["gateway", "billing"])


def test_the_command_writes_the_plan_and_names_stale_outputs(three: Path, monkeypatch, capsys) -> None:
    from scripts import artifact_cli as cli
    monkeypatch.setattr(cli, "_get_workspace", lambda: three.parents[1])
    stale = three / pl.ENTRIES_DIR / "old-shard.json"
    stale.parent.mkdir(parents=True)
    stale.write_text("[]")
    (stale.parent / ".product.json").write_text("[]")   # hidden: the apply never reads it
    cli.cmd_bootstrap_plan(argparse.Namespace(project="Fleet", material=None), None)
    out = json.loads(capsys.readouterr().out)
    assert out["stale_outputs"] == [(pl.ENTRIES_DIR / "old-shard.json").as_posix()]
    assert [s["id"] for s in out["shards"]] == [s["id"] for s in pl.make_plan(three)["shards"]]
    assert (three / pl.PLAN_FILE).is_file() and (three / ap.CONTRACT_FILE).is_file()
    with pytest.raises(SystemExit) as exc:
        cli.cmd_bootstrap_plan(argparse.Namespace(project="Fleet", material=["rel.md"]), None)
    assert exc.value.code == 2


def test_repo_roots_come_from_ownership_not_from_survey_json(three: Path) -> None:
    data = survey.read_survey(three)
    owned_root = data["repos"][1]["root"]
    data["repos"][1]["root"] = "/somewhere/else"
    survey.write_survey(three, data)
    plan = pl.make_plan(three)
    assert {r["repo"]: r["root"] for r in plan["repos"]}["billing"] == owned_root
    arch = next(i for s in plan["shards"] for i in s["inputs"] if i.get("path") == "ARCHITECTURE.md")
    assert {c["repo"]: c["root"] for c in arch["check_against"]}["billing"] == owned_root


def test_shard_ids_and_outputs_stay_unique_when_a_part_looks_like_a_repo(tmp_path, monkeypatch) -> None:
    proj = tmp_path / "Projects" / "Twins"
    proj.mkdir(parents=True)
    big = _repo(tmp_path, "x", [_doc("CONTRIBUTING.md", 3, ["contributing"], 5000),
                                _doc("SECURITY.md", 3, ["security"], 5000)])
    lookalike = _repo(tmp_path, "x.1", [_doc("SECURITY.md", 3, ["security"], 10)])
    survey.write_survey(proj, {"schema": survey.SCHEMA, "version": survey.VERSION,
                               "project": "Twins", "repos": [lookalike, big]})
    monkeypatch.setattr(survey, "owned_repos", lambda d: [   # the look-alike's id comes first
        {"name": r["repo"], "root": r["root"], "db_path": None} for r in (lookalike, big)])
    plan = pl.make_plan(proj, budget=6000)
    ids = [s["id"] for s in plan["shards"]]
    assert len(ids) == len(set(ids)) and len({s["output"] for s in plan["shards"]}) == len(ids)
    assert any(i.startswith("repo-x.") for i in ids) and "repo-x.1" in ids
