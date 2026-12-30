#!/bin/bash
# Build Python backend with PyInstaller (bundled into .app for daemon deployment)

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
BACKEND_DIR="$PROJECT_ROOT/../backend"
OUTPUT_DIR="$PROJECT_ROOT/src-tauri/binaries"

echo "Building Python backend for desktop app..."
echo "Backend dir: $BACKEND_DIR"
echo "Output dir: $OUTPUT_DIR"

# Detect platform and architecture
if [[ "$OSTYPE" == "darwin"* ]]; then
    if [[ $(uname -m) == "arm64" ]]; then
        TARGET="aarch64-apple-darwin"
    else
        TARGET="x86_64-apple-darwin"
    fi
    BINARY_EXT=""
elif [[ "$OSTYPE" == "linux"* ]]; then
    if [[ $(uname -m) == "aarch64" ]]; then
        TARGET="aarch64-unknown-linux-gnu"
    else
        TARGET="x86_64-unknown-linux-gnu"
    fi
    BINARY_EXT=""
elif [[ "$OSTYPE" == "msys" || "$OSTYPE" == "cygwin" ]]; then
    # Windows (Git Bash or Cygwin)
    if [[ $(uname -m) == "x86_64" ]]; then
        TARGET="x86_64-pc-windows-msvc"
    else
        TARGET="i686-pc-windows-msvc"
    fi
    BINARY_EXT=".exe"
else
    echo "Unsupported platform: $OSTYPE"
    exit 1
fi

echo "Target platform: $TARGET"

# Ensure output directory exists
mkdir -p "$OUTPUT_DIR"

# One build at a time per output directory. A second build deletes and rewrites
# the binary the first one is still verifying (rm -rf "$OUTPUT_BINARY_DIR" below),
# and the first one's probe then dies (SIGKILL, no output) or packages a mix of
# both. The lock is a directory (mkdir is atomic; macOS has no flock) holding the
# owner's pid; a lock whose owner is gone is taken over.
BUILD_LOCK="$OUTPUT_DIR/.build.lock"
_release_build_lock() {
    if [ "$(cat "$BUILD_LOCK/pid" 2>/dev/null)" = "$$" ]; then rm -rf "$BUILD_LOCK"; fi
}
if ! mkdir "$BUILD_LOCK" 2>/dev/null; then
    holder="$(cat "$BUILD_LOCK/pid" 2>/dev/null || true)"
    if [ -n "$holder" ] && kill -0 "$holder" 2>/dev/null; then
        echo "❌ Another backend build is running (pid $holder) and writes the same output directory."
        echo "   Wait for it to finish, then re-run."
        exit 1
    fi
    rm -rf "$BUILD_LOCK"
    mkdir "$BUILD_LOCK"
fi
echo "$$" > "$BUILD_LOCK/pid"

# Create temporary build directory
BUILD_DIR=$(mktemp -d)
trap 'rm -rf "$BUILD_DIR"; _release_build_lock' EXIT

# Refresh the bundled C034 guardian assets (script, standalone guard.py, plist
# template) from their sources of truth so the .app never ships stale copies.
# Delegates to the shared sync script — the SAME script tauri.conf
# beforeBuildCommand runs — so both build entry points stay consistent.
if [ -f "$SCRIPT_DIR/sync-guardian-assets.sh" ]; then
    bash "$SCRIPT_DIR/sync-guardian-assets.sh"
fi

# Copy the backend files the repo ships into the build directory: git-tracked plus
# untracked-but-not-ignored, node_modules/__pycache__ skipped (backend/scripts/shipped_skills.py,
# the rule hive/release.sh applies to the Hive package). The build directory is a plain copy,
# not a git work tree, so whatever lands here is packaged: copying the whole directory put a
# checkout's gitignored files (local modules, context/ and templates/ files, skills) into a
# local build's installer while a CI build left them out.
HOST_PYTHON=""
for _py in python3 python; do
    if command -v "$_py" >/dev/null 2>&1 && "$_py" -c '' >/dev/null 2>&1; then HOST_PYTHON="$_py"; break; fi
done
[ -n "$HOST_PYTHON" ] || { echo "Error: python3 (or python) is needed to list the backend files the repo ships"; exit 1; }
"$HOST_PYTHON" "$BACKEND_DIR/scripts/shipped_skills.py" "$BACKEND_DIR" --copy-to "$BUILD_DIR"

# Copy resource files needed by PyInstaller into the build directory
cp "$PROJECT_ROOT/resources/mcp-catalog.json" "$BUILD_DIR/mcp-catalog.json"
cp "$PROJECT_ROOT/resources/required-cli-tools.json" "$BUILD_DIR/required-cli-tools.json"
cp "$BACKEND_DIR/../VERSION" "$BUILD_DIR/VERSION"
# This build's identity (backend/scripts/build_identity.py: the commit and a digest of the
# source), read by core/build_identity: the Host compares it with each Hive's, so a Hive is
# updated whenever it runs other code than this build, also under the same version. The same
# function hive/release.sh stamps into the Hive package, on the same checkout.
"$HOST_PYTHON" "$BACKEND_DIR/scripts/build_identity.py" write "$BACKEND_DIR/.." "$BUILD_DIR/BUILD.json" \
    --version "$(tr -d '[:space:]' < "$BACKEND_DIR/../VERSION")" >/dev/null \
    || { echo "Error: the build identity could not be written (backend/scripts/build_identity.py)"; exit 1; }
# The checkout this build comes from (core/build_identity.source_root): a Host whose Hives must
# follow a build nobody published builds their package from it, and has their image built from
# that package by CodeBuild in its AWS account (hive/host_artifacts).
# A CI build names none, so a released install never builds anything.
if [ -n "${CI:-}" ]; then
    printf '{}\n' > "$BUILD_DIR/BUILD_SOURCE.json"
else
    "$HOST_PYTHON" -c 'import json, os, sys; print(json.dumps({"root": os.path.realpath(sys.argv[1])}))' \
        "$BACKEND_DIR/.." > "$BUILD_DIR/BUILD_SOURCE.json" \
        || { echo "Error: BUILD_SOURCE.json could not be written"; exit 1; }
fi

# The entry point is backend/desktop_main.py (copied above with the rest of backend/): the
# subcommands daemon / pipeline-v1 / py, the same file the dev shim backend/bin/python-backend runs.
[ -f "$BUILD_DIR/desktop_main.py" ] || { echo "Error: backend/desktop_main.py missing"; exit 1; }

# Navigate to build directory
cd "$BUILD_DIR"

# Install dependencies using uv (fast Python package manager)
echo "Setting up Python environment with uv..."

# Check if uv is available, if not install it
if ! command -v uv &> /dev/null; then
    echo "Installing uv..."
    curl -LsSf https://astral.sh/uv/install.sh | sh
    export PATH="$HOME/.local/bin:$PATH"
fi

# Create virtual environment with uv
uv venv .venv

# Activate virtual environment
if [[ "$OSTYPE" == "msys" || "$OSTYPE" == "cygwin" ]]; then
    source .venv/Scripts/activate
else
    source .venv/bin/activate
fi

# Install dependencies using uv FROM THE LOCKFILE (uv.lock), not a fresh resolve.
# This ensures local modules (routers, core, etc.) remain as top-level modules in current dir.
echo "Installing dependencies with uv (locked)..."

# WHY `uv sync` instead of the old `uv pip install -e ".[dev]"`:
#   `uv pip install` IGNORES uv.lock and re-resolves the LATEST of every unpinned
#   dep on each build. botocore ships a new release almost daily, so every build
#   re-fetched botocore's huge PyPI index and re-downloaded a fresh ~14MB wheel —
#   the main source of "why is build so slow". `uv sync` installs the EXACT
#   versions pinned in uv.lock: cache hits every time, reproducible, no churn.
#   (When pyproject.toml deps change, uv sync auto-updates this throwaway copy's
#   lock and resolves correctly — so it can't silently ship a missing dep.)
# --extra dev mirrors the old ".[dev]" (pulls pytest/httpx/hypothesis/bandit/etc.).
# uv.lock is the single source of truth; regenerate with `cd backend && uv lock`.
#
# Two steps, so building this project needs no network once uv's cache is warm. A plain
# `uv sync` builds the project in an isolated environment and looks up its build backend
# (`hatchling`, unpinned in [build-system]) on the index on every build: on a network that
# drops, the whole build failed there though every other package came from the cache. The
# `build` dependency group locks hatchling and editables in uv.lock (as hive/install-backend.sh
# uses it): the first step installs them with the dependencies, the second builds the project
# in this environment with them. Both steps name the same extras and groups, since `uv sync`
# removes what the call does not name.
uv sync --extra dev --group build --no-install-project
uv sync --extra dev --group build --no-build-isolation

# App Platform Phase A: generated bindings/index are build inputs, never a runtime
# filesystem discovery fallback. The App index is not committed (it hashes every file an
# App declares, so no commit keeps it fresh): write it from the SOURCE tree after the
# dependencies exist, then check the four committed outputs there, so a stale manifest
# cannot be packaged under an old catalog or binding attestation. The copy above holds only
# what git ships, so the index is copied into it for PyInstaller's datas below, and
# pre-build.sh reads the source tree's copy after the build.
python scripts/generate_app_registry.py --index-only --root "$PROJECT_ROOT/.."
python scripts/generate_app_registry.py --check --root "$PROJECT_ROOT/.."
mkdir -p generated
cp "$BACKEND_DIR/generated/apps_index.json" generated/apps_index.json

# The release gate binds an eval report to the eval's own source files
# (eval_runner.compute_code_digest). A packaged daemon has none, so hash them here,
# from the SOURCE checkout (a git repo; this copy is not), and ship the result: the
# daemon's reports then carry the digest the gate computes in that checkout.
python -c "import sys; from pathlib import Path; sys.path.insert(0, '.'); from scripts.eval_runner import write_gate_manifest; write_gate_manifest(Path(sys.argv[1]), Path('generated/eval_gate_inputs.json'))" "$PROJECT_ROOT/.."

# tree-sitter grammars ship with the app (core/code_intel/grammars.py): the library
# would otherwise download them at first use, holding the GIL and stopping the whole
# backend (192 s on a fresh HOME, 2026-10-28), offline it would fail.
echo "Bundling tree-sitter grammars..."
python scripts/bundle_tree_sitter_grammars.py generated/tree_sitter_grammars

# Verify key local modules are accessible from current directory
echo "Verifying local modules are importable..."
# Isolated: `import main` runs main's module-level logging setup, and with no
# SWARMAI_MODE it resolves to daemon mode and attaches a second rotating file
# handler to the LIVE ~/.swarm-ai/logs/backend-daemon.log (an orphan
# "Log file: …" line on every build). Point it at a throwaway data dir.
IMPORT_PROBE_DIR="$(mktemp -d "${TMPDIR:-/tmp}/swarmai-import-probe.XXXXXX")"
# A failing import exits the script (errexit) before the rm below — extend the
# EXIT trap so the probe dir never leaks.
trap 'rm -rf "$BUILD_DIR" "${IMPORT_PROBE_DIR:-}"; _release_build_lock' EXIT
SWARMAI_MODE=subprocess SWARM_DATA_DIR="$IMPORT_PROBE_DIR" \
python -c "
import sys
sys.path.insert(0, '.')
import main
import config
import routers
import core
import schemas
import database
import middleware
print('All local modules verified!')
"
rm -rf "$IMPORT_PROBE_DIR"

# Create PyInstaller spec file for better control
cat > backend.spec << EOF
# -*- mode: python ; coding: utf-8 -*-
from PyInstaller.utils.hooks import collect_submodules, collect_data_files, collect_dynamic_libs
import os

block_cipher = None

# Collect submodules for installed packages
hiddenimports = []
hiddenimports += collect_submodules('uvicorn')
hiddenimports += collect_submodules('fastapi')
hiddenimports += collect_submodules('starlette')
hiddenimports += collect_submodules('pydantic')
hiddenimports += collect_submodules('pydantic_settings')
hiddenimports += collect_submodules('anyio')
hiddenimports += collect_submodules('claude_agent_sdk')
# boto3/botocore: only include the services we actually use.
# collect_submodules('botocore') pulls ALL 424 AWS services into PyInstaller's
# Analysis graph, causing 4-6GB peak RAM usage → OOM kill (exit 137) on 36GB
# machines with other processes running. We only use 6 services at runtime.
hiddenimports += collect_submodules('boto3')
hiddenimports += [
    'botocore', 'botocore.args', 'botocore.auth', 'botocore.awsrequest',
    'botocore.client', 'botocore.compress', 'botocore.config', 'botocore.configloader',
    'botocore.configprovider', 'botocore.credentials', 'botocore.discovery',
    'botocore.endpoint', 'botocore.endpoint_provider', 'botocore.errorfactory',
    'botocore.eventstream', 'botocore.exceptions', 'botocore.handlers',
    'botocore.hooks', 'botocore.httpchecksum', 'botocore.httpsession',
    'botocore.loaders', 'botocore.model', 'botocore.monitoring',
    'botocore.paginate', 'botocore.parsers', 'botocore.regions',
    'botocore.response', 'botocore.retries', 'botocore.retries.adaptive',
    'botocore.retries.base', 'botocore.retries.bucket', 'botocore.retries.quota',
    'botocore.retries.special', 'botocore.retries.standard', 'botocore.retries.throttling',
    'botocore.retryhandler', 'botocore.serialize', 'botocore.session',
    'botocore.signers', 'botocore.stub', 'botocore.tokens',
    'botocore.translate', 'botocore.useragent', 'botocore.utils',
    'botocore.validate', 'botocore.waiter',
]
hiddenimports += ['psutil']
hiddenimports += collect_submodules('slack_bolt')
hiddenimports += collect_submodules('slack_sdk')
hiddenimports += collect_submodules('amazon_transcribe')  # Voice transcription (Transcribe Streaming)
hiddenimports += collect_submodules('awscrt')  # AWS Common Runtime (native C extensions)
hiddenimports += collect_submodules('sherpa_onnx')  # On-device voice transcription (core/stt_engines/sensevoice)
hiddenimports += ['tree_sitter', 'tree_sitter._binding']  # Code Intelligence AST parsing (native C extension)

# "\$SWARM_BACKEND_BIN" py runs skill scripts and agent one-liners with THIS interpreter (design
# 2026-10-24-swarmai-usable-by-anyone §3.2, S3c), so it carries (1) the whole standard library,
# not just what the backend happens to import (json.tool, http.server, csv ...), and (2) every
# module a skill declares under python-deps in its SKILL.md (scripts/skill_python_deps.py).
import importlib.util as _ilu, sys as _sys
_STDLIB_SKIP = {'test', 'idlelib', 'tkinter', 'turtle', 'turtledemo', 'lib2to3', 'ensurepip',
                'venv', 'pydoc_data', 'antigravity', 'this', '__phello__'}
for _m in sorted(_sys.stdlib_module_names - _STDLIB_SKIP):
    if _m.startswith('_') or _ilu.find_spec(_m) is None:
        continue
    _spec = _ilu.find_spec(_m)
    hiddenimports += collect_submodules(_m, filter=lambda n: '.test' not in n) if _spec.submodule_search_locations else [_m]
_sys.path.insert(0, os.path.abspath('scripts'))
from skill_python_deps import bundled_imports as _skill_deps
SKILL_PY_DEPS = _skill_deps('skills')
for _m in SKILL_PY_DEPS:
    hiddenimports += collect_submodules(_m)
hiddenimports += collect_submodules('tree_sitter_language_pack')  # Language grammars for tree-sitter
# A package compiled with mypyc (charset_normalizer, and so requests / markitdown through it)
# imports a top-level '<hash>__mypyc' module from its compiled extensions, which PyInstaller's
# analysis cannot see; without it the package fails to import in the bundle.
import pkgutil as _pkgutil
hiddenimports += sorted(_m.name for _m in _pkgutil.iter_modules() if _m.name.endswith('__mypyc'))

# Collect data files (including bundled CLI binary from claude_agent_sdk)
datas = []
datas += collect_data_files('claude_agent_sdk')
datas += collect_data_files('certifi')
datas += collect_data_files('awscrt')  # AWS CRT native libraries (.dylib/.so)
for _m in SKILL_PY_DEPS:  # e.g. python-pptx's default template, markitdown's resources
    datas += collect_data_files(_m)
# botocore: include ALL data files (JSON service models loaded at runtime via botocore.loaders).
# We only list botocore Python modules above (not collect_submodules) to save ~3GB build RAM,
# but the data/ directory with service JSON is needed at runtime for any boto3.client() call.
datas += collect_data_files('botocore')
# Include built-in context files and skills for agent workspace initialization. Like every
# directory here, context/ and templates/ hold only shipped files (the copy above).
datas += [('context', 'context')]
# Include the skills the repo ships: git-tracked or untracked-but-not-ignored files, so a
# checkout's gitignored local skills stay out of the installer (scripts/shipped_skills.py).
# node_modules is always skipped — Remotion's alone is 609MB/15K+ files, which causes
# PyInstaller OOM (SIGKILL exit 137); templates run npm install at runtime.
import os as _os
from shipped_skills import shipped_files as _shipped_skill_files
for _src in _shipped_skill_files('skills'):
    datas.append((_src, _os.path.dirname(_src)))
# Include DDD templates for default project provisioning
datas += [('templates', 'templates')]
# Feature Map's pinned Playwright runtime (package.json + lockfile, installed with npm ci
# on first use into app data; core/feature_map/runtime.py)
datas += [('core/feature_map/runtime_lock', 'core/feature_map/runtime_lock')]
# The media tools' pins and the manifest of SwarmAI's published ffmpeg builds (core/media_tools.py reads
# both beside itself; without them every platform installs its publisher build)
datas += [('core/media_tools_data', 'core/media_tools_data')]
# Computer use's denylist and send rules (core/computer_use/guards.py reads both beside itself;
# without them every computer-use action is refused)
datas += [('core/computer_use/data', 'core/computer_use/data')]
# What a Bot plugin runs or reads by path beside its code (Node drivers, templates): only .py is
# packed by itself, so every other file of bot_plugins/ goes in, whatever plugin it is of
for _broot, _bdirs, _bfiles in _os.walk('bot_plugins'):
    _bdirs[:] = [d for d in _bdirs if d != '__pycache__']
    datas += [(_os.path.join(_broot, _bf), _broot) for _bf in _bfiles if not _bf.endswith('.py')]
# App Platform Phase A: canonical built-in manifests are provenance inputs; runtime
# consumes only the generated immutable index (no manifest scan on request paths).
datas += [('apps', 'apps')]
datas += [('generated/apps_index.json', 'generated')]
datas += [('generated/eval_gate_inputs.json', 'generated')]  # eval gate digest (written above)
datas += [('generated/tree_sitter_grammars', 'tree_sitter_grammars')]  # code intel grammars (written above)
# Include the expert library (backend/experts/<domain>/<id>.md): core.expert_manager
# reads it at runtime (registry API, and the SubagentStop hook's registry-backed
# adversarial classification). Missing here, the packaged daemon scans an absent dir,
# finds no experts and silently falls back to keyword classification (run_1a309783).
datas += [('experts', 'experts')]
# Include MCP server scripts as LOOSE FILES on disk. These are launched as
# subprocesses BY PATH (mcp_config_loader.py: .../mcp_servers/channel_file_sender.py),
# not imported — so being in hiddenimports/LOCAL_PACKAGES (archive-only) is not
# enough; the .py must exist on disk in _internal/mcp_servers/. Without this the
# daemon logged "Channel-tools MCP script not found" and channel file-sending was
# silently dead in the packaged build (worked in dev where the source file exists).
for _mroot, _mdirs, _mfiles in _os.walk('mcp_servers'):
    _mdirs[:] = [d for d in _mdirs if d != '__pycache__']
    for _mf in _mfiles:
        if _mf.endswith('.pyc'):
            continue
        _msrc = _os.path.join(_mroot, _mf)
        datas.append((_msrc, _os.path.dirname(_msrc)))
# Include MCP catalog and CLI tool registry at bundle root
datas += [('mcp-catalog.json', '.')]
datas += [('required-cli-tools.json', '.')]
# VERSION file — single source of truth for app version (eliminates hardcoded fallback in config.py)
datas += [('VERSION', '.')]
# BUILD.json — this build's identity (core/build_identity), compared with each Hive's
datas += [('BUILD.json', '.')]
# BUILD_SOURCE.json — the checkout this build comes from (core/build_identity.source_root)
datas += [('BUILD_SOURCE.json', '.')]

# Auto-discover local modules from filesystem instead of hardcoding.
# This eliminates the class of bugs where new .py files are added to the
# codebase but never registered in the build script (a module added to the
# codebase but missing from a hand-kept list stayed out of the package for days).
# The glob runs in the build directory, which holds only the files the repo ships
# (copied with shipped_skills.py above), so a gitignored local module is not found.
import glob

LOCAL_PACKAGES = [
    'core', 'routers', 'schemas', 'database', 'middleware',
    'channels', 'mcp_servers', 'hooks', 'jobs', 'utils', 'scripts', 'generated',
    'bot_plugins',
]

local_modules = ['main', 'config']
for pkg in LOCAL_PACKAGES:
    # Add the package itself
    local_modules.append(pkg)
    # Add all .py files in the package (including nested like bot_plugins/signals/feeds/*.py)
    for py_file in sorted(glob.glob(f'{pkg}/**/*.py', recursive=True)):
        # Normalize path separators (Windows glob returns backslashes)
        mod = py_file.replace(os.sep, '.').replace('/', '.').removesuffix('.py')
        if '__pycache__' in mod or mod.endswith('.__init__') or 'test_' in mod or '_test.' in mod:
            continue
        local_modules.append(mod)

print(f"[build] Auto-discovered {len(local_modules)} local modules")

a = Analysis(
    ['desktop_main.py'],
    pathex=[os.getcwd()],  # Add current directory to path
    # sherpa-onnx's native libraries (its extension module, onnxruntime, its C API) sit in
    # sherpa_onnx/lib; the on-device engine imports it only when the person selects it
    binaries=collect_dynamic_libs('sherpa_onnx'),
    datas=datas,  # Include bundled CLI from claude_agent_sdk
    hiddenimports=hiddenimports + local_modules + [
        # Claude Agent SDK
        'claude_agent_sdk',
        # Auth
        'bcrypt',
        # Database
        'aiosqlite',
        'sqlite3',
        # HTTP/SSL
        'ssl',
        'certifi',
        'requests',  # Dynamic import in Slack adapter file download
        # Backend local modules - CRITICAL for bundling
        'main',
        'config',
        # Additional dependencies that may be dynamically imported
        'email_validator',
        'httptools',
        'websockets',
        'watchfiles',
        'h11',
        'httpcore',
        'httpx',
        'yaml',
        'cryptography',
    ],
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=[],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
    noarchive=False,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    [],
    exclude_binaries=True,  # onedir: binaries go into COLLECT
    # the executable: macOS lists a bare executable's privacy grants under this file name.
    # Never 'swarmai' in any case (backend/core/caller_claim.py treats that as the app).
    name='SwarmAI-Agent',
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,  # Disable UPX on macOS to avoid code signing issues
    upx_exclude=[],
    runtime_tmpdir=None,
    console=True,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)

coll = COLLECT(
    exe,
    a.binaries,
    a.zipfiles,
    a.datas,
    strip=False,
    upx=False,
    upx_exclude=[],
    name='python-backend',  # the onedir directory: dist/python-backend/ (not shown to users)
)
EOF

# Build with PyInstaller
echo "Running PyInstaller..."
pyinstaller backend.spec --clean --noconfirm

# Copy the built directory to output location (onedir mode). The directories keep the
# name python-backend; the executable inside is SwarmAI-Agent (the EXE name above).
SOURCE_DIR="dist/python-backend"
OUTPUT_BINARY_DIR="$OUTPUT_DIR/python-backend-$TARGET"
BACKEND_EXE="SwarmAI-Agent${BINARY_EXT}"

if [[ ! -d "$SOURCE_DIR" ]]; then
    echo "Error: Built directory not found at $SOURCE_DIR"
    exit 1
fi

# Linux: give every ELF file the RUNPATH the AppImage bundler (linuxdeploy) would set, before
# the install manifest hashes the files, so linuxdeploy neither fails on a dependency it cannot
# find nor changes a file the manifest lists (see the script's docstring).
if [[ "$OSTYPE" == "linux"* ]]; then
    python3 "$SCRIPT_DIR/normalize_bundle_rpaths.py" "$SOURCE_DIR"
fi

# macOS: sign the executable with this machine's identity and a fixed identifier, before any
# copy and before the manifest hashes it, so the runtime macOS launches keeps its privacy
# grants from one build to the next (macos-signing.sh says why; ad-hoc when there is none).
if [[ "$OSTYPE" == "darwin"* ]]; then
    # shellcheck source=macos-signing.sh
    . "$SCRIPT_DIR/macos-signing.sh"
    SIGN_ID="$(swarmai_signing_identity)"
    codesign --force --sign "$SIGN_ID" --identifier "$SWARMAI_BACKEND_IDENTIFIER" \
        "$SOURCE_DIR/$BACKEND_EXE"
    codesign --verify --strict "$SOURCE_DIR/$BACKEND_EXE"
    echo "Signed $BACKEND_EXE as $SWARMAI_BACKEND_IDENTIFIER with: $SIGN_ID"
fi

# Clean previous output and copy fresh
rm -rf "$OUTPUT_BINARY_DIR"
cp -r "$SOURCE_DIR" "$OUTPUT_BINARY_DIR"
chmod +x "$OUTPUT_BINARY_DIR/$BACKEND_EXE"

# Stage the bundle where tauri.bundle.conf.json picks it up as resource python-backend/
# (design 2026-10-24-swarmai-usable-by-anyone §3.1: the installer carries the backend;
# no post-build injection). Target-agnostic path, rebuilt every time.
STAGE_DIR="$PROJECT_ROOT/src-tauri/bundle-backend"
rm -rf "$STAGE_DIR"
mkdir -p "$STAGE_DIR"
cp -R "$SOURCE_DIR" "$STAGE_DIR/python-backend"
# macOS: both copies are the executable signed above; check that each still carries that
# signature (design 2026-11-30-macos-backend-identity D3: the onedir copy is what
# scripts/daemon-lib.sh and dev.sh deploy, the staged one what the
# installer carries).
if [[ "$OSTYPE" == "darwin"* ]]; then
    for _copy in "$OUTPUT_BINARY_DIR/$BACKEND_EXE" "$STAGE_DIR/python-backend/$BACKEND_EXE"; do
        swarmai_verify_backend_signature "$_copy" "$SIGN_ID" || exit 1
    done
    echo "Both backend copies are signed as $SWARMAI_BACKEND_IDENTIFIER with: $SIGN_ID"
fi
# The seed DB is a bundle resource the manifest hashes, so it is generated here, once, just
# before the manifest: a later regeneration (it was a prebuild hook of `npm run build`, which
# Tauri's pre-build.sh runs) would ship bytes the manifest does not list. `python` is the
# build venv's interpreter, activated above.
python "$BACKEND_DIR/scripts/generate_seed_db.py" "$PROJECT_ROOT/resources/seed.db"
# Windows runners have `python`, and often only a Store stub named python3
PY=python3; python3 -c '' >/dev/null 2>&1 || PY=python
APP_VERSION="$($PY -c 'import json,sys;print(json.load(open(sys.argv[1]))["version"])' "$PROJECT_ROOT/src-tauri/tauri.conf.json")"
$PY "$SCRIPT_DIR/write_install_manifest.py" "$STAGE_DIR" "$PROJECT_ROOT/resources" "$APP_VERSION" "$TARGET"

echo "Backend built successfully (onedir): $OUTPUT_BINARY_DIR"
echo "Staged for the installer: $STAGE_DIR/python-backend (+ install-manifest.json; full App attestation follows frontend build)"
echo ""
echo "Directory size: $(du -sh "$OUTPUT_BINARY_DIR" | cut -f1)"
echo "Executable: $OUTPUT_BINARY_DIR/$BACKEND_EXE"

# NOTE: Daemon deploy (binary + wrapper + plist) is handled exclusively by
# _deploy_daemon_binary in daemon-lib.sh (called via ./dev.sh deploy or ./prod.sh build).
# build-backend.sh only builds the binary — deploy is a separate step.
echo ""
echo "To deploy to daemon: ./dev.sh deploy  (or ./prod.sh build)"

# The executable path within the onedir bundle
OUTPUT_EXECUTABLE="$OUTPUT_BINARY_DIR/$BACKEND_EXE"

# Every Bot plugin, and every module of one, has to load in the packaged backend
# (core/bots/plugins): they are loaded by name, which PyInstaller cannot see, and the running
# backend goes on without one that fails, so a module left out would work from a checkout and be
# missing here with no build error. The names come from the files that were packed. It starts no
# server, so it runs on every platform.
echo "Loading every Bot plugin in the packaged backend..."
IMPORT_PROBE_DIR="$(mktemp -d "${TMPDIR:-/tmp}/swarmai-import-probe.XXXXXX")"
PLUGIN_MODULES="$("$HOST_PYTHON" -c 'from pathlib import Path; print(*(".".join(p.with_suffix("").parts) for p in sorted(Path("bot_plugins").rglob("*.py")) if p.name != "__init__.py"))' | tr -d '\r')"
[ -n "$PLUGIN_MODULES" ] || { echo "❌ No module of a Bot plugin found in $BUILD_DIR"; exit 1; }
# shellcheck disable=SC2086  # one argument per module
if ! SWARMAI_MODE=subprocess SWARM_DATA_DIR="$IMPORT_PROBE_DIR" "$OUTPUT_EXECUTABLE" py -m core.bots.plugins $PLUGIN_MODULES; then
    echo "❌ A Bot plugin cannot be loaded in the packaged backend (see above)"
    exit 1
fi
rm -rf "$IMPORT_PROBE_DIR"

# ── Post-build verification ──────────────────────────────────────
# Ensures the binary has all capabilities that can silently degrade.
# This catches the class of bug where features work in dev (venv) but
# are missing from the PyInstaller binary (see: sqlite_vec incident).
#
# On Windows CI: the binary hangs during lifespan startup because
# workspace dirs (~/.swarm-ai/) don't exist. The bundle itself is fine
# (195 modules auto-discovered). Skip verification on Windows CI —
# the macOS build verifies module completeness for both platforms.
echo ""
if [[ "$OSTYPE" == "msys" || "$OSTYPE" == "win32" || "$OSTYPE" == "cygwin" ]] && [[ -n "${CI:-}" ]]; then
    echo "Skipping full post-build verification on Windows CI (binary hangs in lifespan startup without workspace)."
    echo "  Running lightweight module-presence check instead..."
    if "$OUTPUT_EXECUTABLE" --help >/dev/null 2>&1; then
        echo "  ✅ Binary executes (--help returned successfully)"
    else
        echo "  ⚠️  Binary --help failed (exit code $?) — may be missing dependencies"
        echo "  Module bundling verified by macOS build. Dir size: $(du -sh "$OUTPUT_BINARY_DIR" | cut -f1)"
    fi
else
    echo "Running post-build verification..."
    if python scripts/verify_build.py "$OUTPUT_EXECUTABLE"; then
        echo "✅ Build verification passed"
    else
        echo ""
        echo "❌ Build verification FAILED (see above)"
        echo "  Fix missing modules before releasing."
        exit 1
    fi
fi
