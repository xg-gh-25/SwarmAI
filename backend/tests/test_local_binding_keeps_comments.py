"""bindings.yaml keeps the person's comments and layout when bind writes it (core.local_binding).

The writes used to re-dump the parsed YAML, which dropped every comment: a Brain's bindings.yaml
carries its decisions in them (who reviews, why auto-merge, why a sandbox build)."""
from pathlib import Path

import pytest
import yaml

from core import local_binding

BINDINGS = """\
# Default CR reviewers for every repository: the person's decision, kept as a comment.
default_reviewers: [alice:optional, bob:optional]
# What SwarmAI writes here carries no attribution.
attribution: none
bindings:
- repo: Service
  kind: internal
  clone: ssh://git.example.com/pkg/Service
  worktree: /work/src/Service
  delivery_contract:
    remote_kind: code-amazon-cr
    auto_merge: true   # every revision merges once its checks pass
    branch: mainline
# The web app: built from its own package.
- repo: Web
  kind: internal
  clone: ssh://git.example.com/pkg/Web
  worktree: /work/src/Web
  delivery_contract: {remote_kind: code-amazon-cr, branch: mainline}
"""


@pytest.fixture()
def brain(tmp_path, monkeypatch):
    d = tmp_path / "Projects" / "B"
    d.mkdir(parents=True)
    (d / "bindings.yaml").write_text(BINDINGS, encoding="utf-8")
    monkeypatch.setattr(local_binding, "provision", lambda project_dir: {})
    monkeypatch.setattr(local_binding, "binding_for", lambda root, repo: {
        "repo": repo, "kind": "internal", "clone": f"ssh://git.example.com/pkg/{repo}", "worktree": str(root),
        "delivery_contract": {"remote_kind": "code-amazon-cr", "branch": "mainline"}})
    return d


def _data(text: str):
    return yaml.safe_load(text)


def test_recording_a_binding_adds_it_at_the_end_of_the_list_and_changes_nothing_else(brain, tmp_path):
    root = tmp_path / "src" / "App"
    root.mkdir(parents=True)
    assert local_binding.record(brain, root) == "App"
    text = (brain / "bindings.yaml").read_text(encoding="utf-8")
    assert text.startswith(BINDINGS)                         # every comment and line before it, as it was
    added = _data(text)["bindings"][-1]
    assert added == {"repo": "App", "kind": "internal", "clone": "ssh://git.example.com/pkg/App",
                     "worktree": str(root.resolve()), "delivery_contract": {"remote_kind": "code-amazon-cr", "branch": "mainline"}}
    assert _data(text)["default_reviewers"] == ["alice:optional", "bob:optional"]
    assert (brain / "bindings.yaml.bak").read_text(encoding="utf-8") == BINDINGS


def test_a_key_after_the_list_and_its_comment_stay_after_the_new_binding(brain, tmp_path):
    (brain / "bindings.yaml").write_text(BINDINGS + "# Trailing settings.\nrefresh: daily\n", encoding="utf-8")
    root = tmp_path / "src" / "App"
    root.mkdir(parents=True)
    local_binding.record(brain, root)
    text = (brain / "bindings.yaml").read_text(encoding="utf-8")
    assert text.startswith(BINDINGS)
    assert text.endswith("# Trailing settings.\nrefresh: daily\n")
    assert [b["repo"] for b in _data(text)["bindings"]] == ["Service", "Web", "App"]


def test_relocating_a_binding_changes_only_its_worktree_line(brain, tmp_path):
    root = tmp_path / "elsewhere" / "Web"
    root.mkdir(parents=True)
    local_binding.set_worktree(brain, "Web", root)
    text = (brain / "bindings.yaml").read_text(encoding="utf-8")
    assert text == BINDINGS.replace("  worktree: /work/src/Web\n", f"  worktree: {root.resolve()}\n")


def test_a_flow_style_list_it_cannot_edit_in_place_is_still_written_correctly(brain, tmp_path, caplog):
    (brain / "bindings.yaml").write_text(
        "# a comment\nbindings: [{repo: Service, kind: internal, clone: ssh://h/Service, worktree: /w/Service, "
        "delivery_contract: {remote_kind: code-amazon-cr, branch: mainline}}]\n",
        encoding="utf-8")
    root = tmp_path / "src" / "App"
    root.mkdir(parents=True)
    local_binding.record(brain, root)
    data = _data((brain / "bindings.yaml").read_text(encoding="utf-8"))
    assert [b["repo"] for b in data["bindings"]] == ["Service", "App"]
    assert "comments are gone" in caplog.text


def test_a_file_without_a_bindings_key_keeps_its_comments_and_gains_the_list(brain, tmp_path):
    (brain / "bindings.yaml").write_text("# only settings so far\nattribution: none\n", encoding="utf-8")
    root = tmp_path / "src" / "App"
    root.mkdir(parents=True)
    local_binding.record(brain, root)
    text = (brain / "bindings.yaml").read_text(encoding="utf-8")
    assert text.startswith("# only settings so far\nattribution: none\nbindings:\n- repo: App\n")
