#!/usr/bin/env python3
"""Pollinate works: a folder with work.json, versions, a revision guard and a renderer.

A work is any folder with a ``work.json`` (design section 13.1). It is
registered in place in ``<workspace>/.pollinate/works.json`` (workspace =
the SwarmWS root, as backend config resolves it). A deck's source is one HTML
file; each slide is a top-level ``<section data-slide-id="s-xxxx">``. A poster
or page is one HTML file (the whole page has id ``main``); copy is a Markdown
file.

Commands (design section 13.2):

  init    make a new work: folder, work.json, empty source, .gitignore, registry entry
  adopt   register a folder that already has a source; add missing slide ids
          (nothing else in the file changes) and store v001 (by the person).
          A deck with no <section> in its source and a <script> (its slides are
          built when the page loads, maybe in shadow DOM) is adopted as a static
          copy: ``<name>.static.html`` next to it, made and checked slide by slide
          by work_normalise.py, becomes the source, and the original file, never
          changed, is recorded as ``origin`` in work.json.
          ``--kind video`` registers a video project with no versions as soon as
          it has a brief.md or storyboard.json (or a film in out/*.mp4): it is
          listed with the works, in progress until the film exists; open, cut
          and render refuse it. ``--derived-from <folder>`` records the earlier
          film a new cut was made from (``derived_from`` in work.json and the
          registry entry)
  open    start a revision: when the source on disk differs from the current
          version (the person edited it), store it first as ``<current>-user``;
          then record the declared scope (``--scope``, ``--add``, ``--remove``,
          ``--shared``; a look change is ``--shared`` plus only the slides whose
          content changes, and open adds ``scope_note`` when --shared comes with
          every slide in the scope, which leaves the guard nothing to check)
          and the chat session running it (SWARM_APP_SESSION_ID, when set; cut
          records it on its version too).
          An edit SwarmAI's write record (below) says an agent session made is
          not stored as the person's: it stays in this revision as the agent's
          own (``changed_by_agent``), and open refuses it outside the scope.
          ``--mine`` says those edits are the agent's own: they stay in this
          revision instead, and only if the guard finds them inside the scope.
          Then it copies the source into the agent's draft (``.pollinate-draft/``, printed as
          ``edit``) and records the source's slide order and hashes (``open.start``):
          from here the agent edits only its draft, and the person keeps the source
  cut     fold the person's changes to the source since open into the draft (a slide
          both changed differently stops the cut as a conflict, unless ``--override``
          names it after the person chose the draft's), render, measure, run the craft
          checks, run the guard on the draft, export PPTX and store a new version;
          ``current`` moves, and the merge is written to the source, only when
          everything passes. A source change the write record says an agent session
          made is not folded: it is listed in ``agent_writes`` and put back as it was
          before that write (an in-scope one the draft lacks stops the cut). A cut that
          fails is stored as ``<next version>-try<N>``: it takes no version number, and
          out/ stays the current version's. Before the first good version there is no
          revision: cut takes src/ as it is, and a failed one is fixed there and cut
          again. With looks stored on the base (or a shared file changed by the
          draft), the out-of-scope slides whose picture changed are ``render_changed``
  render  a preview into review/render/ (no version, out/ untouched) of the source on
          disk, or of the draft while a revision is open, judged by the checks cut runs
          (_checks, and the guard while a revision is open); refused when the source
          differs from the current version and no revision is open (open first).
          ``--version V --out D`` renders an old version into D
  close   drop the open revision: the draft goes; the agent's edits in the source
          (those the revision began with, and the agent writes the record names) go
          back to the base version's; the person's edits stay
  list    print the registry

The guard (design section 13.4) compares the agent's draft with the base version
of the open revision, so it judges only the agent's own changes. A slide outside the scope that was changed, deleted or
moved is a violation, and so is a change to a shared file (or to the deck
outside its slides) unless ``open --shared`` was given. (13.4 first said a
note containing ``shared`` allows it; a note is free text, so only an open
record written before the flag existed is still read that way.) A revision
opened by an older work.py has no draft: the agent edited the source, and the
guard compares the source.

Who wrote a change to the source is decided by a record, never guessed from the bytes:
SwarmAI's hooks (backend/core/work_write_record.py) compare the source's content around
every agent Write / Edit / MultiEdit / NotebookEdit / Bash call that may touch the work
and keep each changed file with its content before and after, in ``.pollinate-writes/``
(agent_source_writes reads it). The person's edits are no agent tool call and never in it; run by hand or in CI
there is no record, and open and cut behave as without it.

Every version is a read-only snapshot in ``.versions/<id>/`` (the source,
checks.json, guard.json, measure.json, and agent-writes/ when cut put back an agent's
direct write to the source); so is each failed try. After a cut, out/ and review/ hold
the current version's outputs; a failed cut's go to review/failed-<id>/ with the
checks.json, guard.json and measure.json it was judged by, and stay there (a passing cut
keeps them) until the next failed cut replaces them. ``render`` writes its preview, with
its measure.json and checks.json, to review/render/. Both are ignored by git.

Exit codes: 0 ok, 1 a check or the guard failed, 2 usage or environment error.
"""
from __future__ import annotations

import argparse
import hashlib
import html.parser
import json
import os
import re
import secrets
import shutil
import stat
import subprocess
import sys
import tempfile
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import work_normalise  # noqa: E402
import work_render  # noqa: E402

SCHEMA = 1
KINDS = ("deck", "poster", "page", "copy")
# A video is registered as a work (adopt --kind video) so it is listed with the others, but
# Pollinate does not make it: the video skill renders and checks its own film, so open, cut
# and render refuse it.
VIDEO = "video"
ALL_KINDS = KINDS + (VIDEO,)
# Kinds whose rendered output carries the person's brand signature (kinds/*.md): a deck on
# its closing slide, a poster and a page in the footer. Copy is text for a platform post.
SIGNED_KINDS = ("poster",)   # the old brand gate judged posters only; a deck or page is often made for work
DEFAULT_SRC = {"deck": "src/deck.html", "poster": "src/index.html",
               "page": "src/index.html", "copy": "src/copy.md"}
DEFAULT_SIZE = {"deck": "1920x1080", "poster": "1080x1350", "page": "1200x800", "copy": "1080x1080"}
DEFAULT_FORMATS = {"deck": ["html", "pdf", "png", "pptx"], "poster": ["png"],
                   "page": ["png", "html"], "copy": ["md"]}
KNOWN_FORMATS = {"html", "pdf", "png", "pptx", "md"}
SHARED = "_shared"
WHOLE = "main"
ID_ATTR = "data-slide-id"
EXISTING_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}\Z")
GITIGNORE_LINES = ("out/", "review/", ".render-tmp-*/", ".pollinate-draft/")
# The agent's own copy of the source while a revision is open: open writes it, the agent
# edits only it, and cut folds the person's changes to the source in (_merge_revision).
DRAFT = ".pollinate-draft"
ORDER = "order"
SKELETON = {
    "deck": ('<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
             '<title>{title}</title>\n<link rel="stylesheet" href="shared.css">\n</head>\n'
             '<body>\n</body>\n</html>\n'),
    "poster": ('<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
               '<title>{title}</title>\n</head>\n<body>\n</body>\n</html>\n'),
    "copy": "",
}
SKELETON["page"] = SKELETON["poster"]


class UsageError(Exception):
    """Wrong arguments or a work in a state the command cannot use (exit 2)."""


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def norm_hash(text: str) -> str:
    """Hash of a text unit: line ends made \\n, outer white space removed (13.1)."""
    t = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    return sha256(t.encode("utf-8", "surrogateescape"))


def dec(data: bytes) -> str:
    return data.decode("utf-8", "surrogateescape")


def enc(text: str) -> bytes:
    return text.encode("utf-8", "surrogateescape")


def write_json(path: Path, data) -> None:
    """Write JSON through a temporary file and a rename, so a crash leaves the old file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix="." + path.name + ".", dir=path.parent)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    os.replace(tmp, path)


# ── slides in the source text ──────────────────────────────────────────────

class _SectionFinder(html.parser.HTMLParser):
    """Find top-level <section> elements with their offsets in the source text."""

    def __init__(self, text: str):
        super().__init__(convert_charrefs=False)
        self.text = text
        self._line_starts = [0] + [m.end() for m in re.finditer("\n", text)]
        self.depth = 0
        self.found: list = []
        self._cur = None

    def _pos(self) -> int:
        line, col = self.getpos()
        return self._line_starts[line - 1] + col

    def handle_starttag(self, tag, attrs):
        if tag != "section":
            return
        if self.depth == 0:
            start = self._pos()
            raw = self.get_starttag_text() or ""
            self._cur = {"start": start, "tag_end": start + len(raw), "attrs": attrs,
                         "line": self.getpos()[0]}
        self.depth += 1

    def handle_endtag(self, tag):
        if tag != "section" or self.depth == 0:
            return
        self.depth -= 1
        if self.depth == 0:
            pos = self._pos()
            close = self.text.find(">", pos)
            self._cur["end"] = close + 1 if close >= 0 else len(self.text)
            self.found.append(self._cur)
            self._cur = None


def parse_slides(text: str) -> list:
    """Top-level sections in source order: [{id, start, tag_end, end, line, raw}].

    ``id`` is None when the section has no data-slide-id. Raises UsageError for
    an unclosed section, an empty or badly formed id, or a repeated id.
    """
    finder = _SectionFinder(text)
    finder.feed(text)
    finder.close()
    if finder._cur is not None:
        raise UsageError(f"the <section> on line {finder._cur['line']} is never closed")
    slides, seen = [], set()
    for f in finder.found:
        values = [v for k, v in f["attrs"] if k == ID_ATTR]
        sid = values[0] if values else None
        if values and (len(values) > 1 or sid is None or not EXISTING_ID_RE.match(sid) or sid == SHARED):
            raise UsageError(
                f"the <section> on line {f['line']} has a bad {ID_ATTR} ({sid!r}); use letters, "
                "digits, '-' or '_' (at most 64), or remove it so an id is added")
        if sid in seen:
            raise UsageError(f"{ID_ATTR}={sid!r} is used by more than one section (line {f['line']})")
        if sid:
            seen.add(sid)
        slides.append({"id": sid, "start": f["start"], "tag_end": f["tag_end"], "end": f["end"],
                       "line": f["line"], "raw": text[f["start"]:f["end"]]})
    return slides


def new_slide_id(used: set) -> str:
    """A fresh id ``s-<hex>`` not in ``used`` (4 hex digits, more if crowded)."""
    for digits in (4, 4, 4, 4, 6, 6, 8, 8, 8, 8):
        sid = "s-" + secrets.token_hex(4)[:digits]
        if sid not in used:
            return sid
    raise UsageError("could not find a free slide id")


def add_missing_ids(text: str, used: set):
    """Insert ``data-slide-id`` into every top-level section without one.

    Only the attribute text is inserted, right after ``<section``; every other
    byte stays as it was. Returns (new_text, [added ids]).
    """
    slides = parse_slides(text)
    used = set(used) | {s["id"] for s in slides if s["id"]}
    added = []
    plan = []
    for s in slides:
        if s["id"] is None:
            sid = new_slide_id(used)
            used.add(sid)
            added.append(sid)
            plan.append((s["start"] + len("<section"), f' {ID_ATTR}="{sid}"'))
    for pos, ins in reversed(plan):
        text = text[:pos] + ins + text[pos:]
    return text, added


def frame_text(text: str, slides: list) -> str:
    """The deck without its slides: each slide and the space around it is one marker."""
    parts, last = [], 0
    for s in slides:
        parts.append(text[last:s["start"]])
        parts.append("\0")
        last = s["end"]
    parts.append(text[last:])
    joined = "".join(parts).replace("\r\n", "\n").replace("\r", "\n")
    joined = re.sub(r"\s*\0\s*", "\0", joined)
    return re.sub("\0+", "\0", joined)


# ── the work ───────────────────────────────────────────────────────────────

def work_dir_of(value: str) -> Path:
    return Path(value).expanduser().resolve()


def load_meta(wdir: Path) -> dict:
    path = wdir / "work.json"
    if not path.is_file():
        raise UsageError(f"{wdir} is not a work (no work.json); run init or adopt first")
    try:
        meta = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise UsageError(f"{path} is not valid JSON: {exc}") from None
    if meta.get("schema") != SCHEMA or meta.get("kind") not in ALL_KINDS:
        raise UsageError(f"{path} is not a schema {SCHEMA} work.json")
    return meta


def save_meta(wdir: Path, meta: dict) -> None:
    write_json(wdir / "work.json", meta)


def src_layout(wdir: Path, meta: dict):
    """(src_root, source path relative to src_root, standard layout?)."""
    src = Path(meta["src"])
    if src.is_absolute() or ".." in src.parts:
        raise UsageError(f"work.json src must be a path inside the work, not {meta['src']}")
    if src.parts and src.parts[0] == "src" and len(src.parts) > 1:
        return wdir / "src", Path(*src.parts[1:]).as_posix(), True
    return wdir, src.as_posix(), False


def _skip_name(name: str) -> bool:
    return name.startswith(".")


def collect_files(wdir: Path, meta: dict, keep=()) -> dict:
    """The files of the current source: {key: bytes}; the source itself is one of them.

    Standard layout (source under src/): every file under src/ (dot files are
    skipped). A source elsewhere (an adopted folder): the source and the local
    files it uses, read through its CSS too, plus every ``keep`` key (the base
    version's shared files) that still exists, so a file a slide stops using is
    still guarded and only a real deletion counts as one.
    """
    root, rel, standard = src_layout(wdir, meta)
    source = root / rel
    if not source.is_file():
        raise UsageError(f"source file not found: {source}")
    files = {rel: source.read_bytes()}
    if standard:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(d for d in dirnames if not _skip_name(d))
            for name in sorted(filenames):
                if _skip_name(name):
                    continue
                p = Path(dirpath) / name
                if p.is_symlink() and not _inside(p.resolve(), root.resolve()):
                    continue
                key = p.relative_to(root).as_posix()
                if key != rel:
                    files[key] = p.read_bytes()
    else:
        skip = {(wdir / d).resolve() for d in (".versions", "out", "review", DRAFT)}
        for p in sorted(work_render.local_files_of(root, source)):
            if any(_inside(p, s) for s in skip) or not p.is_file():
                continue
            key = p.relative_to(root.resolve()).as_posix()
            if key != rel:
                files[key] = p.read_bytes()
        for key in keep:
            p = _safe_join(root, key)
            if key not in files and key != rel and p is not None and p.is_file():
                files[key] = p.read_bytes()
    return files


def _safe_join(root: Path, rel_path: str):
    """root/rel_path when it is a relative path that stays inside root, else None."""
    rp = Path(rel_path or "")
    if not rel_path or rp.is_absolute() or ".." in rp.parts:
        return None
    target = (root / rp).resolve()
    return target if _inside(target, root.resolve()) else None


def _inside(path: Path, root: Path) -> bool:
    try:
        path.relative_to(root)
        return True
    except ValueError:
        return False


def compute_state(meta: dict, files: dict, rel: str) -> dict:
    """Slide order and hashes (13.1) for a set of source files."""
    text = dec(files[rel])
    shared = {k: sha256(v) for k, v in files.items() if k != rel}
    if meta["kind"] == "deck":
        slides = parse_slides(text)
        missing = [s["line"] for s in slides if not s["id"]]
        if missing:
            raise UsageError(f"sections on lines {missing} have no {ID_ATTR}")
        order = [s["id"] for s in slides]
        hashes = {s["id"]: norm_hash(s["raw"]) for s in slides}
        shared[rel] = norm_hash(frame_text(text, slides))
        raws = {s["id"]: s["raw"] for s in slides}
    else:
        order = [WHOLE]
        hashes = {WHOLE: norm_hash(text)}
        raws = {WHOLE: text}
    hashes[SHARED] = dict(sorted(shared.items()))
    return {"slides": order, "hashes": hashes, "raws": raws}


def used_ids(meta: dict) -> set:
    ids = set(meta.get("slides") or [])
    for v in meta.get("versions", []):
        ids.update(k for k in v.get("hashes", {}) if k != SHARED)
    return ids


def version_entry(meta: dict, vid):
    for v in meta.get("versions", []):
        if v["id"] == vid:
            return v
    return None


def _taken_ids(meta: dict, wdir) -> set:
    """Version ids in work.json and snapshot folders on disk (a crash may leave one)."""
    taken = {v["id"] for v in meta.get("versions", [])}
    vroot = Path(wdir) / ".versions" if wdir else None
    if vroot and vroot.is_dir():
        taken.update(p.name for p in vroot.iterdir() if not p.name.startswith("."))
    return taken


TRY_RE = re.compile(r"-try\d+\Z")


def next_version_id(meta: dict, wdir=None) -> str:
    """The next version number. A failed cut's try (``v003-try1``) holds no number: the
    person's versions stay v001, v002, v003 however many cuts failed on the way."""
    nums = [int(m.group(1)) for vid in _taken_ids(meta, wdir) if not TRY_RE.search(vid)
            for m in [re.match(r"v(\d+)", vid)] if m]
    return f"v{max(nums, default=0) + 1:03d}"


def try_version_id(meta: dict, wdir, vid: str) -> str:
    """The id of a failed cut that would have been ``vid``: ``<vid>-try<N>``, N from 1."""
    taken = _taken_ids(meta, wdir)
    n = 1
    while f"{vid}-try{n}" in taken:
        n += 1
    return f"{vid}-try{n}"


def user_version_id(meta: dict, wdir=None) -> str:
    cur = meta.get("current")
    root = re.sub(r"-user\d*$", "", cur) if cur else next_version_id(meta, wdir)
    taken = _taken_ids(meta, wdir)
    vid, n = f"{root}-user", 1
    while vid in taken:
        n += 1
        vid = f"{root}-user{n}"
    return vid


def _readonly_tree(path: Path) -> None:
    for dirpath, _dirs, files in os.walk(path):
        for name in files:
            p = Path(dirpath) / name
            p.chmod(stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)


def stage_snapshot(wdir: Path, vid: str, files: dict) -> Path:
    """Write the source files of a new version into a staging folder under .versions/."""
    vroot = wdir / ".versions"
    if (vroot / vid).exists():
        raise UsageError(f"version {vid} already exists; versions are never written twice")
    vroot.mkdir(parents=True, exist_ok=True)
    for old in vroot.glob(".staging-*"):
        shutil.rmtree(old, ignore_errors=True)
    stage = Path(tempfile.mkdtemp(prefix=f".staging-{vid}-", dir=vroot))
    for key, data in files.items():
        dest = stage / "src" / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
    return stage


def seal_snapshot(wdir: Path, stage: Path, vid: str, extra: dict) -> None:
    """Add the json files, make the snapshot read-only and move it to .versions/<vid>."""
    if (wdir / ".versions" / vid).exists():
        raise UsageError(f"version {vid} already exists; versions are never written twice")
    for name, data in extra.items():
        write_json(stage / name, data)
    _readonly_tree(stage)
    os.replace(stage, wdir / ".versions" / vid)


def ensure_gitignore(wdir: Path) -> None:
    path = wdir / ".gitignore"
    have = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    missing = [line for line in GITIGNORE_LINES if line not in have]
    if missing:
        prefix = "" if not have or path.read_bytes().endswith(b"\n") else "\n"
        with open(path, "a", encoding="utf-8") as fh:
            fh.write(prefix + "\n".join(missing) + "\n")


# ── registry ───────────────────────────────────────────────────────────────

def _swarmws() -> Path:
    """The SwarmWS root, resolved exactly as backend config.get_swarmws (a skill script
    cannot import backend config): SWARM_WORKSPACE, then SWARMWS, then
    $SWARM_DATA_DIR/SwarmWS, then ~/.swarm-ai/SwarmWS."""
    for var in ("SWARM_WORKSPACE", "SWARMWS"):
        value = os.environ.get(var, "").strip()
        if value:
            return Path(os.path.expanduser(value))
    return Path(os.environ.get("SWARM_DATA_DIR") or Path.home() / ".swarm-ai") / "SwarmWS"


def workspace_dir() -> Path:
    return _swarmws()


def registry_path() -> Path:
    return workspace_dir() / ".pollinate" / "works.json"


def _lock(path: Path):
    try:
        import fcntl
    except ImportError:  # Windows: no lock; writes are still atomic renames
        return None
    path.parent.mkdir(parents=True, exist_ok=True)
    fh = open(path.with_suffix(".lock"), "a")
    fcntl.flock(fh, fcntl.LOCK_EX)
    return fh


def load_registry() -> dict:
    path = registry_path()
    if not path.is_file():
        return {"schema": 1, "works": []}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data.get("works"), list):
            raise ValueError("no works list")
        return data
    except (json.JSONDecodeError, ValueError, AttributeError):
        keep = path.with_name(f"works.json.corrupt-{datetime.now().strftime('%Y%m%d%H%M%S')}")
        os.replace(path, keep)
        print(f"warning: the registry was not valid JSON; kept it as {keep} and started a new one",
              file=sys.stderr)
        return {"schema": 1, "works": []}


def _prune(reg: dict) -> list:
    """Drop the entries whose folder no longer holds a work.json; returns the dropped paths.
    A work that comes back (a drive mounted again) is registered again by its next command."""
    keep, gone = [], []
    for w in reg["works"]:
        path = w.get("path") if isinstance(w, dict) else None
        if isinstance(path, str) and (Path(path) / "work.json").is_file():
            keep.append(w)
        else:
            gone.append(path)
    reg["works"] = keep
    return gone


def register(wdir: Path, meta: dict) -> None:
    lock = _lock(registry_path())
    try:
        reg = load_registry()
        _prune(reg)
        works = [w for w in reg["works"] if w.get("path") != str(wdir)]
        entry = {"path": str(wdir), "kind": meta["kind"], "title": meta.get("title") or wdir.name,
                 "updated": now_iso()}
        if meta.get("derived_from"):
            entry["derived_from"] = meta["derived_from"]
        works.append(entry)
        reg["works"] = works
        reg["schema"] = 1
        write_json(registry_path(), reg)
    finally:
        if lock:
            lock.close()


# ── guard (13.4) ───────────────────────────────────────────────────────────

class _TextRuns(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.texts, self.images = [], []

    def handle_data(self, data):
        t = " ".join(data.split())
        if t:
            self.texts.append(t)

    def handle_starttag(self, tag, attrs):
        if tag in ("img", "image", "source", "video"):
            for k, v in attrs:
                if k in ("src", "href", "xlink:href") and v:
                    self.images.append(v if not v.startswith("data:") else v[:40] + "…")


def _runs(raw: str):
    p = _TextRuns()
    p.feed(raw)
    p.close()
    return p.texts, p.images


def _short(t: str, n: int = 60) -> str:
    return t if len(t) <= n else t[: n - 1] + "…"


def change_detail(old_raw: str, new_raw: str) -> str:
    """Say in a few words what changed in a slide: a text block, an image, or markup."""
    if old_raw is None:
        return "content changed"
    ot, oi = _runs(old_raw)
    nt, ni = _runs(new_raw)
    for img in oi:
        if img not in ni:
            return f"image removed: {_short(img)}"
    for img in ni:
        if img not in oi:
            return f"image added: {_short(img)}"
    for a, b in zip(ot, nt):
        if a != b:
            return f"text changed: '{_short(a)}' -> '{_short(b)}'"
    if len(ot) > len(nt):
        return f"text removed: '{_short(ot[len(nt)])}'"
    if len(nt) > len(ot):
        return f"text added: '{_short(nt[len(ot)])}'"
    return "markup or style changed (same text and images)"


def _kept_in_order(a: list, b: list, weight) -> set:
    """Longest common subsequence of a and b with the most weight; returns the kept ids."""
    n, m = len(a), len(b)
    dp = [[0] * (m + 1) for _ in range(n + 1)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            if a[i] == b[j]:
                dp[i][j] = weight(a[i]) + dp[i + 1][j + 1]
            else:
                dp[i][j] = max(dp[i + 1][j], dp[i][j + 1])
    kept, i, j = set(), 0, 0
    while i < n and j < m:
        if a[i] == b[j] and dp[i][j] == weight(a[i]) + dp[i + 1][j + 1]:
            kept.add(a[i])
            i += 1
            j += 1
        elif dp[i + 1][j] >= dp[i][j + 1]:
            i += 1
        else:
            j += 1
    return kept


def shared_declared(note: str) -> bool:
    """The first 13.4 form, read only for an open record that has no ``shared`` key.

    A note is free text ("leave shared.css alone" contains the word), so a new
    open never takes permission from it; ``open --shared`` is the only way.
    """
    return bool(re.search(r"\bshared\b", note or "", re.I))


def guard(base, base_raws: dict, state: dict, open_: dict) -> dict:
    """Compare the new state with the base version (13.4) and return guard.json."""
    open_ = open_ or {}
    scope = list(open_.get("scope") or [])
    allowed_delete = set(scope) | set(open_.get("remove") or [])
    result = {"base": base["id"] if base else None, "scope": scope, "added": [],
              "removed_ok": [], "violations": [], "notes": [], "ok": True}
    new_order = state["slides"]
    if base is None:
        result["added"] = list(new_order)
        return result
    base_order = base.get("slides") or [k for k in base["hashes"] if k != SHARED]
    base_hashes = base["hashes"]
    new_set, base_set = set(new_order), set(base_order)
    viol = result["violations"]
    result["added"] = [s for s in new_order if s not in base_set]
    declared_add = int(open_.get("add") or 0)
    if len(result["added"]) > declared_add:
        result["notes"].append(
            f"{len(result['added'])} slides were added, the open revision declared {declared_add}")
    for pos, sid in enumerate(base_order, 1):
        if sid in new_set:
            continue
        if sid in allowed_delete:
            result["removed_ok"].append(sid)
        else:
            viol.append({"slide": sid, "kind": "deleted",
                         "detail": f"page {pos} ({sid}) of {base['id']} is gone and was not in the scope"})
    for sid in new_order:
        if sid in base_set and sid not in scope and state["hashes"][sid] != base_hashes.get(sid):
            viol.append({"slide": sid, "kind": "modified",
                         "detail": change_detail(base_raws.get(sid), state["raws"][sid])})
    common_base = [s for s in base_order if s in new_set]
    common_new = [s for s in new_order if s in base_set]
    kept = _kept_in_order(common_base, common_new, lambda s: 1 if s in scope else 1000)
    for sid in common_base:
        if sid not in kept and sid not in scope:
            viol.append({"slide": sid, "kind": "moved",
                         "detail": f"was page {base_order.index(sid) + 1} of {base['id']}, "
                                   f"is now page {new_order.index(sid) + 1}"})
    allowed = open_["shared"] if "shared" in open_ else shared_declared(open_.get("note", ""))
    if not allowed:
        old_shared = base_hashes.get(SHARED, {})
        new_shared = state["hashes"][SHARED]
        for key, h in old_shared.items():
            if key not in new_shared:
                viol.append({"slide": SHARED, "kind": "deleted", "detail": f"shared file deleted: {key}"})
            elif new_shared[key] != h:
                what = ("the deck outside its slides (head, styles, scripts) changed"
                        if key == base.get("source") else f"shared file changed: {key}")
                viol.append({"slide": SHARED, "kind": "modified", "detail": what})
    result["ok"] = not viol
    return result


# ── the agent's draft, and the merge at cut ────────────────────────────────

def draft_root(wdir: Path) -> Path:
    return wdir / DRAFT


def _missing_draft(wdir: Path, path: Path) -> UsageError:
    return UsageError(
        f"the revision's draft {path} is missing; run work.py open --dir {wdir} --scope <ids> "
        f"again to restore it as it was at open (edits you made in it are gone; the "
        f"person's edits to the source are kept)")


DRAFT_MARK = ".pollinate-draft-of-work"


def write_draft(wdir: Path, files: dict) -> None:
    """The agent's draft: the source files under .pollinate-draft/, keyed as in a version
    snapshot. A folder of that name that work.py did not make (no mark file) is the
    person's: it is never deleted, open refuses instead."""
    root = draft_root(wdir)
    if root.is_symlink() or (root.exists() and not (root / DRAFT_MARK).is_file()):
        raise UsageError(f"{root} exists and was not made by work.py; move it away, then open again")
    if root.exists():
        shutil.rmtree(root)
    root.mkdir()
    (root / DRAFT_MARK).write_text("the agent's draft of an open Pollinate revision; work.py owns it\n",
                                   encoding="utf-8")
    for key, data in files.items():
        dest = _safe_join(root, key)
        if dest is None:
            raise UsageError(f"source file {key!r} is not inside the work")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)


def _restore_draft(wdir: Path, meta: dict, op: dict) -> None:
    """Rebuild a lost draft as it was made: from files that hash to ``open.start``.

    The base version's snapshot when it matches the start (an open without --mine), else
    the source when it still matches the start (nobody edited it since open). Anything
    else would put the person's edits since open into the agent's draft, so it refuses.
    """
    root, rel, _ = src_layout(wdir, meta)
    start = op.get("start") or {}
    want = (start.get("slides"), start.get("hashes"))
    base = version_entry(meta, op.get("base")) if op.get("base") else None
    candidates = []
    if base is not None:
        candidates.append(_tree_files(wdir / ".versions" / base["id"] / "src"))
    candidates.append(collect_files(wdir, meta, keep=(start.get("hashes") or {}).get(SHARED, {})))
    for files in candidates:
        try:
            st = compute_state(meta, files, rel) if rel in files else None
        except UsageError:
            st = None
        if st is not None and (st["slides"], st["hashes"]) == want:
            write_draft(wdir, files)
            return
    raise UsageError(
        "the revision's draft is missing and cannot be rebuilt as it was at open: the open "
        "started from edits that are in no version, and the source changed since. Tell the "
        "person; their source is untouched")


def _tree_files(root: Path) -> dict:
    """Every file under root (dot names skipped, no symlink out): {key: bytes}."""
    files = {}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if not _skip_name(d))
        for name in sorted(filenames):
            p = Path(dirpath) / name
            if _skip_name(name) or (p.is_symlink() and not _inside(p.resolve(), root.resolve())):
                continue
            files[p.relative_to(root).as_posix()] = p.read_bytes()
    return files


def collect_draft(wdir: Path, meta: dict) -> dict:
    """The draft's files. In an adopted folder (source outside src/) the draft holds only the
    files the source used at open, so a file of the work's folder that the draft's source
    starts to use is read from the folder, as collect_files would."""
    root, rel, standard = src_layout(wdir, meta)
    source = draft_root(wdir) / rel
    if not source.is_file():
        raise _missing_draft(wdir, source)
    files = _tree_files(draft_root(wdir))
    if not standard:
        inl = work_render.Inliner(root, [], fetch=False)
        inl.html(dec(files[rel]), (root / rel).parent)
        skip = {(wdir / d).resolve() for d in (".versions", "out", "review", DRAFT)}
        for p in sorted(inl.used_files):
            if any(_inside(p, s) for s in skip) or not p.is_file() or not _inside(p, root.resolve()):
                continue
            key = p.relative_to(root.resolve()).as_posix()
            files.setdefault(key, p.read_bytes())
    return files


def _conflict_detail(s, a, p) -> str:
    if p is None:
        return "the person deleted it after open; your draft changed it"
    if a is None:
        return "your draft deletes it; the person changed it after open"
    if s is None:
        return "you and the person both added it, differently"
    return "the person changed it after open, and your draft changed it differently"


def _merge_order(so: list, ao: list, po: list, present: set, override: set,
                 overrode: list, conflicts: list):
    """The slide order of the merge, or None on a conflict.

    Slides both sides still have keep the order of the side that moved them (both moved
    them the same way is no conflict); a slide only the other side has goes after the
    slide before it there. ``present`` is the slides the merge keeps.
    """
    common = set(so) & set(ao) & set(po)
    sc, ac, pc = ([x for x in seq if x in common] for seq in (so, ao, po))
    if pc == sc or pc == ac:
        primary, secondary = ao, po
    elif ac == sc:
        primary, secondary = po, ao
    elif ORDER in override:
        overrode.append(ORDER)
        primary, secondary = ao, po
    else:
        conflicts.append({"slide": ORDER, "detail": "you and the person both moved slides, differently"})
        return None
    out = [x for x in primary if x in present]
    for i, sid in enumerate(secondary):
        if sid in present and sid not in out:
            prev = next((y for y in reversed(secondary[:i]) if y in out), None)
            out.insert(out.index(prev) + 1 if prev else 0, sid)
    return out


def _build_deck(text: str, order: list, raws: dict, relayout: bool = True):
    """``text`` (the deck whose frame the merge keeps) with its slides replaced by ``order``.

    Same slides in the same order: each one is replaced in place. Otherwise (``relayout``)
    the slides are laid out again with the space ``text`` has between its slides; None when
    something other than white space stands between them (its place in a new order is
    unknown), or when ``relayout`` is off.
    """
    slides = parse_slides(text)
    if [s["id"] for s in slides] == order:
        for s in reversed(slides):
            text = text[:s["start"]] + raws[s["id"]] + text[s["end"]:]
        return text
    if not slides or not relayout:
        return None
    gaps = [text[a["end"]:b["start"]] for a, b in zip(slides, slides[1:])]
    if any(g.strip() for g in gaps):
        return None
    sep = gaps[0] if gaps else "\n"
    return text[:slides[0]["start"]] + sep.join(raws[i] for i in order) + text[slides[-1]["end"]:]


def _merge_revision(meta: dict, rel: str, start: dict, agent: tuple, person: tuple,
                    override: set, person_wins: bool = False) -> dict:
    """Fold the person's changes to the source since open into the agent's draft.

    Who made a change is known by where it was made, never guessed from its content: the
    agent writes only its draft, the person the source (an agent write to the source that
    SwarmAI's write record names was already taken out of ``person``, agent_source_writes); ``start`` is the source's slide
    order and hashes that open recorded. ``agent`` and ``person`` are (state, files) of
    the draft and of the source now. Per unit (a slide, a shared file, the deck outside
    its slides, the slide order): a unit one side changed takes that side's version; both
    changed it the same way is no conflict; both changed it differently is a conflict,
    unless ``override`` names it (the person chose the revision's version).

    ``person_wins`` (close): a unit both changed differently takes the person's version
    instead of being a conflict.

    Returns {"files", "folded", "overrode", "conflicts"}; "files" is None on a conflict.
    """
    a_state, a_files = agent
    p_state, p_files = person
    sh, ah, ph = start.get("hashes") or {}, a_state["hashes"], p_state["hashes"]
    folded, overrode, conflicts = [], [], []

    def side(unit, s, a, p, what=""):
        if p == s or p == a:
            return "agent"
        if a == s:
            folded.append(unit)
            return "person"
        if unit in override:
            overrode.append(unit)
            return "agent"
        if person_wins:
            folded.append(unit)
            return "person"
        conflicts.append({"slide": unit, "detail": what + _conflict_detail(s, a, p)})
        return "agent"

    so = list(start.get("slides") or [])
    present, raws = set(), {}
    for sid in dict.fromkeys(so + a_state["slides"] + p_state["slides"]):
        who = side(sid, sh.get(sid), ah.get(sid), ph.get(sid))
        st = a_state if who == "agent" else p_state
        if sid in st["raws"]:
            present.add(sid)
            raws[sid] = st["raws"][sid]
    files, frame = {}, a_files
    s_sh, a_sh, p_sh = sh.get(SHARED) or {}, ah[SHARED], ph[SHARED]
    for key in sorted(set(s_sh) | set(a_sh) | set(p_sh)):
        what = "the deck outside its slides: " if key == rel else f"shared file {key}: "
        theirs = side(key, s_sh.get(key), a_sh.get(key), p_sh.get(key), what) == "person"
        if key == rel:
            frame = p_files if theirs else a_files
        elif key in (p_files if theirs else a_files):
            files[key] = (p_files if theirs else a_files)[key]
    order = _merge_order(so, a_state["slides"], p_state["slides"], present, override,
                         overrode, conflicts)
    if order is not None:
        if meta["kind"] == "deck":
            # Neither side changed the deck outside its slides: both texts carry that frame,
            # so the one whose slides already stand in the merged order is used in place.
            texts = [frame] + ([p_files if frame is a_files else a_files]
                               if a_sh.get(rel) == p_sh.get(rel) else [])
            text = next((t for t in (_build_deck(dec(f[rel]), order, raws, relayout=False)
                                     for f in texts) if t is not None), None)
            if text is None:
                text = _build_deck(dec(frame[rel]), order, raws)
            if text is None:
                conflicts.append({"slide": ORDER, "detail": "the slide order cannot be merged into the "
                                  "deck's frame (it has content between its slides): make the same "
                                  "slide move in your draft, then cut"})
            else:
                files[rel] = enc(text)
        else:
            files[rel] = enc(raws.get(WHOLE, ""))
    return {"files": None if conflicts else files, "folded": folded, "overrode": overrode,
            "conflicts": conflicts}


def _write_source(wdir: Path, meta: dict, root: Path, expected: dict, files: dict) -> None:
    """Write the merged files into the source, only if it still holds ``expected``.

    A file whose bytes did not change is not written, so the person's files are touched
    only where the merge differs from them. Every new file is written to a temporary file
    next to it first; the source is compared with ``expected`` once more after that, and
    only then are the files swapped in by rename, so a save the person makes during cut
    stops the write instead of being overwritten, and a failed write leaves no half file.
    """
    plan = []
    for key, data in files.items():
        if expected.get(key) != data:
            plan.append((key, data))
    plan += [(key, None) for key in expected if key not in files]
    temps = {}
    try:
        for key, data in plan:
            dest = _safe_join(root, key)
            if dest is None:
                raise UsageError(f"merged file {key!r} is not inside the source folder")
            if data is None:
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            fd, tmp = tempfile.mkstemp(prefix=f".{dest.name}.", suffix=".pollinate-tmp", dir=dest.parent)
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
            os.chmod(tmp, stat.S_IMODE(dest.stat().st_mode) if dest.exists() else 0o644)
            temps[key] = tmp
        if collect_files(wdir, meta, keep=tuple(expected)) != expected:
            raise UsageError("the source changed on disk while cut ran (the person may be editing it); "
                             "nothing was written and no version was made. Run cut again.")
        for key, data in plan:
            if data is not None:
                os.replace(temps.pop(key), _safe_join(root, key))
            elif (root / key).is_symlink():
                (root / key).unlink()           # the link itself, never what it points to
            elif _safe_join(root, key).is_file():
                _safe_join(root, key).unlink()
    finally:
        for tmp in temps.values():
            Path(tmp).unlink(missing_ok=True)


# ── who wrote the source: the product's record of agent writes ─────────────

# The write record SwarmAI keeps in a work folder (backend/core/work_write_record.py,
# its RECORD_DIR): one entry per agent tool call that changed a file of the work, with
# the file's content before and after. A person's edit (in the app, in an editor) is no
# agent tool call and is never in it; with no SwarmAI session (by hand, CI) there is no
# record and nothing below changes anything.
WRITES = ".pollinate-writes"
_SHA_RE = re.compile(r"[0-9a-f]{64}\Z")
_WRITE_TOOLS = ("Write", "Edit", "MultiEdit", "NotebookEdit", "Bash")
_SESSION_RE = re.compile(r"[A-Za-z0-9_.:-]{1,128}\Z")
_FILE_RE = re.compile(r"[^\x00-\x1f]{1,1024}\Z")


def _valid_entry(e) -> bool:
    """A record entry in the shape core/work_write_record writes. Its strings reach the
    agent in open's and cut's messages, so a planted log (a cloned work) can put no free
    text there: anything else is dropped."""
    if not (isinstance(e, dict) and e.get("v") == 1 and isinstance(e.get("t"), (int, float))
            and e.get("tool") in _WRITE_TOOLS and isinstance(e.get("file"), str)
            and _FILE_RE.match(e["file"]) and ".." not in e["file"].split("/")
            and not e["file"].startswith("/")):
        return False
    if e.get("session") is not None and not (isinstance(e["session"], str) and _SESSION_RE.match(e["session"])):
        return False
    if not isinstance(e.get("at"), str) or _epoch(e["at"]) is None:
        return False
    return all(e.get(k) is None or (isinstance(e[k], str) and _SHA_RE.match(e[k])) for k in ("before", "after"))


def _epoch(iso):
    try:
        return datetime.fromisoformat(iso).timestamp()
    except (TypeError, ValueError):
        return None


def read_agent_writes(wdir: Path, since) -> list:
    """Entries of the work's write record at or after ``since`` (epoch seconds), oldest
    first; [] when there is none or ``since`` is unknown."""
    log = wdir / WRITES / "log.jsonl"
    if since is None or (wdir / WRITES).is_symlink() or log.is_symlink() or not log.is_file():
        return []
    out = []
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        try:
            e = json.loads(line)
        except ValueError:
            continue
        if _valid_entry(e) and e["t"] >= since:
            out.append(e)
    out.sort(key=lambda e: e["t"])
    return out


def _blob(wdir: Path, sha):
    """The bytes a record entry names, or None (not kept, missing or not matching)."""
    if not isinstance(sha, str) or not _SHA_RE.match(sha):
        return None
    path = wdir / WRITES / "blobs" / sha
    if path.is_symlink() or path.parent.is_symlink():
        return None
    try:
        data = path.read_bytes()
    except OSError:
        return None
    return data if sha256(data) == sha else None


def _same_order(a, b) -> bool:
    """Two slide orders agree on the slides both have (an added or deleted slide is no move)."""
    a, b = tuple(a or ()), tuple(b or ())
    common = set(a) & set(b)
    return [x for x in a if x in common] == [x for x in b if x in common]


def _file_units(meta: dict, rel: str, key: str, data):
    """The units one source file holds, and the hashes of its sections without an id.

    A unit is ("slide", id), ("frame",) (the deck outside its slides), ("order",) or
    ("file", key); its value is the hash the guard uses (the order: the id tuple), None
    when absent. Raises UsageError when the deck cannot be read."""
    if key != rel:
        return {("file", key): sha256(data) if data is not None else None}, set()
    if data is None:
        return {("frame",): None, ("order",): ()}, set()
    text = dec(data)
    if meta["kind"] != "deck":
        return {("slide", WHOLE): norm_hash(text)}, set()
    slides = parse_slides(text)
    units = {("slide", s["id"]): norm_hash(s["raw"]) for s in slides if s["id"]}
    units[("frame",)] = norm_hash(frame_text(text, slides))
    units[("order",)] = tuple(s["id"] for s in slides if s["id"])
    return units, {norm_hash(s["raw"]) for s in slides if not s["id"]}


def _state_units(meta: dict, rel: str, state: dict) -> dict:
    """The units of a state or version entry (its slides and hashes), as _file_units names them."""
    h = state.get("hashes") or {}
    units = {("slide", sid): h.get(sid) for sid in state.get("slides") or []}
    for key, val in (h.get(SHARED) or {}).items():
        units[("frame",) if key == rel else ("file", key)] = val
    if meta["kind"] == "deck":
        units[("order",)] = tuple(state.get("slides") or [])
    return units


def _unit_name(unit, rel: str) -> str:
    return unit[1] if unit[0] in ("slide", "file") else (rel if unit[0] == "frame" else ORDER)


def agent_source_writes(wdir: Path, meta: dict, rel: str, ref: dict, files: dict, raw: dict,
                        since, idless=None) -> dict:
    """The changes of the source since ``ref`` that the write record says an agent made.

    ``ref`` is the state the changes are counted from (open's ``start`` at cut, the current
    version at open); ``files`` the source now (sections given ids in memory, ``idless``
    maps each such id to its section's hash before), ``raw`` the same files as on disk.
    A unit changed since ``ref`` is the agent's when the last recorded agent write that
    changed it left exactly what the source holds now; the person changing it after that
    makes it theirs again. Its content before the agent's writes (the first of a run of
    agent writes, each starting from what the one before left) is what the person had.

    Returns {"units": [{unit, kind, file, session, tool, at}], "files": the source with
    those units put back as they were before the agent wrote them (None when the deck
    cannot be put together again), "opaque": [files an agent write still holds whose
    content the record could not keep]}. All empty without a record.
    """
    out = {"units": [], "files": files, "opaque": []}
    entries = read_agent_writes(wdir, since)
    if not entries:
        return out
    root, _rel, standard = src_layout(wdir, meta)
    keys = set(files) | set(raw) | set(((ref.get("hashes") or {}).get(SHARED) or {})) | {rel}

    def key_of(f: str):
        if standard:
            return f[len("src/"):] if f.startswith("src/") else None
        return f

    writes = []         # (entry, key, before units, after units, before content)
    agent_idless = set()
    for e in entries:
        key = key_of(e["file"])
        if key not in keys:
            continue
        bdata = _blob(wdir, e.get("before")) if e.get("before") else None
        adata = _blob(wdir, e.get("after")) if e.get("after") else None
        lost = ((e.get("before") and bdata is None) or (key == rel and e.get("after") and adata is None))
        try:
            if lost or e.get("unsure"):
                raise UsageError("content not kept, or the call waited")
            bu, bidl = _file_units(meta, rel, key, bdata)
            au, aidl = _file_units(meta, rel, key, adata) if key == rel else (
                {("file", key): e.get("after")}, set())
        except UsageError:
            out["opaque"].append({"file": key, "after": e.get("after"), "entry": e})
            continue
        agent_idless |= aidl - bidl
        writes.append((e, key, bu, au, bdata))
    cur = _state_units(meta, rel, compute_state(meta, files, rel))
    base = _state_units(meta, rel, ref)
    changed = [u for u in dict.fromkeys(list(base) + list(cur))
               if not (_same_order(cur.get(u), base.get(u)) if u == ("order",) else cur.get(u) == base.get(u))]
    # an agent write the record could not keep, still on disk as it left it
    for o in out["opaque"]:
        now = raw.get(o["file"])
        if (sha256(now) if now is not None else None) == o["after"] and any(
                (u[0] in ("slide", "frame", "order") and o["file"] == rel) or u == ("file", o["file"])
                for u in changed):
            continue
        o["stale"] = True
    out["opaque"] = [{"file": o["file"], "session": o["entry"].get("session"), "tool": o["entry"].get("tool"),
                      "at": o["entry"].get("at"),
                      "why": ("the call never named, ran in or met this work, so a save of the person's "
                              "while it ran looks the same" if o["entry"].get("unmet") is True else
                              "the call took long enough for the person to have saved while it waited or "
                              "ran" if o["entry"].get("unsure") else "the change was too large to record")}
                     for o in out["opaque"] if not o.get("stale")]
    found = {}
    for u in changed:
        eq = _same_order if u == ("order",) else (lambda a, b: a == b)
        chain = [w for w in writes if u in w[2] or u in w[3]]
        chain = [w for w in chain if not eq(w[2].get(u), w[3].get(u))]
        if not chain or not eq(cur.get(u), chain[-1][3].get(u)):
            continue
        t = len(chain) - 1
        while t > 0 and eq(chain[t - 1][3].get(u), chain[t][2].get(u)):
            t -= 1
        if eq(cur.get(u), chain[t][2].get(u)):
            continue
        found[u] = (chain[t], chain[-1][0])
    added = [sid for sid, h in (idless or {}).items() if h in agent_idless]
    if not found and not added:
        return out
    infos = []
    for u, (_w, last) in found.items():
        infos.append({"unit": _unit_name(u, rel), "kind": u[0], "file": last["file"],
                      "session": last.get("session"), "tool": last.get("tool"), "at": last.get("at")})
    for sid in added:
        e = next((w[0] for w in reversed(writes) if w[1] == rel), {})
        infos.append({"unit": sid, "kind": "slide", "file": e.get("file"), "session": e.get("session"),
                      "tool": e.get("tool"), "at": e.get("at")})
    out["units"] = infos
    out["files"] = _undo_units(meta, rel, files, found, added)
    return out


def _undo_units(meta: dict, rel: str, files: dict, found: dict, added: list):
    """``files`` with every unit in ``found`` put back as it was before the agent's writes
    and the sections in ``added`` (the agent's, without an id) taken out; None when the
    deck cannot be put together again."""
    files = dict(files)
    deck_units = {u: w for u, w in found.items() if u[0] in ("slide", "frame", "order")}
    for u, (w, _last) in found.items():
        if u[0] == "file":
            if w[4] is None:
                files.pop(u[1], None)
            else:
                files[u[1]] = w[4]
    if not deck_units and not added:
        return files
    if meta["kind"] != "deck":
        w = deck_units.get(("slide", WHOLE))
        if w is not None:
            files[rel] = w[0][4] if w[0][4] is not None else b""
        return files
    text = dec(files[rel])
    slides = parse_slides(text)
    order = [s["id"] for s in slides]
    raws = {s["id"]: s["raw"] for s in slides}

    def before(w):
        btext = dec(w[4]) if w[4] is not None else ""
        bslides = parse_slides(btext) if btext else []
        return btext, [s["id"] for s in bslides if s["id"]], {s["id"]: s["raw"] for s in bslides if s["id"]}

    for sid in added:
        if sid in raws:
            order.remove(sid)
            raws.pop(sid)
    for u, (w, _last) in deck_units.items():
        if u[0] != "slide":
            continue
        _bt, border, braws = before(w)
        sid = u[1]
        if sid not in braws:
            if sid in raws:
                order.remove(sid)
                raws.pop(sid)
            continue
        raws[sid] = braws[sid]
        if sid not in order:
            i = border.index(sid)
            prev = next((y for y in reversed(border[:i]) if y in order), None)
            order.insert(order.index(prev) + 1 if prev else 0, sid)
    if ("order",) in deck_units:
        _bt, border, _br = before(deck_units[("order",)][0])
        new = [x for x in border if x in raws]
        for i, sid in enumerate(order):
            if sid not in new:
                prev = next((y for y in reversed(order[:i]) if y in new), None)
                new.insert(new.index(prev) + 1 if prev else 0, sid)
        order = new
    frame = text
    if ("frame",) in deck_units:
        frame = before(deck_units[("frame",)][0])[0]
    built = _build_deck(frame, order, raws)
    if built is None:
        return None
    files[rel] = enc(built)
    return files


def _slide_label(unit: dict, order: list) -> str:
    if unit["kind"] == "slide":
        sid = unit["unit"]
        return f"slide {order.index(sid) + 1} ({sid})" if sid in order else f"slide {sid}"
    if unit["kind"] == "frame":
        return "the deck outside its slides"
    if unit["kind"] == "order":
        return "the slide order"
    return f"shared file {unit['unit']}"


def _agent_words(units: list, order: list) -> str:
    """'slide 3 (s-7f3a) (Write, 2026-11-30T08:00:01.123+00:00, session S)' for each unit."""
    parts = []
    for u in units:
        how = ", ".join(x for x in (u.get("tool"), u.get("at"),
                                    f"session {u['session']}" if u.get("session") else None) if x)
        parts.append(f"{_slide_label(u, order)} ({how})" if how else _slide_label(u, order))
    return "; ".join(parts)


# ── commands ───────────────────────────────────────────────────────────────

def _parse_ids(value) -> list:
    return [x.strip() for x in (value or "").split(",") if x.strip()]


def _parse_formats(value, kind: str) -> list:
    if not value:
        return list(DEFAULT_FORMATS[kind])
    fmts = _parse_ids(value)
    bad = [f for f in fmts if f not in KNOWN_FORMATS]
    if bad:
        raise UsageError(f"unknown formats {bad}; use {sorted(KNOWN_FORMATS)}")
    return fmts


def _size(value: str) -> dict:
    try:
        return work_render.parse_size(value)
    except ValueError as exc:
        raise UsageError(str(exc)) from None


def _print(obj) -> None:
    print(json.dumps(obj, indent=1, ensure_ascii=False))


def _session() -> str | None:
    """The chat session running this command (SWARM_APP_SESSION_ID), or None.

    Recorded on the open revision and on each cut, so the overlay can take the person back
    to the chat that is changing the work."""
    sid = os.environ.get("SWARM_APP_SESSION_ID", "").strip()
    return sid or None


def _refuse_video(meta: dict) -> None:
    if meta.get("kind") == VIDEO:
        raise UsageError("a video is listed as a work but not made by work.py: the video skill "
                         "renders and checks it; open, cut and render do not apply")


def cmd_init(args) -> int:
    wdir = work_dir_of(args.dir)
    if (wdir / "work.json").exists():
        raise UsageError(f"{wdir} is already a work")
    src_rel = DEFAULT_SRC[args.kind]
    if (wdir / src_rel).exists():
        raise UsageError(f"{wdir / src_rel} already exists; use adopt for an existing work")
    size = _size(args.size or DEFAULT_SIZE[args.kind])
    (wdir / "src").mkdir(parents=True, exist_ok=True)
    (wdir / src_rel).write_text(SKELETON[args.kind].replace("{title}", _html_escape(args.title))
                                .replace('<html lang="en">', f'<html lang="{lang_of(args.title)}">'),
                                encoding="utf-8")
    if args.kind == "deck" and not (wdir / "src" / "shared.css").exists():
        (wdir / "src" / "shared.css").write_text("", encoding="utf-8")
    meta = {"schema": SCHEMA, "kind": args.kind, "title": args.title, "style": args.style,
            "size": size, "src": src_rel, "slides": [], "current": None, "open": None, "versions": []}
    save_meta(wdir, meta)
    ensure_gitignore(wdir)
    register(wdir, meta)
    _print({"work": str(wdir), "kind": args.kind, "src": src_rel})
    return 0


def lang_of(text: str) -> str:
    """The page language a title is written in: ``ja`` with kana, ``ko`` with hangul, ``zh``
    with Han characters, else ``en`` (the browser picks CJK glyph shapes and line breaking
    by it)."""
    if re.search(r"[\u3040-\u30ff\u31f0-\u31ff]", text or ""):
        return "ja"
    if re.search(r"[\uac00-\ud7af\u1100-\u11ff]", text or ""):
        return "ko"
    if re.search(r"[\u3400-\u4dbf\u4e00-\u9fff\uf900-\ufaff]", text or ""):
        return "zh"
    return "en"


def _html_escape(t: str) -> str:
    return t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


def _title_of(text: str, fallback: str) -> str:
    m = re.search(r"<title[^>]*>(.*?)</title>", text, re.I | re.S)
    return " ".join(m.group(1).split()) if m and m.group(1).strip() else fallback


def _adopt_video(wdir: Path, args) -> int:
    """Register a video project in place: work.json with kind video and no versions.

    It may be registered as soon as it is started: the folder needs a brief.md, a
    storyboard.json or a film in out/*.mp4 (an empty folder is refused). Until the film
    exists the overlay shows it in progress, with its stage read from those files. The
    chat session running adopt (SWARM_APP_SESSION_ID) is recorded as ``session``, so the
    overlay can open the chat that is making it.

    Its title, size and style come from the arguments, else from the video's
    storyboard.json (title, width, height, style) when it already has one; otherwise they
    stay null and the overlay reads them from the storyboard once it is written (a video
    registered at its brief has none yet), then the folder name.

    ``--derived-from`` (a new cut made from an earlier film, e.g. by the video skill's
    derive.py) is stored as ``derived_from``: the earlier project's absolute path."""
    has_film = any(p.is_file() for p in (wdir / "out").glob("*.mp4"))
    if not (has_film or (wdir / "brief.md").is_file() or (wdir / "storyboard.json").is_file()):
        raise UsageError(f"{wdir} has no brief.md, storyboard.json or out/*.mp4; "
                         "write the brief first, then register the video")
    board = {}
    try:
        loaded = json.loads((wdir / "storyboard.json").read_text(encoding="utf-8"))
        board = loaded if isinstance(loaded, dict) else {}
    except (OSError, ValueError):
        board = {}
    if args.size:
        size = _size(args.size)
    elif isinstance(board.get("width"), int) and isinstance(board.get("height"), int):
        size = {"w": board["width"], "h": board["height"]}
    else:
        size = None
    title = args.title or (board.get("title") if isinstance(board.get("title"), str) else None)
    style = args.style or (board.get("style") if isinstance(board.get("style"), str) else None)
    derived = _derived_from(wdir, getattr(args, "derived_from", None))
    meta = {"schema": SCHEMA, "kind": VIDEO, "title": title, "style": style, "size": size,
            "src": None, "slides": [], "current": None, "open": None, "versions": [],
            "session": _session()}
    if derived:
        meta["derived_from"] = derived
    save_meta(wdir, meta)
    register(wdir, meta)
    _print({"work": str(wdir), "kind": VIDEO, "title": title or wdir.name, "film": has_film})
    return 0


def _derived_from(wdir: Path, value):
    """The folder a video was derived from (its earlier film), as an absolute path, or None."""
    if not value:
        return None
    src = Path(value).expanduser().resolve()
    if not src.is_dir():
        raise UsageError(f"--derived-from {value}: not a folder")
    if src == wdir.resolve():
        raise UsageError("--derived-from names the work itself")
    return str(src)


def cmd_adopt(args) -> int:
    wdir = work_dir_of(args.dir)
    if not wdir.is_dir():
        raise UsageError(f"{wdir} is not a folder")
    if (wdir / "work.json").exists():
        raise UsageError(f"{wdir} is already a work")
    if getattr(args, "derived_from", None) and args.kind != VIDEO:
        raise UsageError("--derived-from is for --kind video (a new cut made from an earlier film)")
    if args.kind == VIDEO:
        return _adopt_video(wdir, args)
    if args.src:
        src_path = Path(args.src).expanduser()
        src_path = (src_path if src_path.is_absolute() else wdir / src_path).resolve()
        if not _inside(src_path, wdir):
            raise UsageError("--src must be a file inside the work folder")
        src_rel = src_path.relative_to(wdir).as_posix()
    else:
        src_rel = DEFAULT_SRC[args.kind]
    if not (wdir / src_rel).is_file():
        raise UsageError(f"source file not found: {wdir / src_rel}; give it with --src")
    meta = {"schema": SCHEMA, "kind": args.kind, "title": "", "style": args.style,
            "size": _size(args.size or DEFAULT_SIZE[args.kind]), "src": src_rel,
            "slides": [], "current": None, "open": None, "versions": []}
    root, rel, _std = src_layout(wdir, meta)
    source = root / rel
    original = source.read_bytes()
    meta["title"] = args.title or _title_of(dec(original), wdir.name)
    normalised = None
    if args.kind == "deck" and _built_by_script(dec(original)):
        # The slides exist only once a script runs: adopt a static copy (work_normalise),
        # checked slide by slide against the page; the original stays as the origin.
        try:
            normalised = work_normalise.normalise(root, rel, meta["size"], meta["title"],
                                                  infer_size=not args.size)
        except work_normalise.NormaliseError as exc:
            _print({"error": str(exc), "normalise": exc.report})
            print(f"error: {exc}", file=sys.stderr)
            return 1
        if normalised.get("size"):
            meta["size"] = normalised["size"]      # the slides' own size, when none was asked for
        meta["origin"] = {"src": src_rel, "sha256": sha256(original), "at": now_iso(),
                          "built_by_script": True}
        src_rel = (Path(src_rel).parent / Path(normalised["source"]).name).as_posix()
        meta["src"] = src_rel
        root, rel, _std = src_layout(wdir, meta)
        source = root / rel
        original = source.read_bytes()
    had_versions = (wdir / ".versions").exists()
    try:
        added, state, vid = _store_adopted(wdir, meta, source, rel, original)
    except BaseException:
        if normalised is not None and not (wdir / "work.json").exists():
            # The adopt did not finish: what it made goes (the static copy, the snapshot it
            # sealed), so the folder is as it was and adopt can run again.
            source.unlink(missing_ok=True)
            if not had_versions:
                shutil.rmtree(wdir / ".versions", ignore_errors=True)
        raise
    ensure_gitignore(wdir)
    register(wdir, meta)
    result = {"work": str(wdir), "version": vid, "slides": state["slides"], "ids_added": added}
    if normalised is not None:
        result["normalised"] = normalised
    _print(result)
    return 0


def _store_adopted(wdir: Path, meta: dict, source: Path, rel: str, original: bytes):
    """Add missing slide ids, store v001 and write work.json (the adopt's own steps)."""
    added = []
    if meta["kind"] == "deck":
        new_text, added = add_missing_ids(dec(original), set())
        if added:
            source.write_bytes(enc(new_text))
    files = collect_files(wdir, meta)
    state = compute_state(meta, files, rel)
    vid = "v001"
    stage = stage_snapshot(wdir, vid, files)
    seal_snapshot(wdir, stage, vid, {})
    meta["versions"].append(_entry(vid, "user", [], "ok", state, rel, {}, note="adopted"))
    meta["current"] = vid
    meta["slides"] = state["slides"]
    save_meta(wdir, meta)
    return added, state, vid


def _built_by_script(text: str) -> bool:
    """A deck source whose slides a script builds: no top-level <section>, and a <script>."""
    return not parse_slides(text) and work_normalise.has_script(text)


def _entry(vid, by, scope, status, state, rel, outputs, **extra) -> dict:
    e = {"id": vid, "at": now_iso(), "by": by, "scope": list(scope), "status": status,
         "slides": list(state["slides"]), "source": rel, "hashes": state["hashes"], "outputs": outputs}
    e.update({k: v for k, v in extra.items() if v is not None})
    return e


def _differs(state: dict, base: dict) -> list:
    """Ids whose content or place differs from the base (``_shared`` included)."""
    if base is None:
        return list(state["slides"])
    changed = []
    bh = base["hashes"]
    for sid in state["slides"]:
        if state["hashes"][sid] != bh.get(sid):
            changed.append(sid)
    for sid in base.get("slides", []):
        if sid not in state["hashes"]:
            changed.append(sid)
    if state["hashes"][SHARED] != bh.get(SHARED, {}):
        changed.append(SHARED)
    if not changed and state["slides"] != base.get("slides"):
        changed.append("order")
    return changed


def _assign_ids(wdir: Path, meta: dict, source=None) -> list:
    """Give every section of the deck ``source`` (default: the work's source) an id."""
    if meta["kind"] != "deck":
        return []
    if source is None:
        root, rel, _ = src_layout(wdir, meta)
        source = root / rel
    if not source.is_file():
        raise UsageError(f"source file not found: {source}")
    text = dec(source.read_bytes())
    new_text, added = add_missing_ids(text, used_ids(meta))
    if added:
        source.write_bytes(enc(new_text))
    return added


def cmd_open(args) -> int:
    wdir = work_dir_of(args.dir)
    meta = load_meta(wdir)
    _refuse_video(meta)
    if args.add is not None and args.add < 0:
        raise UsageError("--add must be 0 or more")
    if args.scope is None and not (args.shared or args.add or args.remove):
        raise UsageError("say what the revision may change: --scope <slide ids> (may be empty), "
                         "--shared for shared files, --add N or --remove <ids>")
    scope, remove = _parse_ids(args.scope), _parse_ids(args.remove)
    if meta.get("open"):
        op = meta["open"]
        op.update({"scope": scope, "add": args.add if args.add is not None else op.get("add", 0),
                   "remove": remove, "note": args.note if args.note is not None else op.get("note", ""),
                   "shared": _shared_allowed(args), "at": now_iso()})
        if _session():
            op["session"] = _session()
        _check_ids(meta, scope + remove, meta.get("slides") or [])
        edit, note = None, "a revision was already open; scope updated, base kept"
        if op.get("draft"):
            _root, rel, _ = src_layout(wdir, meta)
            edit = draft_root(wdir) / rel
            if not edit.is_file():
                _restore_draft(wdir, meta, op)
                note += "; the draft was missing and was restored to what the source held at open"
        save_meta(wdir, meta)
        out = {"open": op, "user_version": None, "changed_by_user": [], "changed_by_agent": [],
               "edit": str(edit) if edit else None, "note": note}
        _add_scope_note(out, op, meta.get("slides") or [])
        _print(out)
        return 0
    root, rel, _ = src_layout(wdir, meta)
    # Sections without an id get one on disk here; the hash each had before lets the write
    # record still recognise one an agent added (agent_source_writes).
    idless_before = _idless_hashes(meta, root / rel)
    pre_ids = (root / rel).read_bytes() if (root / rel).is_file() else None
    added_now = _assign_ids(wdir, meta)
    idless = dict(zip(added_now, idless_before)) if len(added_now) == len(idless_before) else {}
    current = version_entry(meta, meta.get("current"))
    files = collect_files(wdir, meta, keep=(current or {}).get("hashes", {}).get(SHARED, {}))
    # the source as the write record last saw it: before open gave its sections ids
    raw = dict(files, **({rel: pre_ids} if pre_ids is not None else {}))
    state = compute_state(meta, files, rel)
    mine = bool(getattr(args, "mine", False))
    # With --mine the edits on disk belong to this revision, so a slide the agent already
    # deleted is still a current slide that --remove (or --scope) may name.
    known = state["slides"] + ([s for s in current.get("slides", []) if s not in state["slides"]]
                               if mine and current else [])
    _check_ids(meta, scope + remove, known)
    user_vid, changed, agent_changed = None, [], []
    if current is not None:
        changed = _differs(state, current)
        if changed and mine:
            # The agent says the edits on disk are its own (made before it opened). They are
            # not stored as the person's version: they stay on disk on top of current and
            # must already fit the declared scope, by the same guard cut runs. Refusing here,
            # not at cut, matters: a failed guard tells the agent to undo the change, and a
            # wrong --mine would then undo an edit the person made.
            proposed = {"scope": scope, "add": args.add or 0, "remove": remove,
                        "note": args.note or "", "shared": _shared_allowed(args)}
            g = guard(current, _base_raws(wdir, current), state, proposed)
            if not g["ok"]:
                details = "; ".join(f"{v['slide']} {v['kind']}: {v['detail']}" for v in g["violations"])
                raise UsageError(
                    f"--mine: changes on disk since {current['id']} fall outside the declared scope "
                    f"({details}). If you made them, put those slides in --scope (or --remove, or "
                    f"--shared for shared files). If the person made them, open without --mine: they "
                    f"are stored as the person's version.")
            print(f"note: {', '.join(changed)} changed on disk since {current['id']} and are kept as "
                  f"this revision's own edits (--mine); cut checks them against the scope.",
                  file=sys.stderr)
        elif changed:
            # What the write record says an agent session wrote since current is not the
            # person's: it stays in this revision as the agent's own edit (as --mine keeps
            # it), and only the rest is stored as the person's version.
            person_files, person_state = files, state
            agents = agent_source_writes(wdir, meta, rel, current, files, raw,
                                         _epoch(current.get("at")), idless)
            if agents["opaque"]:
                names = "; ".join(f"{o['file']} ({o.get('tool')}, {o.get('at')}: {o['why']})"
                                  for o in agents["opaque"])
                raise UsageError(
                    f"an agent session wrote {names} directly in the source since {current['id']}, so "
                    f"that change cannot be told apart from the person's edits. Ask the person which "
                    f"edits are theirs; nothing was stored.")
            if agents["units"]:
                person_files = agents["files"]
                words = _agent_words(agents["units"], current.get("slides") or [])
                if person_files is None:
                    raise UsageError(
                        f"an agent session wrote {words} in the source since {current['id']}, and the "
                        f"deck cannot be put together without it. Put those slides back as they are in "
                        f"{current['id']} ({wdir / '.versions' / current['id'] / 'src'}), then open "
                        f"again; nothing was stored.")
                person_state = compute_state(meta, person_files, rel)
                proposed = {"scope": scope, "add": args.add or 0, "remove": remove,
                            "note": args.note or "", "shared": _shared_allowed(args)}
                theirs = {"id": current["id"], "slides": person_state["slides"],
                          "hashes": person_state["hashes"], "source": rel}
                g = guard(theirs, person_state["raws"], state, proposed)
                if not g["ok"]:
                    details = "; ".join(f"{v['slide']} {v['kind']}: {v['detail']}" for v in g["violations"])
                    raise UsageError(
                        f"an agent session wrote {words} in the source since {current['id']}; that is "
                        f"not the person's edit, so it is not stored as their version, and it falls "
                        f"outside the declared scope ({details}). If this revision should keep it, "
                        f"put those slides in --scope (or --remove, or --shared for shared files). If "
                        f"not, put them back in src/ as they are in {current['id']} "
                        f"({wdir / '.versions' / current['id'] / 'src'}) and open again. Nothing was "
                        f"stored.")
                agent_changed = [u["unit"] for u in agents["units"]]
                print(f"note: an agent session wrote {words} in the source since {current['id']}: "
                      f"kept as this revision's own edits, not the person's; cut checks them "
                      f"against the scope.", file=sys.stderr)
            changed = _differs(person_state, current)
            if changed:
                user_vid = user_version_id(meta, wdir)
                stage = stage_snapshot(wdir, user_vid, person_files)
                seal_snapshot(wdir, stage, user_vid, {})
                # The write record names no agent write that left these edits: they are
                # stored as the person's. Without a SwarmAI session there is no record, so
                # the entry says only that they were found on disk, and the agent is told
                # to confirm it with the person.
                meta["versions"].append(_entry(user_vid, "user", [c for c in changed if c != "order"],
                                               "ok", person_state, rel, {},
                                               note="edits found on disk at open", found_on_disk=True))
                meta["current"] = user_vid
                meta["slides"] = person_state["slides"]
                print(f"note: {', '.join(changed)} changed on disk since {current['id']} and were "
                      f"stored as the person's version {user_vid}. If you made these edits yourself, "
                      f"tell the person (open --mine keeps your own edits as yours and checks them "
                      f"against the scope).", file=sys.stderr)
    # The agent edits its own draft; the person keeps the source. ``start`` is what the
    # source held at open, so cut knows each side's changes by hash, not by guessing.
    write_draft(wdir, files)
    ensure_gitignore(wdir)
    meta["open"] = {"scope": scope, "add": args.add or 0, "remove": remove, "note": args.note or "",
                    "shared": _shared_allowed(args), "at": now_iso(), "base": meta.get("current"),
                    "draft": DRAFT, "start": {"slides": state["slides"], "hashes": state["hashes"]}}
    if _session():
        meta["open"]["session"] = _session()
    save_meta(wdir, meta)
    register(wdir, meta)
    out = {"open": meta["open"], "user_version": user_vid,
           "changed_by_user": [] if mine else changed,
           "changed_by_agent": changed if mine else agent_changed,
           "slides": state["slides"], "edit": str(draft_root(wdir) / rel)}
    _add_scope_note(out, meta["open"], state["slides"])
    _print(out)
    return 0


def _add_scope_note(out: dict, open_: dict, slides: list) -> None:
    """A shared change with every slide in the scope leaves the guard nothing to check.

    A look change across the deck (shared.css, the deck's head) is declared as the shared
    files (``--shared``) and only the slides whose content changes; cut then names the
    slides it made look different (``render_changed``) and still compares every other
    slide's source with the base. Declared as every slide, a slide the draft rewrote by
    mistake in the same revision passes unseen."""
    scope = set(open_.get("scope") or [])
    if open_.get("shared") and len(slides) > 1 and set(slides) <= scope:
        out["scope_note"] = (
            "--scope names every slide, so the guard checks no slide's source in this revision. "
            "For a look change across the deck, open with --shared and only the slides whose "
            "content changes in --scope (none for a pure look change): cut then names the slides "
            "that look different (render_changed) and still guards every other slide.")
        print(f"note: {out['scope_note']}", file=sys.stderr)


def cmd_close(args) -> int:
    """Drop the open revision: the draft goes, the person's edits stay.

    What the agent put in src/ for this revision is put back as the base version has it:
    the edits the revision started from (``--mine``, or an agent's write open kept as the
    revision's own) and every write SwarmAI's record names during the revision. A unit
    the person changed since open keeps the person's version. The files close overwrites
    are copied to ``review/closed-<time>/`` first; the draft is removed."""
    wdir = work_dir_of(args.dir)
    meta = load_meta(wdir)
    _refuse_video(meta)
    op = meta.get("open")
    if not op:
        raise UsageError("no revision is open; nothing to close")
    root, rel, _ = src_layout(wdir, meta)
    start = op.get("start") or {}
    base = version_entry(meta, op.get("base")) if op.get("base") else None
    put_back, kept = [], []
    files = person_raw = None
    if start and base is not None:
        person_raw = collect_files(wdir, meta, keep=set(base.get("hashes", {}).get(SHARED, {}))
                                   | set((start.get("hashes") or {}).get(SHARED, {})))
        person_files = dict(person_raw)
        idless = {}
        if meta["kind"] == "deck":
            before_ids = [norm_hash(x["raw"]) for x in parse_slides(dec(person_files[rel])) if not x["id"]]
            text, more = add_missing_ids(dec(person_files[rel]), used_ids(meta))
            person_files[rel] = enc(text)
            idless = dict(zip(more, before_ids))
        agents = agent_source_writes(wdir, meta, rel, start, person_files, person_raw,
                                     _epoch(op.get("at")), idless)
        if agents["opaque"]:
            names = "; ".join(f"{o['file']} ({o.get('tool')}, {o.get('at')}: {o['why']})"
                              for o in agents["opaque"])
            raise UsageError(f"an agent session wrote {names} directly in the source during this "
                             f"revision, and it cannot be told apart from the person's edits. Ask the "
                             f"person what to keep; nothing was changed and the revision stays open.")
        if agents["units"]:
            if agents["files"] is None:
                raise UsageError("an agent session wrote the source during this revision and the deck "
                                 "cannot be put back together without it (it has content between its "
                                 "slides); nothing was changed and the revision stays open")
            person_files = agents["files"]
            put_back += [u["unit"] for u in agents["units"]]
        person_state = compute_state(meta, person_files, rel)
        base_files = _tree_files(wdir / ".versions" / base["id"] / "src")
        base_state = compute_state(meta, base_files, base.get("source", rel))
        # the base version stands where the agent's draft would: a unit the revision began
        # with changed (the agent's) goes back to the base, a unit the person changed since
        # open stays theirs, also when the agent had changed it too
        merged = _merge_revision(meta, rel, start, (base_state, base_files),
                                 (person_state, person_files), set(), person_wins=True)
        if merged["files"] is None:
            raise UsageError("the source cannot be put back together (it has content between its "
                             "slides); nothing was changed and the revision stays open")
        files = merged["files"]
        kept = merged["folded"]
        put_back += [k for k in _changed_keys(start, base) if k not in kept and k not in put_back]
    if files is not None and files != person_raw:
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        keep_dir = wdir / "review" / f"closed-{stamp}"
        for key, data in person_raw.items():
            if files.get(key) != data:
                dest = _safe_join(keep_dir, key)
                if dest is not None:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(data)
        _write_source(wdir, meta, root, person_raw, files)
    draft = draft_root(wdir)
    if draft.is_dir() and not draft.is_symlink() and (draft / DRAFT_MARK).is_file():
        shutil.rmtree(draft)
    meta["open"] = None
    save_meta(wdir, meta)
    register(wdir, meta)
    _print({"closed": True, "current": meta.get("current"), "put_back": put_back,
            "kept_person": kept})
    return 0


def _changed_keys(start: dict, base: dict) -> list:
    """The units (slide ids, shared files) the revision began with changed from the base."""
    sh, bh = start.get("hashes") or {}, base.get("hashes") or {}
    keys = [k for k in dict.fromkeys(list(start.get("slides") or []) + list(base.get("slides") or []))
            if sh.get(k) != bh.get(k)]
    s_sh, b_sh = sh.get(SHARED) or {}, bh.get(SHARED) or {}
    keys += [k for k in sorted(set(s_sh) | set(b_sh)) if s_sh.get(k) != b_sh.get(k)]
    return keys


def _idless_hashes(meta: dict, source: Path) -> list:
    """Hashes of the deck's sections without an id, in order ([] when none or unreadable)."""
    if meta["kind"] != "deck" or not source.is_file():
        return []
    try:
        return [norm_hash(x["raw"]) for x in parse_slides(dec(source.read_bytes())) if not x["id"]]
    except UsageError:
        return []


def _unversioned_changes(wdir: Path, meta: dict):
    """(changed, deleted): what differs on disk from the current version while no revision
    is open, and which of those slides are gone from disk.

    Empty when a revision is open (render then shows the agent's draft, and cut folds the
    person's edits to the source since open in by the hashes open recorded; a revision
    opened by an older work.py has no draft and its edits on the source are the agent's),
    when there is no current version yet (the first source is being written), or when the
    disk matches current.
    """
    if meta.get("open") or not meta.get("current"):
        return [], []
    current = version_entry(meta, meta["current"])
    if current is None:
        return [], []
    root, rel, _ = src_layout(wdir, meta)
    files = collect_files(wdir, meta, keep=current.get("hashes", {}).get(SHARED, {}))
    try:
        state = compute_state(meta, files, rel)
    except UsageError:
        return [NO_ID], []
    changed = _differs(state, current)
    return changed, [s for s in changed if s in current.get("slides", []) and s not in state["slides"]]


NO_ID = "sections without an id"


def _open_hint(d: str, changed: list, deleted: list) -> str:
    """The open --mine command that fits these changes: edited slides in --scope, deleted
    ones in --remove, --shared for shared files."""
    edited = [c for c in changed if c not in (SHARED, "order", NO_ID) and c not in deleted]
    parts = [f"work.py open --dir {d} --scope {','.join(edited) or '<ids>'}"]
    if deleted:
        parts.append(f"--remove {','.join(deleted)}")
    if SHARED in changed:
        parts.append("--shared")
    return " ".join(parts + ["--mine"])


def _shared_allowed(args) -> bool:
    """Shared changes are allowed only by --shared on this open call (never guessed from the note)."""
    return bool(args.shared)


def _check_ids(meta: dict, ids: list, slides: list) -> None:
    known = set(slides) | {WHOLE} if meta["kind"] != "deck" else set(slides)
    unknown = [i for i in ids if i not in known]
    if unknown:
        raise UsageError(f"unknown slide ids {unknown}; the slides are {slides}")


def _load_craft():
    """craft_checks.py (design 13.3) when it is installed next to this script."""
    try:
        import craft_checks
    except ModuleNotFoundError as exc:
        if exc.name == "craft_checks":
            return None
        raise
    if not (hasattr(craft_checks, "PROBE_JS") and hasattr(craft_checks, "evaluate")):
        return None
    return craft_checks


def _base_raws(wdir: Path, base) -> dict:
    """Slide texts of the base version, read from its snapshot (for violation details)."""
    if not base:
        return {}
    path = _safe_join(wdir / ".versions" / base["id"] / "src", base.get("source", ""))
    if path is None or not path.is_file():
        return {}
    text = dec(path.read_bytes())
    if base.get("slides") == [WHOLE]:
        return {WHOLE: text}
    try:
        return {s["id"]: s["raw"] for s in parse_slides(text) if s["id"]}
    except UsageError:
        return {}


NEVER_CARRIED = {"craft"}    # the checks could not judge the slide: not something it already had


def _fail_counts(findings: list) -> dict:
    """(slide, check) -> how many fail-level texts or elements (carried ones count as fails); a grouped
    finding counts its ``count``, so grouping never hides that an edit added one more small text."""
    counts: dict = {}
    for f in findings or []:
        if f.get("slide") and (f.get("level") == "fail" or f.get("carried")):
            key = (f["slide"], f.get("check"))
            counts[key] = counts.get(key, 0) + _finding_count(f)
    return counts


def _finding_count(f: dict) -> int:
    """how many texts or elements a finding stands for: craft checks group one cause into one finding with a
    ``count`` (font_floor), every other finding is one"""
    n = f.get("count")
    return n if isinstance(n, int) and not isinstance(n, bool) and n > 0 else 1


def _base_counts(wdir: Path, base):
    """The base version's fail counts from its checks.json; None when it has none (a
    version the person made: the adopted one, or one that absorbed their hand edits)."""
    try:
        found = json.loads((Path(wdir) / ".versions" / base["id"] / "checks.json").read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return _fail_counts(found.get("findings"))


def _same_slides(base, state: dict) -> set:
    """Slides whose hash equals the base version's, when no shared file changed."""
    old = base.get("hashes", {})
    if old.get(SHARED) != state["hashes"].get(SHARED):
        return set()
    return {sid for sid in state["slides"] if sid in old and old[sid] == state["hashes"].get(sid)}


def _needs_base_counts(findings: list, base, state: dict) -> bool:
    same = _same_slides(base, state)
    return any(f.get("level") == "fail" and f.get("slide") and f["slide"] not in same
               and f.get("check") not in NEVER_CARRIED for f in findings)


def _carry_over_unchanged(findings: list, base, state: dict, before: dict) -> None:
    """A finding the base version already had is kept as a warning, not a new failure.

    A version fails only for what it made worse. The person's own deck (an adopted v10,
    say) has issues they accepted; revising slide 3 must not fail because slide 20 always
    had 14px labels, nor because slide 3 itself already had a small eyebrow before the
    edit. Two cases carry a fail over:
    - the slide is unchanged: its hash equals the base version's and no shared file (CSS,
      the deck frame, assets) changed;
    - the slide changed but did not get worse: ``before`` (the base version's fail counts)
      has at least as many findings of the same check on that slide (counted, because a
      finding has no id that survives an edit of its text).
    A check that gained findings on a slide keeps all of them as failures. With no base
    (the first cut after init) every slide is new. Deck-level findings (no slide id) and
    checks that could not judge a slide keep their level.
    """
    if not base:
        return
    same = _same_slides(base, state)
    now = _fail_counts([f for f in findings if f.get("level") == "fail"])
    for f in findings:
        if f.get("level") != "fail" or not f.get("slide") or f.get("check") in NEVER_CARRIED:
            continue
        key = (f["slide"], f.get("check"))
        if f["slide"] in same:
            note = "(unchanged slide, already so before this version)"
        elif now[key] <= before.get(key, 0):
            note = "(already so before this version)"
        else:
            continue
        f["level"] = "warn"
        f["carried"] = True
        f["msg"] = f"{note} {f.get('msg', '')}"


def _python_argv() -> list[str]:
    """How to run another Python script: the packaged SwarmAI program runs scripts through
    its ``py`` command (``sys.executable`` is the program itself, not a Python); a plain
    interpreter runs them directly."""
    return [sys.executable, "py"] if getattr(sys, "frozen", False) else [sys.executable]


def _wants_text_layer(meta: dict, formats: list) -> bool:
    """A deck exported to PPTX gets its text layer (editable text), unless the work chose
    the all-picture export (``cut --pptx-pictures``)."""
    return (meta["kind"] == "deck" and "pptx" in formats
            and not (meta.get("pptx") or {}).get("pictures"))


def _export_pptx(meta: dict, slides_dir: Path, dest: Path, findings: list, outputs: dict) -> list:
    """Run export_pptx.py: editable text over the text-free pictures of the deck's text
    layer (``out/text-layer/``, written by the render), or ``--pictures`` when the work
    chose the all-picture export. Returns the fonts the PPTX names that a typical Office
    install on Windows or macOS lacks (export_pptx ``fonts_office_lacks``), also kept as a
    warn finding with the exporter's note, so the delivery can say PowerPoint will show
    other fonts there."""
    script = Path(__file__).resolve().parent / "export_pptx.py"
    if not script.is_file():
        findings.append({"slide": "", "check": "pptx", "level": "warn",
                         "msg": "export_pptx.py is not installed; deck.pptx was not made", "where": ""})
        return []
    size = meta["size"]
    cmd = [*_python_argv(), str(script), "--slides", str(slides_dir), "--out", str(dest),
           "--size", f"{size['w']}x{size['h']}", "--json"]
    opts = meta.get("pptx") or {}
    if opts.get("pictures"):
        cmd += ["--pictures"]
    else:
        cmd += ["--text-layer", str(slides_dir.parent / work_render.TEXT_LAYER_DIR)]
    if opts.get("template"):
        cmd += ["--template", str(opts["template"])]
        for key, flag in (("keep_head", "--keep-head"), ("base_index", "--base-index"),
                          ("keep_tail", "--keep-tail")):
            if opts.get(key) is not None:
                cmd += [flag, str(int(opts[key]))]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=600)
    except subprocess.TimeoutExpired:
        findings.append({"slide": "", "check": "pptx", "level": "fail",
                         "msg": "export_pptx.py did not finish in 10 minutes", "where": ""})
        return []
    if proc.returncode != 0 or not dest.is_file():
        findings.append({"slide": "", "check": "pptx", "level": "fail",
                         "msg": f"export_pptx.py failed (exit {proc.returncode}): "
                                f"{(proc.stderr or proc.stdout).strip()[:300]}", "where": ""})
        return []
    outputs["pptx"] = work_render.sha256_file(dest)
    try:
        result = json.loads(proc.stdout)
    except ValueError:
        return []
    lacking = [f for f in result.get("fonts_office_lacks") or [] if isinstance(f, dict) and f.get("font")]
    if lacking:
        note = next((n for n in result.get("notes") or [] if str(n).startswith("fonts Office lacks")), "")
        findings.append({"slide": "", "check": "pptx", "level": "warn", "msg": note or (
                            "fonts Office lacks: " + ", ".join(f["font"] for f in lacking)),
                         "where": "deck.pptx", "fonts_office_lacks": lacking})
    return lacking


def _replace_dir(dest: Path, src: Path) -> None:
    """Move every file of ``src`` into ``dest`` after removing what the renderer owns."""
    dest.mkdir(parents=True, exist_ok=True)
    work_render._clear_outputs(dest)
    for item in src.iterdir():
        target = dest / item.name
        if target.is_dir():
            shutil.rmtree(target)
        elif target.exists():
            target.unlink()
        os.replace(item, target)


def _judge(res: dict, meta: dict, craft, reference) -> list:
    """The render's own findings plus the craft checks on every measured slide, and the
    brand signature check on the work as a whole."""
    findings = list(res["findings"])
    for m in res["measure"]:
        if craft:
            try:
                found = craft.evaluate(m, meta["size"], meta.get("craft"), reference)
            except ValueError as exc:
                found = [{"slide": m.get("slide", "") if isinstance(m, dict) else "", "check": "craft",
                          "level": "fail", "msg": f"craft_checks could not judge this slide: {exc}",
                          "where": ""}]
        else:
            found = work_render.builtin_evaluate(m, meta["size"])
        findings.extend(found or [])
    if craft and hasattr(craft, "check_signature") and meta["kind"] in SIGNED_KINDS and res["measure"]:
        findings.extend(_brand_findings(res["measure"], meta, craft))
    return findings


def _brand_findings(measures: list, meta: dict, craft) -> list:
    """craft_checks.check_signature with the person's brand (brand_config.py). No brand
    file, or one that sets no signature, gives nothing; a broken one is a failed check."""
    import brand_config
    try:
        sig = brand_config.signature()
    except brand_config.BrandConfigError as exc:
        return [{"slide": "", "check": "brand", "level": "fail",
                 "msg": f"the brand file cannot be read: {exc}", "where": str(brand_config.user_brand_path())}]
    try:
        return craft.check_signature(measures, sig, meta.get("craft"))
    except ValueError as exc:
        return [{"slide": "", "check": "craft", "level": "fail",
                 "msg": f"craft_checks could not judge the brand signature: {exc}", "where": ""}]


class _BaseRender:
    """The base version's snapshot rendered once, when a check needs it: the fail counts of
    a base that has no checks.json, or the slide looks of a base that has none stored."""

    def __init__(self, wdir: Path, base, meta: dict, craft, formats: list, out: Path):
        self.wdir, self.base, self.meta, self.craft, self.formats, self.out = wdir, base, meta, craft, formats, out
        self._res = None
        self._tried = False

    def result(self):
        """The render result, or None when there is no base or it cannot be rendered."""
        if self._tried:
            return self._res
        self._tried = True
        if not self.base:
            return None
        src = Path(self.wdir) / ".versions" / self.base["id"] / "src"
        try:
            self._res = work_render.render(src, self.base.get("source", ""), self.meta["kind"],
                                           self.meta["size"], self.out, None,
                                           ["png"] + (["html"] if "html" in self.formats else []),
                                           probe_js=self.craft.PROBE_JS if self.craft else None,
                                           extra_sizes=None)
        except work_render.RenderError:
            self._res = None
        return self._res

    def fail_counts(self, reference) -> dict:
        """Fail counts of a base version that has no checks.json, by rendering its snapshot.

        Only a version the person made lacks checks (the adopted one, or one that absorbed
        their hand edits); the first edit of a slide on it is judged against what that
        slide already had. A base that cannot be rendered counts as clean, so nothing is
        carried."""
        res = self.result()
        return _fail_counts(_judge(res, self.meta, self.craft, reference)) if res else {}

    def looks(self):
        """{slide: look} of the base: stored with its version, else rendered now."""
        stored = ((self.base or {}).get("outputs") or {}).get("looks")
        if isinstance(stored, dict) and stored:
            return stored
        res = self.result()
        return (res or {}).get("outputs", {}).get("looks") or None


def _checks(res: dict, meta: dict, craft, reference, base, state: dict, base_render) -> list:
    """The findings a version is judged by: the render's own, the craft checks, and a fail
    the base already had carried over as a warning. ``cut`` and ``render`` both use this,
    so a draft render reports what a cut of it would fail on."""
    findings = _judge(res, meta, craft, reference)
    if base:
        before = _base_counts(base_render.wdir, base)
        if before is None and _needs_base_counts(findings, base, state):
            before = base_render.fail_counts(reference)
        _carry_over_unchanged(findings, base, state, before or {})
    return findings


def _render_changes(g: dict, base, agent_state: dict, state: dict, open_: dict, outputs: dict,
                    base_render) -> None:
    """Name in the guard result the slides outside the scope whose rendering changed.

    Their source is guarded already; a change to a shared file (allowed by ``--shared``)
    or to the deck around them still changes how they look, and "only the declared scope
    changed" must stay true. Each slide's look (its picture without the generated slide
    numbers, work_render) is compared with the base version's. Done when the agent's draft
    changed a shared file, or when the base has looks stored (then it costs nothing)."""
    looks = outputs.get("looks") or {}
    if not base or not looks:
        return
    stored = (base.get("outputs") or {}).get("looks")
    drafted_shared = agent_state["hashes"][SHARED] != base["hashes"].get(SHARED, {})
    if not stored and not drafted_shared:
        return
    before = base_render.looks()
    if not before:
        return
    scope = set(open_.get("scope") or [])
    order, bh = state["slides"], base["hashes"]
    # a slide whose own source changed (the person's folded edit) is not a render effect
    changed = [{"slide": sid, "page": order.index(sid) + 1} for sid in order
               if sid not in scope and state["hashes"].get(sid) == bh.get(sid)
               and sid in before and sid in looks and before[sid] != looks[sid]]
    if changed:
        g["render_changed"] = changed
        pages = ", ".join(f"slide {c['page']} ({c['slide']})" for c in changed)
        why = ("your draft changed a shared file" if drafted_shared else
               "the person changed a shared file" if state["hashes"][SHARED] != bh.get(SHARED, {}) else
               "the deck around them changed: an insert, a move or the slide order")
        g["notes"].append(f"outside the scope, {pages} look different from {base['id']} ({why}); "
                          f"name them in the delivery")


def cmd_cut(args) -> int:
    wdir = work_dir_of(args.dir)
    meta = load_meta(wdir)
    _refuse_video(meta)
    formats = _parse_formats(args.formats, meta["kind"])
    if meta.get("current") and not meta.get("open"):
        # Before the first good version there is nothing to revise and no draft: the agent
        # writes src/, and a cut that fails is fixed there and cut again (a try, below).
        raise UsageError("no revision is open; run: work.py open --dir D --scope <ids> first")
    _apply_cut_options(wdir, meta, args)
    reference = _reference(wdir, meta)
    root, rel, _ = src_layout(wdir, meta)
    open_ = meta.get("open") or {}
    base = version_entry(meta, open_.get("base")) if open_.get("base") else None
    override = _parse_ids(getattr(args, "override", None))
    merged = person_raw = None
    agents = {"units": [], "files": None, "opaque": []}
    if open_.get("draft"):
        draft_src = draft_root(wdir) / rel
        if not draft_src.is_file():
            raise _missing_draft(wdir, draft_src)
        added_ids = _assign_ids(wdir, meta, draft_src)
        start = open_.get("start") or {}
        agent_files = collect_draft(wdir, meta)
        agent_state = compute_state(meta, agent_files, rel)
        try:
            person_raw = collect_files(wdir, meta, keep=set((base or {}).get("hashes", {}).get(SHARED, {}))
                                       | set((start.get("hashes") or {}).get(SHARED, {})))
            person_files = dict(person_raw)
            idless = {}
            if meta["kind"] == "deck":
                # Sections the person added get ids here, in memory: their file is written
                # only by a passing cut, with the merge.
                before_ids = [norm_hash(x["raw"]) for x in parse_slides(dec(person_files[rel]))
                              if not x["id"]]
                text, more = add_missing_ids(dec(person_files[rel]),
                                             used_ids(meta) | set(agent_state["slides"]))
                person_files[rel] = enc(text)
                added_ids += more
                idless = dict(zip(more, before_ids))
            person_state = compute_state(meta, person_files, rel)
        except UsageError as exc:
            raise UsageError(
                f"the person's source {root / rel} cannot be read right now ({exc}); they may be in "
                f"the middle of editing it. Do not edit it yourself: cut again later, or ask the "
                f"person. Nothing was written.") from None
        # A change in the source that the write record says an agent session made is not the
        # person's: it is put back, on the person's side, as it was before that write.
        agents = agent_source_writes(wdir, meta, rel, start, person_files, person_raw,
                                     _epoch(open_.get("at")), idless)
        refused = _agent_write_refusal(agents, open_, start, agent_state, draft_src, rel)
        if refused:
            _print({"version": None, "status": "agent_write", "current": meta.get("current"),
                    "ids_added": added_ids, "agent_writes": agents["units"] or agents["opaque"],
                    "source": str(root / rel), "draft": str(draft_src), "message": refused})
            return 1
        if agents["units"]:
            person_files = agents["files"]
            person_state = compute_state(meta, person_files, rel)
            gone = {u["unit"] for u in agents["units"] if u["unit"] in idless}
            added_ids = [i for i in added_ids if i not in gone]
        mine, theirs = _differs(agent_state, start), _differs(person_state, start)
        touched = [u for u in theirs if u in set(open_.get("scope") or []) | set(open_.get("remove") or [])]
        if not mine and touched:
            # Nothing of the agent's is in its draft, yet the revision's own slides changed in
            # the source: the usual sign that the agent wrote src/ instead of its draft.
            raise UsageError(
                f"your draft ({draft_src}) has no changes since open, but the source changed "
                f"{', '.join(touched)}, in this revision's scope. You edit the draft, never src/. "
                f"Copy the change you mean to make into the draft, then cut; if you wrote src/ "
                f"yourself, say so to the person. Nothing was written.")
        known = (set(start.get("slides") or []) | set(agent_state["slides"]) | set(person_state["slides"])
                 | set(agent_state["hashes"][SHARED]) | set(person_state["hashes"][SHARED]) | {ORDER})
        unknown = [o for o in override if o not in known]
        if unknown:
            raise UsageError(f"--override names {unknown}, which are not slides, shared files or "
                             f"'{ORDER}' of this revision")
        merged = _merge_revision(meta, rel, start, (agent_state, agent_files),
                                 (person_state, person_files), set(override))
        if merged["conflicts"]:
            # The person changed what the draft changed too: only they can say whose wins.
            _print({"version": None, "status": "conflict", "current": meta.get("current"),
                    "ids_added": added_ids, "conflicts": merged["conflicts"], "folded": merged["folded"],
                    "source": str(root / rel), "draft": str(draft_src),
                    "message": "the person changed these after open, and your draft changed them too. "
                               "Show the person both (theirs in source, yours in draft) and ask which "
                               "to keep. Theirs: copy it into your draft. Yours or a mix: put it in "
                               "your draft and cut --override <ids> once they said so. Nothing was "
                               "written and no version was made."})
            return 1
        files = merged["files"]
    else:
        if override:
            raise UsageError("--override is only for a revision that has a draft (opened by this work.py)")
        # A revision opened by an older work.py has no draft: the agent edited the source.
        added_ids = _assign_ids(wdir, meta)
        files = collect_files(wdir, meta, keep=(base or {}).get("hashes", {}).get(SHARED, {}))
        agent_state = None
    state = compute_state(meta, files, rel)
    vid = next_version_id(meta, wdir)
    stage = stage_snapshot(wdir, vid, files)
    tmp = Path(tempfile.mkdtemp(prefix=".render-tmp-", dir=wdir))
    try:
        craft = _load_craft()
        try:
            res = work_render.render(stage / "src", rel, meta["kind"], meta["size"], tmp / "out",
                                     tmp / "review", formats,
                                     probe_js=craft.PROBE_JS if craft else None,
                                     extra_sizes=meta.get("sizes"),
                                     text_layer=_wants_text_layer(meta, formats))
        except work_render.RenderEnvError:
            shutil.rmtree(stage, ignore_errors=True)
            raise
        base_render = _BaseRender(wdir, base, meta, craft, formats, tmp / "base")
        # A folded slide is judged like any changed one: who wrote src/ is known by protocol
        # (the agent edits its draft) and the write record, and a write neither sees is
        # folded as the person's, so a defect there is never waved through.
        findings = _checks(res, meta, craft, reference, base, state, base_render)
        outputs = res["outputs"]
        pptx_fonts = []
        if meta["kind"] == "deck" and "pptx" in formats:
            pptx_fonts = _export_pptx(meta, tmp / "out" / "slides", tmp / "out" / "deck.pptx", findings, outputs)
        # The guard judges the agent's own changes: its draft against the base. The person's
        # changes since open are not the agent's, so they are folded in, never violations.
        g = guard(base, _base_raws(wdir, base), agent_state or state, open_)
        _render_changes(g, base, agent_state or state, state, open_, outputs, base_render)
        folded = overrode = None
        if merged is not None:
            folded, overrode = merged["folded"] or None, merged["overrode"] or None
            g["folded"], g["overrode"] = merged["folded"], merged["overrode"]
        if agents["units"]:
            # Never the person's: named in guard.json, and what the agent wrote is kept with
            # the version (the source on disk as cut found it), so nothing is lost.
            g["agent_writes"] = agents["units"]
            for key in sorted({u["unit"] if u["kind"] == "file" else rel for u in agents["units"]}):
                if key in person_raw:
                    dest = stage / "agent-writes" / key
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    dest.write_bytes(person_raw[key])
        ok = g["ok"] and not any(f.get("level") == "fail" for f in findings)
        if not ok:
            # A failed cut is a try of the version it would have been: it is kept (the
            # overlay and the eval read it) but holds no version number.
            vid = try_version_id(meta, wdir, vid)
        if ok and merged is not None:
            # The person's file is written only now, by a passing cut, and only if it still
            # holds what was merged (else exit 2, nothing written).
            _write_source(wdir, meta, root, person_raw, files)
        checks = {"ok": not any(f.get("level") == "fail" for f in findings), "probe": res["probe"],
                  "formats": formats, "findings": findings}
        measure = {"schema": 1, "canvas": meta["size"], "probe": res["probe"], "slides": res["measure"]}
        seal_snapshot(wdir, stage, vid, {"checks.json": checks, "guard.json": g, "measure.json": measure})
        status = "ok" if ok else "failed"
        meta["versions"].append(_entry(vid, "agent", open_.get("scope", []), status, state, rel, outputs,
                                       base=g["base"], note=open_.get("note") or None,
                                       session=_session(), folded=folded, overrode=overrode,
                                       agent_writes=[u["unit"] for u in agents["units"]] or None))
        if ok:
            meta["current"] = vid
            meta["open"] = None
            meta["slides"] = state["slides"]
            _replace_dir(wdir / "out", tmp / "out")
            _replace_dir(wdir / "review", tmp / "review")
            # The preview was of the draft this cut made a version of. The last failed cut's
            # outputs stay (review/failed-<try>/, named by its try): a reviewer compares the
            # try with the version that passed. The next failed cut replaces them.
            shutil.rmtree(wdir / "review" / RENDER_DIR, ignore_errors=True)
        else:
            review = wdir / "review"
            review.mkdir(exist_ok=True)
            for old in review.glob("failed-*"):
                shutil.rmtree(old, ignore_errors=True)
            failed = review / f"failed-{vid}"
            os.replace(tmp / "out", failed)
            if (tmp / "review" / "sheet.jpg").is_file():
                os.replace(tmp / "review" / "sheet.jpg", failed / "sheet.jpg")
            # what the try was judged by, next to its pictures (also in .versions/<try>/)
            for name, data in (("checks.json", checks), ("guard.json", g), ("measure.json", measure)):
                write_json(failed / name, data)
        save_meta(wdir, meta)
        register(wdir, meta)
        if ok and merged is not None:
            shutil.rmtree(draft_root(wdir), ignore_errors=True)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    fails = [f for f in findings if f.get("level") == "fail"]
    out = {"version": vid, "status": status, "current": meta["current"], "ids_added": added_ids,
           "guard": {"ok": g["ok"], "violations": g["violations"], "notes": g["notes"]},
           "failed_checks": fails,
           "outputs": str(wdir / "out") if ok else str(wdir / "review" / f"failed-{vid}")}
    if g.get("render_changed"):
        out["render_changed"] = g["render_changed"]
    if pptx_fonts:
        out["pptx_fonts_office_lacks"] = pptx_fonts
    if merged is not None:
        out.update({"folded": merged["folded"], "overrode": merged["overrode"]})
    if agents["units"]:
        order = list((open_.get("start") or {}).get("slides") or [])
        out["agent_writes"] = agents["units"]
        out["agent_writes_note"] = (
            f"an agent session wrote {_agent_words(agents['units'], order)} directly in the source "
            f"during this revision, not in your draft. That is not the person's edit and is not "
            f"kept as theirs: " + (
                f"this cut put it back in the source as it was before that write (what the agent "
                f"wrote is kept in {wdir / '.versions' / vid / 'agent-writes'}). "
                if ok else "a passing cut puts it back in the source as it was before that write. ")
            + "If the change was meant, make it in your draft inside the scope and cut again. "
              "Tell the person which of their slides an agent had written and that it was put back.")
    _print(out)
    return 0 if ok else 1


def _agent_write_refusal(agents: dict, open_: dict, start: dict, agent_state: dict,
                         draft_src: Path, rel: str):
    """Why cut stops for an agent's direct write to the source, or None.

    An agent write the record could not keep (too large) is still in the source: its
    parts cannot be told from the person's. An agent-written unit inside the revision's
    scope that the draft does not change: the change went to the wrong file, and putting
    the source back would drop it."""
    order = list(start.get("slides") or [])
    if agents["opaque"]:
        names = "; ".join(f"{o['file']} ({o.get('tool')}, {o.get('at')}: {o['why']})"
                          for o in agents["opaque"])
        return (f"an agent session wrote {names} directly in the source during this revision, so "
                f"that change cannot be told apart from the person's edits. Do not fold it as theirs: show the person the file, ask what to keep, "
                f"and put the source back to what they say. Nothing was written and no version "
                f"was made.")
    if agents["units"] and agents["files"] is None:
        return (f"an agent session wrote {_agent_words(agents['units'], order)} directly in the "
                f"source during this revision, and the deck cannot be put back together without it "
                f"(it has content between its slides). That change is not the person's: put those "
                f"slides in the source back as they were at open (your draft has them so), then "
                f"cut. Nothing was written and no version was made.")
    scope = set(open_.get("scope") or []) | set(open_.get("remove") or [])
    sh, ah = start.get("hashes") or {}, agent_state["hashes"]
    inside = []
    for u in agents["units"]:
        if u["kind"] == "slide" and u["unit"] in scope and ah.get(u["unit"]) == sh.get(u["unit"]):
            inside.append(u)
        elif u["kind"] in ("file", "frame") and open_.get("shared") and \
                ah[SHARED].get(u["unit"]) == (sh.get(SHARED) or {}).get(u["unit"]):
            inside.append(u)
    if not inside:
        return None
    return (f"an agent session wrote {_agent_words(inside, order)} directly in the source, not in "
            f"your draft ({draft_src}); it is in this revision's scope and your draft does not "
            f"have it. Make that change in your draft, then cut: cut puts the source back as it "
            f"was before that write. If the person made it, say so to them. Nothing was written "
            f"and no version was made.")


REFERENCE_COPY = ".reference/measure.json"
# where ``render`` writes its preview (outputs and contact sheet): never out/, which holds
# the current version's outputs and is written only by a passing cut
RENDER_DIR = "render"
RENDER_JUDGED = ("measure.json", "checks.json")


def _apply_cut_options(wdir: Path, meta: dict, args) -> None:
    """Store cut's --template / --reference choices in work.json so later cuts reuse them.

    --template T.pptx with --keep-head / --base-index / --keep-tail: the PPTX export puts the
    slides into the person's template (design 13.5). --pptx-pictures: the PPTX export gives
    one picture per slide instead of editable text; --pptx-editable goes back to editable.
    --reference R: R is another work's folder (its current version's measure.json is used)
    or a measure.json file; it is copied into this work, because a reference must live
    inside the work it judges.
    """
    pictures, editable = getattr(args, "pptx_pictures", False), getattr(args, "pptx_editable", False)
    if pictures and editable:
        raise UsageError("--pptx-pictures and --pptx-editable do not go together")
    template = getattr(args, "template", None)
    if template:
        tpath = Path(template).expanduser().resolve()
        if not tpath.is_file() or tpath.suffix.lower() != ".pptx":
            raise UsageError(f"--template must be an existing .pptx file: {template}")
        kept = {"pictures": True} if (meta.get("pptx") or {}).get("pictures") else {}
        meta["pptx"] = {"template": str(tpath), **kept}
        for key in ("keep_head", "base_index", "keep_tail"):
            val = getattr(args, key, None)
            if val is not None:
                if val < 0 or (key == "base_index" and val < 1):
                    raise UsageError(f"--{key.replace('_', '-')} must be {'>= 1' if key == 'base_index' else '>= 0'}")
                meta["pptx"][key] = val
    elif any(getattr(args, k, None) is not None for k in ("keep_head", "base_index", "keep_tail")):
        raise UsageError("--keep-head / --base-index / --keep-tail need --template")
    if pictures:
        meta["pptx"] = {**(meta.get("pptx") or {}), "pictures": True}
    elif editable and meta.get("pptx"):
        meta["pptx"].pop("pictures", None)
        if not meta["pptx"]:
            meta.pop("pptx")
    ref = getattr(args, "reference", None)
    if ref:
        rpath = Path(ref).expanduser().resolve()
        if rpath.is_dir():
            rmeta = load_meta(rpath)
            cur = rmeta.get("current")
            if not cur:
                raise UsageError(f"reference work {ref} has no current version; cut it once first")
            rpath = rpath / ".versions" / cur / "measure.json"
        if not rpath.is_file():
            raise UsageError(f"--reference must be a work folder or a measure.json file: {ref}")
        dest = wdir / REFERENCE_COPY
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(rpath, dest)
        meta["reference"] = REFERENCE_COPY


def _reference(wdir: Path, meta: dict):
    ref = meta.get("reference")
    if not ref:
        return None
    path = _safe_join(wdir, ref)
    if path is None or not path.is_file():
        raise UsageError(f"reference measure must be a file inside the work: {ref}")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        raise UsageError(f"reference measure is not readable JSON: {ref} ({exc})") from None


def cmd_render(args) -> int:
    wdir = work_dir_of(args.dir)
    meta = load_meta(wdir)
    _refuse_video(meta)
    formats = _parse_formats(args.formats, meta["kind"])
    root, rel, standard = src_layout(wdir, meta)
    if args.version:
        entry = version_entry(meta, args.version)
        if entry is None:
            raise UsageError(f"no version {args.version}")
        if not args.out:
            raise UsageError("--version needs --out DIR (out/ holds only the current version)")
        out = Path(args.out).expanduser().resolve()
        if _inside(out, wdir) and not _inside(out, (wdir / "review").resolve()):
            raise UsageError("--out must be outside the work folder, or under its review/ folder")
        src_root = wdir / ".versions" / args.version / "src"
        rel = entry.get("source", rel)
        if _safe_join(src_root, rel) is None:
            raise UsageError(f"version {args.version} names a source outside its snapshot")
        return _render_into(meta, src_root, rel, out, out / "review", formats)
    if args.out:
        raise UsageError("--out is only for --version")
    # Edits made with no revision open are never rendered: shown from there, they would skip
    # the guard, and the next open would store them as the person's version.
    changed, deleted = _unversioned_changes(wdir, meta)
    if changed:
        raise UsageError(
            f"{', '.join(changed)} changed on disk since {meta['current']} and no revision is open. "
            f"If you made these edits: {_open_hint(args.dir, changed, deleted)} "
            f"(cut then checks them against the scope). If the person made them: work.py open "
            f"--dir {args.dir} --scope <ids you will change> (stores theirs as their version). "
            f"Then render again.")
    open_ = meta.get("open") or {}
    if open_.get("draft"):
        # While a revision is open the agent's work is its draft; the person's edits to the
        # source since open reach a version only through cut, which folds them in.
        if not (draft_root(wdir) / rel).is_file():
            raise _missing_draft(wdir, draft_root(wdir) / rel)
        _assign_ids(wdir, meta, draft_root(wdir) / rel)
    else:
        _assign_ids(wdir, meta)
    # judged against what a cut of it would be judged against: the open revision's base,
    # else the current version (render then shows the current source)
    base_id = open_.get("base") if open_ else meta.get("current")
    base = version_entry(meta, base_id) if base_id else None
    if open_.get("draft"):
        files = collect_draft(wdir, meta)
    else:
        files = collect_files(wdir, meta, keep=(base or {}).get("hashes", {}).get(SHARED, {}))
    # The preview goes to review/render/, never out/: out/ holds the current version's
    # outputs (its PDF, its PPTX), which a preview of a draft must not replace.
    preview = wdir / "review" / RENDER_DIR
    for name in RENDER_JUDGED:      # a render that stops part way leaves no stale measure
        (preview / name).unlink(missing_ok=True)
    tmp = Path(tempfile.mkdtemp(prefix=".render-tmp-", dir=wdir))
    try:
        for key, data in files.items():
            dest = _safe_join(tmp / "src", key)
            if dest is None:
                raise UsageError(f"source file {key!r} is not inside the work")
            dest.parent.mkdir(parents=True, exist_ok=True)
            dest.write_bytes(data)
        state = compute_state(meta, files, rel)
        craft = _load_craft()
        res = work_render.render(tmp / "src", rel, meta["kind"], meta["size"], preview, preview, formats,
                                 probe_js=craft.PROBE_JS if craft else None, extra_sizes=meta.get("sizes"),
                                 text_layer=_wants_text_layer(meta, formats))
        base_render = _BaseRender(wdir, base, meta, craft, formats, tmp / "base")
        # The same checks cut runs, so a draft that renders clean also cuts clean.
        findings = _checks(res, meta, craft, _reference(wdir, meta), base, state, base_render)
        pptx_fonts = []
        if meta["kind"] == "deck" and "pptx" in formats:
            pptx_fonts = _export_pptx(meta, preview / "slides", preview / "deck.pptx", findings, res["outputs"])
        g = guard(base, _base_raws(wdir, base), state, open_) if open_ else {"ok": True, "violations": [], "notes": []}
        if open_:
            _render_changes(g, base, state, state, open_, res["outputs"], base_render)
        # The preview keeps what it was judged by, as a version does (a reviewer reads
        # measure.json); the next render or a passing cut replaces it.
        write_json(preview / "measure.json",
                   {"schema": 1, "canvas": meta["size"], "probe": res["probe"], "slides": res["measure"]})
        write_json(preview / "checks.json",
                   {"ok": not any(f.get("level") == "fail" for f in findings), "probe": res["probe"],
                    "formats": formats, "findings": findings})
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    fails = [f for f in findings if f.get("level") == "fail"]
    out = {"out": str(preview), "outputs": res["outputs"], "failed_checks": fails,
           "guard": {"ok": g["ok"], "violations": g["violations"], "notes": g["notes"]}}
    if g.get("render_changed"):
        out["render_changed"] = g["render_changed"]
    if pptx_fonts:
        out["pptx_fonts_office_lacks"] = pptx_fonts
    _print(out)
    return 1 if fails or not g["ok"] else 0


def _render_into(meta: dict, src_root: Path, rel: str, out: Path, review, formats: list) -> int:
    """An old version rendered into a folder of the caller's (``render --version``)."""
    craft = _load_craft()
    res = work_render.render(src_root, rel, meta["kind"], meta["size"], out, review, formats,
                             probe_js=craft.PROBE_JS if craft else None, extra_sizes=meta.get("sizes"),
                             text_layer=_wants_text_layer(meta, formats))
    if meta["kind"] == "deck" and "pptx" in formats:
        _export_pptx(meta, out / "slides", out / "deck.pptx", res["findings"], res["outputs"])
    fails = [f for f in res["findings"] if f.get("level") == "fail"]
    _print({"out": str(out), "outputs": res["outputs"], "failed_checks": fails})
    return 1 if fails else 0


def cmd_list(args) -> int:
    lock = _lock(registry_path())
    try:
        reg = load_registry()
        if _prune(reg):
            write_json(registry_path(), reg)
    finally:
        if lock:
            lock.close()
    for w in reg["works"]:
        w["exists"] = True
    _print(reg)
    return 0


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(prog="work.py", description="Pollinate works: versions, guard, renderer.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("init", help="make a new work")
    p.add_argument("--dir", required=True)
    p.add_argument("--kind", required=True, choices=KINDS)
    p.add_argument("--title", required=True)
    p.add_argument("--style")
    p.add_argument("--size", help="canvas size, e.g. 1920x1080")
    p = sub.add_parser("adopt", help="register an existing work in place")
    p.add_argument("--dir", required=True)
    p.add_argument("--kind", required=True, choices=ALL_KINDS)
    p.add_argument("--src", help="the existing source file (default src/deck.html or src/index.html)")
    p.add_argument("--title")
    p.add_argument("--style")
    p.add_argument("--size")
    p.add_argument("--derived-from", dest="derived_from",
                   help="video only: the earlier film's project folder this one was made from (recorded as derived_from)")
    p = sub.add_parser("open", help="start a revision with a declared scope")
    p.add_argument("--dir", required=True)
    p.add_argument("--scope", help="slide ids whose content may change, comma separated (may be empty; "
                                   "optional with --shared, --add or --remove)")
    p.add_argument("--add", type=int, help="how many slides will be added")
    p.add_argument("--remove", help="slide ids that may be deleted, comma separated")
    p.add_argument("--note", help="what this revision does")
    p.add_argument("--shared", action="store_true",
                   help="allow changes to shared files and to the deck outside its slides")
    p.add_argument("--mine", action="store_true",
                   help="the changes already on disk are the agent's own: keep them in this revision "
                        "(they must fit the scope) instead of storing them as the person's version")
    p = sub.add_parser("cut", help="render, check, guard and store a new version")
    p.add_argument("--dir", required=True)
    p.add_argument("--formats", help="comma separated: html,pdf,png,pptx")
    p.add_argument("--template", help="the person's .pptx template for the PPTX export (kept for later cuts)")
    p.add_argument("--keep-head", dest="keep_head", type=int, help="template slides kept at the start")
    p.add_argument("--base-index", dest="base_index", type=int, help="template slide (1-based) used as the base")
    p.add_argument("--keep-tail", dest="keep_tail", type=int, help="template slides kept at the end")
    p.add_argument("--pptx-pictures", dest="pptx_pictures", action="store_true",
                   help="PPTX as one picture per slide, text not editable (kept for later cuts)")
    p.add_argument("--pptx-editable", dest="pptx_editable", action="store_true",
                   help="back to the default PPTX: editable text over a background picture")
    p.add_argument("--reference", help="a reference work folder or measure.json to match (kept for later cuts)")
    p.add_argument("--override", help="slide ids (or shared files, or 'order') the person and the draft both "
                                      "changed, where the person chose the draft's version, comma separated")
    p = sub.add_parser("render", help="render without making a version")
    p.add_argument("--dir", required=True)
    p.add_argument("--formats")
    p.add_argument("--version", help="render this old version instead of the source on disk")
    p.add_argument("--out", help="output folder for --version")
    p = sub.add_parser("close", help="drop the open revision: the draft goes, the person's edits stay")
    p.add_argument("--dir", required=True)
    sub.add_parser("list", help="print the registry")
    return ap


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    handler = {"init": cmd_init, "adopt": cmd_adopt, "open": cmd_open, "cut": cmd_cut,
               "render": cmd_render, "close": cmd_close, "list": cmd_list}[args.cmd]
    try:
        return handler(args)
    except (UsageError, work_render.RenderEnvError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - exit 1 means "a check failed", never a crash
        print(f"error: work.py {args.cmd} stopped: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
