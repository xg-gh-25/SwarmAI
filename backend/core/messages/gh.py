"""One run of the GitHub CLI, for whoever reads or writes GitHub with the person's own login: the
notifications and replies of GitHub Community, and the review source of the review Bots.

Without a shell, a body on stdin only. Which path may be asked is the caller's to check.

Public: ``Runner``, ``run_gh``.
"""
from __future__ import annotations

import asyncio
import os
from typing import Awaitable, Callable, Optional

from core import process_group
from core.messages.sources.base import SourceAuthError
from core.messages.sources.common import source_text

# (rc, stdout, stderr) of one gh invocation
Runner = Callable[[list[str], Optional[bytes], float], Awaitable[tuple[int, bytes, bytes]]]


async def run_gh(argv: list[str], stdin: Optional[bytes], timeout: float) -> tuple[int, bytes, bytes]:
    env = {**os.environ, "GH_PROMPT_DISABLED": "1", "GH_NO_UPDATE_NOTIFIER": "1", "NO_COLOR": "1"}
    # its own process group (core/process_group): the timeout, a cancelled pull and the
    # daemon's shutdown end gh and anything it started
    try:
        rc, out, err = await process_group.run_async(
            *argv,
            input=stdin,
            timeout=timeout,
            grace=0,
            stdin=asyncio.subprocess.PIPE if stdin is not None else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
            env=env,
        )
    except FileNotFoundError as exc:
        raise SourceAuthError("the GitHub CLI (gh) is not installed", fix=source_text("gh_install")) from exc
    return rc or 0, out, err
