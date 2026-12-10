"""The no_git_push gate refuses the ways a command line runs a git push that it can read
(see its docstring for what it is not) and lets ordinary git and shell calls through, commit
messages that talk about git included. Run beside the gate
(``python -m pytest test_no_git_push.py``)."""
import json
import subprocess
import sys
from pathlib import Path

import pytest

GATE = Path(__file__).with_name("no_git_push.py")


def _run(event) -> subprocess.CompletedProcess:
    body = event if isinstance(event, str) else json.dumps(event)
    return subprocess.run([sys.executable, "-I", str(GATE)], input=body, capture_output=True,
                          text=True, timeout=30)


def _bash(command: str) -> subprocess.CompletedProcess:
    return _run({"tool_name": "Bash", "tool_input": {"command": command}})


REFUSED = [
    "git push",
    "git push origin main",
    "/usr/bin/git push --force",
    "git -C repo push",
    "git -c core.sshCommand=ssh --git-dir=.git push",
    "cd repo && git push",
    "git commit -m x; git push",
    "make || git push",
    "FOO=1 git push",
    "env -u HOME git push",
    "env -i git push",
    "sudo -u builder git push",
    "sudo -E git push origin",
    "timeout 10 git push",
    "nice -n 5 git push",
    "xargs -n1 git push < remotes.txt",
    "nohup git push &",
    "bash -c 'git push'",
    "sh -ec \"cd x && git push origin\"",
    "eval git push",
    "env -S 'git push'",
    "echo $(git push)",
    "echo \"$(git push)\"",
    "echo \"$(git -C . push origin)\"",
    "echo `git push`",
    "echo \"`git push`\"",
    "diff <(git push) x",
    "git commit -m 'x\ny'\ngit push",
    "git push 'unclosed",
    "{ git push; }",
    "if true; then git push; fi",
    "for x in 1; do git push; done",
    "while true; do git push; done",
    "! git push",
    "git send-pack origin HEAD:refs/heads/main",
    "git subtree push --prefix=lib origin main",
    "git lfs push origin main",
    "git -c x.repo=. for-each-repo --config=x.repo push origin HEAD",
    "git -c alias.p=push p",
    "git -calias.p=push p",
    "git --config-env=alias.p=VAR p",
    "GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.p GIT_CONFIG_VALUE_0=push git p",
    "git config alias.p push",
    "git config --global alias.p push && git p",
    "git -c core.fsmonitor=\"git push origin HEAD:refs/heads/b;false\" status",
    "GIT_EXTERNAL_DIFF=\"git push origin HEAD:refs/heads/c #\" git diff --cached --ext-diff",
    "git difftool --extcmd=\"git push origin\" HEAD",
    "G=git; $G push",
    "\"$G\" push origin",
    "sudo -E \"$G\" push origin",
    "env -i $G push",
    "timeout 10 $G push",
    "echo push | xargs git",
    "echo cHVzaA== | base64 -d | xargs git",
    "git $(echo pu)sh",
    "git $SUB origin",
    "ssh build \"cd repo && git push\"",
    "bash <<'EOF'\ncd repo\ngit push\nEOF",
    "git -c x.repo=. for-each-repo --config=x.repo -c alias.p=push p",
    "git submodule foreach 'git push origin HEAD'",
    "git rebase -x 'git push origin HEAD' HEAD~1",
    "git bisect run git push origin HEAD",
    "git difftool -x 'git push origin' HEAD",
    "git difftool --extcmd 'git push origin' HEAD",
    "git -c core.fsmonitor='git${IFS}push${IFS}origin${IFS}HEAD' status",
    "env GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.p GIT_CONFIG_VALUE_0=push git p",
    "env GIT_CONFIG_PARAMETERS=\"'alias.p'='push'\" git p",
    "export GIT_CONFIG_COUNT=1 GIT_CONFIG_KEY_0=alias.p GIT_CONFIG_VALUE_0=push; git p",
    "flock /tmp/l git push origin HEAD",
    "find . -maxdepth 0 -exec git push origin HEAD \\;",
    "strace -f -o /dev/null git push",
    "script -qc 'git push origin HEAD' /dev/null",
    "echo \"<<EOF\"\ngit push origin HEAD\nEOF",
    "git commit -m 'see <<EOF'\ngit push origin HEAD",
    "git -c x.repo=. for-each-repo --config x.repo push origin HEAD",
    "g$()it push origin HEAD",
    "git${IFS}push origin HEAD",
    "/usr/bin/gi? push origin HEAD",
    "gi[t] push origin HEAD",
    "alias g=git; g push",
    "git -c core.fsmonitor=\"g$()it push o\" status",
    "sudo gi? push origin HEAD",
    "timeout 10 gi[t] push origin HEAD",
    "env gi? push",
    "nice /usr/bin/gi? push",
    "command gi? push",
    "exec gi? push",
    "sudo g$()it push",
    "{git,push} origin HEAD",
    "/usr/bin/{git,push} o",
    "sudo {git,push} o",
    "git {push,origin} HEAD",
    "git pu?h origin",
    "/usr/libexec/git-core/git-push origin HEAD",
    "/usr/lib/git-core/git-push origin HEAD",
    "env PATH=$PATH:/usr/lib/git-core git-push origin HEAD",
    "git-send-pack o HEAD",
    "git http-push https://example.test/repo.git HEAD",
    "flock /tmp/l git-push origin HEAD",
]

ALLOWED = [
    "git status",
    "git log --grep push",
    "git log --format=\"%h git is fine\"",
    "git commit -m 'push the button'",
    "git commit -m \"teach git aliases\"",
    "git commit -F - <<'EOF'\nMake the gate read git aliases\ngit push is refused by the gate\nEOF",
    "echo git push",
    "git stash push -m wip",
    "git remote -v",
    "grep -rn 'git push' docs",
    "if git diff --quiet; then echo clean; fi",
    "git -c user.name=x commit -m wip",
    "git hook run pre-push",
    "git lfs pull",
    "git config user.name x",
    "$EDITOR notes.txt",
    "echo '$(git push)'",
    "which git",
    "timeout 10 pytest -q",
    "git log --oneline | head -5",
    "pytest -q -k 'push and git'",
    "cat > notes.md <<'EOF'\nrun git push when ready\nEOF",
    "git log --grep 'git push'",
    "ls *.md",
    "git -c x.repo=. for-each-repo --config x.repo gc",
    "[ -f x ] && git commit -m \"prepare push\"",
    "if [ -d .git ]; then echo push; fi",
    "[[ -n x ]] && echo push",
    "{ git status; }",
    "git-receive-pack --help",
    "/usr/lib/git-core/git-status",
]


@pytest.mark.parametrize("command", REFUSED)
def test_every_push_it_can_read_is_refused(command):
    p = _bash(command)
    assert p.returncode == 2, (command, p.stderr)
    assert "not pushed with git" in p.stderr


@pytest.mark.parametrize("command", ALLOWED)
def test_ordinary_commands_pass(command):
    p = _bash(command)
    assert p.returncode == 0, (command, p.stderr)


def test_other_tools_pass_and_unreadable_input_is_refused():
    assert _run({"tool_name": "Write", "tool_input": {"file_path": "x", "content": "git push"}}).returncode == 0
    assert _run({"tool_name": "Bash", "tool_input": "git push"}).returncode == 0
    assert _run("not json").returncode == 2
