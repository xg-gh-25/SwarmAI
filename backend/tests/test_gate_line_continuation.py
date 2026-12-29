"""A backslash-newline continues a Bash command line, for every Bash judge.

What is tested: bash removes an unquoted backslash-newline, so ``kill \\`` + newline +
``-9 1`` is ONE command, for the gates' reader and for ``split_segments``. Kept as a separator (bash does
not join there): inside single quotes, after an unquoted ``#`` (it may end a comment,
so the next line runs as its own command). Bash's own reading is the oracle: a
continued ``echo`` whose next line reads like a push is one echo command.
"""
from __future__ import annotations

import pytest

from core import security_hooks as sh
from core.shell_segments import join_continuations, split_segments

BS = "\\\n"
CWD = "/Users/u/repo"


def _rule(cmd: str):
    hits = sh._danger_hits(cmd, list(sh.DEFAULT_DANGEROUS_PATTERNS), CWD)
    return hits[0]["rule"] if hits else None


@pytest.mark.parametrize("cmd,rule", [
    (f"mv {BS}  Projects/ACME /tmp/o", "store_root"),
    (f"kill {BS}-9 1", "pattern:kill -9 *"),
    (f"ki{BS}ll -9 1", "pattern:kill -9 *"),                           # a word split in two
    # after a comment the next line is its own command: still caught
    (f"echo x # note {BS}kill -9 1", "pattern:kill -9 *"),
    # a `#` inside a word starts no comment: bash joins, and so does the gate
    (f"cat a#b {BS}&& kill {BS}-9 1", "pattern:kill -9 *"),
    (f"echo $# {BS}; kill -9 1", "pattern:kill -9 *"),
    (f"cat <<'EOF'\nfoo {BS}EOF\nkill -9 1", "pattern:kill -9 *"),
])
def test_a_continued_command_is_caught_by_its_rule(cmd, rule):
    assert _rule(cmd) == rule


def test_a_continued_commit_is_a_commit():
    assert sh._command_has_git_commit(f"git {BS}  commit -m x")


def test_bash_reads_a_continued_echo_as_one_echo():
    assert _rule(f"echo hi {BS}kill -9 1") is None
    assert _rule("echo hi\nkill -9 1") == "pattern:kill -9 *"


def test_join_continuations_keeps_quotes_and_comments_apart():
    assert join_continuations(f"a {BS}b") == "a b"
    assert join_continuations(f"a # c {BS}d") == f"a # c {BS}d"
    assert join_continuations(f"a # c {BS}d {BS}e") == f"a # c {BS}d e"   # comment ended
    assert join_continuations(f"a#b {BS}c") == "a#b c"                    # not a comment
    assert join_continuations(f"'x {BS}y'") == f"'x {BS}y'"
    assert join_continuations(f"$'x {BS}y'") == f"$'x {BS}y'"
    assert join_continuations(f'"x {BS}y"') == f'"x {BS}y"'
    # an escaped backslash before a newline does not continue; one more backslash does
    assert join_continuations("a \\\\\nb") == "a \\\\\nb"
    assert join_continuations(f"a \\\\{BS}b") == "a \\\\b"
    assert join_continuations("plain\nlines") == "plain\nlines"


def test_split_segments_reads_a_continued_line_as_one_segment():
    assert split_segments(f"git -C /x {BS}  push --force") == [["git", "-C", "/x", "push", "--force"]]
    assert split_segments(f"a # c {BS}git push") == [["a", "#", "c", " "], ["git", "push"]]
