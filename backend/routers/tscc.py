"""What a chat's model is given: the data of the "What Swarm sees in this chat" panel
(docs/design/2026-12-29-what-swarm-sees.md).

- ``GET /api/chat/{session_id}/system-prompt``  — every part with its text
- ``GET /api/chat/{session_id}/recall``         — what was looked up for the message
- ``GET /api/chat/{session_id}/security-scan``  — passwords, keys and addresses in it

All three read what ``core.prompt_parts`` recorded when the parts were given; none builds a
prompt, runs a recall or touches the send path. A chat that has not run since the backend
started answers with an empty result, never a 404: that is a state, not an error. Secret
values are hidden in every text that leaves here (``core.prompt_scan``). A context file that was
written since it went into the chat is said to have changed (``prompt_parts.with_changes``).
"""

import logging
import re
from typing import Optional

from fastapi import APIRouter

from core import executors, prompt_parts, prompt_scan
from schemas.tscc import (
    PromptPart,
    RecallHit,
    RecallSnapshot,
    SecurityScanResult,
    SystemPromptMetadata,
)

logger = logging.getLogger(__name__)

tscc_router = APIRouter()

_DAY_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _metadata(session_id: str) -> Optional[dict]:
    from core import session_registry
    return session_registry.system_prompt_metadata.get(session_id)


@tscc_router.get("/chat/{session_id}/system-prompt", response_model=SystemPromptMetadata)
async def get_system_prompt(session_id: str):
    metadata = _metadata(session_id)
    if metadata is None:
        return SystemPromptMetadata()
    parts = list(metadata.get("parts") or [])

    def shown() -> list[PromptPart]:
        return [PromptPart(**{**p, "text": prompt_scan.mask(p.get("text") or "")})
                for p in prompt_parts.with_changes(parts)]
    return SystemPromptMetadata(**{**metadata, "parts": await executors.run_nav(shown),
                                   "degraded": prompt_scan.mask(metadata.get("degraded") or "")})


def _shown_hits(hits: list[dict], titles: dict[str, str]) -> list[RecallHit]:
    """The recorded *hits* as the panel lists them: a title, where it is from, a day and a
    file it can open. Reads the Library's mounts: off the event loop."""
    from core.recall_multi import is_repo_doc_source
    from routers.library_api import _normalize_hit_source, _resolve_mount_source, _text_mount_paths
    mounts = _text_mount_paths() if any(h["source"].startswith("mount:") for h in hits) else {}
    out: list[RecallHit] = []
    for h in hits:
        domain, source, heading = h["domain"], h["source"], h["heading"]
        folder, path = "", ""
        if domain == "session":
            kind, title = "chat", titles.get(h["session_id"], "")
        elif domain == "context_files":
            kind, title, path = "memory", heading, f".context/{source}"
        else:                       # the Library: recall for a chat asks nothing else
            folder = "repo" if is_repo_doc_source(source) else source.partition("/")[0] if "/" in source else ""
            kind = "log" if folder == "DailyActivity" else "doc"
            # a daily log's heading is "time | session | title"
            title = heading.rpartition(" | ")[2] if kind == "log" else heading
            title = title or source.rpartition("/")[2].rpartition(".")[0]
            path, mount = _resolve_mount_source(source, mounts)
            if not mount:
                path = _normalize_hit_source(domain, source)
            if path.startswith(("mount:", "bind:")):
                path = ""
        day = h["date"] or next(iter(_DAY_RE.findall(source)), "")
        out.append(RecallHit(kind=kind, title=prompt_scan.mask(title.strip()), folder=folder, date=day, path=path,
                             text=prompt_scan.mask(h["text"]), session_id=h["session_id"]))
    return out


@tscc_router.get("/chat/{session_id}/recall", response_model=RecallSnapshot)
async def get_recall(session_id: str):
    recall = prompt_parts.recall_of(_metadata(session_id))
    if recall is None:
        return RecallSnapshot()
    hits = recall.get("hits") or []
    titles: dict[str, str] = {}
    chats = sorted({h["session_id"] for h in hits if h["session_id"]})
    if chats:
        try:
            from core.session_manager import session_openings
            titles = {sid: o.title for sid, o in (await session_openings(chats)).items()}
        except Exception:  # noqa: BLE001 — a chat without its title is still listed
            logger.warning("titles of the chats a recall found not read", exc_info=True)
    keywords = await executors.run_nav(prompt_scan.mask_words, recall.get("keywords") or [],
                                       recall.get("message") or "")
    return RecallSnapshot(ran=True, keywords=keywords,
                          hits=await executors.run_nav(_shown_hits, hits, titles))


@tscc_router.get("/chat/{session_id}/security-scan", response_model=SecurityScanResult)
async def get_security_scan(session_id: str):
    parts = list((_metadata(session_id) or {}).get("parts") or [])
    if not parts:
        return SecurityScanResult()
    return SecurityScanResult(scanned=True, **await executors.run_nav(prompt_scan.scan, parts))
