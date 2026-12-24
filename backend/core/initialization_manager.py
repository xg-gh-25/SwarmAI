"""Initialization Manager for fast startup optimization.

This module manages application initialization state and flow, implementing
a two-phase initialization strategy:
- First run: Full initialization (scan skills, MCPs, create default resources)
- Subsequent runs: Quick validation (verify resources exist)

Validates: Requirements 1.1, 1.2, 1.3, 2.1, 3.1
"""
import logging

from core import executors
from database import db

logger = logging.getLogger(__name__)

# Constants
DEFAULT_SETTINGS_ID = "default"
DEFAULT_AGENT_ID = "default"


def refresh_context_files(workspace_path: str) -> list[dict]:
    """Refresh ``<workspace>/.context`` from the templates, then check every
    product-owned seeded file (``ContextFileSpec.template_owned``, today SELF.md)
    against its template (``core.context_template_drift.check``): a template that
    changed since its file was copied is recorded once as a pending drift. Over a copy
    nobody edited the new version is written at once (``apply_untouched``: nothing of
    the person's is replaced, so nothing is asked); over an edited copy the drift stays
    pending and the Need-You channel shows it, and that file is never written. Returns
    the drifts still pending. Blocking: run it off the event loop."""
    from pathlib import Path
    from core.context_directory_loader import ContextDirectoryLoader
    from core import context_template_drift

    context_dir = Path(workspace_path) / ".context"
    templates_dir = Path(__file__).resolve().parent.parent / "context"
    ContextDirectoryLoader(context_dir=context_dir, templates_dir=templates_dir).ensure_directory()
    context_template_drift.check(context_dir, templates_dir)
    context_template_drift.apply_untouched(context_dir, templates_dir)
    return context_template_drift.pending_drifts(context_dir)


def clear_abandoned_git_lock(workspace_path: str) -> bool:
    """The backend's start: remove the workspace's ``.git/index.lock`` only when no git holds
    it (core/git_index_lock; the person's own git may be running in the workspace while the
    backend starts). True when removed."""
    from core import git_index_lock
    return git_index_lock.release_abandoned(workspace_path) is not None

class InitializationManager:
    """Manages application initialization state and flow.
    
    This class coordinates the initialization process, deciding whether to run
    full initialization or quick validation based on the initialization_complete
    flag stored in the database.
    """
    
    def __init__(self):
        """Initialize the InitializationManager."""
        self._mode: str = "unknown"
    
    async def get_initialization_status(self) -> dict:
        """Get current initialization state.
        
        Returns:
            dict with keys:
                - initialization_complete: bool - Whether first-time init is done
                - mode: str - 'first_run', 'quick_validation', or 'reset'
        
        Validates: Requirements 1.1, 5.1, 5.2
        """
        is_complete = await self.is_initialization_complete()
        return {
            "initialization_complete": is_complete,
            "mode": self._mode if self._mode != "unknown" else ("quick_validation" if is_complete else "first_run"),
        }
    
    async def is_initialization_complete(self) -> bool:
        """Check if first-time initialization has been completed.
        
        Returns:
            True if initialization_complete flag is set, False otherwise.
        
        Validates: Requirements 1.1, 1.4, 6.1
        """
        try:
            settings = await db.app_settings.get(DEFAULT_SETTINGS_ID)
        except Exception as e:
            logger.error("Failed to check initialization status: %s", e)
            return False
        if settings is None:
            return False
        return bool(settings.get("initialization_complete", 0))
    
    async def set_initialization_complete(self, complete: bool) -> None:
        """Set the initialization complete flag.
        
        Args:
            complete: True to mark initialization as complete, False otherwise.
        
        Validates: Requirements 1.3, 1.4, 6.1
        """
        try:
            settings = await db.app_settings.get(DEFAULT_SETTINGS_ID)
            if settings is None:
                # Create default settings if they don't exist
                from datetime import datetime, timezone
                now = datetime.now(timezone.utc).isoformat()
                settings = {
                    "id": DEFAULT_SETTINGS_ID,
                    "initialization_complete": 1 if complete else 0,
                    "created_at": now,
                    "updated_at": now,
                }
                await db.app_settings.put(settings)
            else:
                await db.app_settings.update(DEFAULT_SETTINGS_ID, {
                    "initialization_complete": 1 if complete else 0
                })
            logger.info("Set initialization_complete to %s", complete)
        except Exception as e:
            logger.error("Failed to set initialization status: %s", e)
            raise

    async def run_quick_validation(self) -> bool:
        """Run quick validation to check if required resources exist.
        
        This method performs fast checks to verify that the default agent
        and workspace exist in the database, without performing full
        directory scanning or registration.
        
        Returns:
            True if all required resources exist, False otherwise.
        
        Validates: Requirements 3.2, 3.3, 3.4, 6.1
        """
        self._mode = "quick_validation"
        logger.info("Running quick validation...")
        
        try:
            # Check if default agent exists
            agent = await db.agents.get(DEFAULT_AGENT_ID)
            if agent is None:
                logger.warning("Quick validation failed: default agent not found")
                return False

            # Check if default workspace config exists
            workspace = await db.workspace_config.get_config()
            if workspace is None:
                logger.warning("Quick validation failed: workspace config not found")
                return False
        except Exception as e:
            logger.error("Quick validation failed with error: %s", e)
            return False

        logger.info("Quick validation passed: all required resources exist")
        return True

    async def run_full_initialization(self) -> bool:
        """Run full initialization (skills, MCPs, agent, workspace).
        
        This method performs complete initialization including:
        - Scanning and registering default skills
        - Scanning and registering default MCP servers
        - Creating/updating the default agent (SwarmAgent)
        - Creating the default workspace (SwarmWorkspace)
        - Setting up skill symlinks in the workspace
        - Copying templates into the workspace
        
        The initialization_complete flag is only set to True if ALL
        critical steps succeed (agent and workspace creation).
        
        Returns:
            True if all critical steps succeeded, False otherwise.
        
        Validates: Requirements 1.1, 2.2, 2.3, 2.4, 2.5, 2.6, 3.2, 4.1, 8.1
        """
        from pathlib import Path
        from config import get_swarmws
        from core.agent_defaults import ensure_default_agent
        from core.swarm_workspace_manager import swarm_workspace_manager
        
        self._mode = "first_run"
        logger.info("Running full initialization...")
        
        try:
            # Run skill_ids → allowed_skills migration BEFORE SkillManager is used.
            # This is idempotent and safe to call on every startup.
            try:
                from core.skill_migration import migrate_skill_ids_to_allowed_skills
                await migrate_skill_ids_to_allowed_skills(db)
                logger.info("Skill migration check completed")
            except Exception as e:
                logger.error("Skill migration failed (non-fatal): %s", e)
                # Non-critical — continue initialization; the migration will
                # retry on next startup since it is idempotent.

            # Create/update default agent (includes skill and MCP registration)
            # This is a critical step - failure means we don't set initialization_complete
            try:
                await ensure_default_agent()
                logger.info("Default agent ensured during full initialization")
            except Exception as e:
                logger.error("Failed to ensure default agent: %s", e)
                # Do NOT set initialization_complete - this is a critical failure
                return False
            
            # Create/migrate default workspace (includes folder structure)
            # This is a critical step - failure means we don't set initialization_complete
            try:
                await swarm_workspace_manager.ensure_default_workspace(db)
                logger.info("Default workspace ensured during full initialization")
            except Exception as e:
                logger.error("Failed to ensure default workspace: %s", e)
                # Do NOT set initialization_complete - this is a critical failure
                return False
            
            # Refresh built-in skills and context files
            await self.refresh_builtin_defaults()

            # --- MCP file-based config: migration + catalog merge ---
            try:
                ws_path = get_swarmws()

                # One-time migration from DB + legacy JSON → mcp-dev.json
                from core.mcp_migration import migrate_if_needed
                await migrate_if_needed(ws_path)

                # Merge bundled catalog template → mcp-catalog.json
                from core.mcp_config_loader import merge_catalog_template
                from utils.bundle_paths import get_resources_dir
                _backend_dir = Path(__file__).resolve().parent.parent
                _dev_resources = _backend_dir.parent / "desktop" / "resources"
                resources_dir = get_resources_dir(_dev_resources)
                template_path = resources_dir / "mcp-catalog.json"
                merge_catalog_template(ws_path, template_path)

                # Ensure .claude/mcps/ directory exists
                (ws_path / ".claude" / "mcps").mkdir(parents=True, exist_ok=True)
            except Exception as e:
                logger.warning("MCP file config setup failed (non-critical): %s", e)
            
            # All critical steps succeeded - set the flag
            await self.set_initialization_complete(True)
            logger.info("Full initialization completed successfully")
            return True
            
        except Exception as e:
            logger.error("Full initialization failed: %s", e)
            # Do NOT set initialization_complete
            return False

    async def refresh_builtin_defaults(self) -> None:
        """Refresh built-in skills and context files.

        Called on every startup (both full init and quick validation).
        Each step is independent — failure in one does not block others.

        Steps:
            0. Clean stale git index.lock (safe at startup — no git ops in flight)
            1. Re-scan skills (populates cache with latest built-in skills)
            2. Re-project skill symlinks (creates/removes symlinks based on cache)
            3. Refresh built-in context files (system-owned ones overwritten from source;
               seeded ones checked for template drift, never overwritten)

        Validates: Requirements 2.1, 2.3
        """
        from pathlib import Path
        from config import get_swarmws

        workspace_path = str(get_swarmws())

        # Step 0: Clean a git index.lock a previous crash/restart left (only when no git
        # holds it: clear_abandoned_git_lock). OFF-LOOP: probe + unlink in ONE hop.
        try:
            if await executors.run_in("subprocess", clear_abandoned_git_lock, workspace_path):
                logger.warning(
                    "Removed stale .git/index.lock from %s (left by previous crash)",
                    workspace_path,
                )
        except Exception as e:
            logger.warning("Failed to clean stale git index.lock: %s", e)

        # Steps 0-2 are one refresh of the projected skills: a process start waits for all
        # of it, and none installed meanwhile interleaves (projection_layer.refresh_lock)
        from core.projection_layer import refresh_lock
        async with refresh_lock():
            # Step 0: Build the DDD skill registry manifest (before scan, so the
            # ddd tier reads a fresh manifest). Fail-soft: a registry error must not
            # block skill discovery. Wires the workspace root onto the singleton so
            # its ddd tier (and projection's source validation) can resolve
            # Projects/*/skills/. (run_597f4ed1, Run 2 REGISTRY+MOUNT)
            try:
                from core.skill_manager import skill_manager as _sm0
                from core import ddd_skill_registry
                _ws = Path(workspace_path)
                _sm0.workspace_root = _ws
                await executors.run_in("skills", ddd_skill_registry.build_manifest, _ws)
                logger.info("DDD skill registry manifest built during refresh")
            except Exception as e:
                logger.error("DDD registry build failed during refresh (non-fatal): %s", e)

            # Step 1: Re-scan skills (MUST run before projection)
            _sm = None
            try:
                from core.skill_manager import skill_manager as _sm
                # project_skills below reads the cache, which scan_all() alone leaves as it was
                _sm.invalidate_cache()
                await _sm.get_cache()
                logger.info("SkillManager scan completed during refresh")
            except Exception as e:
                logger.error("Skill scan failed during refresh (non-fatal): %s", e)

            # Step 2: Re-project skills (uses the cache rebuilt in step 1)
            try:
                if _sm is None:
                    from core.skill_manager import skill_manager as _sm
                from core.projection_layer import ProjectionLayer
                _projection = ProjectionLayer(_sm)
                await _projection.project_skills(Path(workspace_path), allow_all=True)
                logger.info("Skill symlinks projected during refresh")
            except Exception as e:
                logger.error("Skill projection failed during refresh (non-fatal): %s", e)

        # Step 3: Refresh built-in context files
        # Note: templates_dir uses __file__-relative path here, which is safe
        # because initialization_manager.py always passes templates_dir
        # explicitly. The sys._MEIPASS fallback is only needed in
        # SkillManager where builtin_path defaults from __file__.
        # OFF-LOOP: both steps are blocking filesystem work (copy, hash, state file).
        try:
            pending = await executors.run_in("io", refresh_context_files, workspace_path)
            logger.info("Context directory refreshed during refresh")
            if pending:
                logger.warning(
                    "Context templates changed since they were copied: %s",
                    ", ".join(f"{p['file']} ({p['kind']})" for p in pending),
                )
        except Exception as e:
            logger.error("Context refresh failed during refresh (non-fatal): %s", e)

        # Step 4 (removed): config.json symlink no longer needed — config.json
        # now lives directly in SwarmWS/ via AppConfigManager.

        # Step 5: Check CLI tool availability (non-fatal, report-only)
        # Actual installation is deferred to user consent or explicit request.
        try:
            from core.cli_tool_provisioner import check_all_tools
            status = await executors.run_in("io", check_all_tools)
            if status["missing"]:
                missing_ids = [t["id"] for t in status["missing"]]
                logger.warning(
                    "CLI tools missing (%d/%d): %s — "
                    "install via 'brew install %s' or ask SwarmAI to provision",
                    len(status["missing"]), status["total"],
                    missing_ids,
                    " ".join(
                        t.get("install", {}).get("brew", t["id"])
                        for t in status["missing"]
                    ),
                )
            else:
                logger.info(
                    "All %d required CLI tools are available",
                    status["total"],
                )
        except Exception as e:
            logger.error("CLI tool check failed (non-fatal): %s", e)


    async def reset_to_defaults(self) -> dict:
        """Reset initialization state and re-run full initialization.
        
        This method clears the initialization_complete flag and triggers
        full initialization, useful for recovering from configuration issues.
        
        Returns:
            dict with keys:
                - success: bool - Whether reset completed successfully
                - error: Optional[str] - Error message if failed
        
        Validates: Requirements 4.2, 4.3, 4.4, 4.5
        """
        self._mode = "reset"
        logger.info("Resetting to defaults...")
        
        try:
            # Clear the initialization flag
            await self.set_initialization_complete(False)
            logger.info("Cleared initialization_complete flag")
            
            # Trigger full initialization
            success = await self.run_full_initialization()
            
            if success:
                logger.info("Reset to defaults completed successfully")
                return {"success": True, "error": None}
            else:
                error_msg = "Full initialization failed during reset"
                logger.error(error_msg)
                return {"success": False, "error": error_msg}
                
        except Exception as e:
            error_msg = f"Reset to defaults failed: {e}"
            logger.error(error_msg)
            return {"success": False, "error": error_msg}


# Global instance
initialization_manager = InitializationManager()
