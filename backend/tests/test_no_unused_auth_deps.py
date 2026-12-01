"""PyJWT and slowapi served the JWT routes and ``middleware/rate_limit.py``, both deleted
with trust boundary step 2 (the caller credential replaced them). Nothing imports them, so
the backend does not list them, the lock does not pin them for that reason, and the
packaged build does not collect them."""
import re
import tomllib
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
REPO = BACKEND.parent
_IMPORT = re.compile(r"^\s*(?:import\s+(jwt|slowapi)\b|from\s+(jwt|slowapi)(?:\.|\s+import\b))", re.M)


def _sources():
    skip = {".venv", "node_modules", "__pycache__", "build", "dist"}
    for path in BACKEND.rglob("*.py"):
        if not skip.intersection(path.relative_to(BACKEND).parts):
            yield path


def test_jwt_and_slowapi_are_neither_imported_nor_listed():
    importers = [str(p.relative_to(REPO)) for p in _sources()
                 if _IMPORT.search(p.read_text(encoding="utf-8", errors="replace"))]
    assert importers == []
    project = tomllib.loads((BACKEND / "pyproject.toml").read_text())["project"]
    listed = [d for d in project.get("dependencies", [])
              + [d for extra in project.get("optional-dependencies", {}).values() for d in extra]]
    names = {re.split(r"[\s<>=!~\[;]", d, 1)[0].lower() for d in listed}
    assert not names & {"pyjwt", "slowapi"}
    lock = (BACKEND / "uv.lock").read_text()
    assert 'name = "slowapi"' not in lock
    # PyJWT may stay in the lock only as another package's dependency, never as ours
    start = lock.index('[[package]]\nname = "swarmai-backend"')
    end = lock.find("\n[[package]]", start + 1)
    root = lock[start:end if end != -1 else None]
    assert '{ name = "pyjwt"' not in root and '{ name = "slowapi"' not in root
    build = (REPO / "desktop" / "scripts" / "build-backend.sh").read_text()
    assert "slowapi" not in build and "'jwt'" not in build
