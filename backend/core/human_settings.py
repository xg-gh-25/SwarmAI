"""human_settings — the standing decisions only the person makes, in one read
(``GET /api/human-settings``, routers/human_settings.py; design
Projects/SwarmAI/2-understanding/knowledge/designs/2026-12-14-human-settings.md, part B,
narrowed on 2026-12-16 to the person's decisions only).

**What is in it.** A standing setting is a value that stays until the person changes it and
whose write is refused to every agent. Of those it lists only the ones that are the person's
own decision about what SwarmAI may do on their behalf (``SETTINGS``): whether SwarmAI
delivers a repository on its own (``ship_grant``), what each Bot may do and whether it is
paused (``bot_policy``, ``bot_paused``), which Brains a Bot may bring along
(``brain_visibility``), which Inbox channels it reads (``inbox_source``), the AWS account it
signs in to (``aws_account``) and the Hives it spends in (``hive_fleet``,
``hive_elastic_account``, ``hive_elastic_standby``, ``ssh_machine``). Not in it:

- person-only values that are configuration rather than a decision: the CI reader command
  and the delivery method of a repository (``/api/ship/ci-command``, ``/api/ship/delivery``),
  the internal toolkit folder and the code hosts it declares, the in-place markers
  (``worktree_inplace_markers``) and the Elastic Workers image (``hive_agentcore_image``).
  They stay person-only (an agent's write is refused exactly as before) and keep their
  routes and files; they are just not listed;
- approvals and answers that wait on the person (Needs You: staged context changes,
  governance proposals, question cards, pipeline decisions, Hive waits): they are not
  settings;
- one-off acts (connecting an account now, adding a Hive, ``ship now``, sending a reply);
- the app's own preferences that every ``PUT /api/settings`` key also refuses to agents
  (models, language, sandbox, backup, the model sign-in method): each has its own Settings
  tab, and none of them grants anything off this machine;
- a setting that only a system writes (``hive_agentcore_image_managed``).

**A group only when its feature is in use.** Bots when a Bot exists (``list_bots``), Inbox
when a channel is connected (a row of ``routers/inbox.list_sources``), Hives when a resident
Hive, Elastic Workers or an SSH machine exists (a ``hive_instances`` row of any carrier).
Delivery lists the repositories there are, and the AWS account is always listed.

**Each row**: ``id`` (unique in the reply), ``key`` (the kind of setting, one of
``SETTINGS``), ``group`` (``GROUPS``), ``what`` (one plain sentence), ``scope``
(``{"kind": "global"}``, or ``repository`` with its ``path`` / ``name`` / ``branch``,
``bot`` / ``brain`` / ``ssh_machine`` / ``inbox_source`` with its ``id`` and ``name``),
``value``, ``default``, ``is_default``, ``source`` (``person`` the person set it,
``toolkit`` the internal toolkit gives it, ``default`` nothing set) and ``change``: how to
change it, one of ``{"kind": "endpoint", "method", "path", "body"}`` (the existing write
route and its body's shape) or ``{"kind": "editor", "editor", ...}`` (a richer editor that
already exists; it also names its endpoint).

**The ship grant as one rule.** Most repositories share one grant (the same value from the
same source), so the reply also carries ``rules.ship_grant`` (``ship_grant_rule``):
``{"value", "source", "count", "total"}`` of the grant most repositories follow, and each
``ship_grant`` row says ``follows_rule``. The tab shows the rule as one line and lists only
the repositories that differ from it.

A part that cannot be read is named in ``problems`` (``{"group", "why"}``) with a fixed text
(``UNREADABLE``); its reason goes to the daemon log only, and the rest is still returned.

**Where values come from.** The existing readers, never a copy: ``core/ship_policy`` (the
grant and its source), the app config (``AppConfigManager``), ``hive/agentcore_provisioner``
and ``hive/fleet``, the SSH machines' rows (``routers/hive._ssh_rows``),
``core/aws_account.view``, the Bots store (``core/bots/store``) and the Inbox's source list
(``routers/inbox.list_sources``). Reading it is not person-only: an agent may read what it
may not change.

Repositories: every one SHIP knows (an entry of the ship policy that records its checkout)
or a Brain binds with a checkout on this machine (``Projects/*/bindings.yaml``), once per
checkout, sorted by name.

Blocking (file reads, git calls for each repository's origin); ``collect`` runs the
blocking parts on the ``nav`` pool.

Public: ``GROUPS``, ``SETTINGS``, ``UNREADABLE``, ``collect()``, ``repositories()``,
``ship_grant_rule()``.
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
GROUPS = ("delivery", "hives", "aws", "bots", "inbox")

#: every kind of setting the reply holds: key -> (group, what it is in one sentence)
SETTINGS: "dict[str, tuple[str, str]]" = {
    "ship_grant": ("delivery", "Whether SwarmAI sends this repository's landed work on its own "
                               "(a push, or a code review its reviewers approve)."),
    "hive_elastic_standby": ("hives", "Whether Elastic Workers is kept ready to take work."),
    "hive_elastic_account": ("hives", "The AWS account Elastic Workers runs in when several "
                                      "are connected."),
    "hive_fleet": ("hives", "How many resident Hives to keep, and the default size and region "
                            "of a new one."),
    "ssh_machine": ("hives", "What this SSH machine takes: any task, or only tasks that need "
                             "the private network or name it."),
    "aws_account": ("aws", "The AWS account SwarmAI signs in to for models, storage and Hives."),
    "bot_policy": ("bots", "What this Bot may do on its own, and what waits for you."),
    "bot_paused": ("bots", "Whether this Bot is paused."),
    "brain_visibility": ("bots", "Whether a Bot may bring this Brain's knowledge to people "
                                 "other than you."),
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
    return [_row("ship_grant", ship_policy.ship_grant(path), default="off",
                 source=ship_policy.grant_source(path), scope=scope, rid=f"ship_grant:{path}",
                 change=_endpoint("PUT", "/api/ship/grant", {"repo": path, "ship": "auto | off"}))]


def _delivery() -> "list[dict]":
    out: "list[dict]" = []
    for repo in repositories():
        out.extend(_delivery_rows(repo))
    return out


def ship_grant_rule(rows: "list[dict]") -> "Optional[dict]":
    """The grant most ``ship_grant`` rows of *rows* follow: ``{"key": "ship_grant", "value",
    "source", "count", "total"}``, a grant being its value and where it comes from (a grant
    the person set ``auto`` is not the toolkit's ``auto``: it does not follow the toolkit).
    A tie goes to the grant of the first repository by name. Marks each ``ship_grant`` row
    ``follows_rule``. None when there is no repository."""
    grants = [r for r in rows if r["key"] == "ship_grant"]
    if not grants:
        return None
    counts: "dict[tuple, int]" = {}
    for r in grants:
        key = (r["value"], r["source"])
        counts[key] = counts.get(key, 0) + 1
    (value, source), count = max(counts.items(), key=lambda kv: kv[1])   # first of a tie
    for r in grants:
        r["follows_rule"] = (r["value"], r["source"]) == (value, source)
    return {"key": "ship_grant", "value": value, "source": source, "count": count,
            "total": len(grants)}


# ── Hives ────────────────────────────────────────────────────────────────────

def _hive_settings() -> "list[dict]":
    from hive import agentcore_provisioner as ac
    from hive import fleet
    fleet_cfg = fleet.get_config()
    return [
        _row("hive_elastic_standby", ac.standby_on(), default=True,
             change=_editor("swarm-out-settings", "PUT", "/api/hive/elastic/standby",
                            {"on": "true | false"})),
        _row("hive_elastic_account", ac.chosen_account(), default=None,
             change=_editor("swarm-out-settings", "PUT", "/api/hive/elastic/standby",
                            {"on": True, "account_ref": "<account>"})),
        _row("hive_fleet", {k: fleet_cfg.get(k) for k in ("desired_count", "instance_type", "region")
                            if k in fleet_cfg},
             default={},
             change=_editor("swarm-out-settings", "PUT", "/api/aws-account/hive-fleet",
                            {"desired_count": "<n>", "instance_type": "<type>", "region": "<region>"})),
    ]


async def _hive_exists() -> bool:
    """Whether any Hive exists: a ``hive_instances`` row of any carrier (a resident Hive,
    Elastic Workers, an SSH machine)."""
    from routers.hive import _conn
    async with _conn() as c:
        cur = await c.execute("SELECT 1 FROM hive_instances LIMIT 1")
        return await cur.fetchone() is not None


async def _hives() -> "list[dict]":
    """The Hives group, only when a Hive exists (module doc): Elastic Workers, the resident
    Hives, then each SSH machine."""
    from core import executors
    if not await _hive_exists():
        return []
    return [*await executors.run_in("nav", _hive_settings), *await _ssh_machines()]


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
    bots = list_bots(ws)
    if not bots:
        return []           # the group shows only when a Bot exists (module doc)
    rows: "list[dict]" = []
    for bot in bots:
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
    ("delivery", _delivery), ("aws", _aws), ("bots", _bots))
#: each part read on the event loop (its readers are async)
_ASYNC = (("hives", _hives), ("inbox", _inbox))


async def collect() -> dict:
    """``{"groups": GROUPS, "settings": [row, ...], "problems": [{"group", "why"}],
    "rules": {"ship_grant": ship_grant_rule}}``: every listed setting, in group order
    (module doc); ``rules`` is empty when there is no repository."""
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
    rule = ship_grant_rule(rows)
    return {"groups": list(GROUPS), "settings": rows, "problems": problems,
            "rules": {"ship_grant": rule} if rule else {}}
