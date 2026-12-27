"""Start state `earlier-output`: two outputs of earlier chats, for the Canvas search walk.

Each is a real page in the replay workspace, recorded through ProductRegistry (the store the
Outputs page lists). One has a title of its own, the other only its folder's name.
"""
from config import get_swarmws
from core.product_registry import ProductRegistry

PAGES = {
    "Projects/Atlas/deliverables/2026-12-20-nav-study/index.html":
        "<!doctype html><title>Navigation study</title><h1>Navigation study</h1><p>Six places.</p>",
    "Projects/Atlas/deliverables/2026-12-18-pricing-page/index.html": "<!doctype html><p>Draft</p>",
}

ws = get_swarmws()
for rel, text in PAGES.items():
    page = ws / rel
    page.parent.mkdir(parents=True, exist_ok=True)
    page.write_text(text, encoding="utf-8")
registry = ProductRegistry(ws)
registry.register_batch([str(ws / rel) for rel in PAGES])
listed = {p.path for p in registry.list_products()}
assert set(PAGES) <= listed, listed
