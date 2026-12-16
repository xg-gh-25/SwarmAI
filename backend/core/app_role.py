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


def is_worker() -> bool:
    return os.environ.get("SWARMAI_MODE") == "hive"
