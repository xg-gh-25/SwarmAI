"""A film the video skill made reaches the Canvas and the Outputs page.

The skill writes it to ``<film>/out/<name>.mp4``; a workspace's git ignores ``*.mp4`` for its
size. Three places decide whether a new file is shown: the live watcher's filter, the review
verdict and the product registry. Each one used to drop it.
"""
import subprocess

import pytest

from core.needs_human_review import needs_human_review, needs_human_review_batch
from core.product_registry import ProductRegistry
from core.workspace_surface_watcher import WorkspaceSurfaceWatcher

FILMS = ["Projects/Atlas/assets/intro/out/intro.mp4", "Knowledge/Pollinate/2026-12-29-intro/out/intro.mp4",
         "Projects/Atlas/deliverables/intro.webm"]
NOT_FILMS = ["Projects/Atlas/assets/intro/build/S01.mp4", "Projects/Atlas/node_modules/pkg/assets/out/demo.mp4",
             "Projects/Atlas/assets/.cache/a.mp4", "Knowledge/Notes/clip.mp4"]


@pytest.fixture
def ws(tmp_path):
    subprocess.run(["git", "init", "-q"], cwd=tmp_path, check=True)
    (tmp_path / ".gitignore").write_text("*.mp4\n*.webm\n")
    for rel in FILMS + NOT_FILMS:
        f = tmp_path / rel
        f.parent.mkdir(parents=True, exist_ok=True)
        f.write_bytes(b"film")
    return tmp_path


def test_a_film_passes_the_watcher_the_verdict_and_the_registry(ws):
    watcher = WorkspaceSurfaceWatcher(ws)
    paths = [str(ws / rel) for rel in FILMS]
    assert all(watcher._filter(None, p) for p in paths)
    batch = needs_human_review_batch(paths, swarmws_root=ws)
    assert [(batch[p].review_worthy, batch[p].kind) for p in paths] == [(True, "content")] * len(FILMS)
    assert [needs_human_review(p, swarmws_root=ws) for p in paths] == [batch[p] for p in paths]
    registry = ProductRegistry(ws)
    registry.register_batch(paths)
    assert {p.path for p in registry.list_products()} == set(FILMS)


def test_working_clips_and_vendored_videos_stay_out(ws):
    paths = [str(ws / rel) for rel in NOT_FILMS]
    batch = needs_human_review_batch(paths, swarmws_root=ws)
    assert not any(v.review_worthy for v in batch.values())
    registry = ProductRegistry(ws)
    registry.register_batch(paths)
    assert not registry.list_products()


def test_the_scan_finds_an_earlier_film_and_nothing_else_in_out(ws):
    page = ws / "Projects/Atlas/assets/site/out/index.html"      # an exported site, not a result
    page.parent.mkdir(parents=True)
    page.write_text("<p>built</p>")
    registry = ProductRegistry(ws)
    registry.scan_product_dirs()
    assert {p.path for p in registry.list_products()} == set(FILMS)
