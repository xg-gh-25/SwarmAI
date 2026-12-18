"""This process's boot id: a new value at every start of the backend, never written anywhere
that outlives the process except where a record must say which process made it.

``/health`` and backend.json report it (main.py ``_boot_id``), so the desktop app's watchdog
sees a restart it polled too slowly to catch, and a Hive row claimed for background work
records it (hive/claims.py), so the next start can tell a claim nothing runs under any more
from one this process still holds.
"""
from __future__ import annotations

import uuid

#: twelve hex digits of a random UUID, made once when the module is first imported
BOOT_ID: str = uuid.uuid4().hex[:12]
