"""The App's origin list: production holds only the App's own origins.

Question each test answers: does the packaged daemon treat a dev-only browser origin
(Vite on 1420 or 5173, CRA on 3000) as the App, and do the dev flows still get them?

  - the production default (Settings.cors_origins, then app_origins with dev mode off)
    holds the Tauri origins only: whatever process holds port 1420 is not the App;
  - dev mode (settings.debug, or SWARMAI_MODE=dev) adds the dev origins;
  - the dev scripts start the backend in dev mode.

The same list is the CORS allowlist and the Origin guard's (core/app_origins.py,
tests/test_origin_guard.py).
"""

from pathlib import Path

from config import Settings
from core.app_origins import DEV_ORIGINS, app_origins, dev_mode

REPO = Path(__file__).resolve().parents[2]
DEV_ONLY_ORIGINS = {"http://localhost:1420", "http://127.0.0.1:1420",
                    "http://localhost:5173", "http://localhost:3000"}
TAURI_ORIGINS = {"tauri://localhost", "http://tauri.localhost", "https://tauri.localhost"}


def _class_default_origins():
    """The config.py CLASS-DEFAULT cors_origins, bypassing any local .env.

    A developer's gitignored backend/.env can set CORS_ORIGINS and override the
    class default; the packaged PRODUCTION daemon ships NO .env, so it uses the
    class default. These tests pin the class default (the value production runs),
    so pass ``_env_file=None`` to ignore a local .env.
    """
    return list(Settings(_env_file=None).cors_origins)


def test_production_default_excludes_dev_origins():
    """A default (non-debug, non-dev) daemon must not trust the dev browser origins."""
    for origins in (set(_class_default_origins()),
                    set(app_origins(_class_default_origins(), dev=False, hive_domain=""))):
        assert not (origins & DEV_ONLY_ORIGINS), origins & DEV_ONLY_ORIGINS
        assert not any(":1420" in o or ":5173" in o or ":3000" in o for o in origins), origins


def test_production_default_keeps_the_tauri_origins():
    assert set(_class_default_origins()) == TAURI_ORIGINS


def test_dev_mode_adds_dev_origins():
    dev = set(app_origins(_class_default_origins(), dev=True, hive_domain=""))
    assert dev >= DEV_ONLY_ORIGINS | TAURI_ORIGINS
    assert set(DEV_ORIGINS) <= dev
    assert dev_mode(True, {}) is True
    assert dev_mode(False, {"SWARMAI_MODE": "dev"}) is True
    assert dev_mode(False, {"SWARMAI_DEV_ORIGINS": "1"}) is True
    assert dev_mode(False, {}) is False
    for mode in ("daemon", "subprocess", "hive"):
        assert dev_mode(False, {"SWARMAI_MODE": mode}) is False


def test_a_configured_dev_origin_is_dropped_out_of_dev_mode():
    """An older .env.example put localhost:1420 in CORS_ORIGINS; a checkout that copied it
    must not trust port 1420 outside dev mode."""
    stale = ["http://localhost:1420", "tauri://localhost", "http://127.0.0.1:4173"]
    prod = app_origins(stale, dev=False, hive_domain="")
    assert "http://localhost:1420" not in prod
    assert "tauri://localhost" in prod and "http://127.0.0.1:4173" in prod  # others kept
    assert "http://localhost:1420" in app_origins(stale, dev=True, hive_domain="")


def _launch_line(script: Path) -> str:
    lines = [ln for ln in script.read_text().splitlines()
             if "python main.py" in ln and not ln.lstrip().startswith("#")]
    assert len(lines) == 1, (script, lines)
    return lines[0]


def test_dev_scripts_turn_dev_mode_on():
    """npm run dev:full (tauri dev's beforeDevCommand) and ./dev.sh start a backend the
    Vite UI on 1420 can call; the example env no longer pins 1420 for every checkout."""
    line = _launch_line(REPO / "desktop" / "scripts" / "dev-with-backend.sh")
    assert "SWARMAI_DEV_ORIGINS=1" in line
    assert "DEBUG=true" not in line   # DEBUG also turns on uvicorn reload and /api/dev
    assert "SWARMAI_MODE=dev" in _launch_line(REPO / "dev.sh")
    live = [ln for ln in (REPO / "backend" / ".env.example").read_text().splitlines()
            if ln.strip() and not ln.lstrip().startswith("#")]
    assert not any("1420" in ln for ln in live), live


def test_preflight_allows_if_none_match_for_conditional_gets():
    """The webview's conditional GETs (history, workspace tree) send If-None-Match;
    its preflight was rejected 400, so every cached re-fetch failed (2026-10-22)."""
    from fastapi.testclient import TestClient
    import main
    origin = next(o for o in main.cors_origins if o.startswith("tauri"))
    c = TestClient(main.app, base_url="http://127.0.0.1:18321")   # lifespan not run
    r = c.options("/api/workspace/tree", headers={
        "Origin": origin, "Access-Control-Request-Method": "GET",
        "Access-Control-Request-Headers": "if-none-match"})
    assert r.status_code == 200
    assert "if-none-match" in r.headers.get("access-control-allow-headers", "").lower()
