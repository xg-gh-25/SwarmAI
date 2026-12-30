"""What this instance is for (design docs/design/2026-10-29-hive-run-record-and-worker-role.md §3.1).

A Hive (``SWARMAI_MODE=hive``) is a worker: it executes dispatched work and writes no
cognition of its own. Its CDF only extracts (the S2/S7 session jobs and S3 at a pipeline
landing put lessons in its inbox, for the host); the judge and writer, DailyActivity, the
cognition-writing session hooks and system jobs do not run.

Any other mode is a person's own instance. Launchers set ``SWARMAI_MODE`` before the
process starts; every place that depends on the role calls ``is_worker()`` here, none
reads the environment itself.
"""
from __future__ import annotations

import os
from pathlib import Path


def is_worker() -> bool:
    return os.environ.get("SWARMAI_MODE") == "hive"


#: put there by the person's computer with its copy of the workspace (core/workspace_mirror)
COPY_MARK = Path(".context") / ".persons-copy"


def is_persons_copy() -> bool:
    """This is a Hive on the person's own machine that holds the documents of their workspace: its sessions
    read what the person's computer reads and ask the person where that would. It stays a worker:
    it writes no cognition, and runs no job, Bot or channel a second time."""
    from core import hive_ssh_mode
    if not hive_ssh_mode.active():
        return False
    from core.project_registry import get_swarmws
    return (Path(get_swarmws()) / COPY_MARK).is_file()


def reads_own_memory() -> bool:
    """Whether the memory, Knowledge and days in this workspace are the person's. On any other
    Hive they are an earlier dispatched task's text, which must not reach the next one."""
    return not is_worker() or is_persons_copy()
