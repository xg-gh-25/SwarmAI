#!/usr/bin/env python3
"""read.py: the reading path of a film under a minute, printed section by section.

A short film needs a small part of the references: one writing method of thirteen, one production mode of nine,
one style of fourteen, its genre's playbook. This prints exactly those sections, in reading order, so nothing else
is opened. Three stages, at the step INSTRUCTIONS.md names:

  read.py --stage choose                                        intake: the method, mode and style tables
  read.py --stage make --seconds 30 --method principle --mode explainer --style exec-brief [--scenes 7] [--images]
                                                                brief to scenes: everything the film is made with
  read.py --stage review                                        review: the craft rubric
  add --list to print the sections and their sizes instead of their text

--scenes N > 6 adds the brief for parallel scene writers; --images (the film uses AI-generated images) adds the
image sections. A film of a minute or more reads the full references instead (INSTRUCTIONS.md, the table).

READING_MAP below classifies every section of every reference INSTRUCTIONS.md routes to (tests/test_reading_path.py
fails on a section it does not name): who reads it, or why a short film does not. A section a short film skips is
one for another method, mode, style or genre, a new style, a revision turn or AI images it does not use; a rule a
short film needs is never only in a skipped section.
Exit codes: 0 printed, 2 usage error (unknown method, mode or style).
"""
import argparse
import os
import re
import sys

sys.dont_write_bytecode = True     # do not leave __pycache__ in the skill

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
SHORT_FILM_S = 60          # a film shorter than this takes this path; a longer one reads the full references

# Who reads a section ("when"):
#   all                  every film, at the make stage            choose     at intake (method, mode, style tables)
#   genre:<explainer|ad> the film's genre (its method's group)    method:*   the chosen method (### `<id>` - ...)
#   mode:*               the chosen mode (## `<id>` - ...)        style:*    the chosen style's files
#   review               the review step                          scenes>6   more than 6 scenes (parallel writers)
#   images               the film uses AI-generated images
# and why a short film never reads one:
#   new-style            only to make a new style (stylegen.md, the style-file contract)
#   revision             only on a revision turn (INSTRUCTIONS.md § Revision turns)
# A heading not named is covered by its nearest named ancestor ("*" = the whole file).
READING_MAP = {
    "references/project-contract.md": {"*": "all"},
    "references/director.md": {"*": "all", "14. Revisions": "revision"},
    "references/explainer-playbook.md": {"*": "genre:explainer"},
    "references/ad-playbook.md": {"*": "genre:ad"},
    "references/writing-methods.md": {"(intro)": "choose", "Explainer methods": "method:*", "Ad methods": "method:*"},
    "references/production-modes.md": {"(intro)": "choose", "Rules shared by all modes": "all",
                                       "Optional AI-generated images (local assets only)": "images", "*": "mode:*"},
    "references/shot-types.md": {"*": "all", "Explainer family (16)": "genre:explainer", "Ad family (14)": "genre:ad"},
    # the catalog lists every style, ported or not: the ported ones are all named in § How to choose, and an
    # unported one is a new style (stylegen.md)
    "references/styles/INDEX.md": {"*": "choose", "Catalog (50)": "new-style", "Style contract": "new-style"},
    "references/styles/<style>.md": {"*": "style:*", "Image-gen guidance": "images"},
    "references/styles/<style>.css": {"*": "style:*"},
    "references/scene-contract.md": {"*": "all"},
    "templates/scene.html": {"*": "all"},
    "templates/film.json": {"*": "all"},
    "templates/scene-writer-brief.md": {"*": "scenes>6"},
    "references/craft-rubric.md": {"*": "review"},
    "references/stylegen.md": {"*": "new-style"},
}
SKIP_REASONS = {"new-style", "revision"}
# reading order inside each stage
ORDER = {
    "choose": ["references/writing-methods.md", "references/production-modes.md", "references/styles/INDEX.md"],
    "make": ["references/project-contract.md", "references/director.md", "references/explainer-playbook.md",
             "references/ad-playbook.md", "references/writing-methods.md", "references/production-modes.md",
             "references/shot-types.md", "references/styles/<style>.md", "references/styles/<style>.css",
             "references/scene-contract.md", "templates/scene.html", "templates/film.json",
             "templates/scene-writer-brief.md"],
    "review": ["references/craft-rubric.md"],
}
HEADING = re.compile(r"(#{1,6})\s+(.+?)\s*#*\s*$")
ID_HEADING = re.compile(r"`([a-z0-9-]+)`")


class UsageError(Exception):
    """unknown method, mode or style"""


def read(rel):
    return open(os.path.join(SKILL_DIR, *rel.split("/")), encoding="utf-8").read()


def sections(text, markdown=True):
    """[(level, heading, start, end)] for every heading outside code fences, plus (0, "(intro)", 0, first) for the
    text before the first level-2-or-deeper heading; end is where the next heading of the same or a higher level
    starts. A file that is not Markdown is one section, "*"."""
    if not markdown:
        return [(0, "*", 0, len(text))]
    heads, pos, fence = [], 0, False
    for line in text.splitlines(keepends=True):
        if line.lstrip().startswith(("```", "~~~")):
            fence = not fence
        elif not fence:
            m = HEADING.match(line.rstrip("\n"))
            if m:
                heads.append((len(m.group(1)), m.group(2), pos))
        pos += len(line)
    out = []
    sub = [h for h in heads if h[0] >= 2]
    first = sub[0][2] if sub else len(text)
    out.append((0, "(intro)", 0, first))
    for i, (lvl, name, start) in enumerate(sub):
        end = next((s for (l2, _n, s) in sub[i + 1:] if l2 <= lvl), len(text))
        out.append((lvl, name, start, end))
    return out


def ancestors(secs, idx):
    """the headings above section idx, nearest first"""
    lvl, out = secs[idx][0], []
    for j in range(idx - 1, -1, -1):
        if 0 < secs[j][0] < lvl:
            out.append(secs[j][1])
            lvl = secs[j][0]
    return out


def when_of(rel_key, secs, idx):
    """the classification of section idx in the map entry rel_key; None when nothing names it"""
    m = READING_MAP[rel_key]
    name = secs[idx][1]
    if name in m:
        return m[name]
    for a in ancestors(secs, idx):
        if a in m:
            return m[a]
    return m.get("*")


def resolve(when, name, choice):
    """does a film with this choice read a section classified `when` (heading `name`)?"""
    if when == "all":
        return True
    kind, _, val = when.partition(":")
    if kind == "genre":
        return val == choice["genre"]
    if kind in ("method", "mode"):
        m = ID_HEADING.search(name)
        return bool(m) and m.group(1) == choice[kind]
    if kind == "style":
        return True          # the style files are chosen by their name
    if when == "scenes>6":
        return choice["scenes"] > 6
    if when == "images":
        return choice["images"]
    return False


def methods():
    """{method id: genre} from writing-methods.md's table"""
    out = {}
    for line in read("references/writing-methods.md").splitlines():
        m = re.match(r"\|\s*`([a-z0-9-]+)`\s*\|[^|]*\|\s*(explainer|ad)\s*\|", line)
        if m:
            out[m.group(1)] = m.group(2)
    return out


def modes():
    return [m.group(1) for line in read("references/production-modes.md").splitlines()
            for m in [re.match(r"## `([a-z0-9-]+)`", line)] if m]


def styles():
    d = os.path.join(SKILL_DIR, "references", "styles")
    return sorted(n[:-4] for n in os.listdir(d) if n.endswith(".css") and os.path.isfile(os.path.join(d, n[:-4] + ".md")))


def reads(stage, when, name, choice):
    """does this stage read a section classified `when`?"""
    if stage in ("choose", "review"):
        return when == stage
    return resolve(when, name, choice)


def inside(a, b):
    """section a lies inside section b (b is not a)"""
    return a is not b and b[2] <= a[2] and a[3] <= b[3]


def path(stage, choice=None):
    """the sections a stage reads, in order: [{"file", "section", "text"}]. A section read whole carries its
    sub-sections, except those the map skips, which are cut out of its text."""
    out = []
    for key in ORDER[stage]:
        rel = key.replace("<style>", choice["style"]) if choice else key
        if "<style>" in rel:
            continue
        text = read(rel)
        secs = [s for s in sections(text, markdown=rel.endswith(".md")) if s[2] < s[3]]
        taken = [reads(stage, when_of(key, secs, i), s[1], choice) for i, s in enumerate(secs)]
        for i, sec in enumerate(secs):
            if not taken[i] or any(taken[j] and inside(sec, secs[j]) for j in range(len(secs))):
                continue
            skipped = [s for j, s in enumerate(secs) if not taken[j] and inside(s, sec)]
            skipped = [s for s in skipped if not any(inside(s, t) for t in skipped)]   # the outermost ones
            body, at = "", sec[2]
            for s in sorted(skipped, key=lambda s: s[2]):
                body += text[at:s[2]]
                at = s[3]
            body += text[at:sec[3]]
            out.append({"file": rel, "section": sec[1], "text": body})
    return out


def choice_from(a):
    known = methods()
    if a.method not in known:
        raise UsageError(f"--method {a.method!r}: one of {', '.join(known)}")
    if a.mode not in modes():
        raise UsageError(f"--mode {a.mode!r}: one of {', '.join(modes())}")
    if a.style not in styles():
        raise UsageError(f"--style {a.style!r}: one of {', '.join(styles())} (a new style: references/stylegen.md)")
    return {"genre": known[a.method], "method": a.method, "mode": a.mode, "style": a.style,
            "scenes": a.scenes or 0, "images": bool(a.images)}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Print the reading path of a film under a minute, section by section.")
    ap.add_argument("--stage", required=True, choices=("choose", "make", "review"))
    ap.add_argument("--seconds", type=float, help="the film's planned length (make stage)")
    ap.add_argument("--method", help="writing method id (make stage)")
    ap.add_argument("--mode", default="explainer", help="production mode id (default explainer)")
    ap.add_argument("--style", help="style id (make stage)")
    ap.add_argument("--scenes", type=int, help="planned number of scenes (more than 6 adds the scene-writer brief)")
    ap.add_argument("--images", action="store_true", help="the film uses AI-generated images")
    ap.add_argument("--list", action="store_true", help="print the sections and their sizes, not their text")
    a = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    choice = None
    if a.stage == "make":
        if a.seconds is None or not a.method or not a.style:
            ap.error("--stage make needs --seconds, --method and --style (and --mode unless it is explainer)")
        try:
            choice = choice_from(a)
        except UsageError as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        if a.seconds >= SHORT_FILM_S:
            print(f"note: a film of {a.seconds:g} s is not under a minute: read the full references INSTRUCTIONS.md's "
                  "table names, as the work needs them; this short path is only where they start", file=sys.stderr)
    units = path(a.stage, choice)
    total = sum(len(u["text"].encode("utf-8")) for u in units)
    for u in units:
        size = len(u["text"].encode("utf-8"))
        head = f"==> {u['file']}" + ("" if u["section"] in ("*", "(intro)") else f" § {u['section']}") + \
               f"  ({size / 1000:.1f} KB)"
        if a.list:
            print(head)
        else:
            print(head + "\n" + u["text"].rstrip() + "\n")
    print(f"==> {a.stage}: {len(units)} section(s), {total / 1000:.1f} KB")
    return 0


if __name__ == "__main__":
    sys.exit(main())
