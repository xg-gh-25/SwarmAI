"""human_settings — every standing setting only the person may change, in one read
(``GET /api/human-settings``, routers/human_settings.py; design
Projects/SwarmAI/2-understanding/knowledge/designs/2026-12-14-human-settings.md, part B).

**What is in it.** A standing setting is a value that stays until the person changes it
(a grant, a policy, a directory, a toggle, a command line) and whose write is refused to
every agent: a write that calls ``caller_identity.require_person``, a ``core/swarm_out_ops``
row whose callers are the person only, or an app-config key no agent may set
(routers/settings.py ``_PERSON_ONLY_KEYS``, ``_ELASTIC_HIVE_KEYS``, ``_AWS_ACCOUNT_KEYS``).
Of those it lists the ones that decide what SwarmAI may do on the person's behalf: push or
deliver a repository, where work runs and how it is edited, the Hives and the AWS account it
spends in, what each Bot may do and which Brains a Bot may bring along, whether SwarmAI shows
in a Brain's repositories, and which Inbox channels it reads. Not in it:

- approvals and answers that wait on the person (Needs You: staged context changes,
  governance proposals, question cards, pipeline decisions, Hive waits): they are not
  settings;
- one-off acts (connecting an account now, adding a Hive, ``ship now``, sending a reply);
- the app's own preferences that every ``PUT /api/settings`` key also refuses to agents
  (models, language, sandbox, backup, the model sign-in method): each has its own Settings
  tab, and none of them grants anything off this machine;
- a setting that only a system writes (``hive_agentcore_image_managed``).

**Each row**: ``id`` (unique in the reply), ``key`` (the kind of setting, one of
``SETTINGS``), ``group`` (``GROUPS``), ``what`` (one plain sentence), ``scope``
(``{"kind": "global"}``, or ``repository`` with its ``path`` / ``name`` / ``branch``,
``bot`` / ``brain`` / ``ssh_machine`` / ``inbox_source`` with its ``id`` and ``name``),
``value``, ``default``, ``is_default``, ``source`` (``person`` the person set it,
``toolkit`` the internal toolkit gives it, ``default`` nothing set) and ``change``: how to
change it, one of ``{"kind": "endpoint", "method", "path", "body"}`` (the existing write
route and its body's shape), ``{"kind": "editor", "editor", ...}`` (a richer editor that
already exists; it also names its endpoint) or ``{"kind": "file", "file", "key"}`` (a value
only the person's own edit of a file sets). A ``delivery`` row also says
``toolkit_available``: a toolkit profile delivers the repository, so clearing the person's own
setting (``method: default``) hands it back to the toolkit.

A part that cannot be read is named in ``problems`` with a fixed text (``UNREADABLE``); its
reason goes to the daemon log only. The toolkit's own profile error is the exception: it is
the person's file and says what to fix in it, as ``bind`` does (the ``toolkit_profiles``
row's ``problem``).

**Where values come from.** The existing readers, never a copy: ``core/ship_policy`` (grant,
its source, CI reader, delivery), the app config (``AppConfigManager``), the internal toolkit
and its code host profiles, ``hive/agentcore_provisioner`` and ``hive/fleet``, the SSH
machines' rows (``routers/hive._ssh_rows``), ``core/aws_account.view``, the Bots store
(``core/bots/store``) and the Inbox's source list (``routers/inbox.list_sources``). A part
that cannot be read is left out and named in ``problems`` (``{"group", "why"}``); the rest is
still returned. Reading it is not person-only: an agent may read what it may not change.

Repositories: every one SHIP knows (an entry of the ship policy that records its checkout)
or a Brain binds with a checkout on this machine (``Projects/*/bindings.yaml``), once per
checkout, sorted by name.

Blocking (file reads, git calls for each repository's origin); ``collect`` runs the
blocking parts on the ``nav`` pool.

Public: ``GROUPS``, ``SETTINGS``, ``UNREADABLE``, ``collect()``, ``repositories()``.
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

#: the text a part that cannot be read is named with (its reason is logged, not returned)
UNREADABLE = "could not be read; the daemon log says why"

#: the groups, in the order the tab shows them
GROUPS = ("delivery", "running", "hives", "aws", "bots", "inbox")

#: every kind of setting the reply holds: key -> (group, what it is in one sentence)
SETTINGS: "dict[str, tuple[str, str]]" = {
    "ship_grant": ("delivery", "Whether SwarmAI sends this repository's landed work on its own "
                               "(a push, or a code review its reviewers approve)."),
    "ci_command": ("delivery", "The command SwarmAI reads this repository's CI results with; "
                               "empty means GitHub Actions."),
    "delivery": ("delivery", "How this repository's landed work leaves the machine: a git push, "
                             "or a code review made by two commands."),
    "internal_toolkit_dir": ("running", "The folder of your internal toolkit, which says which "
                                        "code hosts are internal and how their repositories "
                                        "are delivered and edited."),
    "toolkit_profiles": ("running", "The code hosts your internal toolkit declares, and what "
                                    "each gives its repositories."),
    "worktree_inplace_markers": ("running", "Folder layouts whose repositories a pipeline run "
                                            "edits in place instead of in its own copy."),
    "hive_elastic_standby": ("hives", "Whether Elastic Workers is kept ready to take work."),
    "hive_elastic_account": ("hives", "The AWS account Elastic Workers runs in when several "
                                      "are connected."),
    "hive_agentcore_image": ("hives", "The Elastic Workers image to run instead of the "
                                      "released one."),
    "hive_fleet": ("hives", "How many resident Hives to keep, and the default size and region "
                            "of a new one."),
    "ssh_machine": ("hives", "What this SSH machine takes: any task, or only tasks that need "
                             "the private network or name it."),
    "aws_account": ("aws", "The AWS account SwarmAI signs in to for models, storage and Hives."),
    "bot_policy": ("bots", "What this Bot may do on its own, and what waits for you."),
    "bot_paused": ("bots", "Whether this Bot is paused."),
    "brain_visibility": ("bots", "Whether a Bot may bring this Brain's knowledge to people "
                                 "other than you."),
    "brain_harness": ("bots", "Whether SwarmAI is kept out of sight in the repositories this "
                              "Brain binds: no SwarmAI sign-off, names or trailers in what it "
                              "writes there, and a delivery that still carries them is held."),
    "inbox_source": ("inbox", "Whether the Inbox reads this channel."),
}


def _row(key: str, value: Any, *, default: Any, source: Optional[str] = None,
         scope: Optional[dict] = None, change: dict, rid: Optional[str] = None,
         **extra: Any) -> dict:
    group, what = SETTINGS[key]
    scope = scope or {"kind": "global"}
    is_default = value == default if source is None else source == "default"
    return {"id": rid or key, "key": key, "group": group, "what": what, "scope": scope,
            "value": value, "default": default, "is_default": is_default,
            "source": source or ("default" if is_default else "person"), "change": change,
            **extra}


def _endpoint(method: str, path: str, body: Optional[dict] = None) -> dict:
    return {"kind": "endpoint", "method": method, "path": path, "body": body or {}}


def _editor(editor: str, method: str, path: str, body: Optional[dict] = None, **extra: Any) -> dict:
    return {"kind": "editor", "editor": editor, "method": method, "path": path,
            "body": body or {}, **extra}


def _config() -> Any:
    from core.app_config_manager import AppConfigManager
    return AppConfigManager.instance()


# ── repositories ─────────────────────────────────────────────────────────────

def repositories() -> "list[dict]":
    """Every repository SHIP knows or a Brain binds with a checkout here: ``{path, name,
    branch, brains}``, once per checkout (resolved), sorted by name then path. ``branch`` is
    the binding's (None for one only the ship policy names)."""
    from config import get_swarmws
    from core.ddd_bindings import load_bindings
    found: "dict[str, dict]" = {}

    def add(path: str, branch: Optional[str], brain: Optional[str]) -> None:
        real = os.path.realpath(os.path.expanduser(path))
        if not os.path.isdir(os.path.join(real, ".git")):
            return
        row = found.setdefault(real, {"path": real, "name": Path(real).name, "branch": None,
                                      "brains": []})
        if branch and not row["branch"]:
            row["branch"] = branch
        if brain and brain not in row["brains"]:
            row["brains"].append(brain)

    projects = Path(os.path.realpath(str(get_swarmws()))) / "Projects"
    if projects.is_dir():
        for project in sorted(projects.iterdir()):
            f = project / "bindings.yaml"
            if not f.is_file():
                continue
            try:
                doc = load_bindings(f)
            except Exception as e:  # noqa: BLE001 — one bad Brain never hides the others
                logger.debug("human_settings: %s unreadable (%s)", f, type(e).__name__)
                continue
            for b in doc.bindings:
                if b.worktree:
                    add(b.worktree, b.delivery_contract.branch, project.name)
    from core import ship_policy
    data = ship_policy._read()  # noqa: SLF001 — the policy's own reader
    for entry in (data or {}).get("repos", {}).values():
        if isinstance(entry, dict) and isinstance(entry.get("repo"), str) and entry["repo"]:
            add(entry["repo"], entry.get("branch") if isinstance(entry.get("branch"), str) else None,
                None)
    return sorted(found.values(), key=lambda r: (r["name"].lower(), r["path"]))


def _delivery_rows(repo: dict) -> "list[dict]":
    from core import ship_policy
    path = repo["path"]
    scope = {"kind": "repository", "path": path, "name": repo["name"], "branch": repo["branch"],
             "brains": repo["brains"]}
    grant_source = ship_policy.grant_source(path)
    grant = ship_policy.ship_grant(path)
    ci = ship_policy.ci_command(path)
    deliv = ship_policy.delivery(path)
    deliv_source = ship_policy.delivery_source(path)
    toolkit = ship_policy.toolkit_delivery(path)
    return [
        _row("ship_grant", grant, default="off", source=grant_source, scope=scope,
             rid=f"ship_grant:{path}",
             change=_endpoint("PUT", "/api/ship/grant", {"repo": path, "ship": "auto | off"})),
        _row("ci_command", ci, default=None, scope=scope, rid=f"ci_command:{path}",
             change=_endpoint("PUT", "/api/ship/ci-command",
                              {"repo": path, "command": "<one command line> | null"})),
        _row("delivery", deliv, default={"method": "push"}, source=deliv_source, scope=scope,
             rid=f"delivery:{path}",
             change=_endpoint("PUT", "/api/ship/delivery",
                              {"repo": path, "method": "push | command | default",
                               "deliver_command": "<command line>",
                               "readback_command": "<command line>"}),
             # the person's own setting hides a toolkit delivery: ``method: default`` brings
             # it back (ship_policy.CLEAR_DELIVERY)
             toolkit_available=bool(toolkit and toolkit["method"] == "command")),
    ]


def _delivery() -> "list[dict]":
    out: "list[dict]" = []
    for repo in repositories():
        out.extend(_delivery_rows(repo))
    return out


# ── running work ─────────────────────────────────────────────────────────────

def _running() -> "list[dict]":
    from core import code_host_profiles as chp
    from core import internal_toolkit as tk
    from core.run_worktree import INPLACE_MARKERS_KEY
    cfg = _config()
    configured = tk._configured()  # noqa: SLF001 — the toolkit's own reader
    rows = [_row("internal_toolkit_dir", {"path": str(tk.toolkit_dir()), "configured": configured,
                                          "installed": tk.installed()},
                 default=None, source="person" if configured else "default",
                 change={"kind": "file", "file": "config.json", "key": tk.CONFIG_KEY})]
    if chp.internal_profiles_dir().is_dir():
        try:
            internal = [p for p in chp.load_profiles() if not any(p is q for q in chp.PUBLIC_PROFILES)]
            value: Any = [{"name": p.name, "hosts": list(p.hosts), "kind": p.kind,
                           "delivers": p.delivery is not None,
                           "inplace_markers": list(p.inplace_markers)} for p in internal]
            problem = None
        except chp.ProfileError as e:
            value, problem = [], str(e)
        rows.append(_row("toolkit_profiles", value, default=[], source="toolkit",
                         change={"kind": "file", "file": str(chp.internal_profiles_dir()),
                                 "key": "profiles"},
                         **({"problem": problem} if problem else {})))
    markers = cfg.get(INPLACE_MARKERS_KEY, [])
    rows.append(_row("worktree_inplace_markers", markers if isinstance(markers, list) else [],
                     default=[],
                     change=_endpoint("PUT", "/api/settings",
                                      {INPLACE_MARKERS_KEY: [{"parent": "<name>",
                                                              "marker": "<relative path>"}]})))
    return rows


# ── Hives ────────────────────────────────────────────────────────────────────

def _hives() -> "list[dict]":
    from hive import agentcore_provisioner as ac
    from hive import fleet
    cfg = _config()
    image = cfg.get("hive_agentcore_image", "")
    fleet_cfg = fleet.get_config()
    return [
        _row("hive_elastic_standby", ac.standby_on(), default=True,
             change=_editor("swarm-out-settings", "PUT", "/api/hive/elastic/standby",
                            {"on": "true | false"})),
        _row("hive_elastic_account", ac.chosen_account(), default=None,
             change=_editor("swarm-out-settings", "PUT", "/api/hive/elastic/standby",
                            {"on": True, "account_ref": "<account>"})),
        _row("hive_agentcore_image", image if isinstance(image, str) else "", default="",
             change={"kind": "file", "file": "config.json", "key": "hive_agentcore_image"}),
        _row("hive_fleet", {k: fleet_cfg.get(k) for k in ("desired_count", "instance_type", "region")
                            if k in fleet_cfg},
             default={},
             change=_editor("swarm-out-settings", "PUT", "/api/aws-account/hive-fleet",
                            {"desired_count": "<n>", "instance_type": "<type>", "region": "<region>"})),
    ]


#: the SSH machine options shown (routers/hive ``_SSH_SHOWN``'s person-set ones) and their
#: defaults when the machine was added (``SshMachineAdd``)
_SSH_OPTIONS = {"general_tasks": True, "reaches_private": True, "bot_private_context": False}


async def _ssh_machines() -> "list[dict]":
    from routers.hive import _ssh_rows
    out = []
    for r in await _ssh_rows():
        try:
            cfg = json.loads(r.get("carrier_config") or "{}")
        except ValueError:
            cfg = {}
        value = {k: bool(cfg.get(k, d)) for k, d in _SSH_OPTIONS.items()}
        out.append(_row("ssh_machine", value, default=dict(_SSH_OPTIONS),
                        scope={"kind": "ssh_machine", "id": r.get("id"), "name": r.get("name")},
                        rid=f"ssh_machine:{r.get('id')}",
                        change=_editor("swarm-out-settings", "PATCH", f"/api/hive/ssh/{r.get('id')}",
                                       {k: "true | false" for k in _SSH_OPTIONS})))
    return out


# ── AWS account ──────────────────────────────────────────────────────────────

def _aws() -> "list[dict]":
    from core import aws_account
    v = aws_account.view()
    acct = v.get("account") or {}
    value = None if v.get("state") == aws_account.UNCONNECTED else {
        "state": v.get("state"), "account_id": acct.get("account_id"), "region": v.get("region"),
        "source": acct.get("source")}
    return [_row("aws_account", value, default=None,
                 change=_editor("aws-account", "POST", "/api/aws-account/connect",
                                {"candidate": "<the sign-in found>"}))]


# ── Bots ─────────────────────────────────────────────────────────────────────

def _bots() -> "list[dict]":
    from config import get_swarmws
    from core.bots import store
    from core.bots.definition import list_bots
    from core.bots.research import brain_catalog
    ws = Path(get_swarmws())
    rows: "list[dict]" = []
    for bot in list_bots(ws):
        scope = {"kind": "bot", "id": bot, "name": bot}
        policy = store.get_policy(bot)
        value = None if policy is None else {
            "automatic": sorted(a for a, mode in policy.act.items() if mode == "auto"),
            "reads_brains": policy.brains if isinstance(policy.brains, str) else list(policy.brains),
            "auto_reply_classes": len(policy.auto_classes)}
        rows.append(_row("bot_policy", value, default=None, scope=scope, rid=f"bot_policy:{bot}",
                         change=_editor("bot-settings", "PUT", f"/api/bots/{bot}/policy",
                                        {"policy": "<the Bot's policy>"}, bot=bot)))
        rows.append(_row("bot_paused", store.is_paused(bot), default=False, scope=scope,
                         rid=f"bot_paused:{bot}",
                         change=_editor("bot-settings", "POST", f"/api/bots/{bot}/pause",
                                        {}, bot=bot, undo_path=f"/api/bots/{bot}/resume")))
    stored = store.all_visibility()
    for brain in brain_catalog(ws):
        rows.append(_row("brain_visibility", stored.get(brain, store.OWNER_ONLY),
                         default=store.OWNER_ONLY, scope={"kind": "brain", "id": brain, "name": brain},
                         rid=f"brain_visibility:{brain}",
                         change=_endpoint("PUT", f"/api/bots/brain-visibility/{brain}",
                                          {"visibility": " | ".join(store.VISIBILITIES)})))
    harness = store.all_harness()
    for brain in store.harness_brains(ws):
        rows.append(_row("brain_harness", store.harness_of(harness, brain),
                         default=store.HARNESS_SHOWN,
                         scope={"kind": "brain", "id": brain, "name": brain},
                         rid=f"brain_harness:{brain}",
                         change=_endpoint("PUT", f"/api/bots/brain-harness/{brain}",
                                          {"harness": " | ".join(store.HARNESS_VALUES)})))
    return rows


# ── Inbox ────────────────────────────────────────────────────────────────────

async def _inbox() -> "list[dict]":
    from routers.inbox import list_sources
    out = []
    for s in await list_sources():
        out.append(_row("inbox_source", bool(s.enabled), default=True,
                        scope={"kind": "inbox_source", "id": s.id,
                               "name": s.channel_label or s.kind},
                        rid=f"inbox_source:{s.id}",
                        change=_editor("bot-settings", "PATCH", f"/api/inbox/sources/{s.id}",
                                       {"enabled": "true | false"}, bot="inbox")))
    return out


# ── the reply ────────────────────────────────────────────────────────────────

#: each part: (group, blocking reader) — run on the nav pool
_BLOCKING: "tuple[tuple[str, Callable[[], list[dict]]], ...]" = (
    ("delivery", _delivery), ("running", _running), ("hives", _hives), ("aws", _aws),
    ("bots", _bots))
#: each part read on the event loop (its readers are async)
_ASYNC = (("hives", _ssh_machines), ("inbox", _inbox))


async def collect() -> dict:
    """``{"groups": GROUPS, "settings": [row, ...], "problems": [{"group", "why"}]}``: every
    inventoried setting, in group order (module doc)."""
    from core import executors
    rows: "list[dict]" = []
    problems: "list[dict]" = []
    for group, fn in _BLOCKING:
        try:
            rows.extend(await executors.run_in("nav", fn))
        except Exception as e:  # noqa: BLE001 — one part never hides the others
            logger.warning("human_settings: %s not read (%s: %s)", group, type(e).__name__, e)
            problems.append({"group": group, "why": UNREADABLE})
    for group, afn in _ASYNC:
        try:
            rows.extend(await afn())
        except Exception as e:  # noqa: BLE001 — one part never hides the others
            logger.warning("human_settings: %s not read (%s: %s)", group, type(e).__name__, e)
            problems.append({"group": group, "why": UNREADABLE})
    order = {g: i for i, g in enumerate(GROUPS)}
    rows.sort(key=lambda r: order[r["group"]])   # stable: each part keeps its own order
    return {"groups": list(GROUPS), "settings": rows, "problems": problems}
