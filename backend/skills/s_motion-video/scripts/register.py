#!/usr/bin/env python3
"""register.py: where a new film goes, and list a video project as a Pollinate work, under its film's title.

  register.py --new <slug> [--in-project <P>]   a new film's folder, made and printed (INSTRUCTIONS section 0)
  register.py --project P                       at the brief (INSTRUCTIONS section 2), or at delivery if it was not
  register.py --project P --derived-from OLD    a new cut made from an earlier film (derive.py)

A film is a Pollinate work, so a new one goes where Pollinate puts a new work: under the person's project
(Projects/<P>/assets/<slug>/) when the film belongs to one, else Knowledge/Pollinate/<yyyy-mm-dd>-<slug>/, in the
workspace Pollinate's work.py uses (SWARM_WORKSPACE, then SWARMWS, then $SWARM_DATA_DIR/SwarmWS, then
~/.swarm-ai/SwarmWS). --new makes that folder (refusing an unknown project, a slug that is not one folder name, and a
folder that already holds files) and prints its path, nothing else, on stdout. A film made before this rule (under
Services/motion-video/projects/) stays where it is: every script takes its folder with --project, wherever it is.

Pollinate's own work.py writes work.json and the registry (`work.py adopt --kind video`); this script only finds
work.py and gives it the title, so the film is listed under its title instead of its folder name.

Title: storyboard.json's "title" when the storyboard exists (the later decision), else the first "# " heading of
brief.md. Neither: exit 2, nothing is registered (write the film's title as brief.md's first line, "# <title>").

Where work.py is looked for, in order (the first that exists is run; nothing from the project is ever run):
  1. the s_pollinate skill next to this one (built-in skills sit side by side: in the backend, and in the
     workspace's .claude/skills, where SwarmAI keeps their copies)
  2. the built-in skills of the SwarmAI backend running this script: the packaged program's own, the backend on
     this interpreter's import path (what `"$SWARM_BACKEND_BIN" py` puts there), or the backend of
     $SWARM_BACKEND_BIN
  3. $SWARM_WORKSPACE/.claude/skills/s_pollinate (SwarmAI's copy of the skills in the workspace)
None found: exit 2 with one line naming the places.

Running it again on a registered project (one with a work.json) says so and changes nothing (exit 0).
Exit codes: 0 registered (or already registered, or --new made the folder), work.py adopt's own when it refuses (2,
with its reason), 2 when work.py or the title cannot be found, or --new cannot make the folder.
"""
import argparse
import datetime
import json
import os
import re
import subprocess
import sys

sys.dont_write_bytecode = True     # do not leave __pycache__ in the skill

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL_DIR = os.path.dirname(HERE)
WORK_PY = ("s_pollinate", "scripts", "work.py")
ADOPT_TIMEOUT_S = 300
# one folder name: letters (any script), digits, '-' and '_', not starting with '.', '-' or '_'; no separator
NAME = re.compile(r"[^\W_][\w.-]{0,79}\Z")


class NewFolderError(Exception):
    """--new cannot make the folder"""


def workspace():
    """the SwarmWS root, resolved as Pollinate's work.py resolves it"""
    for var in ("SWARM_WORKSPACE", "SWARMWS"):
        value = os.environ.get(var, "").strip()
        if value:
            return os.path.expanduser(value)
    return os.path.join(os.environ.get("SWARM_DATA_DIR") or os.path.join(os.path.expanduser("~"), ".swarm-ai"),
                        "SwarmWS")


def new_folder(slug, project=None, date=None):
    """make a new film's folder where Pollinate puts a new work, and return its path"""
    if not NAME.match(slug or "") or ".." in slug:
        raise NewFolderError(f"--new {slug!r}: a slug is one folder name (letters, digits, - and _), e.g. ai-coding-30s")
    ws = workspace()
    if project is not None:
        if not NAME.match(project) or ".." in project:
            raise NewFolderError(f"--in-project {project!r} is not a project name")
        base = os.path.join(ws, "Projects", project)
        if not os.path.isdir(base):
            raise NewFolderError(f"no project {project} in {os.path.join(ws, 'Projects')}: name one that exists, or "
                                 "leave --in-project out for a film that belongs to no project")
        folder = os.path.join(base, "assets", slug)
    else:
        day = date or datetime.date.today().isoformat()
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            raise NewFolderError(f"--date {day!r}: yyyy-mm-dd")
        folder = os.path.join(ws, "Knowledge", "Pollinate", f"{day}-{slug}")
    if os.path.isdir(folder) and os.listdir(folder):
        raise NewFolderError(f"{folder} already holds files: pick another slug (or work on that film with --project)")
    if os.path.exists(folder) and not os.path.isdir(folder):
        raise NewFolderError(f"{folder} exists and is not a folder")
    os.makedirs(folder, exist_ok=True)
    return folder


def _is_backend(d):
    return bool(d) and all(os.path.isfile(os.path.join(d, *p)) for p in (("desktop_main.py",), ("core", "__init__.py")))


def _backend_skill_dirs():
    """the built-in skill folders of the SwarmAI backend running this script"""
    out = []
    if getattr(sys, "frozen", False) and getattr(sys, "_MEIPASS", None):
        out.append(os.path.join(sys._MEIPASS, "skills"))
    for d in sys.path[1:]:          # sys.path[0] is this script's folder (or the cwd): it vouches for nothing
        if _is_backend(d):
            out.append(os.path.join(os.path.realpath(d), "skills"))
    bin_ = os.environ.get("SWARM_BACKEND_BIN", "").strip()
    if bin_ and os.path.isfile(bin_):
        backend = os.path.dirname(os.path.dirname(os.path.realpath(bin_)))   # <backend>/bin/<program>
        if _is_backend(backend):
            out.append(os.path.join(backend, "skills"))
    return out


def candidates():
    """every place work.py is looked for, in order"""
    places = [os.path.join(os.path.dirname(SKILL_DIR), *WORK_PY)]
    places += [os.path.join(d, *WORK_PY) for d in _backend_skill_dirs()]
    ws = os.environ.get("SWARM_WORKSPACE", "").strip()
    if ws:
        places.append(os.path.join(os.path.expanduser(ws), ".claude", "skills", *WORK_PY))
    seen, out = set(), []
    for p in places:
        key = os.path.normcase(os.path.realpath(p))
        if key not in seen:
            seen.add(key)
            out.append(p)
    return out


def find_work_py():
    """(path or None, the places looked at)"""
    places = candidates()
    for p in places:
        if os.path.isfile(p):
            return p, places
    return None, places


def brief_title(project):
    """the text of brief.md's first '# ' heading, or None"""
    try:
        text = open(os.path.join(project, "brief.md"), encoding="utf-8").read()
    except OSError:
        return None
    fence = False
    for line in text.splitlines():
        if line.lstrip().startswith("```"):
            fence = not fence
            continue
        m = None if fence else re.match(r"#\s+(.+?)\s*#*\s*$", line)
        if m:
            title = re.sub(r"\*\*|__|`", "", m.group(1)).strip()
            return title or None
    return None


def storyboard_title(project):
    try:
        sb = json.load(open(os.path.join(project, "storyboard.json"), encoding="utf-8"))
    except (OSError, ValueError):
        return None
    t = sb.get("title") if isinstance(sb, dict) else None
    return t.strip() if isinstance(t, str) and t.strip() else None


def film_title(project):
    """(title, where it came from) or (None, None)"""
    t = storyboard_title(project)
    if t:
        return t, "storyboard.json"
    t = brief_title(project)
    return (t, "brief.md") if t else (None, None)


def python_argv():
    """how to run another Python script: the packaged SwarmAI program runs scripts through its `py` command"""
    return [sys.executable, "py"] if getattr(sys, "frozen", False) else [sys.executable]


def main(argv=None):
    ap = argparse.ArgumentParser(description="Register a video project as a Pollinate work under its film's title "
                                             "(runs Pollinate's work.py adopt --kind video).")
    ap.add_argument("--project", help="the video project folder")
    ap.add_argument("--derived-from", dest="derived_from", help="the earlier film's project this cut was made from")
    ap.add_argument("--new", metavar="SLUG", help="make a new film's folder where Pollinate puts a new work; print it")
    ap.add_argument("--in-project", dest="in_project", metavar="P",
                    help="with --new: the film belongs to the person's project P (Projects/<P>/assets/<slug>/)")
    ap.add_argument("--date", help="with --new and no project: the folder's date, yyyy-mm-dd (default today)")
    a = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):   # CJK titles must print on any console
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8", errors="replace")
    if a.new is not None:
        if a.project:
            ap.error("--new makes a new film's folder; --project registers an existing one: use one of them")
        try:
            print(new_folder(a.new, a.in_project, a.date))
        except (NewFolderError, OSError) as e:
            print(f"error: {e}", file=sys.stderr)
            return 2
        return 0
    if not a.project:
        ap.error("--project (register a film) or --new (a new film's folder) is required")
    project = os.path.abspath(a.project)
    if not os.path.isdir(project):
        print(f"error: project folder not found: {project}", file=sys.stderr)
        return 2
    if os.path.isfile(os.path.join(project, "work.json")):
        print(f"{project} is already registered as a Pollinate work (it has a work.json): nothing to do")
        return 0
    title, source = film_title(project)
    if not title:
        print(f"error: {project} has no film title: write it as the first line of brief.md, '# <title>' "
              "(the same title storyboard.json gets), then register again", file=sys.stderr)
        return 2
    work_py, places = find_work_py()
    if not work_py:
        print("error: Pollinate's work.py (s_pollinate) was not found; looked in: " + "; ".join(places) +
              '. Run this script with "$SWARM_BACKEND_BIN" py inside SwarmAI', file=sys.stderr)
        return 2
    # "--opt=value": a title that starts with '-' ("-40%") is still the option's value
    cmd = python_argv() + [work_py, "adopt", f"--dir={project}", "--kind=video", f"--title={title}"]
    if a.derived_from:
        cmd += [f"--derived-from={a.derived_from}"]
    print(f"registering {project} as a Pollinate video work titled '{title}' (from {source})", flush=True)
    try:
        r = subprocess.run(cmd, timeout=ADOPT_TIMEOUT_S)
    except (OSError, subprocess.TimeoutExpired) as e:
        print(f"error: Pollinate's work.py adopt did not run: {e}", file=sys.stderr)
        return 2
    return r.returncode


if __name__ == "__main__":
    sys.exit(main())
