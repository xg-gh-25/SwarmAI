"""What a failed build tool's output is reduced to (hive/host_artifacts._tail): the line that says
why, never the build tool's own repeat of the failed step's command."""
from hive.host_artifacts import _tail

STEP = ('#11 ERROR: process "/bin/sh -c mkdir -p /usr/local/libexec/swarmai && bash replay-host.sh image" '
        "did not complete successfully: exit code: 1")


def test_a_step_that_gave_up_on_downloads_says_so_not_its_command():
    out = "\n".join([
        "#11 0.092 tar: Ignoring unknown extended header keyword",
        "#11 191.6 WARN: replay host: dnf could not install the browser packages within 200s",
        "#11 243.0 curl: (28) Operation timed out after 25067 milliseconds",
        "#11 269.9 WARN: host tools: uv 0.13.10 could not be downloaded; the next update tries again",
        STEP,
        "error: failed to solve: process \"/bin/sh -c mkdir -p\" did not complete successfully: exit code: 1",
    ])
    got = _tail(out)
    assert got == ("WARN: replay host: dnf could not install the browser packages within 200s | "
                   "WARN: host tools: uv 0.13.10 could not be downloaded; the next update tries again")


def test_a_tool_error_of_its_own_wins_over_warnings_and_the_step_line():
    out = "\n".join(["WARN: something earlier", "[agentcore-image] ERROR: dist/x.tar.gz not found", STEP])
    assert _tail(out) == "[agentcore-image] ERROR: dist/x.tar.gz not found"


def test_without_errors_or_warnings_the_last_line_and_the_limit():
    assert _tail("one\ntwo\n") == "two"
    assert _tail("") == ""
    assert _tail(STEP) == STEP.removeprefix("#11 ")
    assert len(_tail("x" * 900)) == 400
