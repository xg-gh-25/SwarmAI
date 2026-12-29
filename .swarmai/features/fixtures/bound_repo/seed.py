"""Start state ``bound-repo``: a Brain (Walk) that binds a repository beside the workspace.

Only the binding and the empty folder: the walk fills the repository itself, once per window.
It is a state of its own because the backend reads the bindings once, at their first use, so
they have to be there before any walk's first chat. Run from backend/, after the backend started.
"""
import sys

from config import default_app_data_dir, get_app_data_dir, get_swarmws

if get_app_data_dir().resolve() == default_app_data_dir().resolve():
    sys.exit("bound_repo seed: SWARM_DATA_DIR must name a throwaway folder; this is the app's own data")

repo = get_app_data_dir() / "walk-repo"
brain = get_swarmws() / "Projects" / "Walk"
repo.mkdir(parents=True, exist_ok=True)
brain.mkdir(parents=True, exist_ok=True)
(brain / "bindings.yaml").write_text(f"""\
ddd_spec_version: '1.0'
bindings:
- repo: walk-repo
  kind: external
  clone: {repo}
  worktree: {repo}
  delivery_contract:
    remote_kind: self-hosted-main
    build_system: none
    branch: main
""", encoding="utf-8")
