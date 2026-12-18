"""Which skill files go into the packaged backend (design
docs/design/2026-10-25-skill-listing-recall-and-cleanup.md, S2: the package carries only the
skills the repo ships).

A skill directory that the checkout's ``.gitignore`` excludes (a user's own local skills, such
as internal-only ones kept next to the product skills) is not part of the product: building
from that checkout must not put it into the installer. So when the skills directory is inside a
git work tree, the file list comes from git: tracked files plus untracked files that are not
ignored (a skill being written but not yet committed still ships in a local build), minus
files deleted from the working tree. ``node_modules`` and ``__pycache__`` are always skipped.

Every shipped file no push scan has read yet must first pass the built-in exposure rules
(``backend/core/exposure_rules.py``: a home directory path, an internal host, a 12-digit
account number): an untracked one, a tracked one whose working-tree or staged content differs
from the commit, and one a commit no remote has yet touched (a local build packages unpushed
commits); in a repository with no commit yet, every staged file. A hit raises
``ExposureError`` naming every ``<path>:<line> <rule>`` (never the matched text), so the build
fails instead of packaging a misplaced internal file; a line whose fingerprint is in the
repository's ``.swarmai/range-scan-allowlist.txt`` passes, as it does at push. A file every remote already has went through the push scan and is not read again.

Outside a git work tree (a source tarball) nothing is ignored, so every file is listed. Inside
one, a failing ``git ls-files`` raises, and so does any git failure other than "not a git
repository" (git refusing the checkout, git missing inside a checkout): a silent fallback to
the directory walk would put the ignored files back into the package.

- ``shipped_files(skills_root)`` -> sorted list of file paths, each starting with
  ``skills_root`` as given (the PyInstaller spec uses them as data sources).
- ``shipped_skill_names(skills_root)`` -> set of top-level skill directory names.
- ``copy_shipped(root, dest)`` -> copies the shipped files of ``root`` into ``dest`` at the
  same relative paths (a symlink stays a symlink) and returns their relative paths.
  desktop/scripts/build-backend.sh stages the backend with it
  (``python3 backend/scripts/shipped_skills.py backend --copy-to <build dir>``), so every
  directory the PyInstaller spec packages there (the local modules, ``context``,
  ``templates``, ``skills`` ...) holds only shipped files: the build directory is a copy, not
  a git work tree, so a ``shipped_files`` call inside it lists everything it contains.

Deliberately imports nothing from the backend: the PyInstaller spec in
desktop/scripts/build-backend.sh loads it by path.

hive/release.sh applies the same rule to the whole backend tree
(``python3 backend/scripts/shipped_skills.py backend``), so the Hive package and the desktop
installer leave out the same gitignored files.
"""
from __future__ import annotations

import os
import shutil
import subprocess
from pathlib import Path

_SKIP_DIRS = {"node_modules", "__pycache__"}
#: the built-in exposure rules, loaded by path (this file imports nothing from the backend)
_RULES_FILE = Path(__file__).resolve().parent.parent / "core" / "exposure_rules.py"


class ExposureError(RuntimeError):
    """A file the build would package, and no push scan has read, breaks a built-in
    exposure rule."""


def _exposure_rules():
    import importlib.util
    spec = importlib.util.spec_from_file_location("_swarm_exposure_rules", _RULES_FILE)
    if spec is None or spec.loader is None or not _RULES_FILE.is_file():
        raise RuntimeError("%s is missing: cannot check the files the build packages" % _RULES_FILE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def check_unscanned(top: Path, names: "list[str]") -> None:
    """Raise ``ExposureError`` when a file of *names* (relative to the work tree *top*)
    breaks a built-in exposure rule on a line the repository's allowlist does not name. A
    binary file is not read; a symbolic link is read as its target's name, never followed; a
    file that cannot be read raises."""
    if not names:
        return
    rules = _exposure_rules()
    allowed = rules.allowlist(top)
    hits: "list[str]" = []
    for name in sorted(names):
        full = top / name
        if full.is_symlink():
            lines = [os.readlink(full)]
        elif full.is_file():
            lines = rules.text_lines(full) or ()
        else:
            continue
        for n, line in enumerate(lines, 1):
            hits += ["%s:%d %s" % (name, n, r) for r in rules.line_rules(line)
                     if rules.fingerprint(r, name, line) not in allowed]
    if hits:
        raise ExposureError(
            "file(s) the build would package, not yet pushed, break the built-in exposure "
            "rules (backend/core/exposure_rules.py); replace the text, move the file out of "
            "the checkout or add it to .gitignore (a false positive: its fingerprint, from "
            "scripts/ship_range_scan.py terms --tree, goes in .swarmai/range-scan-allowlist.txt):"
            "\n  " + "\n  ".join(hits))


def _git_names(root: Path, *args: str) -> "set[str]":
    """The NUL-separated names ``git -C root <args>`` prints (repository-relative)."""
    # names from the top whatever the repository's diff.relative says
    out = subprocess.run(["git", "-C", str(root), "-c", "diff.relative=false", *args],  # lifetime: a short local git command; starts no long-lived children
                         capture_output=True, timeout=120)
    if out.returncode != 0:
        raise RuntimeError("git %s failed in %s: %s"
                           % (args[0], root, out.stderr.decode(errors="replace").strip()))
    return {n.strip("\n") for n in out.stdout.decode().split("\0") if n.strip("\n")}


def _not_pushed(root: Path) -> "set[str]":
    """Names under *root* no push scan has read: untracked and not ignored, changed in the
    index or working tree, or touched by a commit no remote-tracking branch holds (in a
    repository with no commit yet, every staged file)."""
    names = _git_names(root, "ls-files", "-z", "--others", "--exclude-standard", "--full-name",
                       "--", ".")
    head = subprocess.run(["git", "-C", str(root), "rev-parse", "--verify", "-q", "HEAD"],  # lifetime: a short local git command; starts no long-lived children
                          capture_output=True, timeout=30)
    if head.returncode == 0:
        names |= _git_names(root, "diff", "--name-only", "-z", "--no-renames", "HEAD", "--", ".")
        names |= _git_names(root, "log", "-m", "--name-only", "--format=", "-z", "--no-renames",
                            "HEAD", "--not", "--remotes", "--", ".")
    else:                      # no commit yet: every staged file is unpushed too
        names |= _git_names(root, "ls-files", "-z", "--cached", "--full-name", "--", ".")
    return names


def _skipped(rel_parts: tuple[str, ...]) -> bool:
    return any(part in _SKIP_DIRS for part in rel_parts)


def _inside_git_dir(root: Path) -> bool:
    return any((d / ".git").exists() for d in (root.resolve(), *root.resolve().parents))


def _in_work_tree(root: Path) -> bool:
    """True inside a git work tree; False only for a real tarball (no ``.git`` above and no
    git, or git says it is not a repository). Any other git failure raises: git refusing
    the checkout ("dubious ownership" in a container or CI runner), a missing git inside
    a checkout, a timeout. Falling back to the walk there would ship the ignored files."""
    try:
        out = subprocess.run(["git", "-C", str(root), "rev-parse", "--is-inside-work-tree"],  # lifetime: a short local git command; starts no long-lived children
                             capture_output=True, text=True, timeout=30,
                             env={**os.environ, "LC_ALL": "C"})  # untranslated messages
    except FileNotFoundError:
        if _inside_git_dir(root):
            raise RuntimeError("%s is inside a git checkout but git is not installed: cannot "
                               "tell which files the repo ships" % root)
        return False  # no git on this machine and no checkout: a tarball
    if out.returncode == 0:
        return out.stdout.strip() == "true"
    if "not a git repository" in out.stderr:
        return False
    raise RuntimeError("git cannot read %s: %s" % (root, out.stderr.strip()))


def shipped_files(skills_root: Path | str) -> list[str]:
    root = Path(skills_root)
    rels: list[Path] = []
    if _in_work_tree(root):
        out = subprocess.run(  # lifetime: a short local git command; starts no long-lived children
            ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others",
             "--exclude-standard", "--full-name", "--", "."],
            capture_output=True, timeout=60)
        if out.returncode != 0:
            raise RuntimeError("git ls-files failed in %s: %s"
                               % (root, out.stderr.decode(errors="replace").strip()))
        top = subprocess.run(["git", "-C", str(root), "rev-parse", "--show-toplevel"],  # lifetime: a short local git command; starts no long-lived children
                             capture_output=True, text=True, timeout=30, check=True)
        root_abs = root.resolve()
        top_abs = Path(top.stdout.strip()).resolve()
        shipped = {n for n in out.stdout.decode().split("\0") if n}
        check_unscanned(top_abs, [n for n in _not_pushed(root) & shipped
                                  if not _skipped((top_abs / n).relative_to(root_abs).parts)])
        for name in out.stdout.decode().split("\0"):
            if not name:
                continue
            rel = (top_abs / name).relative_to(root_abs)
            if (root / rel).is_file():  # tracked but deleted from the working tree: skip
                rels.append(rel)
    else:
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS]
            for f in filenames:
                rels.append(Path(dirpath, f).relative_to(root))
    return sorted(str(root / rel) for rel in set(rels) if not _skipped(rel.parts))


def shipped_skill_names(skills_root: Path | str) -> set[str]:
    root = Path(skills_root)
    return {Path(p).relative_to(root).parts[0] for p in shipped_files(root)
            if len(Path(p).relative_to(root).parts) > 1}


def copy_shipped(root: Path | str, dest: Path | str) -> list[str]:
    root, dest = Path(root), Path(dest)
    rels = [Path(p).relative_to(root) for p in shipped_files(root)]
    for rel in rels:
        target = dest / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(root / rel, target, follow_symlinks=False)
    return [rel.as_posix() for rel in rels]


if __name__ == "__main__":
    import sys
    args = sys.argv[1:]
    try:
        if len(args) == 3 and args[1] == "--copy-to":
            how = "git-tracked + untracked-not-ignored" if _in_work_tree(Path(args[0])) \
                else "not a git work tree: every file"
            print("[shipped] copied %d files of %s (%s)" % (len(copy_shipped(args[0], args[2])), args[0], how))
        else:
            print("\n".join(shipped_files(args[0] if args else "skills")))
    except ExposureError as e:
        print("[shipped] %s" % e, file=sys.stderr)
        sys.exit(1)
