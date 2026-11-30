"""The pydantic ``Settings`` model behind ``config.settings`` (loaded on first use).

Split out of ``config.py`` so that importing ``config`` for its path helpers
(``get_app_data_dir``, ``get_log_file_path``) no longer imports pydantic_settings
(~100 ms). ``config`` re-exports every name here lazily — always import them from
``config``, never from this module, so there is exactly one ``settings`` instance.

Key symbols: ``Settings``, ``get_settings``, ``settings``, ``ENV_FILE``.

The only env file read is ``ENV_FILE``, the ``.env`` next to this module (the dev
checkout's ``backend/.env``; a built backend has none and reads its environment
only). Never the working directory's ``.env``: the backend's commands run from any
directory, including a person's own repositories, whose ``.env`` belongs to another
program. Its keys are not settings of ours (one unknown key made every command fail)
and must never configure this backend. Validation errors never carry the value they
refused (``hide_input_in_errors``): a key or token in a bad line stays out of the
message, the terminal and the logs.
"""
import secrets
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

from config import _read_version

#: the one env file Settings reads: beside this module, never the working directory's
ENV_FILE = Path(__file__).resolve().parent / ".env"


class Settings(BaseSettings):
    """Application settings loaded from environment variables."""

    # Application
    app_name: str = "SwarmAI"
    app_version: str = _read_version()  # reads from VERSION file (single source of truth)
    debug: bool = False

    # Server
    host: str = "127.0.0.1"
    port: int = 8000

    # CORS - the Tauri webview's origins (production default): tauri://localhost on
    # macOS/Linux, http(s)://tauri.localhost on Windows. The same list is the Origin
    # guard's (core/app_origins.py, middleware/origin_guard.py). Dev-only browser origins
    # (the Vite devUrl localhost:1420, Vite 5173, CRA 3000) are NOT here: a page served
    # on one of those ports, or any process holding it, would be treated as the App. They
    # are added only in dev mode (core/app_origins.dev_mode).
    cors_origins: list[str] = ["tauri://localhost", "https://tauri.localhost", "http://tauri.localhost"]

    # Feature Map (design 2026-11-18-feature-map §13 D2): a failed walk that a pipeline
    # run's change reaches keeps the run in TEST. False = the one switch that makes those
    # failures listed only (env FEATURE_CHECKS_BLOCK=false).
    feature_checks_block: bool = True

    # Database
    database_type: str = "sqlite"

    # SQLite configuration
    sqlite_db_path: str | None = None  # If None, uses default user data directory

    # AWS (credentials resolved via standard AWS credential chain, not stored here)
    # aws_region is in config.json via AppConfigManager

    # JWT Authentication
    jwt_secret_key: str = ""  # Set via JWT_SECRET_KEY env var; auto-generated if empty
    jwt_algorithm: str = "HS256"
    access_token_expire_minutes: int = 15
    refresh_token_expire_days: int = 7

    # Hive app-layer auth (defense-in-depth INNER layer; Caddy basic_auth is the OUTER layer).
    # ONLY enforced when SWARMAI_MODE=hive (see middleware/hive_auth.py). Desktop/daemon/
    # subprocess trust the 127.0.0.1 bind and never enforce this. On an EC2 Hive both layers
    # read the access list file instead (hive/user_data.py ACCESS_LIST_PATH); this pair is
    # the credential where there is no list (SSH machines, AgentCore, a manual hive/Caddyfile
    # setup, a package older than the list) and MUST then be the one Caddy validates.
    # hive_pass_hash is a bcrypt hash (produced by `caddy hash-password`), verified via
    # core.auth.verify_password. Empty hash and no list in hive mode => middleware denies ALL
    # (fail-closed).
    hive_user: str = ""  # Set via HIVE_USER env var
    hive_pass_hash: str = ""  # Set via HIVE_PASS_HASH env var (bcrypt hash)

    # Rate Limiting
    rate_limit_per_minute: int = 100

    # NOTE: The following settings have been moved to SwarmWS/config.json
    # (managed by AppConfigManager, single source of truth):
    #   - anthropic_api_key, anthropic_base_url, default_model
    #   - claude_code_use_bedrock
    #   - aws_region, available_models, bedrock_model_map
    #   - sandbox_enabled_default, sandbox_auto_allow_bash, sandbox_excluded_commands
    #   - sandbox_allow_unsandboxed, sandbox_additional_write_paths, sandbox_allowed_hosts

    model_config = SettingsConfigDict(env_file=ENV_FILE, env_file_encoding="utf-8",
                                      hide_input_in_errors=True)


@lru_cache()
def get_settings() -> Settings:
    """Get cached settings instance."""
    s = Settings()
    if not s.jwt_secret_key:
        s.jwt_secret_key = secrets.token_hex(32)
    return s


settings = get_settings()
