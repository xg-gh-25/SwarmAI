"""Mask credentials in a tool's output where it is produced, before anything stores it.

A tool's output goes from the CLI to three places at once: the model's context, the
CLI's own session transcript (the JSONL that ``--resume`` replays and that other
readers, such as a judge reading a run's transcript, open whole; a sub-agent's in
``subagents/*.jsonl``) and the SDK stream, from which SwarmAI keeps a redacted preview
in its own session record. Only that preview was masked
(``core.tool_summarizer.truncate_tool_result``): a command that printed a temporary AWS
credential set (``aws configure export-credentials``, a credential helper's ``print``)
put the secret and session token verbatim into the transcript and in front of the
model, which could then repeat them in its own text.

This PostToolUse hook (matcher ``*``: every tool, MCP and sub-agent calls included, in a
group of its own so no other hook's time budget cuts it short) masks every string of the
tool's response with ``core.tool_summarizer.redact_tool_text`` (every shape the display
path masks, names in code kept) and, when anything changed, hands the masked response
back as ``updatedToolOutput``. The CLI then uses it in place of the original for the
model, the transcript (``tool_result`` and ``toolUseResult``) and the stream (probed
against the bundled CLI, main session and foreground and background sub-agents). Only
string leaves change, so the CLI's output schema check accepts it. An output too large
for the transcript is saved whole by the CLI before the hook runs
(``persistedOutputPath``, in the session's ``tool-results/``; the hook sees only its
first 30 000 characters): that file is masked in place.

What is certainly no credential stays readable: a test result (``'pass': 12``), true /
false / null, an object or array that opens, a time, the name in a secret's ARN
(``core.credential_patterns.plain_value_end``). A wrong result misleads the reader, and a
``[REDACTED]`` it copies into a file breaks the file.

File tools (``FILE_TOOLS``) are masked too (``_mask_file_output``), except for source
the agent edits from: a file in a git working tree, where a masked line could no longer
be matched by an Edit. Even there a credential file name (``.env``, ``*.pem``,
``.git-credentials``, ``*.tfstate`` ...), a credential store in the home folder
(``~/.aws`` ...) and the CLI's own saved outputs (``tool-results/``, a background task's
``.output``) are masked. Grep is masked like any tool: its lines come from any file.

Not covered (by the CLI, or by design):
- a call that FAILED (``PostToolUseFailure``: any Bash command that exits non-zero): the
  CLI ignores a replacement there (probed), so a command that prints a credential and
  then fails keeps it in the transcript.
- the tool's input (a command line that carries a secret): the CLI writes it before any
  hook runs. SwarmAI's own display of it is redacted (``tool_display``).
- shapes no rule knows, such as a bare 40-character AWS secret key with no name next to
  it (``--output text``), or an unquoted password of letters, ``_`` and ``.`` only (kept
  as a name in code: ``sessionToken: newSessionToken``).
- a file tool's output for source in a git working tree (a secret written into code,
  a test fixture), by design: the agent edits from that text.
- file bytes in base64 (``_is_file_bytes``: an image or a PDF whatever field carries it,
  the ``base64`` of a Read result, ``source.data`` of a base64 source, the ``data`` of an MCP
  image, a ``blob``; a Bash image on stdout). A few hundred thousand random characters hold
  some credential shape sooner or later, and one masked character makes the image invalid:
  the model then refuses every later turn of the session, which carries it in its history.
- a background sub-agent still running after its session's process ended (no hook).

Fails open, as every hook here must: an error leaves the output as it was and never
blocks the call (it is logged).

Public: ``MATCHER``, ``FILE_TOOLS``, ``redact_tool_response``,
``create_tool_output_redaction_hook``.
"""
from __future__ import annotations

import asyncio
import logging
import os
import re
import stat
import tempfile
from typing import Any

from core.tool_summarizer import redact_tool_text

logger = logging.getLogger(__name__)

#: every tool (Claude Code's match-all matcher), registered as a group of its own
MATCHER = "*"
#: tools whose output is a file's own text (or the agent's own write echoed back). Grep
#: is not one: its lines come from any file under a directory, ``.env`` included.
FILE_TOOLS: frozenset[str] = frozenset(
    {"Read", "Write", "Edit", "MultiEdit", "NotebookEdit", "NotebookRead"})
#: from this many characters of strings on, the masking runs off the event loop
_OFF_LOOP_CHARS = 64 * 1024
#: a saved output larger than this is not read back into memory to be masked
_PERSISTED_MAX_BYTES = 64 * 1024 * 1024
#: the tools whose large output the CLI saves to ``persistedOutputPath`` (probed)
_PERSISTING_TOOLS: frozenset[str] = frozenset({"Bash"})
#: a Bash image result: the CLI sets ``isImage`` from this prefix on stdout
_IMAGE_STDOUT = re.compile(r"data:image/[\w.+-]+;base64,")
#: file names that hold credentials wherever they are, a repository included
_SECRET_FILE_NAME = re.compile(
    r"(?i)^(?:\.env(?:\..*)?|.*\.env|credentials|(?:.*[_-])?credentials\.json|\.git-credentials"
    r"|\.netrc|\.pgpass|\.npmrc|\.pypirc|\.boto|\.s3cfg|\.htpasswd|secrets?\.[\w.]+"
    r"|.*\.tfstate(?:\.\w+)?|.*\.tfvars|service[_-]?account.*\.json|.*\.pem|.*\.key|.*\.p12"
    r"|.*\.pfx|id_[a-z0-9]+|environ)$")
#: directories under the home folder that are credential stores
_HOME_CREDENTIAL_DIRS = (".aws", ".ssh", ".docker", ".kube", ".azure", ".gnupg",
                         os.path.join(".config", "gcloud"), os.path.join(".config", "gh"))
#: a background task's output file: ``…/claude-<uid>/…/tasks/<id>.output``
_TASK_OUTPUT = re.compile(r"(?:^|/)claude-\d+/(?:.*/)?tasks/[^/]+\.output$")


#: a media file's first bytes in base64: PNG, JPEG, GIF, WebP, PDF
_MEDIA_BYTES = re.compile(r"(?:iVBORw0KGgo|/9j/|R0lGOD|UklGR|JVBERi0)[A-Za-z0-9+/\s]*={0,2}\s*")


def _is_file_bytes(key: Any, value: Any, holder: dict) -> bool:
    """Whether *value* under *key* of *holder* is a file's bytes in base64, by the field
    that carries it."""
    if not isinstance(value, str):
        return False
    return key in ("blob", "base64") or (
        key == "data" and (holder.get("type") == "base64"
                           or (holder.get("type") in ("image", "audio") and "mimeType" in holder)))


def _walk(value: Any) -> Any:
    """Every string masked; a file's bytes in base64 (by its field, ``_is_file_bytes``, or by
    its own first bytes, whatever the field) left as they are. No depth limit: a response is
    parsed JSON, so it is a tree."""
    if isinstance(value, str):
        return value if _MEDIA_BYTES.fullmatch(value) else redact_tool_text(value)
    if isinstance(value, list):
        return [_walk(v) for v in value]
    if isinstance(value, dict):
        return {k: (v if _is_file_bytes(k, v, value) else _walk(v)) for k, v in value.items()}
    return value


def redact_tool_response(response: Any) -> tuple[Any, bool]:
    """*response* with every credential in its strings masked, and whether anything
    changed. Keys, types and structure stay as they were. A Bash image result keeps its
    stdout (base64 image data); its other fields are masked."""
    if (isinstance(response, dict) and response.get("isImage") is True
            and isinstance(response.get("stdout"), str)
            and _IMAGE_STDOUT.match(response["stdout"])):
        masked = {k: (v if k == "stdout" else _walk(v)) for k, v in response.items()}
    else:
        masked = _walk(response)
    return masked, masked != response


def _text_size(value: Any) -> int:
    if isinstance(value, str):
        return len(value)
    if isinstance(value, list):
        return sum(_text_size(v) for v in value)
    if isinstance(value, dict):
        return sum(_text_size(v) for v in value.values())
    return 0


def _real(path: str) -> str:
    return os.path.realpath(os.path.expanduser(path))


def _inside(path: str, root: str) -> bool:
    path, root = os.path.normcase(path), os.path.normcase(root)
    return path == root or path.startswith(root.rstrip(os.sep) + os.sep)


def _target_paths(input_data: dict) -> list[str]:
    """The file tool's target as written (joined to ``cwd``, normalised) and resolved;
    both are checked, so a link with an innocent name either way does not hide it."""
    tool_input = input_data.get("tool_input")
    tool_input = tool_input if isinstance(tool_input, dict) else {}
    path = tool_input.get("file_path") or tool_input.get("notebook_path")
    if not isinstance(path, str) or not path:
        return []
    path = os.path.expanduser(path)
    cwd = input_data.get("cwd")
    if not os.path.isabs(path) and isinstance(cwd, str) and cwd:
        path = os.path.join(cwd, path)
    written = os.path.normpath(os.path.abspath(path))
    return list(dict.fromkeys((written, os.path.realpath(written))))


def _in_work_tree(path: str) -> bool:
    """Whether *path* lies in a git working tree (a ``.git`` beside it or above it)."""
    d = os.path.dirname(path)
    while True:
        if os.path.exists(os.path.join(d, ".git")):
            return True
        parent = os.path.dirname(d)
        if parent == d:
            return False
        d = parent


def _mask_file_output(input_data: dict) -> bool:
    """Whether a file tool's output is masked. It is, except for source the agent edits:
    a file in a git working tree. Even there a credential file name, a credential store
    in the home folder and an output the CLI saved (the session's own project directory,
    a background task's ``.output``) are masked. No target path: masked."""
    paths = _target_paths(input_data)
    if not paths:
        return True
    homes = {os.path.normpath(os.path.abspath(os.path.expanduser("~"))), _real("~")}
    transcript = input_data.get("transcript_path")
    cli_dirs = ({os.path.dirname(os.path.abspath(transcript)), _real(os.path.dirname(transcript))}
                if isinstance(transcript, str) and transcript else set())
    for path in paths:
        if (_SECRET_FILE_NAME.match(os.path.basename(path)) or _TASK_OUTPUT.search(path)
                or any(_inside(path, os.path.join(h, d))
                       for h in homes for d in _HOME_CREDENTIAL_DIRS)
                or any(_inside(path, c) for c in cli_dirs)
                or not _in_work_tree(path)):
            return True
    return False


def _mask_persisted(input_data: dict, response: Any) -> None:
    """Mask the CLI's saved copy of an output too large for the transcript, in place: a
    Bash call's ``persistedOutputPath``, only a regular file directly in this session's
    ``tool-results/`` (beside its transcript), with no link on the way to it."""
    if input_data.get("tool_name") not in _PERSISTING_TOOLS or not isinstance(response, dict):
        return
    saved = response.get("persistedOutputPath")
    transcript, session = input_data.get("transcript_path"), input_data.get("session_id")
    if not (isinstance(saved, str) and isinstance(transcript, str) and transcript
            and isinstance(session, str) and session and "/" not in session
            and session not in (".", "..")):
        return
    root = os.path.normpath(os.path.join(os.path.dirname(os.path.abspath(transcript)),
                                         session, "tool-results"))
    path = os.path.normpath(os.path.abspath(saved))
    if (os.path.realpath(root) != root or os.path.dirname(path) != root
            or os.path.realpath(path) != path):
        return                                   # a link somewhere: never written through
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0))
    except OSError:
        return
    with os.fdopen(fd, encoding="utf-8", errors="surrogateescape", newline="") as f:
        st = os.fstat(f.fileno())
        if not stat.S_ISREG(st.st_mode):
            return
        if st.st_size > _PERSISTED_MAX_BYTES:
            logger.warning("tool output redaction: saved output over %d bytes left as it is",
                           _PERSISTED_MAX_BYTES)
            return
        text = f.read()
    masked = redact_tool_text(text)
    if masked == text:
        return
    fd, tmp = tempfile.mkstemp(dir=root, prefix=".redact-")
    try:
        with os.fdopen(fd, "w", encoding="utf-8", errors="surrogateescape", newline="") as f:
            f.write(masked)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def _redact_call(input_data: dict) -> tuple[Any, bool]:
    response = input_data.get("tool_response")
    _mask_persisted(input_data, response)
    return redact_tool_response(response)


def create_tool_output_redaction_hook():
    """The PostToolUse hook, registered with ``MATCHER`` (every tool)."""

    async def tool_output_redaction(input_data: Any, tool_use_id: Any, context: Any) -> dict:
        try:
            if not isinstance(input_data, dict) or input_data.get("tool_response") is None:
                return {}
            if input_data.get("tool_name") in FILE_TOOLS and not _mask_file_output(input_data):
                return {}
            response = input_data["tool_response"]
            if (_text_size(response) >= _OFF_LOOP_CHARS
                    or (isinstance(response, dict) and response.get("persistedOutputPath"))):
                masked, changed = await asyncio.to_thread(_redact_call, input_data)
            else:
                masked, changed = _redact_call(input_data)
            if not changed:
                return {}
            return {"hookSpecificOutput": {"hookEventName": "PostToolUse",
                                           "updatedToolOutput": masked}}
        except Exception:  # noqa: BLE001 — fail open: never block or break a tool call
            logger.warning("tool output redaction failed", exc_info=True)
            return {}

    return tool_output_redaction
