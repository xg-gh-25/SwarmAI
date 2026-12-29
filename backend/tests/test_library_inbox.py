"""System files are refused before anything of theirs reaches the Library."""
from __future__ import annotations

from pathlib import Path

from core import library_inbox


def test_system_path_is_refused():
    assert library_inbox._is_system_path(Path("/etc/hosts").resolve())
