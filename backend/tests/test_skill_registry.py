"""Tests for core.skill_registry — category and visibility derivation.

Key public symbols tested:
- ``derive_category`` / ``derive_visibility``
"""
from __future__ import annotations

import pytest
from pathlib import Path


# ---------------------------------------------------------------------------
# Visibility comes only from the SKILL.md frontmatter (F5, R5.1)
# ---------------------------------------------------------------------------

@pytest.fixture
def skills_api(tmp_path, monkeypatch):
    """routers.skills over a SkillManager whose tiers are all temp folders."""
    from core.skill_manager import SkillManager
    from routers import skills as api

    manager = SkillManager(builtin_path=tmp_path / "builtin", user_skills_path=tmp_path / "user",
                           plugin_skills_path=tmp_path / "plugin")
    for d in ("builtin", "user", "plugin"):
        (tmp_path / d).mkdir()
    monkeypatch.setattr(api, "skill_manager", manager)

    async def no_projection():
        return None
    monkeypatch.setattr(api, "_trigger_projection", no_projection)
    return api, manager, tmp_path


def _plant(root: Path, folder: str, frontmatter: str = "") -> None:
    (root / folder).mkdir()
    (root / folder / "SKILL.md").write_text(
        f"---\nname: {folder}\ndescription: \"A test skill.\"\n{frontmatter}---\n# {folder}\n",
        encoding="utf-8")


def test_a_name_never_makes_a_skill_internal():
    from core.skill_registry import derive_category, derive_visibility
    for folder in ("s_ivt-notes", "s_acme-report", "s_internal" + "-tool", "s_meddpicc-card"):
        assert derive_visibility(folder) == "public"
        assert derive_category(folder) != "Internal"
    assert derive_visibility("s_anything", "internal") == "internal"
    assert derive_category("s_anything", None, "internal") == "Internal"
    assert derive_visibility("s_anything", "bogus") == "public"


def test_a_stranger_creates_s_ivt_notes_and_it_is_public(skills_api, monkeypatch):
    import asyncio
    from schemas.skill import SkillCreateRequest
    api, _manager, tmp = skills_api
    monkeypatch.setenv("SWARMAI_MODE", "hive")            # not the owner
    created = asyncio.run(api.create_skill(SkillCreateRequest(
        folder_name="s_ivt-notes", name="ivt-notes", description="Notes.", content="# Notes\n")))
    assert created.visibility == "public" and created.category != "Internal"
    assert (tmp / "user" / "s_ivt-notes" / "SKILL.md").is_file()
    listed = asyncio.run(api.list_skills())
    assert "s_ivt-notes" in [s.folder_name for s in listed]


def test_frontmatter_internal_stays_hidden_from_non_owners(skills_api, monkeypatch):
    import asyncio
    from fastapi import HTTPException
    api, _manager, tmp = skills_api
    _plant(tmp / "builtin", "s_owner-only", "visibility: internal\n")
    _plant(tmp / "builtin", "s_open")

    monkeypatch.setenv("SWARMAI_MODE", "hive")
    names = [s.folder_name for s in asyncio.run(api.list_skills())]
    assert "s_open" in names and "s_owner-only" not in names
    assert "s_owner-only" not in [s.folder_name for s in asyncio.run(api.rescan_skills())]
    with pytest.raises(HTTPException) as exc:
        asyncio.run(api.get_skill("s_owner-only"))
    assert exc.value.status_code == 404

    monkeypatch.setenv("SWARMAI_MODE", "daemon")          # the owner sees it, grouped Internal
    owner = {s.folder_name: s for s in asyncio.run(api.list_skills())}
    assert owner["s_owner-only"].visibility == "internal"
    assert owner["s_owner-only"].category == "Internal"


def test_an_existing_internal_name_gets_the_same_409_as_a_public_one(skills_api, monkeypatch):
    import asyncio
    from fastapi import HTTPException
    from schemas.skill import SkillCreateRequest
    api, _manager, tmp = skills_api
    _plant(tmp / "user", "s_secret", "visibility: internal\n")
    _plant(tmp / "user", "s_plain")
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    answers = []
    for folder in ("s_secret", "s_plain"):
        with pytest.raises(HTTPException) as exc:
            asyncio.run(api.create_skill(SkillCreateRequest(
                folder_name=folder, name=folder, description="x", content="# x\n")))
        answers.append((exc.value.status_code, exc.value.detail.replace(folder, "<name>")))
    assert answers[0] == answers[1] and answers[0][0] == 409
