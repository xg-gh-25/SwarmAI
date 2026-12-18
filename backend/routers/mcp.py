"""MCP file-based configuration validation endpoints.

Replaces the DB-backed CRUD router with thin file-based endpoints.
All mutations go through server-side validation before writing to
``.claude/mcps/mcp-catalog.json`` or ``.claude/mcps/mcp-dev.json``.

Endpoints:
- ``GET  /mcp``                — Merged view from both layers (enabled, off and
  unavailable-on-this-platform entries)
- ``PATCH /mcp/catalog/{id}``  — Toggle enabled / update env
- ``PUT  /mcp/dev/{id}``       — Update dev entry
"""

import json
import logging
import os
from pathlib import Path

from fastapi import Depends, APIRouter, Request
from core import caller_identity
from core.caller_policy import refuse_job_writes

from core.mcp_config_loader import (
    get_mcp_file_paths,
    read_layer,
    merge_layers,
    platform_supported,
    _get_tier,
)
from core.exceptions import ValidationException
from schemas.mcp import (
    CatalogUpdateRequest,
    DevUpdateRequest,
    ConfigEntryResponse,
)
from utils.mcp_validation import (
    validate_env_no_system_db,
    validate_config_entry,
)

logger = logging.getLogger(__name__)
# a job may not install or change what this router writes (core/caller_policy.py)
router = APIRouter(dependencies=[Depends(refuse_job_writes)])


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _get_workspace_path() -> Path:
    """Resolve the SwarmWS workspace path."""
    from config import get_swarmws
    return get_swarmws()


def _atomic_write_json(path: Path, data: list[dict]) -> None:
    """Write JSON list to file using atomic tmp+replace pattern."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    try:
        tmp.write_text(
            json.dumps(data, indent=2, ensure_ascii=False),
            encoding="utf-8",
        )
        os.replace(str(tmp), str(path))
    except OSError:
        if tmp.exists():
            tmp.unlink(missing_ok=True)
        raise


def _entry_to_response(entry: dict, layer: str) -> dict:
    """Convert a raw Config_Entry dict to ConfigEntryResponse fields."""
    return {
        "id": entry.get("id", ""),
        "name": entry.get("name", ""),
        "description": entry.get("description"),
        "connection_type": entry.get("connection_type", "stdio"),
        "config": entry.get("config", {}),
        "enabled": entry.get("enabled", layer == "dev"),
        # tier = WHEN a session loads this MCP (always=at spawn / channel=channel
        # sessions / ondemand=on request), orthogonal to `enabled` (=is it available
        # at all). Surfaced so the Connections registry can show load-timing honestly
        # instead of implying a live connection. Route through the loader's _get_tier
        # (NOT a raw .get) so the API is exactly as LENIENT as the runtime loader: a
        # config with a MISSING *or INVALID* tier (e.g. a "lazy" typo borrowed from the
        # skills vocabulary) normalizes to "always" + warns — otherwise the raw bad
        # value would fail the ConfigEntryResponse Literal and 500 the whole panel while
        # the session itself loads that same config fine (adversarial MED, run_3989a574).
        "tier": _get_tier(entry),
        "rejected_tools": entry.get("rejected_tools"),
        "category": entry.get("category"),
        "source": entry.get("source"),
        "plugin_id": entry.get("plugin_id"),
        "layer": layer,
        "required_env": entry.get("required_env"),
        "optional_env": entry.get("optional_env"),
        "presets": entry.get("presets"),
        "platforms": entry.get("platforms") if isinstance(entry.get("platforms"), list) else None,
        "available": platform_supported(entry),
        "install": entry.get("install") if isinstance(entry.get("install"), str) else None,
    }


# ---------------------------------------------------------------------------
# GET endpoints
# ---------------------------------------------------------------------------

@router.get("")
async def list_merged_mcps() -> list[ConfigEntryResponse]:
    """Return all entries from both layers, merged (dev overrides catalog): the enabled,
    the off and the ones not available on this platform (``available``)."""
    ws = _get_workspace_path()
    cat_path, dev_path = get_mcp_file_paths(ws)
    cat = read_layer(cat_path, default_enabled=False)
    dev = read_layer(dev_path, default_enabled=True)
    merged = merge_layers(cat, dev, include_disabled=True)

    # Tag each entry with its layer for the response
    dev_ids = {e.get("id") for e in dev}
    result = []
    for entry in merged:
        eid = entry.get("id")
        layer = "dev" if eid in dev_ids else "catalog"
        result.append(_entry_to_response(entry, layer))
    return result


# ---------------------------------------------------------------------------
# PATCH catalog
# ---------------------------------------------------------------------------

@router.patch("/catalog/{entry_id}")
async def update_catalog_entry(
    entry_id: str, update: CatalogUpdateRequest, request: Request,
) -> ConfigEntryResponse:
    """Update enabled/env on a catalog entry. Turning on an entry that installs something
    first (``install``: Computer use, which operates the person's apps) is the person's
    decision (403 for anyone else); turning it off is anyone's."""
    ws = _get_workspace_path()
    cat_path, _ = get_mcp_file_paths(ws)
    entries = read_layer(cat_path, default_enabled=False)

    target = None
    for entry in entries:
        if entry.get("id") == entry_id:
            target = entry
            break

    if target is None:
        raise ValidationException(
            message="Not found",
            detail=f"Catalog entry '{entry_id}' not found",
            fields=[{"field": "entry_id", "error": "Not found in catalog"}],
        )

    if update.enabled and target.get("install"):
        caller_identity.require_person(caller_identity.of_request(request),
                                       f"turning on {target.get('name') or entry_id}")
    from core import computer_use
    switches = target.get("install") == "computer_use" and update.enabled is not None
    if switches and not update.enabled:
        # turning off clears the person's switch first (fails closed)
        computer_use.set_switch(False, by="anyone")

    if update.enabled and not platform_supported(target):
        raise ValidationException(
            message="Not available on your system",
            detail=f"'{entry_id}' runs only on {', '.join(map(str, target.get('platforms') or []))}",
            fields=[{"field": "enabled", "error": "Not available on this platform"}],
        )

    if update.enabled is not None:
        target["enabled"] = update.enabled

    if update.env is not None:
        validate_env_no_system_db(update.env)
        if "config" not in target or not isinstance(target.get("config"), dict):
            target["config"] = {}
        target["config"]["env"] = update.env

    _atomic_write_json(cat_path, entries)
    if switches and update.enabled:
        # the person's own switch, which session registration reads (core/computer_use):
        # set only once the entry is on, so no failure leaves it on with the entry off
        computer_use.set_switch(True, by="person")
    return ConfigEntryResponse(**_entry_to_response(target, "catalog"))


# ---------------------------------------------------------------------------
# Dev CRUD
# ---------------------------------------------------------------------------


@router.put("/dev/{entry_id}")
async def update_dev_entry(
    entry_id: str, update: DevUpdateRequest,
) -> ConfigEntryResponse:
    """Update an existing dev entry."""
    ws = _get_workspace_path()
    _, dev_path = get_mcp_file_paths(ws)
    entries = read_layer(dev_path, default_enabled=True)

    target = None
    for entry in entries:
        if entry.get("id") == entry_id:
            target = entry
            break

    if target is None:
        raise ValidationException(
            message="Not found",
            detail=f"Dev entry '{entry_id}' not found",
            fields=[{"field": "entry_id", "error": "Not found"}],
        )

    # Apply partial updates
    updates = update.model_dump(exclude_unset=True)
    for key, value in updates.items():
        target[key] = value

    errors = validate_config_entry(target)
    if errors:
        raise ValidationException(
            message="Invalid MCP entry",
            detail="; ".join(errors),
            fields=[{"field": "config", "error": e} for e in errors],
        )

    _atomic_write_json(dev_path, entries)
    return ConfigEntryResponse(**_entry_to_response(target, "dev"))


