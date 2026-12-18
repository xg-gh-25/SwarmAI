"""Interrupted Hive claims are released by the daemon's boot, not by a timeout (hive/claims).

Questions, each on a temporary store with every column the migrations give hive_instances:

- At the daemon's start, is every claim ('updating', 'restarting', 'deleting') of another boot,
  and of none (a daemon from before the column), released at once, with the statuses and
  messages the age-based release wrote?
- Is a claim of this boot kept however old: at start, in a hive_idle round, when the list is read?
- Does every writer of a claim record this boot?
- Is a start release that failed tried again by the hive_idle round, and only until it succeeds?
- Does migration v33 add the column to an existing store without touching its rows?
"""
from __future__ import annotations

import asyncio
import re
import sqlite3
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from core.boot_id import BOOT_ID
from hive import claims
from tests import _ssh_machine_store as store

OTHER = "b0a0d0e0f000"            # a boot id of a daemon that is gone


@pytest.fixture
def db(tmp_path, monkeypatch):
    path = store.make(tmp_path, monkeypatch)
    monkeypatch.setattr(claims, "_RELEASED", {"done": False})     # this test's process start
    return path


def _row(db: Path, hid: str) -> tuple:
    with sqlite3.connect(db) as c:
        return c.execute("SELECT status, error_message, claim_boot FROM hive_instances WHERE id = ?",
                         (hid,)).fetchone()


def _claimed(db: Path, hid: str, status: str, boot, message=None, age: str = "-3 days",
             carrier: str = "ec2") -> None:
    extra = {"carrier_config": store.ssh_config(28400 + len(hid))} if carrier == "ssh" else {}
    store.add(db, hid, f"hive-{hid}", carrier=carrier, status=status, claim_boot=boot,
              error_message=message, **extra)
    with sqlite3.connect(db) as c:
        c.execute("UPDATE hive_instances SET updated_at = datetime('now', ?) WHERE id = ?", (age, hid))


def test_start_releases_claims_of_other_boots(db):
    _claimed(db, "u-old", "updating", OTHER)
    _claimed(db, "u-none", "updating", None, age="-1 minute")        # a daemon from before v33
    _claimed(db, "r-old", "restarting", OTHER, message="kept as it was", carrier="ssh")
    _claimed(db, "r-none", "restarting", None, carrier="ssh")
    _claimed(db, "d-old", "deleting", OTHER, message="Disks saved as snapshots snap-9; deleting the old instance...")
    _claimed(db, "d-none", "deleting", None)
    _claimed(db, "run", "running", OTHER)
    _claimed(db, "err", "error", None, message="Start failed")

    assert asyncio.run(claims.release_at_start(db)) == 6

    interrupted = ("Update interrupted (SwarmAI stopped during it); the Hive's version is unknown, "
                   "check it before updating again.")
    assert _row(db, "u-old")[:2] == ("running", interrupted)
    assert _row(db, "u-none")[:2] == ("running", interrupted), "a claim without a boot id is another boot's"
    assert _row(db, "r-old")[:2] == ("running", "kept as it was")
    assert _row(db, "r-none")[:2] == ("running", None)
    assert _row(db, "d-old")[:2] == ("error", "Interrupted (SwarmAI stopped during it). Last step: "
                                              "Disks saved as snapshots snap-9; deleting the old instance...")
    assert _row(db, "d-none")[:2] == ("error", "Interrupted (SwarmAI stopped during it). Last step: not recorded")
    assert _row(db, "run")[:2] == ("running", None)
    assert _row(db, "err")[:2] == ("error", "Start failed")
    with sqlite3.connect(db) as c:          # each release is a change of the row, dated now
        fresh = c.execute("SELECT COUNT(*) FROM hive_instances WHERE id IN "
                          "('u-old', 'r-old', 'd-old') AND updated_at > datetime('now', '-1 minute')").fetchone()[0]
    assert fresh == 3


def test_claims_of_this_boot_are_kept_however_old(db, monkeypatch):
    """However old its updated_at, a claim of this process is left by the start's release, by the
    hive_idle round and by reading the Hive list."""
    from core import hive_idle
    from routers import hive as route
    for hid, status in (("u", "updating"), ("r", "restarting"), ("d", "deleting")):
        _claimed(db, hid, status, BOOT_ID, message="step 2 of 3", age="-30 days",
                 carrier="ssh" if status == "restarting" else "ec2")
    before = {hid: _row(db, hid) for hid in ("u", "r", "d")}

    assert asyncio.run(claims.release_at_start(db)) == 0
    monkeypatch.setattr(claims, "_RELEASED", {"done": False})     # as if the start's had failed
    assert asyncio.run(hive_idle._release_interrupted_claims()) == 0
    asyncio.run(route.list_instances())

    assert {hid: _row(db, hid) for hid in ("u", "r", "d")} == before
    # nothing of the age-based release is left to take them
    from hive import provisioner
    assert not hasattr(provisioner.HiveProvisioner, "release_stale_updates")
    assert not hasattr(provisioner, "UPDATE_STALE_S") and not hasattr(provisioner, "DELETING_STALE_S")


def test_every_claim_writer_records_the_boot_id(db):
    """Each writer of a claim, given a row whose claim_boot is another boot's, leaves this boot's."""
    from hive import ssh_provisioner as sp
    from hive.provisioner import HiveProvisioner
    from routers import hive as route
    prov = HiveProvisioner(db)
    store.add(db, "e1", "hive-e1", claim_boot=OTHER)
    store.add(db, "e2", "hive-e2", claim_boot=OTHER)
    store.add(db, "e3", "hive-e3", status="error", claim_boot=OTHER)
    store.add(db, "e4", "hive-e4", status="error", claim_boot=OTHER)
    store.add(db, "s1", "dev-dsk", carrier="ssh", carrier_config=store.ssh_config(28411), claim_boot=OTHER)
    store.add(db, "s2", "dev-dsk-two", carrier="ssh", carrier_config=store.ssh_config(28412), claim_boot=OTHER)
    store.add(db, "s3", "dev-dsk-three", carrier="ssh", carrier_config=store.ssh_config(28413), claim_boot=OTHER)

    # the EC2 update's claim (the update route, hive_idle's follow and wake, the access rotation)
    asyncio.run(prov.claim_update("e1"))
    assert _row(db, "e1")[0::2] == ("updating", BOOT_ID)

    # a delete's cleanup: 'deleting' through _update_instance, before any AWS step
    seen = {}

    async def resources(session, region, res):
        seen["during"] = _row(db, "e2")
    with patch.object(prov, "_session", new=AsyncMock(return_value=object())), \
         patch.object(prov, "_get_account", new=AsyncMock(return_value={})), \
         patch.object(prov, "_cleanup_resources", new=resources):
        asyncio.run(prov.cleanup("e2"))
    assert seen["during"][0::2] == ("deleting", BOOT_ID)

    # the retry route's claim, and its later steps (_set_retry_state)
    class Prov:
        async def instance_exists(self, iid):
            return False
    ran = []

    async def no_retry(*a):
        ran.append(a)
    with patch.object(route, "_get_provisioner", lambda: Prov()), \
         patch.object(route, "_retry", no_retry), \
         patch.object(route.hive_accounts, "swarmai_account", lambda: None):
        async def go():
            out = await route.retry_instance("e3")
            await asyncio.sleep(0)
            return out
        assert asyncio.run(go()) == {"status": "retrying"}
    assert _row(db, "e3")[0::2] == ("deleting", BOOT_ID) and ran
    asyncio.run(route._set_retry_state("e4", "deleting", "Disks saved as snapshots snap-1; deleting..."))
    assert _row(db, "e4") == ("deleting", "Disks saved as snapshots snap-1; deleting...", BOOT_ID)

    # an SSH machine's update and restart claims, and its generic row write
    asyncio.run(sp.claim_update("s1"))
    assert _row(db, "s1")[0::2] == ("updating", BOOT_ID)
    asyncio.run(sp.claim_restart("s2"))
    assert _row(db, "s2")[0::2] == ("restarting", BOOT_ID)
    asyncio.run(sp._set("s3", status="updating"))
    assert _row(db, "s3")[0::2] == ("updating", BOOT_ID)

    # the generic EC2 row write with a claiming status, and a write that claims nothing
    asyncio.run(prov._update_instance("e1", status="deleting"))
    assert _row(db, "e1")[0::2] == ("deleting", BOOT_ID)
    with sqlite3.connect(db) as c:
        c.execute("UPDATE hive_instances SET claim_boot = ? WHERE id = 'e1'", (OTHER,))
    asyncio.run(prov._update_instance("e1", status="running"))
    assert _row(db, "e1")[0::2] == ("running", OTHER), "only a claim records the boot"


def test_main_reports_the_boot_id_claims_record():
    import main
    assert main._boot_id == BOOT_ID


#: an SQL write that puts a claiming status into a row
_CLAIM_SQL = re.compile(r"""SET\s+status\s*=\s*'(updating|restarting|deleting)'""")


def test_no_sql_write_claims_a_row_without_the_boot_id():
    """Every SQL text of the backend that sets a claiming status names claim_boot in the same
    statement; the writers that take a status argument go through claims.boot_fields (the
    behaviour test above)."""
    root = Path(__file__).resolve().parents[1]
    missing = []
    for path in sorted(root.rglob("*.py")):
        rel = path.relative_to(root).as_posix()
        if rel.startswith(("tests/", ".venv/")) or "/site-packages/" in rel:
            continue
        text = path.read_text(encoding="utf-8", errors="replace")
        for m in _CLAIM_SQL.finditer(text):
            statement = text[m.start():m.start() + 200]
            if "claim_boot" not in statement:
                missing.append(f"{rel}:{text.count(chr(10), 0, m.start()) + 1}")
    assert missing == []


def test_failed_start_release_is_retried_by_the_round(db, monkeypatch):
    """The start's release could not write the store: startup goes on, and the next hive_idle
    round releases; after that success the round releases nothing more."""
    from core import hive_idle
    real = claims.release_other_boots
    calls = []

    async def flaky(path, boot=BOOT_ID):
        calls.append(path)
        if len(calls) == 1:
            raise sqlite3.OperationalError("database is locked")
        return await real(path, boot)
    monkeypatch.setattr(claims, "release_other_boots", flaky)
    _claimed(db, "u1", "updating", OTHER)

    assert asyncio.run(claims.release_at_start(db)) == 0          # never raises
    assert _row(db, "u1")[0] == "updating"
    assert asyncio.run(hive_idle._release_interrupted_claims()) == 1
    assert _row(db, "u1")[0] == "running"

    _claimed(db, "u2", "updating", OTHER)
    assert asyncio.run(hive_idle._release_interrupted_claims()) == 0
    assert len(calls) == 2, "after one success the round does not release again"


def test_migration_v33_adds_claim_boot_and_keeps_rows(tmp_path):
    from database.sqlite import CURRENT_SCHEMA_VERSION, SQLiteDatabase, close_all_pools

    def init(path: Path) -> None:
        async def go():
            await SQLiteDatabase(db_path=str(path)).initialize()
            await close_all_pools()
        asyncio.run(go())

    path = tmp_path / "m.db"
    init(path)
    with sqlite3.connect(path) as c:
        c.execute("INSERT INTO hive_accounts (id, account_id, created_at) VALUES ('a', '1', 'now')")
        for iid, status in (("h1", "running"), ("h2", "updating")):
            c.execute("INSERT INTO hive_instances (id, name, account_ref, status, version, created_at, "
                      "updated_at) VALUES (?, ?, 'a', ?, '2.5.5', 'c', 'u')", (iid, iid, status))
        # a store written before v33: no column, user_version 32
        c.execute("ALTER TABLE hive_instances DROP COLUMN claim_boot")
        c.execute("PRAGMA user_version = 32")
        before = c.execute("SELECT * FROM hive_instances ORDER BY id").fetchall()
    init(path)
    with sqlite3.connect(path) as c:
        cols = {r[1]: r for r in c.execute("PRAGMA table_info(hive_instances)")}
        assert cols["claim_boot"][2] == "TEXT" and cols["claim_boot"][3] == 0 and cols["claim_boot"][4] is None
        assert c.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION >= 33
        names = [r[1] for r in c.execute("PRAGMA table_info(hive_instances)")]
        rows = c.execute("SELECT * FROM hive_instances ORDER BY id").fetchall()
        assert [r[names.index("claim_boot")] for r in rows] == [None, None]
        assert [tuple(v for n, v in zip(names, r) if n != "claim_boot") for r in rows] == before

    # a store without the table (nothing to add to) still reaches v33
    bare = tmp_path / "bare.db"
    init(bare)
    with sqlite3.connect(bare) as c:
        c.execute("DROP TABLE hive_access")
        c.execute("DROP TABLE hive_instances")
        c.execute("PRAGMA user_version = 32")
    init(bare)
    with sqlite3.connect(bare) as c:
        assert c.execute("PRAGMA user_version").fetchone()[0] == CURRENT_SCHEMA_VERSION
        assert c.execute("SELECT name FROM sqlite_master WHERE name = 'hive_instances'").fetchone() is None


def _store_down(monkeypatch, times: int = 1):
    """The next *times* connections to the store fail (it did not answer), then it answers."""
    import aiosqlite
    real = aiosqlite.connect
    left = {"n": times}

    def connect(*a, **k):
        if left["n"] > 0:
            left["n"] -= 1
            raise sqlite3.OperationalError("database is locked")
        return real(*a, **k)
    monkeypatch.setattr(aiosqlite, "connect", connect)


def test_an_end_the_store_did_not_take_is_written_by_the_next_round(db, monkeypatch):
    """The work under a claim of this boot ended, but writing that end failed: the claim is not
    left until the next start, the next hive_idle round writes the end the work decided."""
    from core import hive_idle
    from hive import ssh_provisioner as sp
    from hive.provisioner import HiveProvisioner
    monkeypatch.setattr(claims, "_RELEASED", {"done": True})
    monkeypatch.setattr(claims, "_FAILED_ENDS", {})
    store.add(db, "s1", "dev-dsk", carrier="ssh", carrier_config=store.ssh_config(28411))
    store.add(db, "e1", "hive-e1")
    asyncio.run(sp.claim_restart("s1"))
    asyncio.run(HiveProvisioner(db).claim_update("e1"))

    _store_down(monkeypatch)
    with pytest.raises(sqlite3.OperationalError):
        asyncio.run(sp.release_restart_claim("s1"))
    _store_down(monkeypatch)
    with pytest.raises(sqlite3.OperationalError):
        asyncio.run(HiveProvisioner(db)._update_instance("e1", status="running", error_message="Update failed: X"))
    assert _row(db, "s1")[0] == "restarting" and _row(db, "e1")[0] == "updating"

    assert asyncio.run(hive_idle._release_interrupted_claims()) == 2
    assert _row(db, "s1")[:2] == ("running", None)
    assert _row(db, "e1")[:2] == ("running", "Update failed: X")
    assert claims._FAILED_ENDS == {}


def test_a_kept_end_never_ends_a_later_claim_or_a_row_out_of_its_claim(db, monkeypatch):
    from core import hive_idle
    from hive.provisioner import HiveProvisioner
    monkeypatch.setattr(claims, "_RELEASED", {"done": True})
    monkeypatch.setattr(claims, "_FAILED_ENDS", {})
    prov = HiveProvisioner(db)
    store.add(db, "e1", "hive-e1")
    store.add(db, "e2", "hive-e2")
    for hid in ("e1", "e2"):
        asyncio.run(prov.claim_update(hid))
        _store_down(monkeypatch)
        with pytest.raises(sqlite3.OperationalError):
            asyncio.run(prov._update_instance(hid, status="running", error_message="kept"))
    # e1: another write ended the claim, and a new update claimed it again
    with sqlite3.connect(db) as c:
        c.execute("UPDATE hive_instances SET status = 'running' WHERE id IN ('e1', 'e2')")
    asyncio.run(prov.claim_update("e1"))
    # e2: it left its claim and stays out of one ('stopped')
    with sqlite3.connect(db) as c:
        c.execute("UPDATE hive_instances SET status = 'stopped' WHERE id = 'e2'")
    assert asyncio.run(hive_idle._release_interrupted_claims()) == 0
    assert _row(db, "e1")[:2] == ("updating", None), "the new claim's update still runs"
    assert _row(db, "e2")[0] == "stopped"
    assert claims._FAILED_ENDS == {}


def test_a_refused_claim_keeps_the_end_of_the_claim_the_row_is_still_in(db, monkeypatch):
    from hive.provisioner import HiveProvisioner
    monkeypatch.setattr(claims, "_FAILED_ENDS", {})
    prov = HiveProvisioner(db)
    store.add(db, "e1", "hive-e1")
    asyncio.run(prov.claim_update("e1"))
    _store_down(monkeypatch)
    with pytest.raises(sqlite3.OperationalError):
        asyncio.run(prov._update_instance("e1", status="running"))
    with pytest.raises(RuntimeError):
        asyncio.run(prov.claim_update("e1"))                 # the person's Update: refused
    assert claims._FAILED_ENDS == {"e1": {"status": "running"}}


def _lock_sh(path: Path) -> str:
    from hive.provisioner import UPDATE_LOCK_PATH, UPDATE_LOCK_SH
    return "set -euo pipefail\n" + UPDATE_LOCK_SH.replace(UPDATE_LOCK_PATH, str(path)) + "\necho locked\n"


@pytest.mark.skipif(__import__("shutil").which("flock") is None, reason="flock(1) is not installed here")
def test_a_second_update_script_stops_while_one_runs_on_the_hive(tmp_path):
    """An update sent while the SSM script of the one a stopped SwarmAI sent still runs on the
    Hive stops before it touches anything."""
    import subprocess
    lock = tmp_path / "update.lock"
    assert subprocess.run(["bash", "-c", _lock_sh(lock)], capture_output=True, text=True).stdout == "locked\n"
    from core import process_group
    holder = process_group.spawn(["flock", str(lock), "sleep", "30"])   # flock and its sleep
    try:
        for _ in range(100):                      # the holder has the lock
            if subprocess.run(["flock", "-n", str(lock), "true"]).returncode != 0:
                break
            __import__("time").sleep(0.05)
        second = subprocess.run(["bash", "-c", _lock_sh(lock)], capture_output=True, text=True)
    finally:
        process_group.kill_group(holder, grace=0)
    assert second.returncode == 1 and "locked" not in second.stdout
    assert second.stdout.startswith("ERROR: another update or Caddy change is still running on this Hive")


def test_the_update_script_takes_the_lock_before_it_touches_anything():
    from hive.provisioner import UPDATE_LOCK_SH
    from tests.test_tree_sitter_bundle_setup import _update_script
    script = _update_script()
    at = script.index(UPDATE_LOCK_SH)
    assert at < script.index("rsync -a --delete") and at < script.index("UPDATE_ARMED=1")
    assert at < script.index("=== Updating to v")


def test_every_script_that_edits_the_caddyfile_takes_the_same_lock_first():
    """The origin guard (apply, remove) and the access list edit the Caddyfile the update also
    edits: each holds the Hive's script lock before its first change."""
    from unittest.mock import MagicMock
    from hive import user_data as ud
    from hive.provisioner import UPDATE_LOCK_SH, HiveProvisioner, _origin_guard_script
    p = HiveProvisioner(Path("/tmp/x.db"))
    session = MagicMock()
    ssm = session.client.return_value
    ssm.send_command.return_value = {"Command": {"CommandId": "c-1"}}
    ssm.get_command_invocation.return_value = {"Status": "Success", "StandardOutputContent": ""}
    with patch.object(p, "_get_instance", new=AsyncMock(return_value={
            "name": "h", "account_ref": "a", "region": "us-east-1", "ec2_instance_id": "i-1"})), \
         patch.object(p, "_get_account", new=AsyncMock(return_value={})), \
         patch.object(p, "_session", new=AsyncMock(return_value=session)):
        asyncio.run(p.update_caddyfile("h1", [{"path": "/api/x"}]))
    sent = [ssm.send_command.call_args.kwargs["Parameters"]["commands"][0]]
    scripts = {"apply": _origin_guard_script("apply", "A" * 43),
               "remove": _origin_guard_script("remove", None),
               "access": ud.access_apply_sh([("host", "$2a$14$" + "a" * 53)], "host"),
               "routes": sent[0]}
    for name, script in scripts.items():
        at = script.index(UPDATE_LOCK_SH)
        first_change = min(i for i in (script.find("cp "), script.find("mv "), script.find("ACCESS_LIST="))
                           if i >= 0)
        assert at < first_change, name


def test_a_later_status_write_drops_the_kept_end_before_a_new_claim_can_meet_it(db, monkeypatch):
    """A kept end, then the row written running by this process after all: the end is dropped
    at once (pinned on the kept-ends map: a claim made after it drops it too, through
    ``claims.claimed``), so a new claim made before the round never meets it."""
    from core import hive_idle
    from hive.provisioner import HiveProvisioner
    monkeypatch.setattr(claims, "_RELEASED", {"done": True})
    monkeypatch.setattr(claims, "_FAILED_ENDS", {})
    prov = HiveProvisioner(db)
    store.add(db, "e1", "hive-e1")
    asyncio.run(prov.claim_update("e1"))
    _store_down(monkeypatch)
    with pytest.raises(sqlite3.OperationalError):
        asyncio.run(prov._update_instance("e1", status="running", error_message="kept"))
    asyncio.run(prov._update_instance("e1", status="running", error_message="written after all"))
    assert claims._FAILED_ENDS == {}
    asyncio.run(prov.claim_update("e1"))
    assert asyncio.run(hive_idle._release_interrupted_claims()) == 0
    assert _row(db, "e1")[0] == "updating"


def test_each_give_back_drops_the_kept_end_it_writes(db, monkeypatch):
    """The give-backs that end a claim with their own SQL (an SSH update's and restart's,
    hive_idle's update give-back) drop a kept end of their row once they commit."""
    from core import hive_idle
    from hive import ssh_provisioner as sp
    monkeypatch.setattr(claims, "_FAILED_ENDS", {})
    store.add(db, "s1", "dev-dsk", carrier="ssh", carrier_config=store.ssh_config(28411))
    store.add(db, "e1", "hive-e1")
    for hid, claim, give_back in (("s1", sp.claim_update, sp.release_update_claim),
                                  ("s1", sp.claim_restart, sp.release_restart_claim),
                                  ("e1", None, hive_idle._release_update_claim)):
        if claim is not None:
            asyncio.run(claim(hid))
        else:
            with sqlite3.connect(db) as c:
                c.execute("UPDATE hive_instances SET status = 'updating', claim_boot = ? WHERE id = ?",
                          (BOOT_ID, hid))
        claims._FAILED_ENDS[hid] = {"status": "running", "error_message": "an older end"}
        asyncio.run(give_back(hid))
        assert hid not in claims._FAILED_ENDS, give_back.__name__
        assert _row(db, hid)[0] == "running"


def test_a_lifecycle_step_of_another_boot_ends_in_error_and_this_boots_is_kept(db):
    """A deploy queued or running, an install, an EC2 stop or start: a stopped SwarmAI's
    leaves the row in 'error' naming the step (Retry and Start take it); this boot's runs on."""
    for status in claims.TRANSIENT:
        _claimed(db, f"x-{status}", status, OTHER)
        _claimed(db, f"n-{status}", status, None)
        _claimed(db, f"m-{status}", status, BOOT_ID)
    assert asyncio.run(claims.release_at_start(db)) == 2 * len(claims.TRANSIENT)
    for status in claims.TRANSIENT:
        for hid in (f"x-{status}", f"n-{status}"):
            assert _row(db, hid)[:2] == (
                "error", f"Interrupted (SwarmAI stopped while the Hive was {status}); "
                         "retry it or start it again")
        assert _row(db, f"m-{status}")[0] == status


def test_every_lifecycle_claim_records_this_boot(db):
    from hive.provisioner import HiveProvisioner
    prov = HiveProvisioner(db)
    store.add(db, "s1", "hive-s1", status="running", claim_boot=OTHER)
    asyncio.run(prov.claim_stop("s1"))
    assert _row(db, "s1")[::2] == ("stopping", BOOT_ID)
    store.add(db, "s2", "hive-s2", status="stopped", claim_boot=OTHER)
    with patch.object(prov, "_get_instance", new_callable=AsyncMock, side_effect=ValueError("x")), \
            patch.object(prov, "_update_instance", new_callable=AsyncMock):
        with pytest.raises(ValueError):
            asyncio.run(prov.start("s2"))
    assert _row(db, "s2")[::2] == ("starting", BOOT_ID)
    store.add(db, "p1", "hive-p1", status="pending", claim_boot=OTHER)
    with patch.object(prov, "_get_instance", new_callable=AsyncMock, side_effect=ValueError("x")), \
            patch.object(prov, "_update_instance", new_callable=AsyncMock), \
            patch.object(prov, "_cleanup", new_callable=AsyncMock, create=True):
        try:
            asyncio.run(prov.deploy("p1"))
        except Exception:  # noqa: BLE001 — only the claim it wrote matters here
            pass
    assert _row(db, "p1")[::2] == ("provisioning", BOOT_ID)
