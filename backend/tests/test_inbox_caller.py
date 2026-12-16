"""The process-tree peer rules of the person-key claim (core/inbox/caller.py).

The claim itself (core/caller_claim.check_claim) is tested in test_caller_claim.py; here the
two helpers it borrows: a vanished process is no peer, and one address has one spelling.
"""
from __future__ import annotations

import subprocess
import sys
import time

from core.inbox import caller


def test_a_vanished_peer_is_no_peer():
    child = subprocess.Popen([sys.executable, "-c", "pass"])
    child.wait(10)
    time.sleep(0.05)
    assert caller.in_backend_tree(child.pid) == "no_peer"


def test_ipv4_mapped_addresses_match():
    assert caller._norm_ip("::ffff:127.0.0.1") == "127.0.0.1"
    assert caller._norm_ip("127.0.0.1") == "127.0.0.1"
