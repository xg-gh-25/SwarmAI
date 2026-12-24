"""ddd_setup_state — whether a Brain's setup (s_project-manager P0..P6) is finished.

One small file per Brain, ``.artifacts/setup.json``:

    {"state": "setting-up" | "ready", "updated_at": "<ISO>", "counts": {...},
     "open": ["<check name>", …],   # the checks not passed yet: FAIL first, then PENDING
     "assets": ["<repo URL or path>", …]}   # what the New Brain form said it governs

Writers (exactly two, one per transition):
- ``create_project`` writes ``setting-up`` as soon as the folder of a NEW project
  exists (never on a re-provision or migration of an existing one), so a create that
  fails halfway leaves a Brain that can still be continued, with the assets it was
  created with;
- the P6 gate (``verify_ddd_complete.py --record``) writes ``ready`` on PASS, or
  keeps ``setting-up`` on FAIL. A write keeps the recorded ``assets``.

``stalled`` finds a setup nobody is carrying on (the ``brain-setup-resume`` job then
continues it with ``RESUME_PROMPT``: design 2026-11-01-brain-to-hive-zero-touch §1).

CDF holds a unit bound for a Brain's DDD while ``holds_cdf`` says the Brain is being set
up (parked ``brain_setting_up``, core.ingestion.pipeline_v2), so a chat's lesson never
lands beside the first knowledge the setup is still writing. ``write_setup_state(...,
"ready")`` releases them at once; CDF's worker (``release_setup_parked``, at its
startup and hourly) releases what ``holds_cdf`` no longer holds: the Brain is ready or gone, its automatic
resumes are spent (``resumes_spent``), or the unit is ``PARK_MAX_S`` old (design
2026-12-07-brain-setup-systematic §3.2). A released unit goes through CDF's normal path,
its duplicate check included.

Reader: the Brain Hub gallery (``setupState``) shows "being born" while it is
``setting-up``, with ``setupProgress`` (checks done of all, from the last P6 counts, and
``next`` — the first check still open) when a P6 run recorded them. A Brain without the file (made before this existed) is
``None`` and is never shown as being born.

Key public symbols: ``SETUP_FILE``, ``STATES``, ``read_setup_state``,
``read_setup_progress``, ``read_setup_assets``, ``write_setup_state``, ``stalled``,
``resumes_spent``, ``holds_cdf``, ``PARK_MAX_S``, ``resume_prompt``.
"""
from __future__ import annotations

import json
import logging
import os
import re
import tempfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

logger = logging.getLogger(__name__)

SETUP_FILE = ".artifacts/setup.json"
STATES = frozenset({"setting-up", "ready"})


def _read_record(project_dir: Path) -> Optional[dict]:
    p = project_dir / SETUP_FILE
    try:
        if not p.is_file() or p.is_symlink():
            return None
        body = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, UnicodeError, ValueError) as exc:
        logger.debug("setup.json unreadable in %s: %s", project_dir, exc)
        return None
    return body if isinstance(body, dict) else None


def read_setup_state(project_dir: Path) -> Optional[str]:
    """``setting-up`` / ``ready``, or None when the Brain has no (valid) record."""
    body = _read_record(project_dir)
    state = body.get("state") if body else None
    return state if state in STATES else None


def read_setup_progress(project_dir: Path) -> Optional[dict[str, int]]:
    """How far an unfinished setup got, from the last P6 ``--record``:
    ``{"done": PASS + N/A, "total": every check, "next": the first open check or
    None}``. None when the Brain is not setting up, or no P6 run recorded counts yet
    (right after create_project)."""
    body = _read_record(project_dir)
    if not body or body.get("state") != "setting-up":
        return None
    counts = body.get("counts")
    if not isinstance(counts, dict):
        return None
    try:
        nums = {str(k): int(v) for k, v in counts.items()}
    except (TypeError, ValueError):
        return None
    total = sum(nums.values())
    if total <= 0:
        return None
    open_checks = body.get("open")
    nxt = (open_checks[0] if isinstance(open_checks, list) and open_checks
           and isinstance(open_checks[0], str) else None)
    return {"done": nums.get("PASS", 0) + nums.get("N/A", 0), "total": total,
            "next": nxt[:80] if nxt else None}


MAX_ASSETS = 20


def read_setup_assets(project_dir: Path) -> Optional[list[str]]:
    """The assets the Brain was created to govern (the New Brain form's GOVERN items:
    a repository URL or a local path each), or None when none were recorded."""
    body = _read_record(project_dir)
    assets = body.get("assets") if body else None
    if not isinstance(assets, list):
        return None
    return [a for a in assets if isinstance(a, str) and a.strip()][:MAX_ASSETS]


def write_setup_state(project_dir: Path, state: str, counts: Optional[dict[str, Any]] = None,
                      open_checks: Optional[list[str]] = None,
                      assets: Optional[list[str]] = None) -> None:
    """Atomically write the record (temp file + rename). *assets* None keeps the ones
    recorded already. Writing ``ready`` then releases the CDF units parked for this Brain
    (``_release_parked``)."""
    if state not in STATES:
        raise ValueError(f"unknown setup state {state!r}")
    p = project_dir / SETUP_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    kept = read_setup_assets(project_dir) if assets is None else \
        [str(a).strip()[:1000] for a in assets if str(a).strip()][:MAX_ASSETS]
    resumes = _resumes(project_dir)
    body = {"state": state, "updated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    if counts:
        body["counts"] = counts
    if open_checks:
        body["open"] = [str(c) for c in open_checks]
    if kept:
        body["assets"] = kept
    if resumes and state == "setting-up":
        body["resumes"] = resumes
    _write_record(project_dir, body)
    if state == "ready":
        _release_parked(project_dir)


def _release_parked(project_dir: Path) -> None:
    """Requeue the CDF units parked for this Brain while it was set up: they are written
    through CDF's normal path (the duplicate check against what the setup wrote included).
    Never raises: the state is written already, and the CDF worker's hourly release pass
    releases what a failure here left parked
    (``core.ingestion.pipeline_v2.release_setup_parked``)."""
    try:
        from core.ingestion.pipeline_v2 import requeue_parked
        released = requeue_parked("brain_setting_up", Path(project_dir).name)
        if released:
            from core.ingestion.api import wake
            wake()
    except Exception:  # noqa: BLE001 -- the worker's hourly release pass releases them
        logger.warning("setup ready: CDF units parked for %s not released now; the CDF "
                       "worker releases them within the hour", Path(project_dir).name,
                       exc_info=True)


def _write_record(project_dir: Path, body: dict[str, Any]) -> None:
    """Write the record atomically (temp file + rename; the temp file is removed when
    the write fails)."""
    p = project_dir / SETUP_FILE
    p.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=p.parent, prefix=".setup-", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(body, fh, indent=2)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


#: a setup with no change for this long is not being carried on
STALL_S = 2 * 3600
#: a stalled setup is continued at most this many times, at least RESUME_GAP_S apart;
#: after that it waits for "Continue setup" (it cannot finish on its own)
MAX_RESUMES = 3
RESUME_GAP_S = 24 * 3600


def _resumes(project_dir: Path) -> list[float]:
    body = _read_record(project_dir)
    got = body.get("resumes") if body else None
    return [float(t) for t in got if isinstance(t, (int, float))][-MAX_RESUMES:] if isinstance(got, list) else []


def record_resume(project_dir: Path, now: Optional[float] = None) -> None:
    """Count one automatic continuation of the setup (kept by every later write while
    the Brain is setting up)."""
    import time as _time
    body = _read_record(project_dir) or {"state": "setting-up"}
    body["resumes"] = [*_resumes(project_dir), _time.time() if now is None else now][-MAX_RESUMES:]
    _write_record(project_dir, body)


def resumes_spent(project_dir: Path, now: Optional[float] = None) -> bool:
    """The automatic continuations are used up: ``MAX_RESUMES`` were made and the last is
    at least ``RESUME_GAP_S`` old, the time another would have been due (``stalled`` no
    longer gives one). The setup then waits for a person's "Continue setup"."""
    import time as _time
    resumes = _resumes(project_dir)
    now = _time.time() if now is None else now
    return len(resumes) >= MAX_RESUMES and now - resumes[-1] >= RESUME_GAP_S


#: a CDF unit is held this long at most for a Brain being set up; the worker's hourly
#: release pass then lets it be written
PARK_MAX_S = 7 * 24 * 3600


def holds_cdf(project_dir: Path, arrived_at: Optional[float], now: Optional[float] = None) -> bool:
    """Whether CDF keeps a unit that arrived at *arrived_at* (epoch seconds) out of this
    Brain's DDD for now: the Brain is ``setting-up``, its automatic resumes are not spent
    and the unit is younger than ``PARK_MAX_S``. A unit whose arrival is unknown is not
    held (it is written as before parking existed). The one rule both for parking a unit
    and for releasing it, so a released unit is never parked again."""
    import time as _time
    if arrived_at is None or read_setup_state(project_dir) != "setting-up":
        return False
    now = _time.time() if now is None else now
    if now - arrived_at >= PARK_MAX_S:
        return False
    return not resumes_spent(project_dir, now)


#: the files whose change means somebody is working on the setup
_WORK_FILES = (SETUP_FILE, "bindings.yaml", "project-agent.yaml", "AGENTS.md")


def _last_change(project_dir: Path) -> float:
    from core.ddd_paths import ddd_path
    from core.project_registry import DDD_CANONICAL_DOCS
    paths = [project_dir / f for f in _WORK_FILES]
    paths += [ddd_path(project_dir, doc) for doc in DDD_CANONICAL_DOCS]
    newest = 0.0
    for p in paths:
        try:
            newest = max(newest, p.stat().st_mtime)
        except OSError:
            continue
    return newest


def stalled(projects_dir: Path, now: Optional[float] = None, idle_s: float = STALL_S) -> list[Path]:
    """The Brains still ``setting-up`` whose setup files have not changed for *idle_s*
    (the session that set them up ended), not continued in the last ``RESUME_GAP_S`` and
    fewer than ``MAX_RESUMES`` times. Oldest first. A folder whose name a New Brain could
    not have (``swarm_workspace_manager._PROJECT_NAME_RE``) is skipped: its name goes into
    the continuing session's instructions."""
    import time as _time
    from core.swarm_workspace_manager import _PROJECT_NAME_RE
    now = _time.time() if now is None else now
    out = []
    try:
        dirs = sorted(d for d in Path(projects_dir).iterdir() if d.is_dir() and not d.is_symlink())
    except OSError:
        return []
    for d in dirs:
        if not _PROJECT_NAME_RE.match(d.name) or read_setup_state(d) != "setting-up":
            continue
        last = _last_change(d)
        resumes = _resumes(d)
        if len(resumes) >= MAX_RESUMES or (resumes and now - resumes[-1] < RESUME_GAP_S):
            continue
        if last and now - last >= idle_s:
            out.append((last, d))
    return [d for _last, d in sorted(out)]


_RESUME_PROMPT = re.compile(r'Continue setting up the "[^\n]*" Brain'
                            r'(?:, following the s_project-manager skill|\.\n\nRun the P6 check first)')


def is_resume_prompt(text: str) -> bool:
    """*text* is ``resume_prompt`` or the one the Brain Hub's "Continue setup" sends."""
    return _RESUME_PROMPT.match(text) is not None


def resume_prompt(name: str) -> str:
    """The prompt that continues an unfinished setup (the Brain Hub's "Continue setup"
    sends the same steps, desktop/src/utils/newBrainDispatch.buildResumeSetupPrompt)."""
    q = json.dumps(name, ensure_ascii=False)          # the name is data, quoted
    return (f"Continue setting up the {q} Brain, following the s_project-manager skill "
            "(.claude/skills/s_project-manager/SKILL.md in the workspace).\n\n"
            "Run the P6 check first (s_project-manager verify_ddd_complete.py --project "
            f"{q}) to see which phases are missing, then finish only those, in order: "
            "P3 bind (each repository the Brain governs, before any knowledge is written), "
            "P2 knowledge (survey, entries, bootstrap-apply; every PRODUCT or TECH section "
            "without evidence gets a gap), P3b the Project Agent (artifact_cli "
            "project-agent-draft), P4 code graph, P5 skills. Ask nobody: decide what you can, "
            "and record what you cannot know as a gap. Do not redo or overwrite what is "
            "already written. Finish with P6 --record.")
