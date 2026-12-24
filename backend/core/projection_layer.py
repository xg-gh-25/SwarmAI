"""Copy-based projection layer for skill discovery by the Claude SDK.

This module was extracted from ``agent_sandbox_manager.py`` to isolate
skill projection concerns.  ``AgentSandboxManager`` retains its
non-skill responsibilities (template copying, ``TEMPLATE_FILES``,
``ensure_templates_in_directory``).  ``ProjectionLayer`` is a new class
that owns *only* skill projection into the Claude SDK's discovery
directory (``SwarmWS/.claude/skills/``).

Skills are projected as real directory copies (via ``shutil.copytree``)
rather than symlinks, so that git tracks actual file content and detects
modifications.  Legacy symlinks from prior versions are cleaned up
transparently.

Key public symbols:

- ``ProjectionLayer``  — Singleton that projects skill copies into a
  workspace, respecting tier precedence and allowed-skills lists.

Lifecycle:
    ``ProjectionLayer`` is instantiated once at app startup (singleton),
    receiving the ``SkillManager`` singleton.  Both are created during
    ``InitializationManager.run_full_initialization`` and shared across
    the application via dependency injection.
"""

import logging
import os
import shutil
import stat
from pathlib import Path

from core import executors
from core.manifest_loader import ManifestLoader
from core.skill_manager import SkillManager
from core.ddd_paths import ddd_path  # six-section layout resolver (SSOT)

import queue as _queue
import threading as _threading

# npm dependency provisioning: one daemon worker thread, FIFO, started lazily.
_dep_jobs: "_queue.Queue" = _queue.Queue()
_dep_worker_lock = _threading.Lock()
_dep_worker: "_threading.Thread | None" = None


def _dep_worker_loop() -> None:
    while True:
        manifest, folder_name = _dep_jobs.get()
        try:
            installed = ManifestLoader.ensure_dependencies(manifest)
            if installed:
                logger.info("Provisioned npm deps for '%s': %s", folder_name, installed)
        except Exception as exc:  # noqa: BLE001 — provisioning is best-effort
            logger.warning("Failed to provision deps for '%s': %s", folder_name, exc)
        finally:
            _dep_jobs.task_done()


def _schedule_dep_provision(manifest, folder_name: str) -> None:
    """Queue a skill's npm dependency check/install for the background worker."""
    global _dep_worker
    _dep_jobs.put((manifest, folder_name))
    with _dep_worker_lock:
        if _dep_worker is None or not _dep_worker.is_alive():
            _dep_worker = _threading.Thread(
                target=_dep_worker_loop, name="skill-npm-deps", daemon=True)
            _dep_worker.start()

logger = logging.getLogger(__name__)

# Directories inside a skill that are provisioned separately (npm) and must NOT
# be walked for the freshness check — they are large, machine-generated, and
# not part of the source-vs-dest content contract.
_FRESHNESS_SKIP_DIRS = {"node_modules", "__pycache__", ".git"}

# Bytecode + OS cruft that must never be COPIED into the projected .claude/skills/
# tree — a source skill's __pycache__/*.pyc would otherwise land in the workspace
# and trip chat-brain-check Q3.2's "binary in skills" gate (run_6eaee58a). Matches
# the house convention at swarm_workspace_manager.py:1028 ("a DDD never ships
# bytecode"). Scoped to bytecode+.DS_Store only — never source (.py/.md/.yaml).
# NOTE: this excludes __pycache__ at COPY time; the freshness check
# (_skill_fingerprint) independently excludes __pycache__ from BOTH src+dst walks,
# so the two are symmetric and a real source edit still re-projects.
#
# ⚠️ node_modules IS EXCLUDED FROM THE COPY, deliberately and symmetrically with
# _FRESHNESS_SKIP_DIRS above (which already excludes it from the freshness walk).
# Without this the two were ASYMMETRIC: freshness ignored node_modules, so an
# existing projection lacking it was judged "fresh" and never re-copied — but a
# projection into an EMPTY dir (no dst yet) took the full copytree and dragged the
# whole tree along. The (since removed) `s_pollinate/templates/remotion/node_modules`
# alone was ~600MB (incl. a ~150MB chrome-headless-shell), so every projection into
# a fresh app-data dir cost ~600MB of real bytes — per pytest test, once conftest
# began handing each test its own empty SWARM_DATA_DIR (2.8GB from a 6-file run,
# then ENOSPC).
# SAFE because a projected node_modules is never the runtime one: npm deps are
# provisioned separately at the destination (see the npm/ManifestLoader block in
# project_skills), and the one skill that ships a vendored tree (s_pollinate)
# renders from its OWN studio at SwarmWS/Services/pollinate-studio/, which carries
# its own node_modules. Proof from the live workspace: the production projection of
# s_pollinate is ~7MB with NO node_modules and pollinate works — this change simply
# makes a fresh projection match what production already converged to.
# Build caches are excluded for the same reason (machine-generated, rebuildable).
_COPY_IGNORE_PATTERNS = (
    "__pycache__", "*.pyc", "*.pyo", ".DS_Store", "node_modules", ".cache",
)
COPY_IGNORE = shutil.ignore_patterns(*_COPY_IGNORE_PATTERNS)


# Bytecode artifacts that must not linger in a PROJECTED skill dir. Used by the
# freshness check to self-heal installs projected BEFORE COPY_IGNORE existed: a
# stale __pycache__/*.pyc in dst is invisible to the file-set fingerprint (which
# skips __pycache__), so without this a pre-fix bytecode leak would survive every
# boot (the exact Q3.2 recurrence). If dst carries bytecode, it is NOT fresh →
# rmtree + re-copy (now COPY_IGNORE-filtered) purges it. (run_6eaee58a, MED-8)
_BYTECODE_SUFFIXES = (".pyc", ".pyo")

# Dirs to prune while HUNTING bytecode in a projected dst. This is
# _FRESHNESS_SKIP_DIRS MINUS __pycache__ — we must NOT prune __pycache__ here
# (that's exactly where .pyc lives, the thing we're hunting), but we DO prune
# node_modules/.git so the scan stays O(skill source) not O(node_modules) on
# every boot (run_6eaee58a, MED meta-review: perf + walker consistency).
_BYTECODE_SCAN_SKIP_DIRS = _FRESHNESS_SKIP_DIRS - {"__pycache__"}


def _dst_has_bytecode(dst: Path) -> bool:
    """True iff a projected skill dir still contains bytecode.

    Prunes node_modules/.git (``_BYTECODE_SCAN_SKIP_DIRS``) so the scan stays
    O(skill source) not O(node_modules) on every boot — a skill like s_pollinate
    ships a large node_modules that must not be walked here (run_6eaee58a, MED
    meta-review: perf). Critically does NOT prune __pycache__ — that is exactly
    where .pyc lives, the thing being hunted. Short-circuits on first hit.
    """
    try:
        for root, dirnames, filenames in os.walk(dst):
            # Prune node_modules/.git in place (NOT __pycache__ — see above).
            dirnames[:] = [d for d in dirnames if d not in _BYTECODE_SCAN_SKIP_DIRS]
            for fn in filenames:
                if fn.endswith(_BYTECODE_SUFFIXES):
                    return True
    except OSError:
        return False  # can't scan → don't force a re-copy on an IO error
    return False


def _skill_fingerprint(root: Path) -> tuple[frozenset[str], float]:
    """Return (relative-file-path set, max file mtime) for a skill dir.

    Walks FILES only (never stat's the dir itself — a directory's mtime is set
    to copy-time by copytree and would always look "fresh"). node_modules et al.
    are skipped (provisioned separately, huge, not part of the content contract).
    An empty/absent tree returns (∅, -1.0).
    """
    paths: set[str] = set()
    max_mtime = -1.0
    top = str(root)
    for folder, dirnames, filenames in os.walk(top):
        dirnames[:] = [d for d in dirnames if d not in _FRESHNESS_SKIP_DIRS]
        rel = "" if folder == top else os.path.relpath(folder, top)
        for name in filenames:
            if name in _FRESHNESS_SKIP_DIRS:
                continue
            try:
                st = os.stat(os.path.join(folder, name))
            except OSError:          # a dangling link, or gone since it was listed
                continue
            if stat.S_ISREG(st.st_mode):
                paths.add(os.path.join(rel, name))
                max_mtime = max(max_mtime, st.st_mtime)
    return frozenset(paths), max_mtime


def project_experts(workspace_path: Path, source: Path | None = None) -> bool:
    """Copy the review-expert prompts into ``<workspace>/.claude/experts/``.

    The native expert-review skill (``s_expert-review``) is projected to
    ``<workspace>/.claude/skills/s_expert-review/`` and its CATALOG.md names each
    prompt as ``../../experts/<domain>/<id>.md``. That path holds in the source tree
    and in the packaged bundle, but the agent reads the PROJECTED skill, inside the
    session's working directory, so the prompts have to be there too. The source is
    the one experts tree the pipeline engine also reads (``expert_manager``); the copy
    is refreshed only when it is stale. Returns True when the copy is current.
    """
    from core.expert_manager import _EXPERTS_ROOT
    src = (source or _EXPERTS_ROOT).resolve()
    dst = Path(workspace_path) / ".claude" / "experts"
    if not src.is_dir():
        logger.warning("expert prompts not projected: %s is not a directory", src)
        return False
    if dst.exists() and not dst.is_symlink() and _is_skill_fresh(src, dst):
        return True
    try:
        if dst.is_symlink():
            dst.unlink()
        elif dst.exists():
            shutil.rmtree(dst)
        shutil.copytree(str(src), str(dst), ignore=COPY_IGNORE)
    except OSError as exc:
        logger.warning("expert prompts not projected to %s: %s", dst, exc)
        return False
    return True


def _is_skill_fresh(src: Path, dst: Path) -> bool:
    """True iff ``dst`` is a current copy of ``src`` (skip re-projection).

    Fresh requires BOTH:
      1. identical relative-file SET (catches added/deleted source files), AND
      2. dst's max file-mtime >= src's max file-mtime (catches edits — copytree
         uses copy2 which PRESERVES source mtime, so an edited source file is
         strictly newer than its stale dest copy).

    Fail-safe: a missing dst, an empty src, or any doubt → NOT fresh (re-copy).
    Correctness (never ship a stale skill) is prioritised over the skip.
    """
    if not dst.exists():
        return False
    # Self-heal (run_6eaee58a, MED-8): a dst projected before COPY_IGNORE existed
    # may carry stale __pycache__/*.pyc that the fingerprint can't see (it skips
    # __pycache__). Treat any bytecode in dst as NOT fresh → forces a clean,
    # COPY_IGNORE-filtered re-copy that purges it. Without this the pre-fix leak
    # survives forever (the Q3.2 recurrence this change must actually stop).
    if _dst_has_bytecode(dst):
        return False
    src_paths, src_mtime = _skill_fingerprint(src)
    if not src_paths:
        return False  # empty/unreadable source → don't trust a skip
    dst_paths, dst_mtime = _skill_fingerprint(dst)
    if src_paths != dst_paths:
        return False  # a file was added to or removed from the source
    return dst_mtime >= src_mtime


class ProjectionLayer:
    """Project skill copies into a workspace for Claude SDK discovery.

    Merges skills from all three tiers (built-in, user, plugin) into
    ``SwarmWS/.claude/skills/`` via ``shutil.copytree()``.  Built-in
    skills are always projected unconditionally.  User and plugin skills
    are projected based on the agent's ``allowed_skills`` list or the
    ``allow_all`` flag.

    Stale entries (both legacy symlinks and real directories pointing to
    skills no longer available) are cleaned up on every projection pass.
    Skill source paths are validated to resolve within one of the three
    known tier directories.
    """

    def __init__(self, skill_manager: SkillManager) -> None:
        """Initialise with a ``SkillManager`` for skill discovery.

        Args:
            skill_manager: The application-wide ``SkillManager`` singleton
                used to query the current skill cache.
        """
        self._skill_manager = skill_manager

    async def project_skills(
        self,
        workspace_path: Path,
        allowed_skills: list[str] | None = None,
        allow_all: bool = False,
    ) -> None:
        """Project skill copies into ``workspace_path/.claude/skills/``.

        Built-in skills are **always** projected unconditionally.  For
        user and plugin skills:

        - If *allow_all* is ``True``, project everything.
        - Otherwise, project only those whose ``folder_name`` appears in
          *allowed_skills*.

        Stale entries (for skills no longer in the target set) are
        removed — both legacy symlinks and real directories.  Each skill
        source path is validated to resolve within a known tier directory
        before copying.  ``OSError`` on individual copies is caught,
        logged, and skipped so one bad entry does not block the rest.

        Args:
            workspace_path: Root of the SwarmWorkspace (e.g.
                ``<app_data>/SwarmWS``).
            allowed_skills: Folder names the current agent may access.
                Ignored when *allow_all* is ``True``.
            allow_all: If ``True``, project all skills from every tier.

        The files are compared and copied on the 'skills' pool, whose one thread runs
        projections whole and in the order they were asked for here. The skill list is read
        and the job queued with no await in between, so a later projection never has the
        older list.
        """
        cache = await self._skill_manager.get_cache()
        await executors.run_in(
            "skills", self._project, cache, workspace_path, allowed_skills, allow_all)

    def _project(
        self,
        cache: dict,
        workspace_path: Path,
        allowed_skills: list[str] | None,
        allow_all: bool,
    ) -> None:
        """``project_skills`` for the skill list *cache*. Blocking; only on the 'skills' pool."""
        skills_dir = workspace_path / ".claude" / "skills"
        skills_dir.mkdir(parents=True, exist_ok=True)

        # Platform filter: Hive (EC2 Linux) excludes macOS/desktop skills
        is_hive = os.environ.get("SWARMAI_MODE") == "hive"
        _hive_excluded = {"macos", "desktop"} if is_hive else set()

        # Determine which skills to project
        allowed_set = set(allowed_skills) if allowed_skills else set()
        target_skills: dict[str, Path] = {}
        skipped_platform: list[str] = []

        for folder_name, info in cache.items():
            # Filter by platform before tier check
            if info.platform in _hive_excluded:
                skipped_platform.append(folder_name)
                continue

            if info.source_tier == "built-in":
                # Built-in skills are ALWAYS projected (trusted platform skills)
                target_skills[folder_name] = info.path
            elif allow_all:
                # allow_all (e.g. the default desktop agent) projects every tier,
                # incl. ddd domain skills — so on SwarmAI they are fully available.
                target_skills[folder_name] = info.path
            elif folder_name in allowed_set:
                # ddd / user / plugin skills are ALLOW-LIST-GATED — projected only
                # when explicitly authorized. DDD domain skills are NOT always-on
                # like built-in: source_tier=="built-in" is the ONLY auth-bypass
                # signal (see hook_builder builtin_names). Authorization of domain
                # skills to non-allow_all agents is a distribution-time concern.
                target_skills[folder_name] = info.path

        if skipped_platform:
            logger.info(
                "Hive mode: skipped %d platform-incompatible skills: %s",
                len(skipped_platform),
                ", ".join(sorted(skipped_platform)),
            )

        # Create or update copies for each target skill
        tier_roots = self._tier_roots()
        for folder_name, skill_path in target_skills.items():
            link_path = skills_dir / folder_name

            # Validate the skill source before copying
            if not self._validate_skill_source(skill_path, tier_roots):
                logger.warning(
                    "Skipping skill '%s': source path %s is outside "
                    "known tier directories",
                    folder_name,
                    skill_path,
                )
                continue

            # Skip-when-fresh (run_bf4cb46e): rmtree+copytree of every skill on
            # every boot was an O(all-skills) filesystem churn that timed out the
            # test TestClient fixture (221s) and slowed every daemon boot. If the
            # existing copy is byte-current with the source (same file-set AND not
            # older — copy2 preserves mtime), skip the whole re-copy + npm re-check.
            # A legacy SYMLINK is never "fresh" (always re-materialised as a copy).
            if (
                link_path.exists()
                and not link_path.is_symlink()
                and _is_skill_fresh(skill_path.resolve(), link_path)
            ):
                logger.debug("Skill '%s' unchanged — skipping re-projection", folder_name)
                continue

            # If entry already exists, remove and re-copy (clean re-copy
            # on every launch is acceptable and avoids stale content)
            if link_path.exists() or link_path.is_symlink():
                try:
                    if link_path.is_symlink():
                        # Legacy symlink — just unlink
                        link_path.unlink()
                    else:
                        shutil.rmtree(link_path)
                except OSError as exc:
                    logger.warning(
                        "Failed to remove existing entry for '%s': %s",
                        folder_name,
                        exc,
                    )
                    continue

            try:
                shutil.copytree(
                    str(skill_path.resolve()),
                    str(link_path),
                    dirs_exist_ok=True,
                    ignore=COPY_IGNORE,
                )
            except OSError as exc:
                logger.error(
                    "Failed to copy skill '%s' from %s: %s",
                    folder_name,
                    skill_path,
                    exc,
                )
                continue

            # Provision npm dependencies declared in manifest.yaml -- OFF this
            # (startup) path: a check + `npm install -g` can take minutes and the
            # backend must answer /health meanwhile. One background worker runs
            # them in order; a skill whose deps are not there yet fails its own
            # first call, as it would with no npm at all.
            manifest = ManifestLoader.load(skill_path)
            if manifest and manifest.dependencies.get("npm"):
                _schedule_dep_provision(manifest, folder_name)

        # Project _shared/ utilities (used by skill generators for path resolution).
        # Source resolution order (run_7ec79cc8 / DDD capability-package Run 3):
        #   1. A DDD PACKAGE's own _shared (Projects/<ddd>/skills/_shared) — once the
        #      a DDD's domain skills migrate INTO their package, _shared lives there and
        #      is NOT in the daemon bundle anymore, so this must be found first.
        #   2. The built-in bundle (_MEIPASS/skills/_shared frozen; backend/skills/_shared dev).
        # Without (1), migrating _shared into the package + dropping it from the bundle
        # would break every generator's `from project_paths import ...` at runtime.
        import sys as _sys
        shared_source: Path | None = None
        ws_root = getattr(self._skill_manager, "workspace_root", None)
        if ws_root is not None:
            projects_dir = (Path(ws_root) / "Projects").resolve()
            try:
                _matches: list[Path] = []
                for _proj in sorted(p for p in projects_dir.iterdir() if p.is_dir()):
                    cand = ddd_path(_proj, "capabilities") / "_shared"
                    # Content-validate (must carry project_paths.py) + reject symlink
                    # escapes — a bare is_dir() first-match would let an unrelated or
                    # future package silently shadow the real _shared (Gate-2 HIGH).
                    if (
                        cand.is_dir()
                        and (cand / "project_paths.py").is_file()
                        and cand.resolve().is_relative_to(projects_dir)
                    ):
                        _matches.append(cand)
                if _matches:
                    shared_source = _matches[0]
                    if len(_matches) > 1:
                        logger.warning(
                            "Multiple DDD _shared packages found (%s) — using %s. "
                            "Ambiguous _shared ownership should be resolved.",
                            [str(m) for m in _matches], shared_source,
                        )
            except OSError:
                pass
        if shared_source is None:
            if hasattr(_sys, "_MEIPASS"):
                shared_source = Path(_sys._MEIPASS) / "skills" / "_shared"
            else:
                shared_source = Path(__file__).resolve().parent.parent / "skills" / "_shared"
        if shared_source.is_dir():
            shared_dest = skills_dir / "_shared"
            if shared_dest.exists():
                shutil.rmtree(shared_dest)
            try:
                shutil.copytree(
                    str(shared_source), str(shared_dest), ignore=COPY_IGNORE
                )
            except OSError as exc:
                logger.warning("Failed to project _shared/: %s", exc)

        # Expert prompts next to the skills (s_expert-review's catalog names them
        # relative to its own directory: ../../experts/<domain>/<id>.md).
        project_experts(workspace_path)

        # Clean up stale entries (both legacy symlinks and real directories)
        self._cleanup_stale_entries(
            skills_dir, set(target_skills.keys()) | {"_shared"},
        )

    def _cleanup_stale_entries(
        self,
        skills_dir: Path,
        target_names: set[str],
    ) -> None:
        """Remove entries in *skills_dir* not present in *target_names*.

        Handles both legacy symlinks and real directories (from the
        copytree migration).  Symlinks are unlinked; real directories
        are removed via ``shutil.rmtree()``.  A warning is logged for
        each stale entry removed.

        Args:
            skills_dir: The ``SwarmWS/.claude/skills/`` directory.
            target_names: Set of folder names that *should* have
                entries.
        """
        try:
            entries = list(skills_dir.iterdir())
        except OSError as exc:
            logger.warning(
                "Failed to list skills directory %s: %s",
                skills_dir,
                exc,
            )
            return

        for entry in entries:
            if entry.name not in target_names:
                logger.warning(
                    "Removing stale skill entry: %s",
                    entry,
                )
                try:
                    if entry.is_symlink():
                        entry.unlink()
                    elif entry.is_dir():
                        shutil.rmtree(entry)
                    else:
                        entry.unlink()
                except OSError as exc:
                    logger.error(
                        "Failed to remove stale entry %s: %s",
                        entry,
                        exc,
                    )

    def _validate_skill_source(self, source: Path, tier_roots: list[Path] | None = None) -> bool:
        """Verify *source* resolves within a known tier directory.

        Resolves the source path to its canonical form and checks that
        it falls within one of the skill source tier directories
        managed by the ``SkillManager``.

        Args:
            source: The path to validate (typically ``SkillInfo.path``).
            tier_roots: ``_tier_roots()``, when the caller checks many sources.

        Returns:
            ``True`` if the source is within a known tier directory,
            ``False`` otherwise.
        """
        try:
            resolved = source.resolve()
        except OSError:
            return False
        roots = self._tier_roots() if tier_roots is None else tier_roots
        return any(resolved.is_relative_to(root) for root in roots)

    def _tier_roots(self) -> list[Path]:
        """The resolved directories a skill source may lie in."""
        tier_roots = [
            self._skill_manager.builtin_path,
            self._skill_manager.user_skills_path,
            self._skill_manager.plugin_skills_path,
        ]
        # the internal toolkit's skills (core.internal_toolkit), a user-level source
        toolkit = getattr(self._skill_manager, "toolkit_skills_path", None)
        if isinstance(toolkit, Path):
            tier_roots.append(toolkit)
        # the Host's user and plugin skills synced to a private SSH machine Hive
        # (core/host_sync); none anywhere else
        host_paths = getattr(self._skill_manager, "host_skills_paths", lambda: (None, None))
        tier_roots.extend(p for p in host_paths() if isinstance(p, Path))
        # App Skills are admitted only from exact paths in the immutable generated
        # binding map. This does not scan App manifests or trust the wider apps tree.
        generated_paths = getattr(
            self._skill_manager, "generated_app_skill_paths", lambda: ()
        )
        tier_roots.extend(generated_paths())
        # DDD-tier skills live under <workspace>/Projects/*/skills/ — accept that
        # root too (else a ddd-owned domain skill fails source validation and is
        # silently dropped from projection). None workspace_root → no ddd root.
        ws_root = getattr(self._skill_manager, "workspace_root", None)
        if ws_root is not None:
            tier_roots.append(ws_root / "Projects")

        resolved_roots: list[Path] = []
        for tier_root in tier_roots:
            try:
                resolved_roots.append(tier_root.resolve())
            except (OSError, ValueError):
                continue
        return resolved_roots


_refresh_lock: "asyncio.Lock | None" = None   # one skill re-scan at a time (it sets the workspace)


def refresh_lock() -> "asyncio.Lock":
    """Held over a whole refresh (manifest, scan, projection: three jobs of the 'skills'
    pool), here and at boot (``initialization_manager``). A process start takes it before its
    toolkit check (``core.internal_toolkit_refresh``), so it cannot slip in between the scan
    and the copy."""
    import asyncio

    global _refresh_lock
    if _refresh_lock is None:
        _refresh_lock = asyncio.Lock()
    return _refresh_lock


async def refresh_workspace_skills(workspace: Path, *, why: str) -> None:
    """Re-scan the domain skills and project them, as a workspace refresh does.

    Rebuilds the domain-skill manifest from ``Projects/``, re-scans every tier and
    re-projects ``.claude/skills/`` (``project_skills`` drops a copy whose source is
    gone). Called after a Brain is installed or deleted. One at a time; a failure is
    logged (*why* names the caller) and never raised: the change itself has already
    happened and its skills follow on the next refresh."""
    from core import ddd_skill_registry
    from core.skill_manager import skill_manager
    async with refresh_lock():
        try:
            skill_manager.workspace_root = workspace
            await executors.run_in("skills", ddd_skill_registry.build_manifest, workspace)
            # project_skills reads the cache; scan_all() alone returns a fresh dict and
            # leaves the cache from boot, so a Brain installed or deleted since then
            # would keep its old skill set
            skill_manager.invalidate_cache()
            await skill_manager.get_cache()
            await ProjectionLayer(skill_manager).project_skills(workspace, allow_all=True)
        except Exception as exc:  # noqa: BLE001 — see the docstring
            logger.error("skill refresh after %s failed: %s", why, exc)
