"""scripts/mutation_check: caught / missed / anchor / timeout, the file always comes
back, a red baseline mutates nothing, a leftover backup blocks until --restore, and a
stop signal or an exception mid-run restores the file (the recovery path runs, AGENT
R28), even when a second signal lands while the file is being put back."""
from __future__ import annotations

import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest

from scripts import mutation_check as mc

FIX = "def add(a, b):\n    return a + b\n"
# the "test": exit 1 unless add(2, 3) == 5
TEST = [sys.executable, "-c", "import sys; sys.path.insert(0, '.'); import calc; sys.exit(0 if calc.add(2, 3) == 5 else 1)"]


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "calc.py").write_text(FIX)
    return tmp_path


def _spec(tmp: Path, muts: list[dict]) -> Path:
    p = tmp / "spec.json"
    p.write_text(json.dumps(muts))
    return p


def test_a_mutation_the_test_sees_is_caught_and_one_it_does_not_is_missed(repo):
    out = mc.check([
        {"file": "calc.py", "name": "drop the fix", "old": "return a + b", "new": "return a - b"},
        {"file": "calc.py", "name": "harmless", "old": "def add(a, b):", "new": "def add(a, b):  # noop"},
    ], TEST, repo, timeout=60, baseline=True)
    assert [m["status"] for m in out["mutations"]] == ["caught", "missed"]
    assert out["ok"] is False and out["caught"] == 1 and out["missed"] == 1
    assert (repo / "calc.py").read_text() == FIX
    assert not (repo / "calc.py.mutation-backup").exists()
    assert Path(out["mutations"][0]["log"]).is_file()


def test_an_anchor_that_is_not_exactly_once_changes_nothing(repo):
    out = mc.check([{"file": "calc.py", "old": "a", "new": "z"}], TEST, repo, timeout=60, baseline=False)
    assert out["mutations"][0]["status"] == "anchor" and out["mutations"][0]["anchor_count"] > 1
    assert out["ok"] is False
    assert (repo / "calc.py").read_text() == FIX


def test_a_red_baseline_mutates_nothing(repo):
    (repo / "calc.py").write_text(FIX.replace("a + b", "a * b"))
    out = mc.check([{"file": "calc.py", "old": "a * b", "new": "a - b"}], TEST, repo, timeout=60, baseline=True)
    assert out["ok"] is False and "baseline" in out["error"]
    assert out["mutations"] == []


def test_a_leftover_backup_blocks_the_file_until_restore(repo, capsys):
    (repo / "calc.py.mutation-backup").write_text(FIX)
    (repo / "calc.py").write_text("broken by a killed run\n")
    out = mc.check([{"file": "calc.py", "old": "x", "new": "y"}], TEST, repo, timeout=60, baseline=False)
    assert out["ok"] is False and out["files"] == [str((repo / "calc.py").resolve())]
    assert (repo / "calc.py").read_text() == "broken by a killed run\n"
    # the CLI refuses to start too, exits 1 and names the way out
    spec = _spec(repo, [{"file": "calc.py", "old": "x", "new": "y"}])
    assert mc.main([str(spec), "--cwd", str(repo), "--no-baseline", "--", *TEST]) == 1
    refused = json.loads(capsys.readouterr().out)
    assert refused["ok"] is False and "--restore" in refused["error"]
    assert (repo / "calc.py").read_text() == "broken by a killed run\n"
    assert mc.main(["--restore", "calc.py", "--cwd", str(repo)]) == 0
    restored = json.loads(capsys.readouterr().out)
    assert (repo / "calc.py").read_text() == FIX
    assert not (repo / "calc.py.mutation-backup").exists()
    # the bytes --restore replaced are kept, never destroyed (they may be the user's edits)
    kept = repo / "calc.py.mutation-replaced"
    assert restored["replaced_kept"] == [str(kept.resolve())]
    assert kept.read_text() == "broken by a killed run\n"


def test_restore_over_an_unchanged_file_keeps_no_copy(repo):
    (repo / "calc.py.mutation-backup").write_text(FIX)
    out = mc.restore([(repo / "calc.py").resolve()])
    assert out["replaced_kept"] == [] and (repo / "calc.py").read_text() == FIX
    assert not (repo / "calc.py.mutation-replaced").exists()


def test_a_file_another_run_holds_is_left_alone(repo):
    # run A applies its own mutation (and holds the backup) after this run's start check,
    # here during this run's baseline: this run must neither take A's mutated file for
    # the original nor touch A's backup
    a_mutated = FIX.replace("def add(a, b):", "def add(a, b):  # run A")
    run_a = [sys.executable, "-c",
             "import pathlib; "
             f"pathlib.Path('calc.py.mutation-backup').write_text({FIX!r}); "
             f"pathlib.Path('calc.py').write_text({a_mutated!r})"]
    out = mc.check([{"file": "calc.py", "old": "return a + b", "new": "return a - b"}],
                   run_a, repo, timeout=60, baseline=True)
    m = out["mutations"][0]
    assert m["status"] == "anchor" and "another run" in m["error"] and out["ok"] is False
    assert (repo / "calc.py").read_text() == a_mutated
    assert (repo / "calc.py.mutation-backup").read_text() == FIX


def test_a_file_that_is_not_utf8_is_matched_as_bytes(repo):
    (repo / "calc.py").write_bytes(b"# caf\xe9\n" + FIX.encode())
    sees = [sys.executable, "-c",
            "import sys; sys.exit(0 if b'a + b' in open('calc.py', 'rb').read() else 1)"]
    out = mc.check([{"file": "calc.py", "old": "return a + b", "new": "return a - b"}],
                   sees, repo, timeout=60, baseline=True)
    assert out["mutations"][0]["status"] == "caught" and out["ok"] is True
    assert (repo / "calc.py").read_bytes() == b"# caf\xe9\n" + FIX.encode()


def test_a_run_at_the_cap_is_a_timeout_not_caught_and_the_file_restored(repo):
    # a killed run says nothing about whether the test sees the mutation: its own
    # status, not counted as caught, and the run is not ok. The hanging command records
    # its pid: after the cap it must be gone, not orphaned
    hang = [sys.executable, "-c",
            "import os, time; open('hang.pid', 'w').write(str(os.getpid())); time.sleep(30)"]
    out = mc.check([{"file": "calc.py", "old": "return a + b", "new": "return a - b"}],
                   hang, repo, timeout=1, baseline=False)
    m = out["mutations"][0]
    assert m["status"] == "timeout" and m["timeout"] is True and m["seconds"] < 15
    assert out["caught"] == 0 and out["timeout"] == 1 and out["ok"] is False
    assert (repo / "calc.py").read_text() == FIX
    assert not (repo / "calc.py.mutation-backup").exists()
    pid = int((repo / "hang.pid").read_text())
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


_SIGNALS = [getattr(signal, n) for n in ("SIGTERM", "SIGINT", "SIGALRM") if hasattr(signal, n)]


@pytest.mark.parametrize("signum", _SIGNALS)
def test_a_stop_signal_mid_run_restores_the_file(repo, tmp_path, signum):
    spec = _spec(tmp_path, [{"file": "calc.py", "old": "return a + b", "new": "return a - b"}])
    before = (repo / "calc.py").read_bytes()
    backend = Path(mc.__file__).resolve().parents[1]
    # the test command records its pid only once the mutation is on disk
    proc = subprocess.Popen(
        [sys.executable, "-m", "scripts.mutation_check", str(spec), "--cwd", str(repo), "--no-baseline",
         "--", sys.executable, "-c",
         "import os, time; open('cmd.pid', 'w').write(str(os.getpid())); time.sleep(30)"],
        cwd=backend, stdout=subprocess.PIPE, text=True,
        # SIGINT at its default: a test process started with it ignored (a background
        # job of a shell) would pass that on, and the checker rightly keeps it ignored
        preexec_fn=lambda: signal.signal(signal.SIGINT, signal.SIG_DFL))
    deadline = time.monotonic() + 20
    while not (repo / "cmd.pid").exists() or not (repo / "cmd.pid").read_text():
        assert time.monotonic() < deadline, "the test command never started"
        time.sleep(0.05)
    assert "a - b" in (repo / "calc.py").read_text()
    proc.send_signal(signum)
    out, _ = proc.communicate(timeout=20)
    assert proc.returncode == 1
    result = json.loads(out)
    assert result["ok"] is False and "restored" in result["error"] and result["files"] == []
    assert (repo / "calc.py").read_bytes() == before
    assert not (repo / "calc.py.mutation-backup").exists()
    # the test command's process group is gone, not left running on the mutated code
    with pytest.raises(ProcessLookupError):
        os.kill(int((repo / "cmd.pid").read_text()), 0)


@pytest.fixture
def stop_handlers():
    old = mc._install_stop_handlers()
    yield
    mc._restore_handlers(old)


def test_a_signal_while_the_file_is_put_back_does_not_stop_the_restore(repo, monkeypatch, stop_handlers):
    # the stop signal lands at the start of the restore write: the restore and the
    # backup removal finish, then the run stops
    real_write = mc._write_newer

    def write(path, data):
        if data == FIX.encode():
            signal.raise_signal(signal.SIGTERM)
        real_write(path, data)

    monkeypatch.setattr(mc, "_write_newer", write)
    with pytest.raises(mc._Terminated):
        mc.check([{"file": "calc.py", "old": "return a + b", "new": "return a - b"}],
                 TEST, repo, timeout=60, baseline=False)
    assert (repo / "calc.py").read_text() == FIX
    assert not (repo / "calc.py.mutation-backup").exists()


def _counting(log: str) -> list[str]:
    """TEST that also appends one line to *log* per run."""
    return [sys.executable, "-c",
            f"import sys; open({log!r}, 'a').write('run\\n'); sys.path.insert(0, '.'); "
            "import calc; sys.exit(0 if calc.add(2, 3) == 5 else 1)"]


def test_a_signal_after_the_run_stops_before_the_next_mutation(repo, monkeypatch, stop_handlers):
    # the stop lands once the first command has exited, before its file is put back:
    # that file is restored, and no second backup or command follows
    real_run = mc._run

    def run(*args):
        out = real_run(*args)
        signal.raise_signal(signal.SIGTERM)
        return out

    monkeypatch.setattr(mc, "_run", run)
    taken = []
    real_take = mc._take_backup
    monkeypatch.setattr(mc, "_take_backup", lambda *a: taken.append(a) or real_take(*a))
    with pytest.raises(mc._Terminated):
        mc.check([{"file": "calc.py", "old": "return a + b", "new": "return a - b"},
                  {"file": "calc.py", "old": "def add", "new": "def sub"}],
                 _counting("runs.txt"), repo, timeout=60, baseline=False)
    assert (repo / "calc.py").read_text() == FIX
    assert not (repo / "calc.py.mutation-backup").exists()
    assert len(taken) == 1 and (repo / "runs.txt").read_text() == "run\n"


def test_a_second_signal_while_the_first_unwinds_changes_nothing(repo, monkeypatch, stop_handlers):
    # first stop during the command, a second one during the restore write: one stop,
    # the file whole again
    hang = [sys.executable, "-c", "import time; time.sleep(30)"]
    real_popen = mc.subprocess.Popen
    real_write = mc._write_newer

    def popen(*a, **k):
        proc = real_popen(*a, **k)
        signal.raise_signal(signal.SIGTERM)  # recorded; acted on inside _run's try
        return proc

    def write(path, data):
        if data == FIX.encode():
            signal.raise_signal(signal.SIGTERM)
        real_write(path, data)

    monkeypatch.setattr(mc.subprocess, "Popen", popen)
    monkeypatch.setattr(mc, "_write_newer", write)
    with pytest.raises(mc._Terminated):
        mc.check([{"file": "calc.py", "old": "return a + b", "new": "return a - b"}],
                 hang, repo, timeout=60, baseline=False)
    assert (repo / "calc.py").read_text() == FIX
    assert not (repo / "calc.py.mutation-backup").exists()


def test_a_stop_while_the_command_starts_kills_it(repo, monkeypatch, stop_handlers):
    started = []
    real_popen = mc.subprocess.Popen

    def popen(*a, **k):
        proc = real_popen(*a, **k)
        started.append(proc.pid)
        signal.raise_signal(signal.SIGTERM)
        return proc

    monkeypatch.setattr(mc.subprocess, "Popen", popen)
    t0 = time.monotonic()
    with pytest.raises(mc._Terminated):
        mc.check([{"file": "calc.py", "old": "return a + b", "new": "return a - b"}],
                 [sys.executable, "-c", "import time; time.sleep(30)"], repo, timeout=60,
                 baseline=False)
    assert time.monotonic() - t0 < 15 and len(started) == 1
    with pytest.raises(ProcessLookupError):
        os.kill(started[0], 0)
    assert (repo / "calc.py").read_text() == FIX


def test_a_stop_before_the_command_starts_runs_nothing(repo, monkeypatch, stop_handlers):
    real_take = mc._take_backup

    def take(*a):
        problem = real_take(*a)
        signal.raise_signal(signal.SIGTERM)
        return problem

    started = []
    real_popen = mc.subprocess.Popen
    monkeypatch.setattr(mc, "_take_backup", take)
    monkeypatch.setattr(mc.subprocess, "Popen", lambda *a, **k: started.append(a) or real_popen(*a, **k))
    with pytest.raises(mc._Terminated):
        mc.check([{"file": "calc.py", "old": "return a + b", "new": "return a - b"}],
                 _counting("runs.txt"), repo, timeout=60, baseline=False)
    assert started == [] and not (repo / "runs.txt").exists()
    assert (repo / "calc.py").read_text() == FIX
    assert not (repo / "calc.py.mutation-backup").exists()


def test_an_edit_saved_while_the_command_runs_is_kept(repo):
    # the command (standing in for a person's editor) saves over the mutated file
    edit = [sys.executable, "-c",
            "import pathlib, sys; pathlib.Path('calc.py').write_text('# my edit\\n'); sys.exit(1)"]
    out = mc.check([{"file": "calc.py", "old": "return a + b", "new": "return a - b"}],
                   edit, repo, timeout=60, baseline=False)
    kept = repo / "calc.py.mutation-replaced"
    assert out["mutations"][0]["replaced_kept"] == str(kept.resolve())
    assert kept.read_text() == "# my edit\n"
    assert (repo / "calc.py").read_text() == FIX


def test_a_stop_after_the_last_checkpoint_never_exits_0(repo, tmp_path, monkeypatch, capsys):
    def late_print(*a, **k):
        signal.raise_signal(signal.SIGTERM)
        print(*a, **k)

    monkeypatch.setattr(mc, "print", late_print, raising=False)
    spec = _spec(tmp_path, [{"file": "calc.py", "old": "return a + b", "new": "return a - b"}])
    assert mc.main([str(spec), "--cwd", str(repo), "--no-baseline", "--", *TEST]) == 1
    assert json.loads(capsys.readouterr().out)["ok"] is True
    assert (repo / "calc.py").read_text() == FIX


def test_main_puts_the_signal_handlers_back(repo, tmp_path):
    # known handlers first: whatever an earlier in-process main() left is not the baseline
    def mine(*_a):
        pass

    known = {s: (signal.default_int_handler if s == signal.SIGINT else mine) for s in _SIGNALS}
    saved = {s: signal.signal(s, h) for s, h in known.items()}
    try:
        spec = _spec(tmp_path, [{"file": "calc.py", "old": "return a + b", "new": "return a - b"}])
        assert mc.main([str(spec), "--cwd", str(repo), "--no-baseline", "--", *TEST]) == 0
        assert {s: signal.getsignal(s) for s in _SIGNALS} == known
    finally:
        for s, h in saved.items():
            signal.signal(s, h)


def test_an_exception_mid_run_restores_the_file_and_reports_it(repo, tmp_path, monkeypatch, capsys):
    def boom(*_a, **_k):
        raise RuntimeError("runner broke")

    monkeypatch.setattr(mc, "_run", boom)
    spec = _spec(tmp_path, [{"file": "calc.py", "old": "return a + b", "new": "return a - b"}])
    assert mc.main([str(spec), "--cwd", str(repo), "--no-baseline", "--", *TEST]) == 1
    result = json.loads(capsys.readouterr().out)
    assert result["ok"] is False and "RuntimeError" in result["error"] and result["files"] == []
    assert (repo / "calc.py").read_text() == FIX
    assert not (repo / "calc.py.mutation-backup").exists()


def test_bad_use_exits_2(tmp_path):
    assert mc.main([str(_spec(tmp_path, []))]) == 2
    assert mc.main([str(_spec(tmp_path, [{"file": "f", "old": "a", "new": "a"}])), "--", "true"]) == 2
