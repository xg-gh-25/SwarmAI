"""swarm_run.lead caches a failed read too (design docs/design/2026-11-30-every-turn-weight.md
§2.3 ②, I11).

A lead run whose audit log cannot be read used to be parsed again on every call (6 times a
turn, plus the background polls), with a warning each time. Both failure paths -- the
engine load raising, and ``load_engine`` returning None -- are now cached under the
existing stamp (the events and contract files' stat), so a damaged log is parsed and
warned about once per version of its files and read again once they change.
"""
from __future__ import annotations

import logging

import pytest

from core import pipeline_human, swarm_run

RUN = "run_0123456789ab"


@pytest.fixture
def stamped(monkeypatch, tmp_path):
    """lead() with a controllable stamp, a workspace of its own and a counting
    load_engine."""
    stamp = {"value": (1, 100, 1)}
    calls = {"n": 0}
    (tmp_path / "Projects").mkdir()
    monkeypatch.setattr(pipeline_human, "_workspace", lambda: tmp_path)
    monkeypatch.setattr(swarm_run, "_CACHE", {})
    monkeypatch.setattr(swarm_run, "_WARNED", {})
    monkeypatch.setattr(swarm_run, "_stamp", lambda run_id: stamp["value"])

    def use(behaviour):
        def load(run_id):
            calls["n"] += 1
            return behaviour(run_id)
        monkeypatch.setattr(pipeline_human, "load_engine", load)
    return stamp, calls, use


def _raise(run_id):
    raise ValueError("damaged log")


def test_i11_exception_path_is_parsed_once_per_stamp(stamped, caplog):
    stamp, calls, use = stamped
    use(_raise)
    with caplog.at_level(logging.WARNING, logger="core.swarm_run"):
        results = [swarm_run.lead(RUN) for _ in range(6)]
    assert results == [None] * 6
    assert calls["n"] == 1
    warnings = [r for r in caplog.records if "unreadable" in r.getMessage()]
    assert len(warnings) == 1


def test_i11_none_path_is_parsed_once_per_stamp(stamped):
    stamp, calls, use = stamped
    use(lambda run_id: None)
    assert [swarm_run.lead(RUN) for _ in range(6)] == [None] * 6
    assert calls["n"] == 1


class _Engine:
    project = "Lib"

    def owner_session(self):
        return "s-owner1"

    def projection(self):
        return {"status": "active", "stage": "build"}


def test_i11_a_changed_log_is_read_again(stamped, caplog):
    stamp, calls, use = stamped
    use(_raise)
    assert swarm_run.lead(RUN) is None and swarm_run.lead(RUN) is None
    assert calls["n"] == 1
    stamp["value"] = (2, 120, 1)                     # the log was written: a new stamp
    use(lambda run_id: _Engine())
    found = swarm_run.lead(RUN)
    assert found is not None and (found.project, found.owner, found.stage) == ("Lib", "s-owner1", "build")
    assert calls["n"] == 2
    assert swarm_run.lead(RUN) is found               # and the good read is cached as before
    assert calls["n"] == 2
    stamp["value"] = (3, 130, 1)
    use(lambda run_id: None)
    assert swarm_run.lead(RUN) is None and swarm_run.lead(RUN) is None
    assert calls["n"] == 3


def test_a_failure_while_the_run_dir_was_away_is_read_again(stamped, tmp_path):
    """load_engine also finds the run's directory (Projects/*/.artifacts/runs/<run>):
    a failure while that directory was missing, doubled or moved is not kept once it is
    back, although the audit files' stamp did not change (review run_c513afe4)."""
    stamp, calls, use = stamped
    use(_raise)
    assert swarm_run.lead(RUN) is None and swarm_run.lead(RUN) is None
    assert calls["n"] == 1                                    # cached while nothing moved
    run_dir = tmp_path / "Projects" / "Lib" / ".artifacts" / "runs" / RUN
    run_dir.mkdir(parents=True)                               # the directory is back
    use(lambda run_id: _Engine())
    found = swarm_run.lead(RUN)
    assert found is not None and found.owner == "s-owner1"
    assert calls["n"] == 2
    # doubled for a moment (a copy in progress): the failure then is not kept either
    stamp["value"] = (4, 140, 1)
    copy = tmp_path / "Projects" / "Lib2" / ".artifacts" / "runs" / RUN
    copy.mkdir(parents=True)
    use(_raise)
    assert swarm_run.lead(RUN) is None
    assert calls["n"] == 3
    copy.rmdir()
    use(lambda run_id: _Engine())
    assert swarm_run.lead(RUN) is not None
    assert calls["n"] == 4


def test_a_failure_is_kept_at_most_the_ttl_and_warned_once_per_stamp(stamped, caplog,
                                                                     monkeypatch):
    """A cause no stamp sees (the run directory moved away and back during the read)
    cannot pin None past FAILURE_TTL_S, well below the Conductor's orphan limit; the
    re-reads after expiry do not warn again for the same stamp (review run_c513afe4)."""
    from core import swarm_run_conductor
    assert swarm_run.FAILURE_TTL_S < swarm_run_conductor.ORPHAN_AFTER_S
    stamp, calls, use = stamped
    use(_raise)
    monkeypatch.setattr(swarm_run, "FAILURE_TTL_S", 0.0)
    with caplog.at_level(logging.WARNING, logger="core.swarm_run"):
        assert [swarm_run.lead(RUN) for _ in range(3)] == [None] * 3
        assert calls["n"] == 3                        # expired at once: read each time
        use(lambda run_id: _Engine())
        assert swarm_run.lead(RUN) is not None        # recovered without a log change
    assert len([r for r in caplog.records if "unreadable" in r.getMessage()]) == 1


def test_a_run_dir_that_moves_during_the_failed_read_is_not_kept(stamped, tmp_path):
    stamp, calls, use = stamped
    run_dir = tmp_path / "Projects" / "Lib" / ".artifacts" / "runs" / RUN

    def appears_then_fails(run_id):
        run_dir.mkdir(parents=True)                   # the directory came back meanwhile
        raise ValueError("0 directories")
    use(appears_then_fails)
    assert swarm_run.lead(RUN) is None
    use(lambda run_id: _Engine())
    assert swarm_run.lead(RUN) is not None            # not kept: read again at once
    assert calls["n"] == 2


def test_a_run_dir_moved_away_during_the_read_and_put_back_is_read_again(stamped, tmp_path):
    """The directory is there before the read, moved away while the load fails and put
    back right after: keyed on the state before the read the failure would look
    unchanged and be kept, so a failure whose directory moved during the read is not
    kept at all (review run_c513afe4)."""
    stamp, calls, use = stamped
    run_dir = tmp_path / "Projects" / "Lib" / ".artifacts" / "runs" / RUN
    run_dir.mkdir(parents=True)
    away = tmp_path / "away"

    def moved_away(run_id):
        run_dir.rename(away)
        raise ValueError("0 directories")
    use(moved_away)
    assert swarm_run.lead(RUN) is None
    away.rename(run_dir)                              # put back as it was (same inode)
    use(lambda run_id: _Engine())
    assert swarm_run.lead(RUN) is not None
    assert calls["n"] == 2


def test_a_new_failure_after_a_recovery_warns_again(stamped, caplog):
    stamp, calls, use = stamped
    with caplog.at_level(logging.WARNING, logger="core.swarm_run"):
        use(_raise)
        swarm_run.FAILURE_TTL_S, ttl = 0.0, swarm_run.FAILURE_TTL_S
        try:
            assert swarm_run.lead(RUN) is None and swarm_run.lead(RUN) is None
            use(lambda run_id: _Engine())
            assert swarm_run.lead(RUN) is not None    # recovered, same stamp
            swarm_run._CACHE.clear()                  # the next read is a fresh one
            use(_raise)
            assert swarm_run.lead(RUN) is None        # a new failure episode
        finally:
            swarm_run.FAILURE_TTL_S = ttl
    assert len([r for r in caplog.records if "unreadable" in r.getMessage()]) == 2
