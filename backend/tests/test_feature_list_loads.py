"""This repository's own walk list (.swarmai/features/features.yaml) is one the reader takes.

Git joins that file by keeping both sides' lines (``merge=union`` in .gitattributes), so a
merge never stops on it: two branches that changed the same line leave a list the reader
refuses. This is the check that says so before a push and in CI (it is in bvt_manifest.txt:
it only reads the checkout). How the reader judges a list: test_feature_map_files.py.
"""
from __future__ import annotations

from pathlib import Path

from core.feature_map import files

FOLDER = Path(__file__).resolve().parents[2] / ".swarmai" / "features"


def test_the_walk_list_loads_and_every_walk_ends_with_what_it_runs():
    walks = files.load_folder(FOLDER).features          # raises with the file and the key
    assert len(walks) > 20
    # A union keeps a long run of lines two new walks share only once, which moves the end of
    # the first walk into the second. Ending with spec/run is what makes the reader see it.
    assert {w.id: list(w.raw)[-1] for w in walks if list(w.raw)[-1] not in ("spec", "run")} == {}
