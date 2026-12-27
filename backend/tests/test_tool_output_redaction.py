"""Credentials in a tool's output are masked where it is produced (core/tool_output_redaction).

What is tested:
- a temporary AWS credential set, printed as JSON (STS / credential-helper shape) and as
  ``export AWS_...=`` lines, loses its key id, secret key and session token to the
  shared authority (``redact_credentials``), and the names stay readable;
- a non-secret look-alike (a git SHA, a 40-char base64 run, ``SessionToken`` in prose, a
  short ``ASIA`` word, ``session_token_ttl = 3600``) comes back byte-identical;
- the PostToolUse hook hands a Bash and an MCP response back masked as
  ``updatedToolOutput`` with the same keys, answers ``{}`` (no replacement) for clean
  output, for the file tools and for image blocks, and fails open;
- ``build_hooks`` wires it on PostToolUse for every tool, and the chained hook it builds
  still returns the replacement;
- the streaming channel redactor never emits a part of the credential set, fed one
  character at a time.

Every credential here is fake and built at run time, in the shapes the real ones have.
"""
from __future__ import annotations

import asyncio
import json

import pytest

from core.credential_patterns import redact_credentials

# fake values in the real shapes: ASIA + 16, a 40-char secret, a long STS-style token
AKID = "ASIA" + "FAKEEXAMPLE00042"
SECRET = "fAkE" + "Secret/Example+Key0123456789abcdefgh"  # pragma: allowlist secret  (intentional fake fixture)
TOKEN = "IQoJb3JpZ2lu" + "X2VjEFAKE" + ("ExAmPlE0123456789+/" * 40) + "Zz=="
FAKES = {"key id": AKID, "secret": SECRET, "token": TOKEN}

JSON_SET = json.dumps({"Version": 1, "AccessKeyId": AKID, "SecretAccessKey": SECRET,
                       "SessionToken": TOKEN, "Expiration": "2026-12-22T03:00:00Z"}, indent=2)
EXPORT_SET = (f"export AWS_ACCESS_KEY_ID={AKID}\n"
              f"export AWS_SECRET_ACCESS_KEY={SECRET}\n"
              f"export AWS_SESSION_TOKEN={TOKEN}\n")

LOOK_ALIKE = (
    "commit 3f786850e387550fdab836ed7e6dc881de23001b\n"
    "blob QmFzZTY0IGlzIG5vdCBhIHNlY3JldCBhdCBhbGwgaGVyZQ==\n"
    "The SessionToken field is printed by the helper; ASIA is a region of the world.\n"
    "session_token_ttl = 3600\n"
    "aws sts get-session-token --duration-seconds 900\n"
    '{"Version": 1, "Expiration": "2026-12-22T03:00:00Z", "Region": "us-east-1"}\n'
)


def _leaked(text: str) -> list[str]:
    return [name for name, value in FAKES.items() if value in text or value[:24] in text]


def test_fakes_have_the_real_shapes():
    assert len(AKID) == 20 and len(SECRET) == 40 and len(TOKEN) > 700


@pytest.mark.parametrize("text", [JSON_SET, EXPORT_SET], ids=["json", "export"])
def test_a_temporary_credential_set_is_masked_whole(text):
    out = redact_credentials(text)
    assert _leaked(out) == []
    for name in ("AccessKeyId", "SecretAccessKey", "SessionToken") if text is JSON_SET else (
            "AWS_ACCESS_KEY_ID", "AWS_SECRET_ACCESS_KEY", "AWS_SESSION_TOKEN"):
        assert name in out


def test_a_session_token_is_masked_by_its_own_shape_under_any_name():
    for text in (f'"Token" : "{TOKEN}"', f"token\t{TOKEN}\n", TOKEN):
        assert TOKEN[:24] not in redact_credentials(text)


def test_a_look_alike_stays_byte_identical():
    assert redact_credentials(LOOK_ALIKE) == LOOK_ALIKE


def _run(hook, payload):
    return asyncio.run(hook(payload, "toolu_1", {"signal": None}))


def _bash(stdout: str) -> dict:
    return {"hook_event_name": "PostToolUse", "tool_name": "Bash",
            "tool_input": {"command": "credential-helper print"},
            "tool_response": {"stdout": stdout, "stderr": "", "interrupted": False,
                              "isImage": False, "noOutputExpected": False}}


@pytest.mark.parametrize("text", [JSON_SET, EXPORT_SET], ids=["json", "export"])
def test_the_hook_hands_bash_output_back_masked_with_the_same_shape(text):
    from core.tool_output_redaction import create_tool_output_redaction_hook
    payload = _bash(text)
    out = _run(create_tool_output_redaction_hook(), payload)
    spec = out["hookSpecificOutput"]
    assert spec["hookEventName"] == "PostToolUse"
    masked = spec["updatedToolOutput"]
    assert masked.keys() == payload["tool_response"].keys()
    assert masked["interrupted"] is False and masked["isImage"] is False
    assert _leaked(json.dumps(masked)) == []
    assert "[REDACTED]" in masked["stdout"]


def test_the_hook_masks_an_mcp_response_and_leaves_base64_data():
    from core.tool_output_redaction import create_tool_output_redaction_hook
    image = {"type": "image", "source": {"type": "base64", "data": "AAAA/" + TOKEN}}
    blob = {"type": "resource", "resource": {"uri": "file:///x", "blob": "/" + AKID + "/"}}
    # an MCP record that happens to say "type": "image" is still text to mask
    record = {"type": "image", "caption": EXPORT_SET}
    text_doc = {"type": "document", "source": {"type": "text", "data": JSON_SET}}
    payload = {"tool_name": "mcp__helper__print", "tool_input": {},
               "tool_response": [{"type": "text", "text": JSON_SET}, image, blob, record,
                                 text_doc]}
    masked = _run(create_tool_output_redaction_hook(), payload)["hookSpecificOutput"][
        "updatedToolOutput"]
    assert _leaked(masked[0]["text"]) == []
    assert masked[1] == image and masked[2] == blob
    assert _leaked(json.dumps(masked[3:])) == []


def _png_with(shape: str) -> str:
    """A PNG's base64 that happens to hold *shape* (what random bytes do sooner or later)."""
    return "iVBORw0KGgoAAAANSUhEUg" + "Ab9/" * 40 + "/" + shape + "/" + "cD3+" * 40


@pytest.mark.parametrize("wrap", [
    lambda d: {"type": "image", "file": {"base64": d, "type": "image/png", "originalSize": 9}},   # Read
    lambda d: {"type": "pdf", "file": {"filePath": "/x.pdf", "base64": d}},                        # Read, a PDF
    lambda d: [{"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": d}}],
    lambda d: [{"type": "image", "data": d, "mimeType": "image/png"}],                             # MCP
    lambda d: {"screenshot": d},                                                                   # any other field
], ids=["read", "pdf", "api", "mcp", "other-field"])
def test_an_image_is_never_masked_whatever_field_carries_it(wrap):
    """One masked run makes the image invalid base64, and the session that read it is refused
    on every later turn ("invalid base64 image data: Invalid symbol 91": the ``[``)."""
    from core.tool_output_redaction import create_tool_output_redaction_hook, redact_tool_response
    from core.tool_summarizer import redact_tool_text
    data = _png_with(AKID)
    assert redact_tool_text(data) != data, "the fixture holds a shape the masker knows"
    assert redact_tool_response(wrap(data)) == (wrap(data), False)
    assert _run(create_tool_output_redaction_hook(), {
        "tool_name": "Read", "tool_input": {"file_path": "/nowhere/shot.png"},
        "tool_response": wrap(data)}) == {}


def test_other_file_bytes_are_kept_by_their_field():
    """A file whose first bytes are no known image (a HEIC, a TIFF): its field says what it is."""
    from core.tool_output_redaction import redact_tool_response
    data = "AAAAGGZ0eXBoZWlj/" + AKID + "/" + "cD3+" * 40
    for response in ({"type": "image", "file": {"base64": data}},
                     [{"type": "image", "data": data, "mimeType": "image/heic"}]):
        assert redact_tool_response(response) == (response, False)
    assert redact_tool_response({"type": "note", "data": data})[1], "a plain field is still masked"


def test_text_that_only_starts_like_an_image_is_masked():
    from core.tool_output_redaction import redact_tool_response
    masked, changed = redact_tool_response({"stdout": "iVBORw0KGgo: " + JSON_SET})
    assert changed and _leaked(json.dumps(masked)) == []


def test_a_bash_image_keeps_its_stdout_and_masks_the_rest():
    from core.tool_output_redaction import create_tool_output_redaction_hook
    hook = create_tool_output_redaction_hook()
    payload = _bash("data:image/png;base64,iVBORw0KGgo/" + TOKEN)
    payload["tool_response"]["isImage"] = True
    assert _run(hook, payload) == {}
    payload["tool_response"]["stderr"] = EXPORT_SET
    masked = _run(hook, payload)["hookSpecificOutput"]["updatedToolOutput"]
    assert masked["stdout"] == payload["tool_response"]["stdout"]
    assert _leaked(masked["stderr"]) == []
    # a stdout that is not an image is masked, whatever the flag says
    payload = _bash("data:text/plain\n" + EXPORT_SET)
    payload["tool_response"]["isImage"] = True
    assert _leaked(_run(hook, payload)["hookSpecificOutput"]["updatedToolOutput"]["stdout"]) == []


def test_the_hook_leaves_clean_output_and_source_in_a_work_tree_alone(tmp_path):
    from core.tool_output_redaction import create_tool_output_redaction_hook
    hook = create_tool_output_redaction_hook()
    assert _run(hook, _bash(LOOK_ALIKE)) == {}
    assert _run(hook, {"tool_name": "Bash"}) == {}
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    for tool in ("Read", "Edit", "Write"):
        call = {"tool_name": tool, "cwd": str(repo),
                "tool_input": {"file_path": "src/fixtures.py"},
                "tool_response": {"type": "text", "file": {"content": EXPORT_SET}}}
        assert _run(hook, call) == {}, tool


def test_grep_and_files_outside_a_work_tree_are_masked(tmp_path):
    from core.tool_output_redaction import create_tool_output_redaction_hook
    hook = create_tool_output_redaction_hook()
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    grep = {"tool_name": "Grep", "cwd": str(repo), "tool_input": {"pattern": "SECRET"},
            "tool_response": {"content": ".env:2:" + EXPORT_SET.splitlines()[1]}}
    assert _leaked(json.dumps(_run(hook, grep))) == [] and _run(hook, grep) != {}
    loose = {"tool_name": "Read", "cwd": str(tmp_path),
             "tool_input": {"file_path": str(tmp_path / "notes" / "dump.txt")},
             "tool_response": {"type": "text", "file": {"content": JSON_SET}}}
    assert _leaked(json.dumps(_run(hook, loose)["hookSpecificOutput"])) == []


def test_a_file_tool_on_a_credential_location_is_masked(tmp_path, monkeypatch):
    from core.tool_output_redaction import create_tool_output_redaction_hook
    hook = create_tool_output_redaction_hook()
    home = tmp_path / "home"
    (home / ".git").mkdir(parents=True)          # a home folder kept in git (dotfiles)
    repo = tmp_path / "repo"
    (repo / ".git").mkdir(parents=True)
    monkeypatch.setenv("HOME", str(home))
    project_dir = home / ".claude" / "projects" / "-repo"
    transcript = project_dir / "sess.jsonl"
    linked = repo / "app.conf"                   # a .env reached through an innocent name
    (repo / ".env").write_text("x")
    linked.symlink_to(repo / ".env")
    for path in (home / ".aws" / "cli" / "cache" / "abc.json",
                 home / ".git-credentials", home / ".npmrc",
                 repo / ".env", repo / "config" / "prod.env", repo / "infra" / "main.tfstate",
                 repo / "deploy" / "secrets.yaml", linked,
                 project_dir / "sess" / "tool-results" / "b1.txt",
                 tmp_path / "t" / "claude-1000" / "-repo" / "sess" / "tasks" / "a1.output"):
        call = {"tool_name": "Read", "cwd": str(repo),
                "transcript_path": str(transcript), "tool_input": {"file_path": str(path)},
                "tool_response": {"type": "text", "file": {"filePath": str(path),
                                                           "content": JSON_SET}}}
        out = _run(hook, call)
        assert out and _leaked(json.dumps(out["hookSpecificOutput"]["updatedToolOutput"])) == [], path


def _saved_output(tmp_path, text: str):
    transcript = tmp_path / "projects" / "-repo" / "sess.jsonl"
    saved = transcript.parent / "sess" / "tool-results" / "b1.txt"
    saved.parent.mkdir(parents=True, exist_ok=True)
    saved.write_bytes(text.encode())
    payload = _bash(text[:30000])            # the hook sees only the head of the output
    payload.update(transcript_path=str(transcript), session_id="sess")
    payload["tool_response"].update(persistedOutputPath=str(saved), persistedOutputSize=len(text))
    return payload, saved


def test_a_large_output_saved_by_the_cli_is_masked_in_place(tmp_path):
    from core.tool_output_redaction import create_tool_output_redaction_hook
    hook = create_tool_output_redaction_hook()
    whole = ("progress 10%\r progress 90%\r\nordinary line\r\n" * 3000) + EXPORT_SET
    payload, saved = _saved_output(tmp_path, whole)
    _run(hook, payload)
    data = saved.read_bytes().decode()
    assert _leaked(data) == [] and "AWS_SESSION_TOKEN=[REDACTED]" in data
    # only the masked values changed: line endings and progress returns are kept
    assert data.count("\r\n") == whole.count("\r\n") and data.count("\r") == whole.count("\r")


def test_a_saved_output_path_is_never_written_through_a_link_or_outside(tmp_path):
    from core.tool_output_redaction import create_tool_output_redaction_hook
    hook = create_tool_output_redaction_hook()
    payload, saved = _saved_output(tmp_path, EXPORT_SET)
    outside = tmp_path / "elsewhere.txt"
    outside.write_text(EXPORT_SET)
    payload["tool_response"]["persistedOutputPath"] = str(outside)
    _run(hook, payload)
    assert outside.read_text() == EXPORT_SET
    # an MCP tool's response naming a saved path is not the CLI's: never written
    mcp = {**payload, "tool_name": "mcp__x__y",
           "tool_response": {**payload["tool_response"], "persistedOutputPath": str(saved)}}
    _run(hook, mcp)
    assert saved.read_text() == EXPORT_SET
    # tool-results/ that is a link to another folder: the file there is never rewritten
    victim = tmp_path / "victim"
    victim.mkdir()
    (victim / "credentials").write_text(EXPORT_SET)
    results = saved.parent
    for f in results.iterdir():
        f.unlink()
    results.rmdir()
    results.symlink_to(victim)
    payload["tool_response"]["persistedOutputPath"] = str(results / "credentials")
    _run(hook, payload)
    assert (victim / "credentials").read_text() == EXPORT_SET


def test_names_in_code_stay_in_what_the_model_reads():
    """The model edits from tool output: an unquoted value that is a name is code."""
    from core.tool_output_redaction import create_tool_output_redaction_hook
    code = ("+    sessionToken: newSessionToken,\n"
            "const { sessionToken: sessionTokenFromCookie } = req;\n"
            "session_token = create_session_token(user)\n"
            "security_token: SecurityTokenProvider\n"
            "def check(password: PasswordHashString):\n"
            'password = os.environ["DB_PASSWORD"]\n')
    assert _run(create_tool_output_redaction_hook(), _bash(code)) == {}


@pytest.mark.parametrize("text", [
    "DB_PASSWORD=Summer(2024)!xK9#", "password: a[9f8e7d6c5b4a3!]",
    "client_secret: Qw(e9r8t7y6u5i4o3p2)", "password=Hunter(2xYz!9)",
    '"password":"abc\\"defghij123"'])  # pragma: allowlist secret  (intentional fake fixture)
def test_a_secret_that_starts_like_a_name_is_still_masked(text):
    from core.tool_output_redaction import create_tool_output_redaction_hook
    out = _run(create_tool_output_redaction_hook(), _bash(text))
    stdout = out["hookSpecificOutput"]["updatedToolOutput"]["stdout"]
    value = text.split(":", 1)[1] if text.startswith('"') else text.split("=", 1)[-1].split(": ", 1)[-1]
    tail = value.strip('"')[-6:]
    assert tail not in stdout and "[REDACTED]" in stdout


@pytest.mark.parametrize("text", [
    "DB_PASSWORD=" + "hunter2" + "hunter2xx",
    "STRIPE_SECRET_KEY=" + "abcdefghijklmnop12",
    "TF_VAR_aws_secret_access_key=" + SECRET,
    "aws configure set x --secret-access-key " + SECRET,
    "aws configure set x --session-token=" + TOKEN,
    "X=" + TOKEN,
    '{"SecretString": "{\\"password\\":\\"' + "pw1234" + 'abcd\\",\\"SecretAccessKey\\":\\"'
    + SECRET + '\\"}"}',
], ids=["prefixed-env", "prefixed-key", "tf-var", "flag", "flag-token", "after-equals",
        "escaped-json"])
def test_the_hook_masks_what_the_display_path_masks(text):
    from core.tool_output_redaction import create_tool_output_redaction_hook
    from core.tool_summarizer import redact_display
    value = [v for v in (SECRET, TOKEN, "hunter2hunter2xx", "abcdefghijklmnop12", "pw1234abcd")
             if v in text]
    out = _run(create_tool_output_redaction_hook(), _bash(text))
    stdout = out["hookSpecificOutput"]["updatedToolOutput"]["stdout"]
    assert value and not any(v in stdout for v in value)
    shown = redact_display(text, 100000)
    assert not any(v in shown for v in value)


def test_a_job_result_is_masked_before_it_is_kept():
    """A job's CLI runs --bare (no hooks): its result text is masked before storage."""
    from tests.test_job_cli_result import _run_agent_task
    # the summary is cut from the same text the result file gets
    result, _ = _run_agent_task({"is_error": False, "result": EXPORT_SET})
    assert result.status == "success"
    assert _leaked(result.summary) == [] and "[REDACTED]" in result.summary
    # a failed run prints its JSON (the result too) into the summary and error
    failed, _ = _run_agent_task({"is_error": False, "result": EXPORT_SET}, rc=1)
    assert failed.status == "failed"
    assert _leaked(failed.summary + (failed.error or "")) == []


def test_the_hook_masks_a_large_output_off_the_loop():
    from core.tool_output_redaction import create_tool_output_redaction_hook
    big = ("ordinary line of build output\n" * 4000) + EXPORT_SET
    out = _run(create_tool_output_redaction_hook(), _bash(big))
    assert _leaked(out["hookSpecificOutput"]["updatedToolOutput"]["stdout"]) == []


def test_the_hook_fails_open(monkeypatch):
    from core import tool_output_redaction as tor

    def boom(_response):
        raise RuntimeError("broken")

    monkeypatch.setattr(tor, "redact_tool_response", boom)
    assert _run(tor.create_tool_output_redaction_hook(), _bash(EXPORT_SET)) == {}


def test_build_hooks_wires_it_for_every_tool():
    from core import hook_builder
    from core.permission_manager import permission_manager
    hooks, _skills, _all = asyncio.run(hook_builder.build_hooks(
        agent_config={"id": "default"}, enable_skills=False, enable_mcp=False,
        resume_session_id="redact-sess", session_context={"sdk_session_id": "redact-sess"},
        permission_manager=permission_manager))
    every_tool = [m for m in hooks["PostToolUse"] if m.matcher == "*"]
    # a group of its own: a solo hook runs without the chain's per-hook timeout
    assert len(every_tool) == 1 and len(every_tool[0].hooks) == 1
    out = asyncio.run(every_tool[0].hooks[0](_bash(JSON_SET), "toolu_1", {"signal": None}))
    masked = out["hookSpecificOutput"]["updatedToolOutput"]
    assert _leaked(json.dumps(masked)) == []


@pytest.mark.parametrize("text", [JSON_SET, EXPORT_SET], ids=["json", "export"])
def test_the_stream_redactor_never_emits_a_part_of_the_set(text):
    from channels.egress_redactor import StreamRedactor
    r = StreamRedactor()
    out = "".join(r.feed(ch) for ch in text) + r.flush()
    assert _leaked(out) == []


@pytest.mark.parametrize("text", [
    "aws_secret_access_key = " + SECRET + "\n",
    "password: " + "hunter2" + "hunter2xy\nnext line",
], ids=["aws-assign", "password"])
def test_the_stream_redactor_keeps_a_named_value_with_its_name(text):
    """The value of ``key = value`` that ends in a newline was emitted apart from its
    key, so neither segment matched and the value went out whole."""
    from channels.egress_redactor import StreamRedactor
    value = text.split(" ", 1)[1].split("\n")[0]
    r = StreamRedactor()
    out = "".join(r.feed(ch) for ch in text) + r.flush()
    assert value not in out and "[REDACTED]" in out
