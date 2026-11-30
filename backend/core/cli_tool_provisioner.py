"""CLI Tool Provisioner — reports which required CLI tools are available.

Reads required-cli-tools.json from the resources directory and checks each tool
with ``shutil.which``. It installs nothing.

Called during initialization as a non-fatal step. Missing tools are logged
but do not block startup.

Key public symbols:
- ``load_registry``   — the tools listed in required-cli-tools.json
- ``check_tool``      — whether one tool is on PATH
- ``check_all_tools`` — the check result for every listed tool
  (called by initialization_manager.py)
"""
import json
import logging
import shutil
import sys
from pathlib import Path

logger = logging.getLogger(__name__)

# Path to the registry file — handles both dev and frozen (PyInstaller) modes
if getattr(sys, "frozen", False):
    _RESOURCES_DIR = Path(sys._MEIPASS)
else:
    _RESOURCES_DIR = Path(__file__).resolve().parent.parent.parent / "desktop" / "resources"
REGISTRY_FILE = _RESOURCES_DIR / "required-cli-tools.json"


def load_registry() -> list[dict]:
    """Load the CLI tool registry from JSON.

    Returns:
        List of tool definitions, or empty list on error.
    """
    try:
        if not REGISTRY_FILE.exists():
            logger.warning("CLI tool registry not found at %s", REGISTRY_FILE)
            return []
        with open(REGISTRY_FILE, "r") as f:
            return json.load(f)
    except Exception as e:
        logger.error("Failed to load CLI tool registry: %s", e)
        return []


def check_tool(tool: dict) -> bool:
    """Check if a CLI tool is available on PATH.

    Args:
        tool: Tool definition from registry.

    Returns:
        True if the tool's check_command is found on PATH.
    """
    cmd = tool.get("check_command", tool["id"])
    return shutil.which(cmd) is not None


def check_all_tools() -> dict:
    """Check availability of all registered CLI tools.

    Returns:
        Dict with keys:
            - available: list of tool IDs that are installed
            - missing: list of tool dicts that are not installed
            - total: total number of registered tools
    """
    registry = load_registry()
    available = []
    missing = []

    for tool in registry:
        if check_tool(tool):
            available.append(tool["id"])
        else:
            missing.append(tool)

    return {
        "available": available,
        "missing": missing,
        "total": len(registry),
    }


