"""Plugin and Marketplace CRUD API endpoints."""
import json
import logging
from datetime import datetime
from typing import Optional
from fastapi import Depends, APIRouter
from core.caller_policy import refuse_job_writes
from schemas.marketplace import (
    MarketplaceResponse,
    PluginInstallRequest,
    PluginResponse,
    AvailablePluginInfo,
)
from database import db
from core.plugin_manager import plugin_manager
from core.skill_manager import skill_manager
from core.exceptions import (
    NotFoundException,
    ValidationException,
)

logger = logging.getLogger(__name__)

# a job may not install or change what this router writes (core/caller_policy.py)
router = APIRouter(dependencies=[Depends(refuse_job_writes)])


# ============== Marketplace Endpoints ==============

@router.get("/marketplaces", response_model=list[MarketplaceResponse])
async def list_marketplaces():
    """List all configured marketplaces."""
    items = await db.marketplaces.list()
    return [_marketplace_to_response(m) for m in items]


# ============== Plugin Endpoints ==============

@router.get("/plugins", response_model=list[PluginResponse])
async def list_plugins():
    """List all installed plugins."""
    items = await db.plugins.list()
    # Enrich with marketplace names
    marketplaces = {m["id"]: m["name"] for m in await db.marketplaces.list()}
    return [_plugin_to_response(p, marketplaces.get(p["marketplace_id"])) for p in items]


@router.post("/plugins/install", response_model=PluginResponse, status_code=201)
async def install_plugin(request: PluginInstallRequest):
    """Install a plugin from a marketplace."""
    # Verify marketplace exists
    marketplace = await db.marketplaces.get(request.marketplace_id)
    if not marketplace:
        raise NotFoundException(
            detail=f"Marketplace with ID '{request.marketplace_id}' not found"
        )

    # Check if already installed
    existing = await db.plugins.list()
    for p in existing:
        if p["name"] == request.plugin_name and p["marketplace_id"] == request.marketplace_id:
            raise ValidationException(
                message="Plugin already installed",
                detail=f"Plugin '{request.plugin_name}' is already installed from this marketplace"
            )

    # Derive cache key from URL (original name before marketplace.json update)
    # This ensures we use the correct cache path even if display name was updated
    url = marketplace["url"]
    cache_key = "/".join(url.replace(".git", "").rstrip("/").split("/")[-2:])

    # Install plugin
    logger.info(f"Installing plugin: name='{request.plugin_name}', cache_key='{cache_key}'")
    result = await plugin_manager.install_plugin(
        plugin_name=request.plugin_name,
        marketplace_name=cache_key,
        version=request.version,
    )

    if not result.success:
        logger.warning(f"Plugin installation failed: {result.error}")
        raise ValidationException(
            message="Plugin installation failed",
            detail=result.error or "Unknown error during installation"
        )

    # Save to database (JSON serialize list fields for SQLite)
    plugin_data = {
        "name": result.name or request.plugin_name,
        "description": result.description,
        "version": result.version or request.version or "latest",
        "marketplace_id": request.marketplace_id,
        "author": result.author,
        "installed_skills": json.dumps(result.installed_skills),
        "installed_commands": json.dumps(result.installed_commands),
        "installed_agents": json.dumps(result.installed_agents),
        "installed_hooks": json.dumps(result.installed_hooks),
        "installed_mcp_servers": json.dumps(result.installed_mcp_servers),
        "status": "installed",
        "install_path": result.install_path,  # Path to installed plugin/skill
        "installed_at": datetime.now().isoformat(),
    }
    plugin = await db.plugins.put(plugin_data)

    # Sync installed skills to skills table
    await _sync_plugin_skills_to_db(
        plugin_id=plugin["id"],
        marketplace_id=request.marketplace_id,
        installed_skills=result.installed_skills,
        skills_dir=plugin_manager.skills_dir,
    )

    return _plugin_to_response(plugin, marketplace["name"])


@router.delete("/plugins/{plugin_id}")
async def uninstall_plugin(plugin_id: str):
    """Uninstall a plugin."""
    plugin = await db.plugins.get(plugin_id)
    if not plugin:
        raise NotFoundException(
            detail=f"Plugin with ID '{plugin_id}' not found"
        )

    # Remove installed files
    removed = await plugin_manager.uninstall_plugin(
        plugin_name=plugin["name"],
        installed_skills=plugin.get("installed_skills", []),
        installed_commands=plugin.get("installed_commands", []),
        installed_agents=plugin.get("installed_agents", []),
        installed_hooks=plugin.get("installed_hooks", []),
    )

    # Remove skills from skills database
    removed_skill_names = await _remove_plugin_skills_from_db(plugin_id)
    logger.info(f"Removed {len(removed_skill_names)} skills from DB for plugin: {plugin_id}")

    # Clean up agent references to this plugin
    agents_updated = await _remove_plugin_from_agents(plugin_id)
    logger.info(f"Removed plugin {plugin_id} from {agents_updated} agents")

    # Delete from database
    await db.plugins.delete(plugin_id)

    return {
        "plugin_id": plugin_id,
        "removed_skills": removed["skills"],
        "removed_commands": removed["commands"],
        "removed_agents": removed["agents"],
        "removed_hooks": removed["hooks"],
    }


# ============== Helper Functions ==============

def _marketplace_to_response(m: dict) -> MarketplaceResponse:
    """Convert database record to response model."""
    cached_plugins = m.get("cached_plugins", [])
    # Ensure cached_plugins is a list of AvailablePlugin-compatible dicts
    if isinstance(cached_plugins, str):
        import json
        try:
            cached_plugins = json.loads(cached_plugins)
        except (json.JSONDecodeError, TypeError, ValueError) as exc:
            # Was a BARE `except:`, which also swallowed KeyboardInterrupt and
            # SystemExit — a shutdown signal arriving mid-parse would have been
            # absorbed into an empty plugin list. Narrowed to the parse errors that
            # can actually occur here, and made observable: [] renders as "this
            # marketplace offers no plugins", indistinguishable from a corrupt cache.
            logger.warning("marketplace %s has an unparseable cached_plugins blob, "
                           "reporting empty: %s", m.get("id"), exc)
            cached_plugins = []

    return MarketplaceResponse(
        id=m["id"],
        name=m["name"],
        description=m.get("description"),
        type=m["type"],
        url=m["url"],
        branch=m.get("branch", "main"),
        is_active=bool(m.get("is_active", True)),
        last_synced_at=m.get("last_synced_at"),
        cached_plugins=[
            AvailablePluginInfo(
                name=p.get("name", ""),
                version=p.get("version", "1.0.0"),
                description=p.get("description"),
                author=p.get("author"),
                keywords=p.get("keywords", []),
            )
            for p in cached_plugins
        ] if cached_plugins else [],
        created_at=m["created_at"],
        updated_at=m["updated_at"],
    )


async def _sync_plugin_skills_to_db(
    plugin_id: str,
    marketplace_id: str,
    installed_skills: list[str],
    skills_dir,
) -> None:
    """Invalidate skill cache after plugin installation.

    Plugin skills are now managed purely via filesystem in ~/.swarm-ai/plugin-skills/.
    The SkillManager will discover them automatically on next cache rebuild.
    This function just invalidates the cache to trigger a rescan.
    """
    # Invalidate the skill cache so the newly installed plugin skills are discovered
    skill_manager.invalidate_cache()
    logger.info(f"Invalidated skill cache after installing {len(installed_skills)} plugin skills")


async def _remove_plugin_skills_from_db(plugin_id: str) -> list[str]:
    """Invalidate skill cache after plugin uninstallation.

    Plugin skills are now managed purely via filesystem. When a plugin is uninstalled,
    the plugin_manager removes the skill directories from ~/.swarm-ai/plugin-skills/.
    This function just invalidates the cache so they disappear from the skill list.

    Returns list of skill names that were removed (extracted from plugin record).
    """
    # Get the plugin record to extract skill names for the return value
    plugin = await db.plugins.get(plugin_id)
    if not plugin:
        return []

    installed_skills = plugin.get("installed_skills", [])
    if isinstance(installed_skills, str):
        try:
            installed_skills = json.loads(installed_skills)
        except Exception:
            installed_skills = []

    # Invalidate the skill cache so the removed plugin skills disappear
    skill_manager.invalidate_cache()
    logger.info(f"Invalidated skill cache after removing {len(installed_skills)} plugin skills")

    return installed_skills


async def _remove_plugin_from_agents(plugin_id: str) -> int:
    """Remove plugin ID from all agents that reference it.

    Returns the number of agents updated.
    """
    agents_updated = 0
    all_agents = await db.agents.list()

    for agent in all_agents:
        plugin_ids = agent.get("plugin_ids", [])
        # Handle JSON string format from SQLite
        if isinstance(plugin_ids, str):
            try:
                plugin_ids = json.loads(plugin_ids)
            except Exception:
                plugin_ids = []

        if plugin_id in plugin_ids:
            # Remove the plugin ID from the list
            new_plugin_ids = [pid for pid in plugin_ids if pid != plugin_id]
            await db.agents.update(agent["id"], {"plugin_ids": json.dumps(new_plugin_ids)})
            agents_updated += 1
            logger.info(f"Removed plugin {plugin_id} from agent '{agent['name']}' ({agent['id']})")

    return agents_updated


def _plugin_to_response(p: dict, marketplace_name: Optional[str] = None) -> PluginResponse:
    """Convert database record to response model."""
    # Parse JSON fields if they're strings
    def parse_list(val):
        if isinstance(val, str):
            try:
                return json.loads(val)
            except (json.JSONDecodeError, TypeError, ValueError) as exc:
                # Same bare-`except:` fix as _marketplace_to_response above. This one
                # feeds PluginResponse fields, so [] silently strips a plugin's
                # declared capabilities/dependencies and the plugin looks inert.
                logger.warning("plugin %s has an unparseable JSON list field, "
                               "reporting empty: %s", p.get("id"), exc)
                return []
        return val or []

    return PluginResponse(
        id=p["id"],
        name=p["name"],
        description=p.get("description"),
        version=p["version"],
        marketplace_id=p["marketplace_id"],
        marketplace_name=marketplace_name,
        author=p.get("author"),
        license=p.get("license"),
        installed_skills=parse_list(p.get("installed_skills")),
        installed_commands=parse_list(p.get("installed_commands")),
        installed_agents=parse_list(p.get("installed_agents")),
        installed_hooks=parse_list(p.get("installed_hooks")),
        installed_mcp_servers=parse_list(p.get("installed_mcp_servers")),
        status=p.get("status", "installed"),
        install_path=p.get("install_path"),
        installed_at=p["installed_at"],
        updated_at=p["updated_at"],
    )
