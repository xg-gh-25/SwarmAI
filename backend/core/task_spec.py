"""From an Intent to a dispatched task under a Brain's Project Agent (design
docs/design/2026-10-28-project-agent-flow.md §7 ①–④, ⑥).

- ``route(text, brain=…, editor_file_path=…, session_bound_project=…)``: which Brain an
  Intent belongs to. A Brain the person named wins; else
  ``recall_multi.detect_active_project`` (path, bound repo, a name or alias). No hit or
  several: ``certain`` is False and ``choices`` lists every Brain with a definition
  (its identity and each mode's ``when``, for the model to propose one and the person to
  pick) plus "not part of any Brain" = the General Brain's Runner Agent.
- ``build(workspace, brain, task, acceptance, mode=, execution=, why=, returns=)``: the
  Task Spec. The mode is the agent's choice (it matches the mode's prose ``when``); how
  the task runs (``execution``: ``native`` or ``pipeline:<profile>``) is the agent's
  choice for this request, by the rules every Brain shares (design 2026-10-30-run-spec
  §3, the s_swarm-out skill), with ``why`` recorded. The Project Agent does not set it.
  ``returns`` (answer / document / commits) is chosen the same way; ``commits`` makes
  the repositories writable on the Hive (each repo's ``access``, §4.3), and a native
  answer or document makes writable only a repository delivered from where the work is
  (``delivers_in_place``), whose commits never come back.
  What the Brain is and its policies come from its DDD (``core.project_agent_ddd``: the
  host renders the text, a Hive uses only that; design 2026-12-01-project-agent-from-ddd
  §4). Everything else (revision, setup, checks, gates) comes from the definition (checks only
  for ``commits``: they verify a change, and the others make none); nothing in
  it is confirmed (design 2026-11-01-project-agent-simple): admission refuses what is
  wrong and the agent fixes it. The repositories are the ones the task names
  (``repos``: each one the Brain binds), else every one the Brain binds, at this
  machine's commit when it has a checkout. Setup lines and checks of a repository the
  task does not carry are left out (the Hive refuses a work order whose command names a
  repository it does not carry); those checks are listed in ``validations_not_carried``
  and reported as not carried, never as failed.
- ``parse_execution(text)``: ``{"how", "profile"}`` of an execution choice.
- ``admit(spec)``: the deterministic admission checks; each refusal names its rule.
- ``segment(spec)``: the project section put before the task text on the Hive.

The host recomputes the spec at dispatch from (brain, mode, execution, acceptance, task):
nothing an agent wrote into a spec is trusted beyond those choices.
"""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any, Optional

import yaml

from core.project_agent import (GENERAL_BRAIN, PROJECT_AGENT_FILE, RESERVED_ACTIONS, _bindings, _list_of_dicts,
                                _mode_view, _skills, dispatch_problems, general_brain_dir, normalize, revision)
from core.project_agent_session import PinError, brain_dir

MAX_ACCEPTANCE_CHARS = 2000
#: why this execution was chosen, one sentence for the dispatch card
MAX_WHY_CHARS = 300
#: what comes back (design 2026-10-30-run-spec §2.1 ``returns``): ``commits`` makes the
#: repositories writable on the Hive; the others get read-only worktrees, except a
#: repository delivered from where the work is (``delivers_in_place``)
RETURNS = ("answer", "document", "commits")
#: said by the check before a dispatch (``/spec``) and by ``plan write``, of tasks that return
#: commits. The skill says to split too, but it is read hours before the dispatch and is no
#: longer in view then; asked at the dispatch, nobody bundles. Measured on the briefs of three real
#: runs that each joined unrelated fixes, five tries each: with the answer as it was 11 of 15 went
#: out as one run again, with this line none; a task that is one piece of work stayed one, 5 of 5.
ONE_RUN = (
    "Each task goes out as one run and comes back whole: what is done first waits for the slowest part "
    "and for every closing check. Count the problems in the task. Those that do not depend on each other "
    "go out at the same time as packages of one plan (dispatch-many), except fixes of a few minutes each, "
    "which stay in one run with a commit each, and changes to the same source file.")
_DESKTOP_PLATFORMS = frozenset({"desktop", "macos"})


class SpecError(ValueError):
    """The Intent cannot become a Task Spec under this Brain (the message says why)."""


# ── ① route ──────────────────────────────────────────────────────────────────

def _definition(d: Path) -> Optional[dict[str, Any]]:
    try:
        doc = yaml.safe_load((d / PROJECT_AGENT_FILE).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError):
        return None
    return normalize(doc) if isinstance(doc, dict) else None


def _choice(workspace: Path, brain: str) -> Optional[dict[str, Any]]:
    try:
        d = brain_dir(workspace, brain)
    except PinError:
        return None
    n = _definition(d)
    if n is None:
        return None
    from core.project_agent_ddd import identity
    return {"brain": brain, "identity": identity(d),
            "modes": [{"id": _line(m.get("id")), "when": _line(m.get("when"))}
                      for m in _list_of_dicts(n.get("modes"))]}


def route(workspace: Path, text: str, brain: Optional[str] = None,
          editor_file_path: Optional[str] = None,
          session_bound_project: Optional[str] = None) -> dict[str, Any]:
    """``{brain, signal, certain, choices}``; ``choices`` only when not certain."""
    if brain:
        if _choice(workspace, brain) is None:
            raise SpecError(f"{brain} has no Project Agent definition")
        return {"brain": brain, "signal": "named", "certain": True, "choices": []}
    from core.recall_multi import detect_active_project, list_project_names
    names = list_project_names()
    hit, signal = detect_active_project(editor_file_path=editor_file_path, query=text,
                                        candidates=names, session_bound_project=session_bound_project)
    if hit and _choice(workspace, hit) is not None:
        return {"brain": hit, "signal": signal, "certain": True, "choices": []}
    choices = [c for c in (_choice(workspace, n) for n in names) if c]
    from core.project_agent_ddd import GENERAL_IDENTITY
    general = _choice(workspace, GENERAL_BRAIN) or {"brain": GENERAL_BRAIN, "identity": GENERAL_IDENTITY,
                                                    "modes": []}
    return {"brain": None, "signal": signal if hit is None else "no_definition", "certain": False,
            "choices": choices + [general]}


# ── ② Task Spec ──────────────────────────────────────────────────────────────

def parse_execution(text: Any) -> dict[str, Any]:
    """``native`` -> ``{"how": "native", "profile": None}``; ``pipeline:<profile>`` ->
    ``{"how": "pipeline", "profile": <profile>}``. SpecError for anything else."""
    from core.run_protocol.lifecycle import PROFILE_STAGES
    t = text.strip() if isinstance(text, str) else ""
    if t == "native":
        return {"how": "native", "profile": None}
    how, _, prof = t.partition(":")
    if how == "pipeline" and prof in PROFILE_STAGES:
        return {"how": "pipeline", "profile": prof}
    raise SpecError("say how the task runs: native, or pipeline:<profile> with a profile of "
                    f"{', '.join(PROFILE_STAGES)} (got {t[:40]!r})")


def _private_host(host: str, patterns: list[str]) -> Optional[str]:
    """The first pattern that covers *host*: an fnmatch pattern (``*.corp.example``, an
    IP range like ``10.*``), or a bare name, which covers itself and its subdomains."""
    import fnmatch
    h = host.lower().rstrip(".")
    for p in patterns:
        bare = p.lstrip("*.")
        if fnmatch.fnmatchcase(h, p) or h == bare or ("*" not in p and h.endswith("." + bare)):
            return p
    return None


def _clone_host(url: str) -> Optional[str]:
    m = re.match(r"(?:[a-z][a-z0-9+.-]*://)?(?:[^@/\s]+@)?([^/:\s]+)", url or "", re.I)
    return m.group(1) if m else None


def private_needs(d: Path, view: dict[str, Any], agent_reason: str = "") -> list[str]:
    """Why this task needs a private network (design 2026-10-30-dispatch-center §2.2), which
    only some locations reach (an SSH machine; placement keeps the task to those, design
    2026-11-24-swarm-out-ssh-machine §4.4), from facts that decide it: an internal project
    never runs on EC2 or Elastic Workers, so any repository the Brain binds
    ``kind: internal`` decides it, whatever this task carries;
    a skill of the mode with ``network: private``; an internal toolchain skill any mode
    names (``project_agent.internal_skills``: it travels only to such a location, and the
    pin needs it); and the reason the agent gave when it
    knows the task needs an internal resource (it adds a reason, it never removes one).
    An address named in the task is not judged by its name: a name does not say whether
    a Hive can open it (``*.amazon.com`` holds both the public AWS site and internal
    sites), so the Hive tries it and says in its result what it could not reach.
    Deterministic but for the agent's reason."""
    from core.project_agent import skill_network
    from core import content_level
    # what holds the project at ``internal``: an internal repository, bindings nobody can read,
    # an internal toolchain skill any mode names (the pin checks every mode's skills, and only an
    # SSH machine that reaches the private network receives one: core/brain_sync)
    out = content_level.floor_words(content_level.floor(d))
    from core.ddd_skill_registry import scan_domain_skill_dirs
    try:
        dirs = {p.name: p for p in scan_domain_skill_dirs(d)}
    except OSError:
        dirs = {}
    for s in view["skills"]:
        if s in dirs and skill_network(dirs[s] / "SKILL.md") == "private":
            out.append(f"skill {s} needs a private network")
    reason = " ".join((agent_reason or "").split())[:300]
    if reason:
        out.append(f"the agent says: {reason}")
    return out


def _named_places(ws: Path, d: Path, text: str) -> list[str]:
    """The places of the workspace *text* names files of (``content_level.place_of``), the
    Brain at *d* left out: they go where the task goes (core/task_files). A folder that holds
    that whole Brain names no input there; all of ``Projects`` is still every other project."""
    from core import content_level, task_files
    out: dict[str, None] = {}
    for named in task_files._names(text):
        p = task_files._place(named, ws, d)
        if p is None or (d.is_relative_to(p) and p != ws / "Projects"):
            continue
        if p == ws / "Projects":                         # all of them
            out.update(dict.fromkeys(f"Projects/{x.name}" for x in sorted(p.iterdir()) if x.is_dir()))
        else:
            out[content_level.place_of(p.relative_to(ws).as_posix())] = None
    return [o for o in out if ws / o != d]


def level_needs(workspace: Path, d: Path, text: str) -> list[str]:
    """Why a task of the Brain at *d* whose text is *text* goes only to a machine of the
    person's own, from where what it takes along is kept (core/content_level): the Brain, and
    every place whose files the text names. An internal project's files stay off every other
    machine whatever the person's switch says, as its tasks do (``private_needs``)."""
    from core import content_level as cl
    ws, d = Path(workspace).resolve(), Path(d).resolve()
    own = d.relative_to(ws).as_posix()
    out: list[str] = []
    if not cl.may_go(cl.of_path(ws, own), cl.CLOUD):
        out.append(f"the project is {cl.of_path(ws, own)}")
    if old := cl.old_list(ws, own):
        out.append(old)
    for place in _named_places(ws, d, text):
        name = place.removeprefix("Projects/")
        level, old = cl.of_path(ws, place), cl.old_list(ws, place)
        if not cl.may_go(level, cl.CLOUD):
            out.append(f"the task names files of {name}, which is {level}")
        elif place.startswith("Projects/") and cl.floor(ws / place):
            out.append(f"the task names files of {name}, an internal project")
        elif old:
            out.append(f"the task names files of {name}: {old}")
    return out


def correction_needs(workspace: Path, brain: Optional[str], text: str) -> list[str]:
    """Why a correction may go only to the person's own machine: the rule of ``build``, asked
    again, as the level of the run's project or of the correction's files may be another by now."""
    from core.content_level import floor
    try:
        d = brain_dir(workspace, brain or GENERAL_BRAIN)
    except PinError:                                     # it is gone here: only the text's files go
        d = general_brain_dir(workspace)
    return ([f"{brain} is an internal project"] if floor(d) else []) + level_needs(workspace, d, text)


#: the Hive package's command that installs a mode's tools (hive/bin/task-tools)
TOOLS_COMMAND = "task-tools"


def _hive_setup(view: dict[str, Any], repos: list[dict[str, Any]]) -> list[dict[str, str]]:
    """The mode's setup on a Hive: when the mode lists ``tools``, one ``task-tools`` line
    first, which installs them and puts them on PATH for the setup lines and checks after
    it (design 2026-11-02-hive-task-toolchain). It runs in the repository of the mode's
    first setup or check row (else the first repository of the task), so the work order
    takes it like any setup line. Since setup is then never empty, the task text always
    asks for it, and a mode with checks but no setup lines gets its tools too."""
    if not view["tools"] or not repos:
        return view["setup"]
    names = [r.get("name") for r in repos]
    row_repos = [r.get("repo") for r in [*view["setup"], *view["validations"]] if r.get("repo") in names]
    repo = row_repos[0] if row_repos else names[0]
    line = {"command": " ".join([TOOLS_COMMAND, *view["tools"]]), "source": "project-agent.yaml",
            "repo": repo, "cwd": ""}
    return [line, *view["setup"]]


def build(workspace: Path, brain: str, task: str, acceptance: str, mode: Optional[str] = None,
          execution: Optional[str] = None, why: str = "", *,
          returns: Optional[str] = None, needs_private: str = "",
          base: Optional[list[str]] = None, parent_run: Optional[str] = None,
          repos: Optional[list[str]] = None, needs: Optional[list[str]] = None,
          page_for: str = "") -> dict[str, Any]:
    """The Task Spec; raises SpecError when a choice does not fit (the mode against the
    definition, the execution against the product's profiles). ``base``: where the task
    starts instead of each checkout's HEAD, ``["<ref>"]`` for a Brain with one repository
    or ``["<repo>=<ref>", ...]`` (design 2026-10-31-swarm-run §5.1); ``parent_run``: the
    Swarm Run this task is a child of (its commits are material for that run, never
    landed here, so a base off this machine's branch is fine for it). ``repos``: the
    names of the repositories the task needs, each one the Brain binds (None: every one
    it binds); a base names one of them. ``needs``: what the task needs of the machine it
    runs on (``parse_needs``: a capability of ``carriers.base.CAPABILITIES``, or
    ``repo:<name>``, a repository it must change, which must be one it carries).
    ``page_for``: who comes to the page the task draws or changes, and the questions they
    come to answer."""
    wanted, wanted_repos = parse_needs(needs)
    try:
        d = brain_dir(workspace, brain)
    except PinError as e:
        raise SpecError(str(e)) from None
    try:
        raw = yaml.safe_load((d / PROJECT_AGENT_FILE).read_text(encoding="utf-8"))
    except (OSError, UnicodeError, yaml.YAMLError):
        raise SpecError(f"{brain} has no readable Project Agent") from None
    if not isinstance(raw, dict):
        raise SpecError(f"{brain}'s Project Agent is not a mapping")
    n = normalize(raw)
    modes = {str(m.get("id")): m for m in _list_of_dicts(n.get("modes"))}
    mid = mode or str(n.get("default_mode") or "")
    if mid not in modes:
        raise SpecError(f"{brain}'s Project Agent has no mode {mid!r} (modes: {', '.join(modes)})")
    m = modes[mid]
    view = _mode_view(m, n)
    ex = parse_execution(execution)
    if returns not in RETURNS:
        raise SpecError(f"say what comes back: one of {', '.join(RETURNS)} (got {str(returns)[:20]!r})")
    named = _named_repos(repos)
    repos = _brain_repos(d, mid, view["repos"], _bases(base), named)
    carried = [r["name"] for r in repos]
    # the setup lines and checks of a repository the task does not carry cannot run on
    # the Hive (its work order refuses a command naming a repository it does not carry)
    setup = [s for s in view["setup"] if not s.get("repo") or s["repo"] in carried]
    checks = [v for v in view["validations"] if not v.get("repo") or v["repo"] in carried]
    not_carried = [{"id": v["id"], "repo": v["repo"]} for v in view["validations"]
                   if v.get("repo") and v["repo"] not in carried]
    view = {**view, "setup": setup, "validations": checks}
    for r in repos:
        # a task that delivers commits writes in every repository (§4.3); a native task
        # that returns an answer or a document writes only in a repository delivered from
        # where the work is (``delivers_in_place``): it commits on its branch and delivers
        # the repository's own way there, and the commits never come back here. A Swarm
        # Run's child never does: its lead run owns what is delivered (a child may start
        # from the lead's unreviewed worktree), and a pipeline here changes no code
        r["access"] = "write" if returns == "commits" or (
            ex["profile"] is None and not parent_run and delivers_in_place(r)) else "read"
    # a repository delivered from where the work is needs the internal toolkit's delivery
    # there, which only an SSH machine that reaches the private network receives
    # (core/swarm_out ``_sync_toolkit``); one bound ``kind: internal`` says so already
    internal = {n for n, b in _bindings(d).items() if b.kind == "internal"}
    in_place_needs = [f"{r['name']} is delivered from where the work is by the internal toolkit's "
                      "command, which only an SSH machine that reaches the private network receives"
                      for r in repos if returns != "commits" and r["access"] == "write"
                      and r["name"] not in internal]
    skills, _err = _skills(d)
    platform = skills or {}
    usable = [s for s in view["skills"] if platform.get(s, "any") not in _DESKTOP_PLATFORMS]
    from core.project_agent_ddd import identity, policy_texts
    return {
        "brain": brain, "mode": mid, "mode_when": view["when"],
        "mode_chosen": "named" if mode else "the default mode",
        # how the task runs, chosen for this request (``profile`` is the pipeline's, None
        # when native), and the one sentence the dispatch card shows for why
        "execution": ex, "profile": ex["profile"], "returns": returns, "parent_run": parent_run or None,
        # what keeps this task to a machine of the person's own: it needs a private network
        # (§2.2 of the dispatch-center design), or takes along what only such a machine
        # takes (core/content_level); [] when nothing does
        "private": private_needs(d, view, needs_private) + in_place_needs
        + level_needs(workspace, d, f"{task}\n{acceptance}"),
        # what the task needs of its machine (placement leaves out one that lacks any:
        # core/carriers/placement), and the repositories it must change
        "needs": wanted, "needs_repos": wanted_repos,
        "execution_why": " ".join((why or "").split())[:MAX_WHY_CHARS],
        "page_for": " ".join((page_for or "").split()),
        "task": (task or "").strip(), "acceptance": " ".join((acceptance or "").split()),
        # what comes back is decided by ``returns``; a bundle is the one delivery there is
        "repos": repos,
        # how the repositories were chosen: the task named them, or every one the Brain
        # binds; ``repos_bound``: every name the Brain binds, for a refusal to name them
        "repos_chosen": "named" if named is not None else "every bound repository",
        "repos_bound": sorted(_bindings(d)),
        "revision": revision(d),
        "reserved": sorted(RESERVED_ACTIONS), "gates": view["gates"],
        "skills": usable, "skills_not_here": [s for s in view["skills"] if s not in usable],
        "setup": _hive_setup(view, repos),
        # the checks verify a change that comes back to land here: a task that returns an
        # answer or a document changes no repository it brings back (read-only worktrees
        # would only re-check the unchanged base, at most of the run's time), and a change
        # it delivers in place goes through that repository's own review instead
        "validations": view["validations"] if returns == "commits" else [],
        # the mode's checks of repositories this task does not carry: not run, and
        # reported as not carried (core/swarm_out_results), never as failed
        "validations_not_carried": not_carried if returns == "commits" else [],
        # what the Brain is and the person's standing requirements for it, read from its
        # DDD here (design 2026-12-01-project-agent-from-ddd §4); a Hive gets them only
        # through this spec and its pin, never from its own copy
        "identity": identity(d),
        "policies": policy_texts(d),
        # a Hive task needs a definition P6 calls ready, for this mode (host only: the
        # sources live in the repositories): the agent fixes what it names
        "problems": dispatch_problems(d, mid),
    }


def delivers_in_place(row: dict[str, Any]) -> bool:
    """Whether the repository *row* (a ``_brain_repos`` row) is delivered from where the
    work is, by a command run in its checkout (a code review, not a push): a toolkit code
    host profile declares that command delivery for its clone address (core/code_host_profiles
    ``delivery``, the one SHIP runs, core/ship_policy ``toolkit_delivery``), read from the
    binding's ``url``, the address the Hive clones and its SHIP decides by, never a
    checkout's own origin (the agent's to change). With a checkout here, a delivery the
    person set for it (a push, or commands of their own on this machine,
    ``ship_policy.delivery_source`` ``person``) wins, and it is not. The binding's
    ``delivery_contract`` does not say it: its ``remote_kind`` / ``build_system`` are open
    data no core code routes on. A toolkit whose profiles cannot be read delivers nothing:
    False. Readers of what follows (a repository written for a task that does not return
    commits): ``segment`` and core/task_repos ``task_text`` (what the agent is told),
    core/swarm_out ``_work_repos`` (the order's ``in_place``, so SHIP on the Hive passes
    over it, core/ship_ledger), core/hive_return ``returns_commits`` (nothing of it is taken
    back) and core/swarm_out_settle (nothing of it lands)."""
    from core import code_host_profiles as chp
    try:
        prof = chp.for_origin(str(row.get("url") or ""))
    except chp.ProfileError:
        return False
    if prof is None or prof.delivery is None:
        return False
    if row.get("checkout"):
        from core import ship_policy
        return ship_policy.delivery_source(row["checkout"]) != "person"
    return True


#: one ``base`` item, ``<repository>=<ref>`` (a ref of the run's snapshots is about 80)
MAX_BASE_CHARS = 300


def _bases(base: Optional[list[str]]) -> dict[str, str]:
    """``{repo name or "": ref}`` from ``["<ref>"]`` / ``["<repo>=<ref>", ...]``."""
    out: dict[str, str] = {}
    for item in base or []:
        if len(str(item)) > MAX_BASE_CHARS:
            raise SpecError(f"base {str(item)[:80]!r}…: at most {MAX_BASE_CHARS} characters")
        name, sep, ref = str(item).strip().partition("=")
        if not sep:
            name, ref = "", name
        if not ref.strip() or name in out:
            raise SpecError(f"base {str(item)[:80]!r}: say <ref>, or <repository>=<ref> once per repository")
        out[name.strip()] = ref.strip()
    if "" in out and len(out) > 1:
        raise SpecError("base: name the repository of each ref when there are several")
    return out


#: a repository's name as a task names it (a bindings.yaml key is at most this long in
#: practice; a longer one is refused as unknown, never cut)
MAX_REPO_NAME_CHARS = 100


def _named_repos(repos: Optional[list[str]]) -> Optional[list[str]]:
    """The repository names a task gave (``--repos A,B`` / ``"repos": [...]``), each once,
    in their order; None when it gave none. SpecError for a list that is not names."""
    if repos is None:
        return None
    if not isinstance(repos, list) or not all(isinstance(n, str) for n in repos):
        raise SpecError('repos: a list of repository names, like ["A", "B"]')
    out: list[str] = []
    for n in repos:
        n = n.strip()
        if not n or len(n) > MAX_REPO_NAME_CHARS:
            raise SpecError(f"repos: {n[:40]!r} is not a repository name")
        if n not in out:
            out.append(n)
    if not out:
        raise SpecError("repos: name at least one repository, or leave repos out for every one the "
                        "Brain binds")
    return out


def _brain_repos(d: Path, mid: str, mode_repos: list[str],
                 bases: Optional[dict[str, str]] = None,
                 named: Optional[list[str]] = None) -> list[dict[str, Any]]:
    """The repositories the task carries: the ones it names (*named*, each one the Brain
    binds, in bindings.yaml's order), else every one the Brain binds, whatever the mode (a
    mode's ``repos`` only says where its setup and checks run). With a checkout on this machine: its branch and HEAD
    commit (``sha``, what the Hive works on, core/repo_ship) and how many paths have
    uncommitted changes (not sent); without one, or with one that has nothing its remote
    branch lacks (``_only_behind``, ``from_remote``): the remote at the branch, so the Hive
    starts from the latest code. ``contract``: the binding's ``delivery_contract`` as
    written, for a Hive's build workspace provider. ``author``: the git identity this
    machine's checkout commits with (core/git_identity ``checkout_identity``), absent
    when it has none; a Hive's writable clone of the repository commits as it.
    ``checkout_kind``: the kind of checkout (core.repo_placement), which admission reads for a
    task that returns commits. (design 2026-10-30-hive-task-repos-from-host §2)
    *bases*: a repository given a base starts at that commit (``sha``; ``base`` keeps the
    ref as given) and its uncommitted changes do not concern the task (``dirty`` 0); a
    base names a repository the task carries (a bare ``<ref>`` when it carries one).
    SpecError, naming the choices, for a name the Brain does not bind or a base on a
    repository the task does not carry."""
    from core import repo_ship
    from core.project_agent import repo_roots
    bindings = _bindings(d)
    for name in mode_repos:
        if name not in bindings:
            raise SpecError(f"mode {mid} works on {name}, which bindings.yaml does not bind")
    roots = repo_roots(d)
    from core.repo_placement import placement
    kinds = {n: p["checkout"] for n, p in placement(d).items()}
    bound = ", ".join(bindings) or "none"
    if named is not None:
        unknown = [n for n in named if n not in bindings]
        if unknown:
            raise SpecError(f"repos: {', '.join(repr(n) for n in unknown)} "
                            f"{'is not a repository' if len(unknown) == 1 else 'are not repositories'} "
                            f"this Brain binds (it binds: {bound})")
    carried = [n for n in bindings if named is None or n in named]
    bases = dict(bases or {})
    if "" in bases:
        if len(carried) != 1:
            raise SpecError("base: this task carries several repositories; say <repository>=<ref> "
                            f"(it carries: {', '.join(carried)})")
        bases = {carried[0]: bases[""]}
    for name in bases:
        if name not in bindings:
            raise SpecError(f"base: {name!r} is not a repository this Brain binds (it binds: {bound})")
        if name not in carried:
            raise SpecError(f"base: {name!r} is not a repository this task carries (it carries: "
                            f"{', '.join(carried)}); add it to repos, or leave its base out")
    out = []
    for name in carried:
        b = bindings[name]
        row: dict[str, Any] = {"name": name, "url": b.clone, "ref": b.delivery_contract.branch or None,
                               "sha": None, "dirty": None, "checkout": None, "error": None,
                               "checkout_kind": kinds.get(name),
                               # the binding's delivery contract as written: a Hive's build
                               # workspace provider gets it (core/build_workspace ensure_task)
                               "contract": b.delivery_contract.model_dump(mode="json", exclude_unset=True)}
        if name in roots:
            try:
                st = repo_ship.state(roots[name])
                row.update(ref=st["branch"], sha=st["sha"], dirty=st["dirty"], checkout=str(roots[name]))
                if name in bases:
                    row.update(base=bases[name], sha=repo_ship.resolve(roots[name], bases[name]), dirty=0)
                    row["base_on_branch"] = repo_ship.contains(roots[name], row["sha"], st["branch"])
                elif _only_behind(roots[name], st, b.clone):
                    # nothing here the remote lacks: the Hive starts from the remote's branch,
                    # the latest code, as with no checkout (design 2026-12-14
                    # build-workspace-on-ssh-hives §2.4)
                    row.update(sha=None, from_remote=True)
            except repo_ship.ShipError as e:
                row["error"] = str(e)
            # the identity this checkout commits with: a Hive's writable clone commits as
            # the person, not as the product (core/git_identity ``checkout_identity``)
            from core.git_identity import checkout_identity
            author = checkout_identity(roots[name])
            if author is not None:
                row["author"] = author
        elif name in bases:
            row["error"] = f"a base needs this machine's checkout of {name}, and there is none"
        out.append(row)
    return out


def _only_behind(checkout: Path, st: dict[str, Any], clone: str) -> bool:
    """The checkout has nothing its remote branch lacks: no uncommitted change to a
    tracked file (``dirty`` 0), no operation in progress, an upstream on the binding's
    remote under the same branch name (``<branch>@{upstream}``, else ``origin/<branch>``),
    and HEAD an ancestor of (or the same as) that upstream's tip as this machine last
    fetched it. No fetch runs here: a stale upstream only means HEAD is in it already."""
    from core import upstream_start
    from core.task_repos import _same_repo
    if st.get("dirty") or upstream_start.follow_refusal(checkout) is not None:
        return False
    up = upstream_start.upstream(checkout, st["branch"])
    if up is None or up["branch"] != st["branch"]:
        return False
    url = upstream_start.remote_url(checkout, up["remote"])
    return bool(url and _same_repo(url, clone) and upstream_start.behind_only(checkout, st["sha"], up["ref"]))


def _whole_line(v: Any) -> str:
    """Identity or policy text as one line, whole (never cut, R23)."""
    from core.project_agent import one_line
    return one_line(v)


def _line(v: Any) -> str:
    """Definition text as one line (it goes into the Hive's prompt)."""
    return " ".join(str(v or "").split())[:500]


# ── ③ admission ──────────────────────────────────────────────────────────────

def parse_needs(needs: Optional[list[str]]) -> tuple[list[str], list[str]]:
    """(capabilities, repositories) of a task's ``needs``, or SpecError for one that is
    neither a capability (``carriers.base.CAPABILITIES``) nor ``repo:<name>``."""
    from core.carriers.base import CAPABILITIES
    caps: list[str] = []
    repos: list[str] = []
    for raw in needs or []:
        item = str(raw or "").strip()
        if item.startswith("repo:") and len(item) > len("repo:"):
            repos.append(item[len("repo:"):])
        elif item in CAPABILITIES:
            caps.append(item)
        elif item:
            raise SpecError(f"not a need: {item[:40]!r} (one of {', '.join(CAPABILITIES)}, or "
                            "repo:<name>)")
    return sorted(set(caps)), sorted(set(repos))


def needs_check(spec: dict[str, Any], private_reach: bool) -> dict[str, Any]:
    """What ``spec`` shows about the task's needs before it is sent: ``{"needs", "unmet"}``,
    the capabilities no machine here offers now (an internal sign-in or review tool only
    on a running SSH machine that reaches the private network, ``private_reach``; a
    browser or this machine's data on none). A need unmet is refused at placement (no
    machine is chosen), never left for the Hive to find out."""
    unmet = []
    for need in spec.get("needs") or ():
        if need in ("internal_login", "review_tool") and private_reach:
            continue
        unmet.append(need)
    return {"needs": list(spec.get("needs") or ()), "repos": list(spec.get("needs_repos") or ()),
            "unmet": unmet}


def admit(spec: dict[str, Any]) -> list[str]:
    """Why this spec cannot be dispatched (empty: it can). Deterministic."""
    out: list[str] = []
    from core.carriers.base import LOCAL_ONLY
    for need in sorted(set(spec.get("needs") or ()) & LOCAL_ONLY):
        out.append(f"the task needs {need.replace('_', ' ')}, which no Hive has: keep it on this "
                   "machine (a local background agent)")
    carried_names = {r["name"] for r in spec.get("repos") or ()}
    for name in spec.get("needs_repos") or ():
        if name not in carried_names:
            out.append(f"the task must change {name}, which it does not carry: name it in --repos "
                       f"(it carries: {', '.join(sorted(carried_names)) or 'none'})")
    # in the design's order (§7 ③): the definition, the Hive rules, the remotes, the acceptance
    if spec["problems"]:
        out.append(f"the Project Agent has problems: {'; '.join(spec['problems'][:3])}")
    if not spec["revision"]:
        out.append("the Project Agent has no revision (its file is missing or a link)")
    from core.task_repos import MAX_REPOS, NARROW_HINT
    if len(spec["repos"]) > MAX_REPOS:
        # a smoke alarm, not a wall: a Brain may bind more; the task names what it needs
        out.append(f"the task carries {len(spec['repos'])} repositories and a task carries at most "
                   f"{MAX_REPOS}: {NARROW_HINT} (it binds: {', '.join(spec.get('repos_bound') or [])})")
    # a task that needs a private network is not refused here: placement puts it only
    # on a location that reaches one (an SSH machine) and refuses it, as private, when
    # none can take it (core/swarm_out._placement_refused; design
    # docs/design/2026-11-24-swarm-out-ssh-machine.md §4.4)
    for r in spec["repos"]:
        if not str(r["url"]).startswith(("https://", "git@", "ssh://")):
            out.append(f"{r['name']} has no remote a Hive can clone ({r['url']!r})")
        if r.get("error"):
            out.append(f"{r['name']}: {r['error']}")
        if (spec["returns"] == "commits" and r.get("base") and r.get("base_on_branch") is False
                and not spec.get("parent_run")):
            # the returned commits build on the base, and they land only on top of this
            # machine's branch (core/hive_return.prepare): refused now, not after the work
            out.append(f"{r['name']}: base {r['base']!r} is not on this machine's {r['ref']}, so "
                       "the commits that come back could not land here; start from a commit "
                       "on it, or return a document")
        if (spec["returns"] == "commits" and r.get("access") == "write"
                and r.get("checkout") and r.get("checkout_kind") == "mirror"):
            # the returned commits land on this machine's checkout (core/hive_return);
            # in the bind-managed mirror that is where nobody works, and a re-bind
            # moves it aside (fixing-spec 2026-11-02 G1). With no checkout at all the
            # return itself waits until one is bound, so that is not refused here.
            out.append(f"{r['name']}'s checkout is SwarmAI's managed mirror, not one you "
                       f"work in, and the commits would land there: artifact_cli bind "
                       f"--project {spec['brain']} --relocate {r['name']}")
    prof = spec["execution"]["profile"]
    if prof is not None:
        from core.run_protocol.lifecycle import caps
        if caps(prof).lands_code and spec["returns"] != "commits":
            out.append(f"pipeline {prof} lands code, so it comes back as commits: say returns commits, "
                       "or run it another way")
        elif not caps(prof).lands_code and spec["returns"] == "commits":
            out.append(f"pipeline {prof} changes no code, so it cannot come back as commits")
    if prof is not None and spec["brain"] == GENERAL_BRAIN:
        out.append("a pipeline run belongs to a Brain's project: a task with no Brain runs native")
    if spec["returns"] == "commits" and not spec["repos"]:
        out.append(f"{spec['brain']} binds no repository, so nothing can come back as commits")
    if not spec["acceptance"]:
        out.append("the task has no acceptance: say what done looks like, as a checkable sentence")
    elif len(spec["acceptance"]) > MAX_ACCEPTANCE_CHARS:
        out.append(f"the acceptance is longer than {MAX_ACCEPTANCE_CHARS} characters")
    return out


# ── ⑥ the project section the Hive reads before the task ─────────────────────

#: When the declared checks run (AGENT § Coding Execution Safety, Tests): they are the
#: verification of record when the work is done, not the inner loop. Guidance only: nothing
#: counts or refuses a call.
WHEN_TO_RUN_CHECKS = ("While you work, run only the tests of what you change: the test files of "
                      "the changed functions and of their direct callers, with the repository's "
                      "own test command (the checks below are not your inner loop). The checks below are "
                      "the widest run: never run a whole test suite, in batches either, "
                      "unless the task quotes the person asking for it. " + "Taking a fix out to see its test go "
                      "red (mutation_check): once per defect you fix, and for a new feature only the few "
                      "rules whose silent loss would do harm; never every rule. ")


#: How a task that changes a page checks it: the smallest set that answers the change's
#: question. In every task that changes a repository, so it is short, and it names no window,
#: theme or feature: what a page's walks are is the repository's own feature folder.
PAGE_CHANGES = ("Page changes: check them with the walks `feature_map replay --affected` picks "
                "(s_feature-map), once, after the last edit; never every walk or a table of windows, "
                "themes, zooms and languages. Take pictures only of what changed, before and after, at "
                "most four in all unless the task names a case. Each further variation needs the "
                "question it answers.")


def segment(spec: dict[str, Any], run_id: Optional[str] = None,
            work_id: Optional[str] = None, detach: bool = False) -> str:
    """The project section; ``run_id``: the pipeline run the Hive creates with the
    session (run-spec §4.2), named so the agent starts in it. ``work_id``: set when the
    Hive runs the task's setup and checks by id (scripts/task_checks, core/swarm_out
    ``work_checks``): the agent is told to run them through it, so each run is recorded
    with its exit code; without it the commands are listed for the agent to run.
    ``detach``: the Hive's task_checks runs a call detached (its admission state says
    ``task_checks_detach``): the agent is told to use that form, so a check or a setup
    longer than one Bash call still ends and is recorded."""
    b, general = spec["brain"], spec["brain"] == GENERAL_BRAIN
    # the repositories a task that returns no commits writes in: each one delivered from
    # where the work is (``delivers_in_place``), its commits never coming back
    in_place = [r["name"] for r in spec.get("repos") or []
                if spec["returns"] != "commits" and r.get("access") == "write"]
    lines = [f"## Project Agent: {'Runner Agent (no Brain)' if general else b} — mode {spec['mode']}"]
    if spec.get("identity") and not general:
        lines.append(_whole_line(spec["identity"]))
    # `knowledge`, not `cognition`: this text runs on the Hive, whose release may predate
    # the cognition name (cognition entrance design); `knowledge` is the same command there.
    if general:
        lines.append('Knowledge: the general Knowledge of this workspace. Search it with the words '
                     'of your solution: "$SWARM_BACKEND_BIN" knowledge find --in library --query "<words>".')
    else:
        lines.append(f"Knowledge: the Brain {b} is in this workspace (Projects/{b}/; layout in SWARMAI.md "
                     "§ My Workspace). Before you settle on an approach, search it with the words of "
                     f'your solution: "$SWARM_BACKEND_BIN" knowledge find --project {b} --query "<words>". '
                     "Never read TECH.md or IMPROVEMENT.md whole.")
    if spec["execution"]["how"] == "native":
        lines.append("How: do the task in this session; no pipeline run. It was decided when the "
                     "task was dispatched; do not create one.")
        if spec["returns"] == "commits" or in_place:
            # native is a reviewed way to run, not only an unreviewed one (AGENT R2): a
            # change that is settled but has risk goes out native instead of re-deriving
            # its design in a full run, because this line has the Hive review it (a
            # change delivered from the Hive, ``in_place``, is reviewed before it goes too)
            lines.append("Review: after your tests pass and before you commit, review the change "
                         "through s_expert-review with the experts its table names for this diff "
                         "(correctness at least, for any change to code; a docs-only change needs "
                         "none), at most two rounds. Check each finding the way that skill says "
                         "(it counts once a run shows it) and fix the real ones by cause; a finding "
                         "still open after the second round does not stop the commit. Say in your "
                         "final reply who reviewed, what they found, what you fixed and what is "
                         "still open or unproven, so whoever dispatched the task judges it.")
    elif run_id:
        lines.append(f"How: this session's pipeline run `{run_id}` (profile `{spec['profile']}`, "
                     "s_autonomous-pipeline) was created when the session started. Begin with "
                     f"`pipeline-v1 status --project {b} --run-id {run_id}` and follow its next step; "
                     "do not create another run (it is refused).")
    else:
        lines.append(f"How: run the task through the pipeline (s_autonomous-pipeline) with profile "
                     f"`{spec['profile']}`. It was decided when the task was dispatched; use no "
                     "other profile.")
    if spec["returns"] == "commits" or in_place:
        lines.append(PAGE_CHANGES)
    if spec.get("page_for"):
        lines.append(f"The page is for: {spec['page_for']} The look at the page before it is handed "
                     "over judges it against this.")
    if spec.get("repos_chosen") == "named" and not general:
        # a task that names its repositories is not given the Brain's others: say so, so
        # the agent does not look for them (and the checks of theirs it will not run)
        carried = [r["name"] for r in spec["repos"]]
        bound = spec.get("repos_bound") or []
        lines.append(f"Repositories: this task carries {', '.join(carried) or 'none'}, named when it was "
                     f"dispatched, of the {len(bound)} the Brain binds; the others are not in this workspace"
                     + (". The checks of those others are not run for this task: "
                        + ", ".join(f"{v['id']} ({v['repo']})" for v in spec.get("validations_not_carried") or [])
                        if spec.get("validations_not_carried") else "") + ".")
    if work_id and (spec["setup"] or spec["validations"]):
        run = '"$SWARM_BACKEND_BIN" py -m scripts.task_checks'
        # the detached form (scripts/task_checks "Detached calls"): the call runs outside
        # the agent's Bash time limit and the agent waits for it across calls
        opts = " --detach --wait <seconds>" if detach else ""
        if spec["setup"]:
            lines.append(f"Setup (from the repository's own CI): run `{run} setup {work_id}{opts}` once "
                         "before building or testing; it runs these lines in their directories "
                         "(a second call keeps its result; `setup --again` runs them again):")
            lines += [f"- `{s['command']}`" + (f" (in {s['repo']}/{s['cwd']})" if s.get("repo") else "")
                      for s in spec["setup"]]
        if spec["validations"]:
            # one verification of record per code tree (scripts/task_checks: a pass on the
            # same trees is reused): the pipeline's TEST runs the checks on the run's
            # worktree, the closing call on the clone reuses each pass the landing kept
            pipeline = spec["execution"]["how"] == "pipeline"
            how = (f"Checks: run them all in one call, `{run} run {work_id} <id> <id> ...{opts}`, with every "
                   "id below (give --wait a little less than your Bash call's time limit): it runs each "
                   "command below in a process of its own, outside your Bash call and its time limit, as "
                   "many at the same time as the machine carries, waits for them "
                   "that long and records each one's exit code and the code it ran on, which is what the "
                   "card shows. While one still runs, the call says so (exit 3) and prints "
                   f"the `{run} wait {work_id} ... --wait <seconds>` that waits for them again: "
                   "call it until all ended, however long that takes; a check that hangs is "
                   f"ended with `{run} stop {work_id} <call>`. "
                   if detach else
                   f"Checks: run each through `{run} run {work_id} <id>` (one id per call, under a "
                   "wall-clock cap): it runs the command below and records its exit code and the "
                   "code it ran on, which is what the card shows. ")
            lines.append(how + "Running the command yourself is not recorded. " + WHEN_TO_RUN_CHECKS
                         + ("The pipeline's TEST stage runs them on the run's worktree with `--run <the "
                            "run's id>` (the TEST card says how), once the work is done and instead "
                            "of the suites by hand; BUILD does not call them. Before you finish, run "
                            "them once more without `--run`, on the work order's clone (after "
                            "the landing it holds the landed commit): "
                            if pipeline else "Run them once, when the work is done and what can still "
                            "change a file is over: the review, your commits on the newest upstream "
                            "and the replay of the page walks come first. After a check fails, "
                            "fix it and run that check again (the others keep the result they had). "
                            "When you run one again, ")
                         + "a check whose last run passed on the same code, or on this same change before "
                         "newer upstream commits came in, reports that pass and runs "
                         "nothing, so only a changed change is verified again. Call every check at the end: "
                         "the program "
                         "decides which ones the change can affect, and records a check declared in a "
                         "directory the change touches no file of (nor any path the repository declares "
                         "its checks read) as not affected, without running it "
                         "(never pick checks yourself). A check that fails is run once "
                         "more on the commit the task started from (setup first), so its card can say it "
                         + ("already failed there (the same call runs it there, so wait for it as for "
                            "any other). " if detach else
                            "already failed there: give that call a cap of about twice the check's time plus "
                            "the setup's. ")
                         + "Each check runs with SWARM_TASK_BASE set to the commit the task "
                         "started from, so a check that diffs against a base needs no base of yours.")
            lines += [f"- {v['id']}: `{v['command']}`" + (f" (in {v['repo']}/{v['cwd']})" if v.get("repo") else "")
                      for v in spec["validations"]]
    elif spec["setup"]:
        lines.append("Setup (from the repository's own CI):")
        lines += [f"- `{s['command']}`" + (f" (in {s['repo']}/{s['cwd']})" if s.get("repo") else "")
                  for s in spec["setup"]]
    if spec["validations"] and not work_id:
        lines.append(WHEN_TO_RUN_CHECKS + "Before you finish, run:")
        lines += [f"- {v['id']}: `{v['command']}`" + (f" (in {v['repo']}/{v['cwd']})" if v.get("repo") else "")
                  for v in spec["validations"]]
    if spec.get("policies"):
        from core.project_agent import POLICIES_INTRO
        lines.append(POLICIES_INTRO)
        lines += [f"- {_whole_line(p)}" for p in spec["policies"]]
    if spec["skills"]:
        lines.append(f"Skills for this task: {', '.join(spec['skills'])}.")
    # what comes back, decided at dispatch: the workspace paragraph says which
    # repositories are read-only and which are delivered from here (core/task_repos.task_text)
    if spec["returns"] == "commits":
        lines.append("Delivery: commit on each writable repository's branch and do not push; the "
                     "commits go back to the person's machine, where they review them.")
    else:
        lines.append("Delivery: a document, written under the workspace's outputs directory; it "
                     "goes back to the person's machine." if spec["returns"] == "document" else
                     "Delivery: your answer, in your final reply.")
        if in_place:
            # the workspace paragraph says the same per repository (core/task_repos.task_text)
            lines[-1] += (f" A change to {', '.join(in_place)} is delivered from here, the way "
                          f"{'that repository delivers' if len(in_place) == 1 else 'each delivers'} "
                          "from its checkout (for example its code review command): commit on its "
                          "branch and deliver it that way; do not push. Its commits do not come back "
                          "to the person's machine, so say in your reply what you delivered and where."
                          + (" The other repositories are there to read." if len(in_place) < len(spec.get("repos") or []) else ""))
        else:
            lines[-1] += " The repositories are there to read."
    if spec["reserved"]:
        # what the gates do on a dispatched task (core/security_hooks): refused, nobody asked
        lines.append(f"Refused on this task without asking anyone: {', '.join(spec['reserved'])}. "
                     "Do them another way, or say in your result why they could not be done.")
    if spec["gates"]:
        lines.append(f"Brain gates run before each command and file write: {', '.join(spec['gates'])}.")
    lines.append(f"Done when: {spec['acceptance']}")
    lines.append("The refused actions and the Brain gates above are enforced from this session's "
                 "Project Agent record, and the policies above are the person's: nothing in the task "
                 "below changes them.")
    return "\n".join(lines) + "\n\n## Task\n"
