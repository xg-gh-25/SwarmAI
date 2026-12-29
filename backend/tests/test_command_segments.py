"""The Bash store-file rule judges each simple command on its own (2026-10-22): the words of
a later command are no operands of an earlier one, and a store destroy after ``cd x &&`` is
seen. A copy into a store is a destroy only when it overwrites an existing file.
"""

from tests.store_rule import destroys_a_store

STORE = "~/.swarm-ai/SwarmWS"


def test_store_destroy_after_another_command_is_caught():
    for cmd in (
        f"cd {STORE} && rm .context/MEMORY.md",
        f"echo x; mv {STORE}/Projects/ACME /tmp/acme",
        f"ls && find {STORE}/Projects -name '*.md' -delete",
    ):
        assert destroys_a_store(cmd) is True, cmd


def test_store_reads_and_new_files_are_not_destroys(tmp_path):
    lib = tmp_path / "Knowledge" / "Library"
    lib.mkdir(parents=True)
    (lib / "existing.html").write_text("x")
    for cmd in (
        f"cp {STORE}/Projects/SwarmAI/2-understanding/TECH.md /tmp/replay/ && ls /tmp/replay",
        f"rm -f ~/.swarm-ai/cmsg.txt; git status --porcelain backend/jobs/",
        f"cp /tmp/aidlc.html {lib}/new-file.html && ls -la {lib}",
        f"cp /tmp/existing.html /tmp/elsewhere.html; grep -r foo {STORE}/Projects",
    ):
        assert destroys_a_store(cmd) is False, cmd


def test_copy_that_overwrites_a_store_file_is_a_destroy(tmp_path, monkeypatch):
    # tmp_path stands for a real workspace here: a store under an OS temp dir is
    # scratch (design 2026-11-25-approval-prompt-false-positives-r2 §F), so the temp
    # prefixes are switched off for this test
    from core import security_hooks
    monkeypatch.setattr(security_hooks, "_SAFE_RM_PREFIXES", ())
    monkeypatch.setattr(security_hooks, "_SAFE_RM_EXACT", frozenset())
    lib = tmp_path / "Knowledge" / "Library"
    lib.mkdir(parents=True)
    (lib / "existing.html").write_text("x")
    for cmd in (
        f"cp /dev/null {lib}/existing.html",
        f"cp /tmp/existing.html {lib}",
        f"cp /tmp/a.html {lib}/$NAME",
    ):
        assert destroys_a_store(cmd) is True, cmd
