"""Governance audit marker — "the default model or the bundled CLI changed, re-audit".

Instructions and mechanisms (gates, reminders, limits) made for an older model or an older
Claude Code CLI become dead weight or friction on a newer one: delete by default. The
one periodic trigger for the audit is a change of the DEFAULT model
(docs/design/2026-10-26-evolution-loop-admission.md §3.5) or of the CLI the Agent SDK
bundles, whose behaviour many mechanisms are built on. Per-tab / per-channel model
overrides are ignored: comparing them would flap between sessions.

State: ``<workspace>/.context/.governance_audit.json``
    {"baseline_model": "<model at first start>", "audited_model": "<model last audited>",
     "audited_cli": "<CLI version last audited, or the one first seen>"}

- ``record_baseline`` — daemon startup; writes ``baseline_model`` only when the file
  does not exist or cannot be read (a first install gets no hint; nothing has been audited, so it is
  never recorded as ``audited_model``), and ``audited_cli`` only when it is missing.
- ``audit_hint`` — pure read, for the system prompt's Governance Audit line. Never writes.
- ``record_audit`` — the s_context-hygiene audit, after the user approved its edits:
  ``python -m core.governance_audit mark``.
"""
from __future__ import annotations

import json
import logging
import os
import sys
import tempfile
from pathlib import Path

logger = logging.getLogger(__name__)

_STATE = Path(".context") / ".governance_audit.json"


def _path(workspace_dir: str | Path) -> Path:
    return Path(workspace_dir) / _STATE


def _read(workspace_dir: str | Path) -> dict | None:
    p = _path(workspace_dir)
    if not p.exists():
        return None
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _write(workspace_dir: str | Path, data: dict) -> None:
    p = _path(workspace_dir)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = tempfile.NamedTemporaryFile("w", dir=p.parent, suffix=".tmp", delete=False, encoding="utf-8")
    try:
        json.dump(data, tmp, indent=2)
        tmp.close()
        os.replace(tmp.name, p)
    except Exception:
        tmp.close()
        Path(tmp.name).unlink(missing_ok=True)
        raise


def bundled_cli() -> str | None:
    """The version of the Claude Code CLI the Agent SDK bundles, or None."""
    try:
        from claude_agent_sdk._cli_version import __cli_version__
    except Exception:  # noqa: BLE001 — a private module: gone means "unknown", no hint
        return None
    return __cli_version__


def record_baseline(workspace_dir: str | Path, default_model: str | None) -> bool:
    """Write ``baseline_model`` when no readable state exists yet, and ``audited_cli`` when
    the state has none. Returns True if ``baseline_model`` was written."""
    if not default_model:
        return False
    cli = bundled_cli()
    if _path(workspace_dir).exists():
        state = _read(workspace_dir)
        if state is not None:
            if cli and not state.get("audited_cli"):
                _write(workspace_dir, {**state, "audited_cli": cli})
            return False
        # An unreadable file would silence the hint forever: start over.
        logger.warning("governance audit state unreadable; rewriting the baseline")
    _write(workspace_dir, {"baseline_model": default_model, **({"audited_cli": cli} if cli else {})})
    return True


def audit_hint(workspace_dir: str | Path, default_model: str | None) -> str | None:
    """One briefing line when the default model differs from the last audited one (or,
    with no audit recorded, from the default model at first start), or the bundled CLI
    differs from the last audited one."""
    state = _read(workspace_dir)
    if not state:
        return None
    cli, seen = bundled_cli(), state.get("audited_cli")
    lines = [line for line in (
        _model_hint(state, default_model),
        cli and seen and cli != seen and (
            f"- The bundled Claude Code CLI changed from {seen} to {cli}. Run the mechanism part of "
            f"the audit (s_context-hygiene §7): the gates, reminders and limits built on how the "
            f"earlier one behaved."),
    ) if line]
    return "\n".join(lines) or None


def _model_hint(state: dict, default_model: str | None) -> str | None:
    if not default_model:
        return None
    audited, baseline = state.get("audited_model"), state.get("baseline_model")
    last = audited or baseline
    if not last or last == default_model:
        return None
    if not audited:
        return (
            f"- No prompt audit of the governance files is recorded; the default model was "
            f"{baseline} at first start and is now {default_model}. Run a prompt audit "
            f"(s_context-hygiene) for instructions written for the earlier model."
        )
    return (
        f"- Default model changed to {default_model}; the governance files were last "
        f"audited for {last}. Run a prompt audit (s_context-hygiene) for instructions "
        f"written for the older model."
    )


def record_audit(workspace_dir: str | Path, model: str) -> None:
    """Record that the governed files and mechanisms were audited (and the edits approved)
    for ``model`` and the CLI bundled now."""
    state = _read(workspace_dir) or {}
    state["audited_model"] = model
    if cli := bundled_cli():
        state["audited_cli"] = cli
    _write(workspace_dir, state)


def _main(argv: list[str]) -> int:
    if argv[:1] != ["mark"]:
        print("usage: python -m core.governance_audit mark [--model M] [--workspace DIR]", file=sys.stderr)
        return 2
    args = dict(zip(argv[1::2], argv[2::2]))
    if "--workspace" in args:
        workspace = Path(args["--workspace"])
    else:
        from core.project_registry import get_swarmws
        workspace = get_swarmws()
    model = args.get("--model")
    if not model:
        from core.app_config_manager import AppConfigManager
        mgr = AppConfigManager.instance()
        mgr.load()
        model = mgr.get("default_model")
    if not model:
        print("no default_model configured", file=sys.stderr)
        return 1
    record_audit(workspace, model)
    print(json.dumps({"ok": True, "audited_model": model, "path": str(_path(workspace))}))
    return 0


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
