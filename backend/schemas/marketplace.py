"""Marketplace and Plugin schemas."""
from typing import Optional, Literal
from pydantic import BaseModel, ConfigDict, Field


# ============== Marketplace Schemas ==============


class AvailablePluginInfo(BaseModel):
    """Basic info for a plugin available in a marketplace."""
    name: str
    version: str
    description: Optional[str] = None
    author: Optional[str] = None
    keywords: list[str] = Field(default_factory=list)


class MarketplaceResponse(BaseModel):
    """Schema for marketplace response."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: Optional[str] = None
    type: Literal["git", "http", "local"]
    url: str
    branch: Optional[str] = "main"
    is_active: bool = True
    last_synced_at: Optional[str] = None
    cached_plugins: list[AvailablePluginInfo] = Field(default_factory=list)
    created_at: str
    updated_at: str


# ============== Plugin Schemas ==============


class PluginInstallRequest(BaseModel):
    """Schema for installing a plugin."""
    plugin_name: str = Field(..., description="Name of the plugin to install")
    marketplace_id: str = Field(..., description="ID of the marketplace to install from")
    version: Optional[str] = Field(None, description="Specific version to install (latest if not specified)")


class PluginResponse(BaseModel):
    """Schema for plugin response."""

    model_config = ConfigDict(from_attributes=True)

    id: str
    name: str
    description: Optional[str] = None
    version: str
    marketplace_id: str
    marketplace_name: Optional[str] = None
    author: Optional[str] = None
    license: Optional[str] = None

    # Installed content
    installed_skills: list[str] = Field(default_factory=list)
    installed_commands: list[str] = Field(default_factory=list)
    installed_agents: list[str] = Field(default_factory=list)
    installed_hooks: list[str] = Field(default_factory=list)
    installed_mcp_servers: list[str] = Field(default_factory=list)

    # Status
    status: Literal["installed", "disabled", "error"] = "installed"
    install_path: Optional[str] = None
    installed_at: str
    updated_at: str


