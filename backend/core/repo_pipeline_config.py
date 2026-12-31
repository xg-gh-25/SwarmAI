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
watch = []               # workflow files (["nightly.yml"]) that run on the branch by themselves
                         # (a schedule, a manual run): a red run of one wakes a session, and
                         # holds no push (core/ship_ci)
scans = []               # exposure scans run on a range before SHIP pushes it (default none):
                         # one-line commands, {origin} = the origin tip; exit 0 = clean
scan_path = []           # the repository's own environment for its scans: dirs of the person's
                         # checkout (never the scanned tree), searched first for a scan's program
                         # (python too) and put first on its PATH, as the repo's CI activates it
rules = []               # repo-relative files or dirs the scans read as rules (baselines, a
                         # scanner's config): set to origin's version in the scan tree, absent
                         # there when origin has none. Every file a scan command names is a rule
                         # too (its script), so a scan names what it checks as a dir or ".",
                         # never as one file (that file would be origin's, its change unread)
```

``[worktree] isolate`` is no longer read (a file that still sets it is accepted): a run
edits in a worktree only the repositories it names at create (``--repo``); any other
repository is edited in place.

``[ship]`` is read by ``ship_settings`` (design docs/design/2026-12-01-ship-loop.md
§5.1). Callers pass ``origin/<branch>`` as the rev, so a local edit takes effect only once
it is pushed. Unlike ``[landing]`` it returns why it fell back: a bad ``[ship]`` table, an
invalid file or an unreadable rev gives the defaults plus a ``problems`` list. Unknown
keys in ``[ship]`` are ignored. A wrong ``watch`` alone is logged and read as None (not
known), never a problem: SHIP pushes nothing while a table has one (core/ship_engine
``settings_invalid``), and what is watched holds no push.

``[hive_return] protected`` is read by ``hive_return_protected``, and ``[checks.reads]``
by ``check_reads``; both fail closed (an unreadable file refuses), unlike the fields
above. ``[checks.reads]`` is what scripts/task_checks ``_not_affected`` compares besides
a check's own directory: a check declared in a directory (its ``cwd``) also counts as
affected when the change touches a path declared for that directory or for a directory
above it (``reads_for``). Keys and paths are literal repo-relative paths (a file or a
directory, no globs).

An invalid file is ignored as a whole (defaults apply) and logged: a typo must never
change who a commit is attributed to in a way nobody asked for.

Public: ``RepoPipelineConfig``, ``parse``, ``read_at``, ``load_at``, ``hive_return_protected``,
``check_reads``, ``checks_reads_of``, ``parse_strict``, ``reads_for``, ``ShipSettings``,
``ship_settings_of``, ``ship_settings``, ``SWARM_IDENTITY``.
"""
from __future__ import annotations

import logging
import re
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
    return _parse(text, where)[0]


def _parse(text: str, where: str) -> "tuple[RepoPipelineConfig, bool]":
    """``parse``'s settings and whether *text* was valid (False: ``DEFAULT`` stands in)."""
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError as exc:
        logger.warning("%s ignored: not valid TOML (%s)", where, exc)
        return DEFAULT, False
    landing = data.get("landing", {}) or {}
    worktree = data.get("worktree", {}) or {}
    if not isinstance(landing, dict) or not isinstance(worktree, dict):
        logger.warning("%s ignored: [landing] / [worktree] must be tables", where)
        return DEFAULT, False
    author = landing.get("author", "repo")
    trailer = landing.get("trailer", "")
    links = worktree.get("link", [])
    if author not in ("repo", "swarm"):
        logger.warning("%s ignored: landing.author must be \"repo\" or \"swarm\"", where)
        return DEFAULT, False
    if not isinstance(trailer, str) or "\n" in trailer or len(trailer) > _MAX_TRAILER:
        logger.warning("%s ignored: landing.trailer must be one line", where)
        return DEFAULT, False
    if not isinstance(links, list) or not all(_valid_link(x) for x in links):
        logger.warning("%s ignored: worktree.link must be repo-relative paths", where)
        return DEFAULT, False
    return RepoPipelineConfig(author=author, trailer=trailer.strip(),
                              links=tuple(dict.fromkeys(links))), True


def read_at(root: str, rev: str = "HEAD", timeout: float = 10) -> Optional[RepoPipelineConfig]:
    """The settings of the repo at *root* as committed in *rev* (``DEFAULT`` when the file
    is not there); None when git could not answer (not started, or not within *timeout*
    seconds), so a caller can tell "declares nothing" from "unknown"."""
    try:
        p = subprocess.run(["git", "-C", str(root), "show", f"{rev}:{CONFIG_PATH}"],  # lifetime: a short local git command; starts no long-lived children
                           capture_output=True, timeout=timeout,
                           env={**_base_env(), "GIT_OPTIONAL_LOCKS": "0"})
    except (OSError, subprocess.SubprocessError) as exc:
        logger.warning("%s in %s unreadable: %s", CONFIG_PATH, root, exc)
        return None
    if p.returncode != 0:
        return DEFAULT       # not committed there: the defaults
    return parse(p.stdout.decode("utf-8", "replace"), where=f"{root}:{rev}:{CONFIG_PATH}")


def load_at(root: str, rev: str = "HEAD") -> RepoPipelineConfig:
    """The settings of the repo at *root* as committed in *rev*; ``DEFAULT`` when the
    file is not there or git cannot read it."""
    cfg = read_at(root, rev)
    return DEFAULT if cfg is None else cfg


class ConfigError(ValueError):
    """The file cannot be read for a setting that must not fall back to a default."""


def _git(root: str, *args: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(["git", "-C", str(root), *args], capture_output=True, timeout=10,  # lifetime: a short local git command; starts no long-lived children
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
#: a workflow file as ``[ship] watch`` names it: its name in .github/workflows, no path
_WORKFLOW_NAME = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._-]{0,99}\.ya?ml")


@dataclass(frozen=True)
class ShipSettings:
    """``[ship]``: which CI reader decides (``ci``) and, for GitHub Actions, which
    workflows' conclusions decide (``ci_workflows``); the exposure scans SHIP runs on a
    range before it pushes it (``scans``: one-line commands, ``{origin}`` standing for
    the origin tip; core/ship_engine), and the directories of the repository's own
    environment its scans run with (``scan_path``: repo-relative, resolved in the person's
    checkout, never in the scanned tree; core/ship_engine looks a scan's program up there
    first, and does not use a directory a commit put files in), and the paths the scans read
    as their rules (``rules``: repo-relative files or directories, such as a baseline or a
    scanner's config; core/ship_engine sets each to origin's version in the scan tree, so a
    landing cannot loosen the scan that checks it), and the workflow files whose own runs
    on the branch are read besides (``watch``, None when it is malformed; core/ship_ci). A
    table an older version wrote may still carry ``guarded`` and ``suppressions`` (the inputs of the removed
    confirmation of push-rule changes): they are ignored, like any key this does not
    read."""
    ci: str = GITHUB_ACTIONS
    ci_workflows: tuple[str, ...] = ("CI",)
    scans: tuple[str, ...] = ()
    scan_path: tuple[str, ...] = ()
    rules: tuple[str, ...] = ()
    watch: Optional[tuple[str, ...]] = ()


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
    scan_path = table.get("scan_path", [])
    if not isinstance(scan_path, list) or not all(
            isinstance(d, str) and _valid_link(d.rstrip("/")) for d in scan_path):
        return ShipSettings(), [f"{CONFIG_PATH}: ship.scan_path must be a list of repo-relative "
                                "directories; defaults used"]
    rules = table.get("rules", [])
    if not isinstance(rules, list) or not all(
            isinstance(r, str) and _valid_link(r.rstrip("/")) for r in rules):
        return ShipSettings(), [f"{CONFIG_PATH}: ship.rules must be a list of repo-relative "
                                "paths; defaults used"]
    named = table.get("watch", [])
    watch: Optional[tuple[str, ...]] = None
    if isinstance(named, list) and all(isinstance(w, str) and _WORKFLOW_NAME.fullmatch(w) for w in named):
        watch = tuple(dict.fromkeys(named))
    else:
        # not a problem: a problem stops every push (module doc)
        logger.warning("%s: ship.watch ignored: it must be a list of workflow file names, such "
                       "as [\"nightly.yml\"]", CONFIG_PATH)
    return ShipSettings(ci=ci, ci_workflows=names, watch=watch,
                        scans=tuple(dict.fromkeys(c.strip() for c in scans)),
                        scan_path=tuple(dict.fromkeys(PurePosixPath(d).as_posix() for d in scan_path)),
                        rules=tuple(dict.fromkeys(PurePosixPath(r).as_posix() for r in rules))), []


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
