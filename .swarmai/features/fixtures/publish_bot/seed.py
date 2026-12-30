"""Material for the Social Bot, and with ``--later`` a person who had the publishing Bot before it (start states
``publish-new`` and ``publish-later``, targets/app.yaml): its files as that Bot left them (a post that is out and has
no numbers yet, a finished one, topics), moved the way a start of the backend moves them, and one topic that asks.
The person (a balcony gardener) and all texts are made up.

Run from backend/ by the start state, before the page is opened. Usage: python seed.py <folder> [--later]
"""
from __future__ import annotations

import json
import os
import sys
from datetime import datetime, timedelta
from pathlib import Path

NOTES = {
    "soil.md": "# Soil in pots\n\nOne third of the soil changed each spring was enough: 14 tomatoes against 13 with all of it new, "
               "and 9 with none changed. After a year soil packs down and water runs off along the wall of the pot.\n",
    "water.md": "# Watering\n\nA gap under the pot lets the water leave. Without one the roots rot, however little is poured.\n"}
BODY = ("Not all of it, every year. A third is enough.\n\nAfter a year soil packs down, the water runs off along the wall "
        "of the pot and the roots stay dry. New soil on top lets it through again.\n\nHow long does water take through yours?")
OLD = "xiaohongshu"


def later(folder: Path) -> None:
    from PIL import Image
    from bot_plugins.social import move
    from bot_plugins.social.store import Social
    social, now = Social(), datetime.now().astimezone()
    home, ref = social.root / OLD, "src-1:soil.md"

    def write(name: str, value: object) -> None:
        file = home / name
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(value), encoding="utf-8")

    def note(note_id: str, title: str, **more: object) -> None:
        write(f"notes/{note_id}/note.json", {
            "id": note_id, "state": "ready", "kind": "pages", "line": "soil", "topic_id": None, "title": title, "body": BODY,
            "tags": ["balcony", "soil", "pots"], "pages": 2, "film_s": None, "sources": [{"ref": ref, "title": "Soil in pots"}], "score": 8,
            "cards": [{"type": "big", "tag": "Soil and feed", "lines": ["A third", "is enough"]},
                      {"type": "text", "title": "Water has to get through", "paras": ["After a year soil packs down."]}],
            "review": {"changes": [], "reason": ""}, "form": {"cover": "big", "title": "claim"}, "problems": [], "made_at": now.isoformat(),
            "published_at": None, "published_by": None, "platform_id": None, "judgment": None, "edited_at": None, "put_away_at": None, "reads": [], **more})
        pages = home / "notes" / note_id / "pages"
        pages.mkdir()
        for n, colour in enumerate(("#F4F1EA", "#EEF3F1"), 1):
            Image.new("RGB", (1080, 1440), colour).save(pages / f"{n:02d}.png")

    write("settings.json", {
        "lines": [{"id": "balcony", "name": "Balcony vegetables", "about": "What a pot can grow"},
                  {"id": "soil", "name": "Soil and feed", "about": "Why one pot does better"}],
        "voice": "", "reader": "", "sources": [{"id": "src-1", "path": str(folder), "pattern": "*.md"}], "use_signals": False, "banned": [],
        "min_score": 8, "at": "23:59", "enabled": False, "notify": False, "language": "en", "account": "Balcony Log"})
    out = (now - timedelta(days=3, hours=1)).isoformat()
    note("note-out", "A third of new soil", state="published", published_by="person", published_at=out, made_at=out)
    note("note-ready", "A gap under the pot")
    write("topics.json", [{
        "id": f"topic-{n}", "line": line, "title": title, "claim": claim, "sources": [ref], "from": "person", "comment_ids": [], "state": "open",
        "created_at": now.isoformat()} for n, (line, title, claim) in enumerate((
            ("balcony", "Three plants for a north side", "Shade is no reason for an empty balcony."),
            ("soil", "Do not feed in winter", "What is not used up stays in the pot as salt."),
            ("balcony", "Why \"mint\" needs its own pot", "Its roots leave no room for others.")), 1)])
    assert move.move(social.root) is None, "what the Bot before kept was not moved"
    social.ask("topic-3", [{"text": "What became of what you planted beside mint?", "why": "Without a case of yours it is only advice."}])


if __name__ == "__main__":
    sys.path[0] = os.getcwd()
    material = Path(sys.argv[1])
    material.mkdir(parents=True, exist_ok=True)
    for name, text in NOTES.items():
        (material / name).write_text(text, encoding="utf-8")
    if "--later" in sys.argv:
        later(material)
