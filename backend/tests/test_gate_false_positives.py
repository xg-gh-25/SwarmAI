"""The two text rules about git and the run CLI that stay (docs/design/
2026-12-29-asked-list-at-exec-time.md §3), each pinned in both directions.

- ``_is_commit_amend`` (run_amend_gate): an amend in the command's plain form, not a text that
  names one;
- run owner session hand-over (run_owner_gate._token_binding): the CLI call may be
  followed by output plumbing and preceded by quoted ``cat > FILE <<'EOF'`` writes.
"""
from __future__ import annotations

import pytest

from core.run_owner_gate import _token_binding
from core.security_hooks import _is_commit_amend

CLI = ("python-backend pipeline-v1 land "
       "--project SwarmAI --run-id run_x --stage deliver")


def test_an_amend_is_read_in_its_plain_form():
    for cmd in ("git add -A && git commit --amend --no-edit", "timeout 60 git -C /r commit --amend",
                "if true; then git commit -a --amend; fi"):
        assert _is_commit_amend(cmd), cmd
    for cmd in ("git commit -m 'never git commit --amend'", "grep -n 'commit --amend' f",
                "cat > n.md <<'EOF'\ngit commit --amend\nEOF"):
        assert not _is_commit_amend(cmd), cmd


# ── run owner token binding ──────────────────────────────────────────────────
@pytest.mark.parametrize("cmd", [
    CLI + " 2>&1 | tail -c 3000",
    CLI + " 2>&1 | python3 -c \"import json,sys;print(json.load(sys.stdin).get('ok'))\"",
    CLI + " > /tmp/ds.json; python3 -I -c \"import json;print(json.load(open('/tmp/ds.json')))\"",
    "cat > /tmp/deliver.json <<'EOF'\n{\"title\": \"it's done\", \"x\": \"$(not run)\"}\nEOF\n" + CLI,
    "cat > /tmp/a <<'A'\nx\nA\ncat >> /tmp/b <<-\"B\"\n\ty\n\tB\n" + CLI + " | head",
])
def test_the_cli_call_first_gets_the_token(cmd):
    b = _token_binding(cmd)
    assert b is not None
    head, rest = b
    assert rest.startswith("python-backend pipeline-v1")
    assert cmd == head + rest


@pytest.mark.parametrize("cmd", [
    "cd /repo && " + CLI,
    "echo hi; " + CLI,
    CLI + " --data $(cat f)",
    "(" + CLI + ")",
    "cat > /tmp/f <<EOF\n$(rm -rf ~)\nEOF\n" + CLI,          # unquoted: the body runs
    "cat > /tmp/f <<'EOF'\nabc\n" + CLI,                     # unterminated heredoc
    "cat > $HOME/f <<'EOF'\nx\nEOF\n" + CLI,                 # a path that expands
    "python3 - <<'EOF'\nprint(1)\nEOF\n" + CLI,              # code runs before the CLI
])
def test_anything_else_before_the_cli_gets_no_session_id(cmd):
    assert _token_binding(cmd) is None
