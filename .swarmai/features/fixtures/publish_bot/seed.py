"""Material for the publishing Bot, and with ``--later`` the Bot some days on (start states
``publish-new`` and ``publish-later``, targets/app.yaml): a post that is out and has no numbers yet,
a finished one, and three topics. The person (a balcony gardener) and all texts are made up; they
are written through the backend's own store.

Run from backend/ by the start state, before the page is opened. Usage: python seed.py <folder> [--later]
"""
from __future__ import annotations

import os
import sys
from datetime import timedelta
from pathlib import Path

NOTES = {
    "soil.md": "# Soil in pots\n\nOne third of the soil changed each spring was enough: 14 tomatoes against 13 with all of it new, "
               "and 9 with none changed. After a year soil packs down and water runs off along the wall of the pot.\n",
    "water.md": "# Watering\n\nA gap under the pot lets the water leave. Without one the roots rot, however little is poured.\n"}
BODY = ("Not all of it, every year. A third is enough.\n\nAfter a year soil packs down, the water runs off along the wall "
        "of the pot and the roots stay dry. New soil on top lets it through again.\n\nHow long does water take through yours?")


def later(folder: Path) -> None:
    from PIL import Image
    from bot_plugins.publishing.store import Store, now
    store = Store("xiaohongshu")
    store.save_settings({
        "lines": [{"id": "balcony", "name": "Balcony vegetables", "about": "What a pot can grow"},
                  {"id": "soil", "name": "Soil and feed", "about": "Why one pot does better"}],
        "sources": [{"path": str(folder), "pattern": "*.md"}], "language": "en", "at": "23:59", "enabled": False})
    ref = f"{store.settings()['sources'][0]['id']}:soil.md"
    cards = [{"type": "big", "tag": "Soil and feed", "lines": ["A third", "is enough"]},
             {"type": "text", "title": "Water has to get through", "paras": ["After a year soil packs down."]}]

    def note(title: str) -> str:
        made = store.new_note({"line": "soil", "title": title, "body": BODY, "tags": ["balcony", "soil", "pots"], "state": "ready",
                               "sources": [{"ref": ref, "title": "Soil in pots"}], "score": 8, "form": {"cover": "big", "title": "claim"}})
        pages = store.work_dir / made["id"]
        pages.mkdir(parents=True)
        for n, colour in enumerate(("#F4F1EA", "#EEF3F1"), 1):
            Image.new("RGB", (1080, 1440), colour).save(pages / f"{n:02d}.png")
        store.swap_pages(made["id"], pages, cards=cards)
        return made["id"]
    out = note("A third of new soil")
    store.update_note(out, state="published")
    store.update_note(out, published_at=(now() - timedelta(days=3, hours=1)).isoformat())
    note("A gap under the pot")
    store.add_topics([{"line": line, "title": title, "claim": claim, "sources": [ref], "from": "person"} for line, title, claim in (
        ("balcony", "Three plants for a north side", "Shade is no reason for an empty balcony."),
        ("soil", "Do not feed in winter", "What is not used up stays in the pot as salt."),
        ("balcony", "Why \"mint\" needs its own pot", "Its roots leave no room for others."))])


if __name__ == "__main__":
    sys.path[0] = os.getcwd()
    material = Path(sys.argv[1])
    material.mkdir(parents=True, exist_ok=True)
    for name, text in NOTES.items():
        (material / name).write_text(text, encoding="utf-8")
    if "--later" in sys.argv:
        later(material)
