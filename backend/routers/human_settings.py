"""GET /api/human-settings: the standing decisions only the person makes, with their
current value and how to change them, and the ship grant most repositories follow
(core/human_settings; design
Projects/SwarmAI/2-understanding/knowledge/designs/2026-12-14-human-settings.md, part B,
narrowed on 2026-12-16 to the person's decisions only).

Read only: nothing here writes. Each setting names the existing write route that changes
it, and those routes keep refusing every caller but the person. Agents may read it; a
non-owner channel session may not (it names the person's Hives and AWS account:
middleware/caller_identity ``OWNER_ONLY_PREFIXES``).
"""
from fastapi import APIRouter

router = APIRouter(prefix="/api/human-settings", tags=["human-settings"])


@router.get("")
async def human_settings() -> dict:
    """``{"groups", "settings", "problems", "rules"}`` (core/human_settings ``collect``)."""
    from core.human_settings import collect
    return await collect()
