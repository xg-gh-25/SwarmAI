"""repo_pipeline_config — a repository's own ``.swarmai/pipeline.toml``.

The one place SwarmAI reads per-repo pipeline settings (design
docs/design/2026-10-24-swarmai-usable-by-anyone.md §3.3.6). Every field is optional;
a missing file means the defaults. The file is read from a git commit (``<rev>:path``),
never from the working tree, so a landing or a worktree reads the same bytes on
every retry.

```toml
[landing]
author = "repo"      # repo (default): the repo's own git user | swarm: Swarm <swarm@swarmai.dev>
trailer = ""         # one line added to every landing commit message, e.g. a Co-Authored-By

[worktree]
link = []            # repo-relative dirs of the main checkout mirrored into a run worktree as entry links

[hive_return]
protected = []       # globs: changes a Hive run made there are marked for the reviewer

[checks.reads]       # per directory a check is declared in: the paths outside it its checks read
web = ["api/schema.json", "shared/fixtures"]

[ship]               # the ship loop's CI reader (core/ci_reader) and SHIP (core/ship_engine)
ci = "github-actions"    # github-actions (default) | a command: never run from here; the
                         # person's own CI reader command (core/ship_policy) is read with
ci_workflows = ["CI"]    # the GitHub Actions workflows whose conclusions decide
scans = []               # exposure scans run on a range before SHIP pushes it (default none):
                         # one-line commands, {origin} = the origin tip; exit 0 = clean
scan_path = []           # the repository's own environment for its scans: dirs of the person's
                         # checkout (never the scanned tree), searched first for a scan's program
                         # (python too) and put first on its PATH, as the repo's CI activates it
guarded = []             # repo paths a landing may not change without the person's confirmation,
                         # like [ship] itself: what the scans read as rules (their baselines)
suppressions = []        # regexes of what switches a scan off for a line (an inline allowlist): a
                         # landing adding a line that matches, or changing the line under one,
                         # waits for the person's confirmation too
```

``[ship]`` is read by ``ship_settings`` (design docs/design/2026-12-01-ship-loop.md
§5.1). Callers pass ``origin/<branch>`` as the rev, so a local edit takes effect only once
it is pushed. Unlike ``[landing]`` it returns why it fell back: a bad ``[ship]`` table, an
invalid file or an unreadable rev gives the defaults plus a ``problems`` list. Unknown
keys in ``[ship]`` are ignored.

``[hive_return] protected`` is read by ``hive_return_protected``, and ``[checks.reads]``
by ``check_reads``; both fail closed (an unreadable file refuses), unlike the fields
above. ``[checks.reads]`` is what scripts/task_checks ``_not_affected`` compares besides
a check's own directory: a check declared in a directory (its ``cwd``) also counts as
affected when the change touches a path declared for that directory or for a directory
above it (``reads_for``). Keys and paths are literal repo-relative paths (a file or a
directory, no globs).

An invalid file is ignored as a whole (defaults apply) and logged: a typo must never
change who a commit is attributed to in a way nobody asked for.

Public: ``RepoPipelineConfig``, ``parse``, ``load_at``, ``hive_return_protected``,
``check_reads``, ``checks_reads_of``, ``parse_strict``, ``reads_for``, ``ShipSettings``,
``ship_settings_of``, ``ship_settings``, ``SWARM_IDENTITY``.
"""
from __future__ import annotations

import logging
import subprocess
import tomllib
from dataclasses import dataclass, field
from pathlib import PurePosixPath
from typing import Optional

logger = logging.getLogger(__name__)

CONFIG_PATH = ".swarmai/pipeline.toml"
SWARM_IDENTITY = ("Swarm", "swarm@swarmai.dev")
_MAX_TRAILER = 200


@dataclass(frozen=True)
class RepoPipelineConfig:
    author: str = "repo"                 # "repo" | "swarm"
    trailer: str = ""
    links: tuple[str, ...] = field(default_factory=tuple)


DEFAULT = RepoPipelineConfig()


def _valid_link(rel: object) -> bool:
    if not isinstance(rel, str) or not rel or rel.startswith(("/", "\\")) or "\\" in rel:
        return False
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in rel):
        return False                         # a NUL is refused by every subprocess argument
    parts = PurePosixPath(rel).parts
    return bool(parts) and all(p not in ("..", ".", "") for p in parts) and parts[0] != ".git"


def parse(text: str, *, where: str = CONFIG_PATH) -> RepoPipelineConfig:
    """The settings in *text*; ``DEFAULT`` when it is not valid TOML or a field is wrong."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        logger.warning("%s ignored: not valid TOML (%s)", where, exc)
        return DEFAULT
    landing = data.get("landing", {}) or {}
    worktree = data.get("worktree", {}) or {}
    if not isinstance(landing, dict) or not isinstance(worktree, dict):
        logger.warning("%s ignored: [landing] / [worktree] must be tables", where)
        return DEFAULT
    author = landing.get("author", "repo")
    trailer = landing.get("trailer", "")
    links = worktree.get("link", [])
    if author not in ("repo", "swarm"):
        logger.warning("%s ignored: landing.author must be \"repo\" or \"swarm\"", where)
        return DEFAULT
    if not isinstance(trailer, str) or "\n" in trailer or len(trailer) > _MAX_TRAILER:
        logger.warning("%s ignored: landing.trailer must be one line", where)
        return DEFAULT
    if not isinstance(links, list) or not all(_valid_link(x) for x in links):
        logger.warning("%s ignored: worktree.link must be repo-relative paths", where)
        return DEFAULT
    return RepoPipelineConfig(author=author, trailer=trailer.strip(),
                              links=tuple(dict.fromkeys(links)))


def load_at(root: str, rev: str = "HEAD") -> RepoPipelineConfig:
    """The settings of the repo at *root* as committed in *rev*; ``DEFAULT`` when the
    file is not there or git cannot read it."""
    try:
        p = subprocess.run(["git", "-C", str(root), "show", f"{rev}:{CONFIG_PATH}"],
                           capture_output=True, timeout=10,
                           env={**_base_env(), "GIT_OPTIONAL_LOCKS": "0"})
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("%s in %s unreadable: %s", CONFIG_PATH, root, exc)
        return DEFAULT
    if p.returncode != 0:
        return DEFAULT       # not committed there: the defaults
    return parse(p.stdout.decode("utf-8", "replace"), where=f"{root}:{rev}:{CONFIG_PATH}")


class ConfigError(ValueError):
    """The file cannot be read for a setting that must not fall back to a default."""


def _git(root: str, *args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, timeout=10,
                              env={**_base_env(), "GIT_OPTIONAL_LOCKS": "0"})
    except (OSError, subprocess.SubprocessError) as exc:
        raise ConfigError(f"{CONFIG_PATH} could not be read ({type(exc).__name__})") from None


def _strict_at(root: str, rev: str, *, proven_absent: bool = False) -> Optional[dict]:
    """The file as committed in *rev*, parsed; None when it is not there. Raises
    ConfigError when git cannot be run or the file is not valid TOML. *proven_absent*:
    None only when git lists *rev*'s tree and the file is not in it (a revision or
    repository git cannot read raises instead)."""
    p = _git(root, "show", f"{rev}:{CONFIG_PATH}")
    if p.returncode == 0:
        return parse_strict(p.stdout)
    if proven_absent:
        ls = _git(root, "ls-tree", "--name-only", f"{rev}^{{tree}}", "--", CONFIG_PATH)
        if ls.returncode != 0 or ls.stdout.strip():
            raise ConfigError(f"{CONFIG_PATH} could not be read at {rev}")
    return None


def parse_strict(raw: bytes) -> dict:
    """*raw* (the file's bytes) as TOML; ConfigError when it is not valid UTF-8 TOML."""
    try:
        return tomllib.loads(raw.decode("utf-8"))
    except (UnicodeError, tomllib.TOMLDecodeError):
        raise ConfigError(f"{CONFIG_PATH} is not valid TOML") from None


def hive_return_protected(root: str, rev: str) -> list[str]:
    """The ``[hive_return] protected`` globs as committed in *rev* ([] when the file or
    the table is absent). Raises ConfigError when the file is there but not valid: a
    typo must not quietly drop a protected path (design 2026-10-28-project-agent-flow
    §7 ⑨)."""
    data = _strict_at(root, rev)
    if data is None:
        return []
    table = data.get("hive_return", {})
    globs = table.get("protected", []) if isinstance(table, dict) else None
    if not isinstance(globs, list) or not all(isinstance(g, str) and g.strip() for g in globs):
        raise ConfigError(f"{CONFIG_PATH}: hive_return.protected must be a list of paths or globs")
    return [g.strip() for g in globs]


def checks_reads_of(data: dict) -> dict[str, tuple[str, ...]]:
    """The ``[checks.reads]`` table of the parsed file *data*: each declared directory
    with the paths outside it that its checks read ({} when the table is absent).
    ConfigError when ``[checks]`` or ``reads`` is not a table, or a key or path is not
    a plain repo-relative path (``_valid_link``) or a value not a list of them."""
    checks = data.get("checks", {})
    if not isinstance(checks, dict):
        raise ConfigError(f"{CONFIG_PATH}: [checks] must be a table")
    reads = checks.get("reads", {})
    if not isinstance(reads, dict):
        raise ConfigError(f"{CONFIG_PATH}: checks.reads must be a table of directory = [paths]")
    out: dict[str, tuple[str, ...]] = {}
    for d, paths in reads.items():
        if not _valid_link(d.rstrip("/")) or not isinstance(paths, list) \
                or not all(isinstance(x, str) and _valid_link(x.rstrip("/")) for x in paths):
            raise ConfigError(f"{CONFIG_PATH}: checks.reads.{d} must be a list of repo-relative "
                              "paths, under a repo-relative directory")
        key = d.rstrip("/")
        out[key] = tuple(dict.fromkeys([*out.get(key, ()), *(x.rstrip("/") for x in paths)]))
    return out


def check_reads(root: str, rev: str) -> dict[str, tuple[str, ...]]:
    """``[checks.reads]`` as committed in *rev* of the repo at *root* ({} when the file
    or the table is absent; ``checks_reads_of``). Raises ConfigError when the file
    cannot be read or is not valid: a typo must not quietly drop a declared read, which
    would leave a check the change affects unrun."""
    data = _strict_at(root, rev, proven_absent=True)
    return {} if data is None else checks_reads_of(data)


def reads_for(declared: dict[str, tuple[str, ...]], cwd: str) -> tuple[str, ...]:
    """The paths *declared* (``check_reads``) for a check in directory *cwd*: those of
    *cwd* itself and of every directory above it, in declaration order, once each."""
    parts = PurePosixPath(cwd).parts
    out: list[str] = []
    for key, paths in declared.items():
        if PurePosixPath(key).parts == parts[:len(PurePosixPath(key).parts)]:
            out += paths
    return tuple(dict.fromkeys(out))


GITHUB_ACTIONS = "github-actions"
_MAX_SHIP_FIELD = 500


@dataclass(frozen=True)
class ShipSettings:
    """``[ship]``: which CI reader decides (``ci``) and, for GitHub Actions, which
    workflows' conclusions decide (``ci_workflows``); the exposure scans SHIP runs on a
    range before it pushes it (``scans``: one-line commands, ``{origin}`` standing for
    the origin tip; core/ship_engine) and the repo paths a landing changes only with the
    person's confirmation, like ``[ship]`` itself (``guarded``: the files the scans read as
    rules, such as their baselines; the files a scan command names are guarded anyway), and
    the regexes of what a scanned line uses to switch a scan off for itself or the line
    below it (``suppressions``: a landing adding such a line, or changing the line under
    one, waits for the person too), and the directories of the repository's own environment
    its scans run with (``scan_path``: repo-relative, resolved in the person's checkout,
    never in the scanned tree; core/ship_engine looks a scan's program up there first, and
    guards those directories like ``guarded``: a landing committing into them waits for the
    person)."""
    ci: str = GITHUB_ACTIONS
    ci_workflows: tuple[str, ...] = ("CI",)
    scans: tuple[str, ...] = ()
    guarded: tuple[str, ...] = ()
    suppressions: tuple[str, ...] = ()
    scan_path: tuple[str, ...] = ()


def _one_line(value: object) -> bool:
    return (isinstance(value, str) and bool(value.strip()) and len(value) <= _MAX_SHIP_FIELD
            and not any(ord(ch) < 32 or ord(ch) == 127 for ch in value))


def ship_settings_of(data: dict) -> tuple[ShipSettings, list[str]]:
    """The ``[ship]`` table of the parsed file *data*, with the problems that made it
    fall back. A wrong field drops the whole table to the defaults."""
    import shlex
    table = data.get("ship", {})
    if not isinstance(table, dict):
        return ShipSettings(), [f"{CONFIG_PATH}: [ship] must be a table; defaults used"]
    ci = table.get("ci", GITHUB_ACTIONS)
    flows = table.get("ci_workflows", list(ShipSettings.ci_workflows))
    if not _one_line(ci):
        return ShipSettings(), [f"{CONFIG_PATH}: ship.ci must be \"{GITHUB_ACTIONS}\" or a "
                                "one-line command; defaults used"]
    ci = ci.strip()
    if ci != GITHUB_ACTIONS:
        try:
            argv = shlex.split(ci)
        except ValueError:
            argv = []
        if not argv:
            return ShipSettings(), [f"{CONFIG_PATH}: ship.ci is not a command line "
                                    "(unbalanced quotes?); defaults used"]
    if not isinstance(flows, list) or not flows or not all(_one_line(f) for f in flows):
        return ShipSettings(), [f"{CONFIG_PATH}: ship.ci_workflows must be a non-empty list of "
                                "workflow names; defaults used"]
    names = tuple(dict.fromkeys(f.strip() for f in flows))
    scans = table.get("scans", [])
    if not isinstance(scans, list) or not all(_one_line(c) for c in scans):
        return ShipSettings(), [f"{CONFIG_PATH}: ship.scans must be a list of one-line "
                                "commands; defaults used"]
    for c in scans:
        try:
            argv = shlex.split(c)
        except ValueError:
            argv = []
        if not argv:
            return ShipSettings(), [f"{CONFIG_PATH}: ship.scans has an entry that is not a "
                                    "command line (unbalanced quotes?); defaults used"]
    guarded = table.get("guarded", [])
    if not isinstance(guarded, list) or not all(
            isinstance(g, str) and _valid_link(g.rstrip("/")) for g in guarded):
        return ShipSettings(), [f"{CONFIG_PATH}: ship.guarded must be a list of repo-relative "
                                "paths; defaults used"]
    import re
    marks = table.get("suppressions", [])
    if not isinstance(marks, list) or not all(_one_line(m) for m in marks):
        return ShipSettings(), [f"{CONFIG_PATH}: ship.suppressions must be a list of one-line "
                                "regexes; defaults used"]
    for m in marks:
        try:
            re.compile(m)
        except re.error:
            return ShipSettings(), [f"{CONFIG_PATH}: ship.suppressions has an entry that is not "
                                    "a regex; defaults used"]
    scan_path = table.get("scan_path", [])
    if not isinstance(scan_path, list) or not all(
            isinstance(d, str) and _valid_link(d.rstrip("/")) for d in scan_path):
        return ShipSettings(), [f"{CONFIG_PATH}: ship.scan_path must be a list of repo-relative "
                                "directories; defaults used"]
    return ShipSettings(ci=ci, ci_workflows=names,
                        scans=tuple(dict.fromkeys(c.strip() for c in scans)),
                        guarded=tuple(dict.fromkeys(g.rstrip("/") for g in guarded)),
                        suppressions=tuple(dict.fromkeys(m.strip() for m in marks)),
                        scan_path=tuple(dict.fromkeys(PurePosixPath(d).as_posix() for d in scan_path))), []


def ship_settings(repo, rev: str) -> tuple[ShipSettings, list[str]]:
    """``[ship]`` of the repo at *repo* as committed in *rev* (callers pass
    ``origin/<branch>``), and the problems that made it fall back to the defaults: a
    file that is not valid TOML, a bad ``[ship]`` table, or a rev git cannot read. An
    absent file or table is the defaults with no problem."""
    try:
        data = _strict_at(str(repo), rev, proven_absent=True)
    except ConfigError as exc:
        return ShipSettings(), [f"{exc}; [ship] defaults used"]
    return (ShipSettings(), []) if data is None else ship_settings_of(data)


def _base_env() -> dict:
    import os
    return {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
