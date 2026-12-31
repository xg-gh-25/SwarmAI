"""The groups of walks (core/feature_map/replay.py ``_in_groups``) in a replay's private
namespace (core/feature_map/replay_ns.py). Its own module: the namespace tests' module-wide
``walls`` replay sets a proxy no download can pass, and the pinned runtime may be fetched here.
Needs what tests/test_feature_map_replay_ns.py needs, and is skipped or failed the same way."""
from __future__ import annotations

import os
import shutil
import sys

import pytest

from core.feature_map import files
from core.feature_map.replay import Selection, replay
from tests.feature_map_fixtures import make_repo, pinned_runtime, runtime_env  # noqa: F401
from tests.test_feature_map_replay_ns import namespaces, needed  # noqa: F401

pytestmark = pytest.mark.skipif(not sys.platform.startswith("linux"),
                                reason="private namespaces exist on Linux only")


def test_walks_run_in_groups_inside_the_namespace(runtime_env, namespaces, needed, tmp_path):  # noqa: F811
    """Groups run inside the namespace as they do outside: each group its own app (a stateful
    API started once per part, in the group's HOME), the shared UI once, the browser sent to its
    own group's API through the port the build holds, and every test a result. The helper inside
    decides how many groups the machine carries."""
    from core.feature_map import replay as rp
    from tests.test_feature_map_groups import API, FEATURES, SPEC, TARGET as GROUPS, UI
    spec = SPEC.replace("['one', 'two', 'three › with a mark']", "['one', 'two', 'three', 'four']")
    assert spec != SPEC
    root = make_repo(tmp_path / "g", target=GROUPS % "", features=FEATURES,
                     specs={"hits.spec.ts": spec}, extra={"api.py": API, "ui.py": UI})
    fmap = files.load_folder(root / ".swarmai" / "features")
    groups = rp._group_count(fmap.targets["web"])             # four walks in two viewports
    if groups < 2:
        pytest.skip(f"this machine has room for one group only ({os.cpu_count()} cores)")
    results, sandbox = replay(fmap, root, Selection(list(fmap.features)))
    try:
        got = sorted((r["walk"], r["project"], r["result"]) for r in results)
        assert got == sorted((w, p, "pass") for w in ("one", "two", "three", "four")
                             for p in ("regular", "compact")), results
        starts = (sandbox / "starts.log").read_text().split()
        # 8 walks no replay timed: longer together than an app takes to start, so two parts
        assert starts.count("api") == 2 and starts.count("ui") == 1, starts
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)
