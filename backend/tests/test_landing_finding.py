"""ship_engine.landing_finding: a repository's range scans read a landing's own commits.

Real git, a real grant and a real scan process, through a session worktree's ``land`` and a
Hive run's ``land``: a finding refuses the landing with no ref moved and stops nobody else; a
clean landing, a scan that cannot run and a branch SHIP does not push land as before.
"""
import asyncio
from pathlib import Path

import pytest

from core import caller_identity, hive_return, ship_engine, ship_policy
from scripts import session_worktree as sw
from tests.test_hive_return import (  # noqa: F401  (world and what it needs are fixtures)
    DID, URL, _commit, _git_world, _hive_bundle, _no_network, _rewrites, git, world)

WORD = "zz-made-up-" + "codename"
SCAN = '''import subprocess, sys
log = subprocess.run(["git", "log", "-p", "-U0", "--format=%B", sys.argv[1]], capture_output=True, text=True)
if log.returncode:
    sys.exit(2)
hit = [l for l in log.stdout.splitlines() if "zz-made-up-" + "codename" in l]
print("made-up-name fp 0123456789abcdef" if hit else "clean")
sys.exit(1 if hit else 0)
'''


@pytest.fixture
def main(world, monkeypatch):  # noqa: F811
    data = world["tmp"] / "appdata"
    data.mkdir()
    monkeypatch.setattr("config.get_app_data_dir", lambda: data)
    for k in ("SWARMAI_MODE", "SWARM_APP_SESSION_ID", "SWARM_TURN_ID", "GIT_REFLOG_ACTION"):
        monkeypatch.delenv(k, raising=False)
    return world["host"]


def _setup(main: Path, scans: str = '"python scan.py {origin}..HEAD"', grant: bool = True) -> None:
    _commit(main, "scan.py", SCAN, "scan")
    _commit(main, ".swarmai/pipeline.toml", f'[ship]\nscans = ["whole-tree-scan-not-here", {scans}]\n', "ship")
    git(main, "push", "-q", "origin", "main")
    if grant:
        ship_policy.set_grant(caller_identity.PERSON, main, "auto", "main", expect=ship_policy.grant_url(main))


def _session(main: Path, text: str, msg: str = "a change") -> dict:
    wt = Path(sw.create(str(main), "fix")["path"])
    _commit(wt, "new.txt", text, msg)
    return sw.land(str(wt))


@pytest.mark.parametrize("text, msg", [(f"about {WORD}\n", "a change"), ("plain\n", f"for {WORD}")])
def test_a_finding_refuses_a_session_landing(main, text, msg):
    _setup(main)
    before = git(main, "rev-parse", "main")
    with pytest.raises(sw.Refused, match="made-up-name fp 0123456789abcdef") as err:
        _session(main, text, msg)
    assert git(main, "rev-parse", "main") == before and WORD not in str(err.value)


@pytest.mark.parametrize("scans, grant, text", [
    ('"python scan.py {origin}..HEAD"', True, "plain\n"),            # clean
    ('"python scan.py no-such..range {origin}"', True, WORD + "\n"),  # cannot run: SHIP decides later
    ('"python scan.py {origin}..HEAD"', False, WORD + "\n"),         # SHIP does not push here
])
def test_these_land_as_before(main, scans, grant, text):
    _setup(main, scans, grant)
    assert _session(main, text)["landed"]


def test_a_finding_in_an_unpushed_landing_below_is_not_this_authors(main):
    _setup(main)
    _commit(main, "below.txt", WORD + "\n", "somebody else's")
    assert _session(main, "plain\n")["landed"]


def test_a_finding_refuses_a_hive_runs_landing(main, world, monkeypatch):  # noqa: F811
    _setup(main)
    _no_network(monkeypatch, world)
    git(world["hive"], "pull", "-q", str(main), "main")
    _commit(world["hive"], "new.txt", WORD + "\n", "the Hive's words")
    _hive_bundle(world)
    st = asyncio.run(hive_return.prepare(DID, URL))
    before = git(main, "rev-parse", "main")
    with pytest.raises(hive_return.ReturnError, match="made-up-name fp"):
        hive_return.land(DID, st["key"], st["tip"], summary="a change")
    assert git(main, "rev-parse", "main") == before
