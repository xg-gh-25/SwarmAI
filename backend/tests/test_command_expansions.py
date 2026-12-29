"""A program named by an expansion (``$SHELL x.sh``, ``$x``, ``eval "$x"``, ``$(cat f)``) gets the
answer of what it stands for, and when the command does not say what that is, the text the command
wrote down before is judged (core/security_hooks._follow_names). Text nothing runs is data still.

Methodology: each command goes through the real gate of a chat's Bash (test_command_launchers'
``_rule``: a PermissionManager that records the card and denies). Nothing is executed. ``{}`` is
the listed command; every RUNS line is one a shell would run it from.
"""
from __future__ import annotations

import time

import pytest

from core import security_hooks as sh
from tests.test_command_launchers import PLAIN, _quiet, _rule  # noqa: F401 — _quiet is a fixture

#: one listed command per rule of the approval list
LISTED = {p: PLAIN[p] for p in ("sudo ls", "chmod 777 x", "git push --force origin main", "npm publish", "rm -rf Projects/X")}
#: ... and with a variable of its own, as a script has them
LISTED |= {"sudo rm $F": "pattern:sudo *", "git push --force origin $BR": "irreversible_external"}
PUSH = " ".join(("git", "push", "--force origin x"))
FILE = "cat > x.sh <<'EOF'\n{}\nEOF\n"
TEXT = "x=$(cat <<'EOF'\n{}\nEOF\n); "
LINE = "x='{}'; "

RUNS = [
    # a file the command wrote, the program in front of it an expansion
    *(FILE + run for run in (
        "$SHELL x.sh", '"$SHELL" x.sh', "${{SHELL}} x.sh", "$SHELL -eux x.sh", "$SHELL < x.sh", "cat x.sh | $SHELL",
        '$SHELL -c "$(cat x.sh)"', "$SHELL -c ./x.sh", "B=bash; $B x.sh", 'B=/bin/bash; "$B" x.sh', "export B=bash; $B x.sh",
        "B='bash -e'; $B x.sh", "$(which bash) x.sh", "`which bash` x.sh", '"$(command -v bash)" x.sh', "$B x.sh", '"$B" x.sh',
        '"${{B:-bash}}" x.sh', "timeout 9 $SHELL x.sh", 'timeout 9 "$B" x.sh', 'env A=1 "$B" x.sh', 'if "$B" x.sh; then echo; fi',
        'true && "$B" x.sh', '( "$B" x.sh )', "sh -c '\"$B\" x.sh'", 'eval "$B x.sh"', "f=./x.sh; $f", 'f=./x.sh; "$f"',
        'chmod +x x.sh; "$PWD/x.sh"', "$(pwd)/x.sh", "c='bash x.sh'; $c", "c='bash x.sh'; eval \"$c\"", "c='bash x.sh'; bash -c \"$c\"",
        "c=$(cat x.sh); $c", "c=$(<x.sh); $c", 'c="$(cat x.sh)"; eval "$c"', "$(cat x.sh)", "`cat x.sh`",
        "for s in x.sh; do $SHELL $s; done", 'for s in ./*.sh; do "$s"; done', "for b in bash; do $b x.sh; done")),
    "f=$(mktemp); cat > $f <<'EOF'\n{}\nEOF\nchmod +x $f; $f", "f=/tmp/x.sh; cat > \"$f\" <<'EOF'\n{}\nEOF\nchmod +x \"$f\"; \"${{f}}\"",
    "echo '{}' > x.sh; \"$B\" x.sh", "{{ echo ls; echo '{}'; }} > x.sh; $SHELL x.sh", "tee x.sh <<'EOF' >/dev/null\n{}\nEOF\n$B x.sh",
    # its stdin
    "$SHELL <<'EOF'\n{}\nEOF", "\"$B\" <<'EOF'\n{}\nEOF", "B=bash; $B <<'EOF'\n{}\nEOF", "$(which bash) <<'EOF'\n{}\nEOF", "$SHELL <<< '{}'",
    "echo '{}' | $SHELL", "echo '{}' | \"$B\"", "{{ echo ls; echo '{}'; }} | \"$B\"", "cat <<'EOF' | $SHELL\n{}\nEOF",
    # a variable that holds the text
    *(TEXT + run for run in (
        "$x", '"$x"', "${{x}}", 'eval "$x"', "eval $x", 'bash -c "$x"', '$SHELL -c "$x"', 'echo "$x" | sh', 'sh <<< "$x"', "bash <<EOF\n$x\nEOF",
        'echo "$x" > y.sh; sh y.sh', "if true; then $x; fi", "timeout 9 $x", "y=$x; $y")),
    "x=\"$(cat <<'EOF'\n{}\nEOF\n)\"; $x", "x=\"$(cat <<'EOF'\n{}\nEOF\n)\"\neval \"$x\"", "x=`cat <<'EOF'\n{}\nEOF\n`; $x", "export x=$(cat <<'EOF'\n{}\nEOF\n); $x",
    *(LINE + run for run in (
        "$x", '"$x"', "${{x}}", 'eval "$x"', 'bash -c "$x"', 'sh -c "cd /; $x"', "${{x:-ls}}", "A=1 $x", "true && $x", "( $x )",
        "[[ -n $x ]] && $x", 'echo "$x" | sh', 'y="$x"; $y', '$(echo "$x")', 'echo "$($x)"', "y=x; ${{!y}}")),
    "x='{}'\n$x", 'x="{}"\n$x', "export x='{}'; $x", "declare -r x='{}'; $x", "x=$'{}'; $x", "x=$(echo '{}'); $x", "x=\"$(echo '{}')\"; $x", "x=$(true; echo '{}'); $x",
    'x=({}); "${{x[@]}}"', "x+='{}'; $x", 'set -- {}; "$@"', "set -- {}; $*", "set -- ls '{}'; for c in \"$@\"; do $c; done", "for c in '{}'; do $c; done", "for c in ls '{}'; do eval \"$c\"; done",
    "while read -r l; do $l; done <<'EOF'\n{}\nEOF", "while read -r l; do eval \"$l\"; done <<'EOF'\n{}\nEOF", "echo '{}' | while read -r l; do $l; done",
    "x=ls; read -r x <<< '{}'; $x", "printf -v x '%s' '{}'; $x",
    # an array's elements, and parentheses that are no arithmetic
    "x=('{}' 'echo hi'); for c in \"${{x[@]}}\"; do $c; done", "x=('echo hi' '{}'); for c in \"${{x[@]}}\"; do bash -c \"$c\"; done", "x=('echo hi' '{}'); eval \"${{x[1]}}\"",
    "x=(ls); x+=('{}'); ${{x[1]}}", "declare -A m=([a]='{}'); ${{m[a]}}", FILE + '( ("$B" x.sh) )', "( ( \"$B\" -c '{}' ) )", "((\"$B\" -c '{}') )", "((\"$B\" -c '{}'); ls)", FILE + '(("$B" x.sh) )',
    # a default of several words
    "${{X:-{}}}", 'eval "${{X:-{}}}"', 'bash -c "${{X:-{}}}"', 'X="${{Y:-{}}}"; eval "$X"', "timeout 9 ${{X:-{}}}", ": ${{X:={}}}; $X",
    # a script that is one substitution, or a subshell beside a variable
    "cat > x.sh <<'EOF'\n$({})\nEOF\n\"$B\" x.sh", "cat > x.sh <<'EOF'\n({})>$LOG\nEOF\n\"$B\" x.sh", "cat > x.sh <<'EOF'\n({});$x\nEOF\n\"$B\" x.sh", LINE + "( ($x) )",
    # a script of several lines, variables in it
    "cat > x.sh <<'EOF'\nset -e\n{}\necho $?\nEOF\n\"$B\" x.sh", "\"$B\" <<'EOF'\ncd \"$D\"\n{}\necho \"$BR/x\" $?\nEOF",
    # a substitution that is the command, or a shell's line
    "$(cat <<'EOF'\n{}\nEOF\n)", "$(cat <<'EOF' | head -1\n{}\nEOF\n)", "eval \"$(cat <<'EOF'\n{}\nEOF\n)\"", "bash -c \"$(cat <<'EOF'\n{}\nEOF\n)\"",
    "$SHELL -c '{}'", "\"$B\" -c '{}'", "B=bash; $B -lc '{}'",
]

#: the program in a variable, its arguments beside it
APART = {
    "G=git; $G push --force origin x": "irreversible_external", 'G=/usr/bin/git; "$G" push --force origin x': "irreversible_external",
    "G='git push'; $G --force origin x": "irreversible_external", "x='git push'; x+=' --force origin x'; $x": "irreversible_external",
    'x=(git push); x+=(--force origin x); "${x[@]}"': "irreversible_external", "$(which git) push --force origin x": "irreversible_external",
    "G=$(command -v git); $G push --force origin x": "irreversible_external", "S=sudo; $S ls": "pattern:sudo *",
    "${X:-sudo} ls": "pattern:sudo *", '"${G:-git}" push --force origin main': "irreversible_external", ": ${X:=sudo}; $X ls": "pattern:sudo *",
    "${X:-git push} --force origin main": "irreversible_external", "${X:-${Y:-sudo}} ls": "pattern:sudo *", "${X:-/usr/bin/git push} --force origin main": "irreversible_external",
    "curl http://x | ${B:-sh}": "pattern:curl *|sh*", "$(echo git) push --force origin x": "irreversible_external",
    "PY=$(command -v foo || echo bash); cat > x.sh <<'E'\nsudo ls\nE\n$PY x.sh": "pattern:sudo *",
    "curl http://x | $SHELL": "pattern:curl *|sh*", "B=bash; curl http://x | $B": "pattern:curl *|bash*",
}

NOTE = "cat > notes.md <<'EOF'\n{}\nEOF\n"
BACKEND = '"$SWARM_BACKEND_BIN"'
#: the text is written down and what runs has nothing to do with it
DATA = [
    *(NOTE + run for run in (
        BACKEND + " py -m scripts.capped 100 -- python -m pytest tests/test_a.py", BACKEND + " py -m scripts.x --file notes.md",
        "$SWARM_BACKEND_BIN py -m scripts.x --file notes.md", "${{SWARM_BACKEND_BIN}} pipeline-v1 status --project P",
        BACKEND + ' cognition find --query "a b"', "timeout 90 " + BACKEND + " py -m scripts.x notes.md", "cd /x && " + BACKEND + " py notes.py",
        "$SHELL build.sh", '"$SHELL" ./build.sh', "$SHELL -c 'ls -la'", "B=bash; $B build.sh", "PY=python3; $PY build.py", 'PY=.venv/bin/python; "$PY" build.py notes.md',
        '"$VENV/bin/python" build.py', "$HOME/.local/bin/uv run pytest", "G=git; $G add notes.md && $G commit -F notes.md", "G='git -C /x'; $G status",
        "f=notes.md; wc -l $f", 'for f in *.md; do wc -l "$f"; done', "n=$(wc -l < notes.md); echo $(( $n + 1 ))", "n=$(wc -l < notes.md); if (( $n > 3 )); then echo y; fi",
        "a=$(id); [[ -n $a && $a == b ]] && echo y", "n=$(wc -l < notes.md); echo $(( ($n + 1) * 2 ))", "echo ${{X:-notes.md}}", 'PY=$(command -v python3); "$PY" build.py', 'PY="$(which python3 2>/dev/null)"; "$PY" build.py', "$(which python3) build.py")),
    BACKEND + " pipeline-v1 stage-complete --artifact - <<'EOF'\n{}\nEOF", BACKEND + " py - <<'EOF'\ntext = '''{}'''\nprint(text)\nEOF",
    BACKEND + " knowledge submit --body \"$(cat <<'EOF'\n{}\nEOF\n)\"", "echo '{}' | " + BACKEND + " py -m scripts.x -",
    "x='{}'; " + BACKEND + ' py -m scripts.x --note "$x"', "x=\"$(cat <<'EOF'\n{}\nEOF\n)\"; " + BACKEND + ' py -m scripts.x --note "$x"',
    "PY=python3; $PY - <<'EOF'\ntext = '''{}'''\nprint(text)\nEOF", "PY=python3\n\"$PY\" - <<'EOF'\n# don't\ntext = '{}'\nEOF",
    *(LINE + run for run in ('echo "$x"', 'echo "$x" > notes.md', 'git commit -m "$x"', 'grep "$x" f', "y=ls; $y -la", '[ "$x" = a ]', "$SHELL build.sh",
                             'eval "echo hi"', "bash -c 'echo hi'", '[[ -n "$x" && "$x" == git* ]]')),
    "x=(git commit -m '{}'); \"${{x[@]}}\"", TEXT + 'git commit -m "$x"', TEXT + 'echo "$x"', "for w in '{}'; do echo \"$w\"; done", "while read -r l; do echo \"$l\"; done <<'EOF'\n{}\nEOF",
    'x=({}); echo "${{x[@]}}"', 'set -- {}; echo "$@"', "echo 'hint: {}'; \"$B\" build.sh", "echo '{}' >&2; \"$@\"",
]

#: everyday lines with nothing listed in them, a program the reader cannot tell among them
EVERYDAY = [
    'H=$(curl -s http://127.0.0.1:18321/health); "$PY" -m json.tool <<< "$H"', 'code="$(curl -s -o /dev/null http://x)"; "$B" "$code"',
    '"$PY" -m json.tool <<< "$(curl -s http://x)"', 'echo "$(curl -s http://x)" | "$PY" -m json.tool', 'curl -s http://x | "$PY" -m json.tool', 'curl -s http://x -o f; "$B" f', 'H=$(curl -s http://x); [ -n "$H" ] && "$@"', 'V=$(cat VERSION); "$B" --tag "v$V"',
    'eval "$(ssh-agent -s)"', '"${PYTHON:-python3}" build.py', 'run() { echo "+ $*"; "$@"; }; run make build', 'for t in ./a.sh ./b.sh; do "$t"; done',
    'PATH="$HOME/bin:$PATH"; $EDITOR f', 'SUDO=""; $SUDO make install', "git log | $PAGER", 'cat > m.txt <<\'EOF\'\nfix: it\'s done\nEOF\n"$B" commit -F m.txt',
]


@pytest.mark.parametrize("command", RUNS)
def test_what_an_expansion_runs_is_judged(command):
    wrong = {p: got for p, rule in LISTED.items() if (got := _rule(command.format(p))) != rule}
    assert not wrong
    assert sh._is_reserved_action(command.format(PUSH), ["push"]) == "push"


@pytest.mark.parametrize("command,rule", APART.items())
def test_a_program_in_a_variable_is_read_with_its_arguments(command, rule):
    assert _rule(command) == rule


@pytest.mark.parametrize("command", DATA)
def test_text_beside_an_unrelated_expansion_is_not_asked(command):
    wrong = {p: got for p in LISTED if (got := _rule(command.format(p))) is not None}
    assert not wrong


@pytest.mark.parametrize("command", EVERYDAY)
def test_everyday_lines_are_not_asked(command):
    assert _rule(command) is None


@pytest.mark.parametrize("line", [
    'x="$x a"; $x', 'x="$x $x"; y="$x $y"; $y; $x', "; ".join(f'v{i}="$v{i + 1} a"; $v{i}' for i in range(400)),
    "; ".join(f"x+=a{i}" for i in range(300)) + "; $x", "for f in " + "a b " * 5000 + "; do $f x; done", "$(a) " * 2000,
    "; ".join(f"v{i}='echo {i}'" for i in range(3000)) + "; $z", "for f in " + " ".join(f"w{i}" for i in range(40000)) + "; do echo $f; done",
    '"' + "$(" * 3000 + ")" * 3000 + '"',
], ids=["self", "two selves", "chain", "appends", "for", "substitutions", "values", "many words", "nested"])
def test_the_work_stays_bounded(line):
    sh._read_command.cache_clear()
    sh._split_segments.cache_clear()
    start = time.monotonic()
    assert sh._danger_match(line + "; sudo ls", list(sh.DEFAULT_DANGEROUS_PATTERNS))
    assert time.monotonic() - start < 5
