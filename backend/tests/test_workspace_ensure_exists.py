"""Tests for routers.workspace.ensure_workspace_exists.

- a missing workspace root with no user-chosen base path is created;
- a missing user-chosen base path is a 404, and nothing is created;
- an existing root is left alone.

Regression: dcd95e518 placed two helpers inside the function body, so its
auto-create tail became unreachable code and a missing root was never created.
"""
import asyncio

import pytest
from fastapi import HTTPException

from routers.workspace import ensure_workspace_exists


def test_missing_root_is_created(tmp_path):
    root = tmp_path / "ws" / "agent"
    asyncio.run(ensure_workspace_exists("a1", root, None))
    assert root.is_dir()


def test_missing_user_base_path_is_404_and_not_created(tmp_path):
    root = tmp_path / "picked"
    with pytest.raises(HTTPException) as exc:
        asyncio.run(ensure_workspace_exists("a1", root, str(root)))
    assert exc.value.status_code == 404
    assert not root.exists()


def test_existing_root_untouched(tmp_path):
    (tmp_path / "keep.txt").write_text("x")
    asyncio.run(ensure_workspace_exists("a1", tmp_path, None))
    assert (tmp_path / "keep.txt").read_text() == "x"
