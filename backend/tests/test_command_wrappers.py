"""command_wrappers: one definition of "a wrapper that runs a command".

The case list is shared with the desktop (desktop/src/pages/chat/commandWrappers.test.ts
reads the same file), so a wrapper one side does not know turns that side red. The gate
cases also run the gate's own text rules: a dangerous command under any wrapper is
refused as it is when written bare."""
from __future__ import annotations

import json
import shlex
from pathlib import Path

import pytest

from core import command_wrappers as cw
from core import security_hooks as sh

CASES_FILE = (Path(__file__).resolve().parents[2] / "desktop" / "src" / "pages" / "chat"
              / "__fixtures__" / "command-wrapper-cases.json")
CASES = json.loads(CASES_FILE.read_text(encoding="utf-8"))["cases"]

GATES = {
    "discard": sh._discards_work,
    "rm": sh._is_dangerous_rm,
    "background": lambda line: sh._is_backgrounded(line, {}),
}


def _ids(cases):
    return [c["name"] for c in cases]


@pytest.mark.parametrize("case", CASES, ids=_ids(CASES))
def test_each_case_reads_as_the_shared_list_says(case):
    got = cw.commands_in(case["line"])
    if "runs" in case:
        assert case["runs"] in got, got
    if "not_run" in case:
        want = case["not_run"]
        assert not any(c[:len(want)] == want for c in got), got
    if "caps_only" in case:
        words = cw._words(case["line"])
        assert words[cw._cap_end(words):] == case["caps_only"]


GATE_CASES = [c for c in CASES if "gate" in c]


@pytest.mark.parametrize("case", GATE_CASES, ids=_ids(GATE_CASES))
def test_a_dangerous_command_under_a_wrapper_is_refused_as_when_written_bare(case):
    judge = GATES[case["gate"]]
    bare = " ".join(case["runs"]) + (" &" if case["gate"] == "background" else "")
    assert judge(bare), bare                      # the rule refuses the bare form ...
    assert judge(case["line"]), case["line"]      # ... and the wrapped one


def test_every_wrapper_form_has_its_dangerous_cases():
    """The task's list: capped, mutation_check, the perl cap, timeout and env -u, each
    wrapping a discard, a recursive rm and a backgrounded command."""
    forms = {"capped": "scripts.capped", "mutation_check": "scripts.mutation_check",
             "perl": "perl -e", "timeout": "timeout ", "env -u": "env -u"}
    for gate in GATES:
        lines = [c["line"] for c in GATE_CASES if c["gate"] == gate]
        for form, marker in forms.items():
            assert any(marker in line for line in lines), (gate, form)


def test_the_token_readers_see_the_new_forms():
    """_unwrap_program (the gates' normalizer), _command_words (the rm / store rules) and
    _skip_leading_wrappers (commit recognition: a suffix of the words) all read them."""
    lines = {
        "capped": ["$SWARM_BACKEND_BIN", "py", "-m", "scripts.capped", "100", "--", "git", "commit"],
        "capped, glued -m": ["python3", "-mscripts.capped", "5", "git", "commit"],
        "mutation_check": ["python", "-m", "scripts.mutation_check", "s.json", "--timeout", "9",
                           "--", "git", "commit"],
        "perl cap": ["perl", "-e", "alarm 100; exec @ARGV", "git", "commit"],
        "env -u": ["env", "-u", "X", "git", "commit"],
        "env -i": ["env", "-i", "A=1", "git", "commit"],
        "nice -n": ["nice", "-n", "5", "git", "commit"],
    }
    for name, words in lines.items():
        assert cw._unwrap_program(words) == ["git", "commit"], name
        assert cw._command_words(words) == ["git", "commit"], name
        suffix = cw._skip_leading_wrappers(words)
        assert suffix == ["git", "commit"] and words[-len(suffix):] == suffix, name


def test_a_shape_that_does_not_parse_keeps_the_wrapper_program():
    for words in (["python", "-m", "scripts.capped", "$T", "--", "git", "commit"],
                  ["python", "-m", "scripts.capped", "0", "git", "commit"],
                  ["python", "-m", "scripts.capped"],
                  ["python", "-c", "x", "-m", "scripts.capped", "5", "git"],
                  ["python", "script.py", "-m", "scripts.capped", "5", "git"],
                  ["python", "-m", "scripts.mutation_check", "--restore", "a.py"],
                  ["python", "-m", "scripts.mutation_check", "s.json", "--"],
                  ["perl", "-e", "alarm 1; unlink 'x'; exec @ARGV", "git", "commit"],
                  ["perl", "-e", "alarm 100; exec @ARGV"]):
        assert cw._runner_end(words) is None, words
        assert cw._strip_wrappers(words) == words, words


def test_env_split_string_stops_the_suffix_at_the_option():
    """`env -S STRING` holds the command in one word: a suffix cannot split it, so the
    suffix reader leaves the option in front, and the full reader splits it."""
    words = ["env", "-u", "X", "-S", "git commit", "-m", "x"]
    assert cw._skip_leading_wrappers(words) == ["-S", "git commit", "-m", "x"]
    assert cw._strip_wrappers(words)[:2] == ["git", "commit"]


def test_commands_in_is_bounded_and_never_raises():
    assert cw.commands_in(None) == []                       # type: ignore[arg-type]
    huge = "make a; " * 5000 + "pytest -q"
    got = cw.commands_in(huge)
    assert ["pytest", "-q"] not in got                      # past the first 4 KB
    assert len(got) <= cw.MAX_LINE_CHARS
    for odd in ("'", '"', "$(", "`", ")", "((", "a\\", "<<", "#", "&&&", "env -S"):
        cw.commands_in(odd)


def test_security_hooks_still_exports_the_moved_names():
    for name in ("_skip_leading_wrappers", "_unwrap_program", "_strip_wrappers",
                 "_command_words", "_SHELL_KEYWORDS", "_js_pm_shell_c_command"):
        assert getattr(sh, name) is getattr(cw, name)


# ── the readers that start from a string ─────────────────────────────────────

def test_a_check_run_under_any_wrapper_counts_as_that_check():
    from core.swarm_out_results import _runs
    check = "python scripts/smoke_import.py"
    for call in (f'cd swarmai && "$SWARM_BACKEND_BIN" py -m scripts.capped 100 -- {check} > l 2>&1',
                 f"perl -e 'alarm 100; exec @ARGV' {check}",
                 f"python -m scripts.mutation_check s.json -- {check} --fast",
                 f"env -u X timeout 50 {check}", f"X=$(pwd) {check}"):
        assert _runs(call, check), call
    for call in (f'grep "{check}" f', f"echo '{check}'", f"cat > s.sh <<EOF\n{check}\nEOF",
                 f"python -m scripts.capped $T -- {check}"):
        assert not _runs(call, check), call
    compound = "cd swarmai && npm run build"
    assert _runs("cd swarmai && timeout 60 npm run build --silent", compound)
    assert not _runs("cd other && npm run build", compound)


def test_a_rerun_under_another_cap_is_the_same_command():
    from core.rerun_nudge import parse_run
    run = "python -m pytest tests/test_a.py -q"
    keys = {parse_run(f"cd backend && {cap} {run} 2>&1 | tail -5")
            for cap in ("", "perl -e 'alarm 100; exec @ARGV'", "perl -e 'alarm 280; exec @ARGV'",
                        '"$SWARM_BACKEND_BIN" py -m scripts.capped 300 --',
                        "python3 -m scripts.capped 90", "timeout 100")}
    assert keys == {(f"cd backend && {run}", True)}
    assert parse_run(f"timeout 100 {run} -v")[0] != parse_run(f"timeout 100 {run}")[0]
    # the rest of the command is kept as written, quotes included, capped or not
    quoted = 'pytest -k "a or b" -q'
    assert parse_run(f"timeout 100 {quoted}")[0] == parse_run(quoted)[0] == quoted
    # an assignment or env in front changes the run: it stays in the key
    assert parse_run("SWARMAI_SUITE=1 pytest -q")[0] != parse_run("pytest -q")[0]
    assert parse_run("env -u X pytest -q")[0] != parse_run("pytest -q")[0]


def test_a_run_capped_ended_at_its_cap_is_not_recorded_as_finished():
    """scripts.capped's own line when it ends a run, read from the real program, so the
    nudge and the cap cannot drift apart."""
    import subprocess
    import sys
    from core.rerun_nudge import _finished
    backend = Path(__file__).resolve().parents[1]
    r = subprocess.run([sys.executable, "-m", "scripts.capped", "0.3", "--", sys.executable,
                        "-c", "import time; time.sleep(30)"], cwd=backend, capture_output=True,
                       text=True, timeout=60)
    assert r.returncode == 124, r
    assert not _finished({"tool_response": {"stdout": r.stdout, "stderr": r.stderr}})
    assert not _finished({"error": "Exit code 124", "is_interrupt": False})
    assert _finished({"tool_response": {"stdout": "ok", "stderr": ""}})


# ── a wrapper that runs the command in another directory ─────────────────────

ELSEWHERE = [
    '"$SWARM_BACKEND_BIN" py -m scripts.mutation_check s.json --cwd /home/u -- {}',
    '"$SWARM_BACKEND_BIN" py -m scripts.mutation_check s.json --cwd=/home/u -- {}',
    'python -m scripts.mutation_check s.json --cw /home/u -- {}',
    "env -C /home/u {}",
    "env --chdir=/home/u {}",
    "env -i -C/home/u {}",
    "sudo -D /home/u {}",
]


def test_the_directory_a_wrapper_switches_to_is_read():
    for form in ELSEWHERE:
        words = shlex.split(form.format("rm -rf work"))
        assert cw._wrapper_chdir(words) == "/home/u", form
    assert cw._wrapper_chdir(["env", "-C", "/a", "env", "-C", "b", "make"]) == "/a/b"
    assert cw._wrapper_chdir(["env", "-S", "-C /q make"]) == "/q"
    assert cw._wrapper_chdir(["timeout", "5", "make"]) is None
    assert cw._wrapper_chdir(["python", "-m", "scripts.mutation_check", "s.json", "--", "make"]) is None


def test_a_relative_rm_is_judged_where_the_wrapper_runs_it():
    """From a temp directory a relative recursive rm is a temp cleanup; run by a wrapper in
    another directory it is that directory's, and is refused there as when cd'd to it."""
    here = "/tmp/x"
    assert not sh._is_dangerous_rm("rm -rf work", cwd=here)
    assert sh._is_dangerous_rm("cd /home/u && rm -rf work", cwd=here)
    for form in ELSEWHERE:
        assert sh._is_dangerous_rm(form.format("rm -rf work"), cwd=here), form
    # a directory the command does not write out: unknown, so a relative rm fails closed
    assert sh._is_dangerous_rm("env -C $D rm -rf work", cwd=here)
    assert not sh._is_dangerous_rm("env -C /tmp/y rm -rf work", cwd=here)


def test_a_discard_run_in_another_directory_is_not_judged_here():
    for form in ELSEWHERE:
        assert sh._discard_dirs(form.format("git checkout -- a.py"), "/repo") is None, form
    assert sh._discard_dirs("timeout 9 git checkout -- a.py", "/repo") == ["/repo"]


def test_a_git_command_run_in_another_directory_names_it():
    from core.worktree_write_gate import _git_segments
    for form in ELSEWHERE[:5]:
        (g,) = _git_segments(form.format("git commit -am x"), "/wt/run")
        assert g["sub"] == "commit" and g["dir"].endswith("/home/u"), (form, g)
    (g,) = _git_segments("git commit -am x", "/wt/run")
    assert g["dir"].endswith("/wt/run")


def test_only_the_assignments_in_front_count_as_assignments():
    assert cw.leading_assignments(["time", "-f", "a=%e", "X=1", "env", "-C", "k=v", "Y=2",
                                   "git"]) == ["X=1", "Y=2"]
    from core import pipeline_command as pc
    (call,), _single = pc.calls('time -f a=%e env -C x=y FOO=1 "$SWARM_BACKEND_BIN" pipeline-v1 status')
    assert call["assigns"] == ["FOO"]
