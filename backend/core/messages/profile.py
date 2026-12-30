"""The person's profile as the message layer's model calls are given it.

Public: ``user_profile``.
"""
from __future__ import annotations

import logging

logger = logging.getLogger(__name__)

_LANGUAGES = {"zh": "Chinese (简体中文)", "en": "English"}


def _app_language() -> str:
    try:
        from core.app_config_manager import AppConfigManager
        return _LANGUAGES.get(str(AppConfigManager.instance().get("ui_language") or ""), "")
    except Exception as exc:  # noqa: BLE001 — no setting: the profile's language
        logger.debug("inbox: ui_language unreadable (%s)", type(exc).__name__)
        return ""


def user_profile() -> str:
    """The person's profile (USER.md) as triage and trend context, after the language
    they use the app in when the app has said it (``ui_language``): the Inbox's own
    sentences (the reason line, trend titles) are written in that language. Measured: a
    profile written in English made every reason English for a person using the app in
    Chinese. Blocking: a file read."""
    language = _app_language()
    head = f"App language: {language}\n\n" if language else ""
    try:
        from core.project_registry import get_swarmws
        path = get_swarmws() / ".context" / "USER.md"
        return head + (path.read_text(encoding="utf-8")[:3000] if path.is_file() else "")
    except Exception as exc:  # noqa: BLE001 — no profile: triage without it
        logger.debug("inbox: USER.md unreadable (%s)", type(exc).__name__)
        return head
