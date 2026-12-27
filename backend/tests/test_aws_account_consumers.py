"""The SwarmAI AWS account, step 2: the daemon's consumers use it (design
docs/design/2026-10-31-swarmai-aws-account.md §5.3, §5.4, §9 step 2).

Questions answered:
1. does the CLI get awsCredentialExport exactly when chat is on Bedrock and the record
   resolves, and nothing otherwise (a key, Anthropic, no record, an unsupported source,
   a Hive) — and is the agent's shell environment left alone?
2. do boto_session / jobs.bedrock / the thinking gateway use the pinned credentials
   (refreshed through resolve), never fall back to the default chain when the account
   cannot be resolved, and keep the default chain when there is no account?
3. do the spawn pre-flight and the readiness sampler stop on an expiry and on another
   account, with the account's own remediation?
4. is the chat path read from the legacy settings by one function, and does a legacy
   sign-in change move the record?
5. headless CLI jobs: the settings flag, no frozen keys, no us-west-2 default.
"""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from core import aws_account as aa
from core.app_config_manager import AppConfigManager

ACCT = "111122223333"
OTHER = "444455556666"


@pytest.fixture
def cfg(tmp_path, monkeypatch):
    mgr = AppConfigManager(config_path=tmp_path / "config.json")
    monkeypatch.setattr(AppConfigManager, "_instance", mgr)
    monkeypatch.delenv("SWARMAI_MODE", raising=False)
    aa._reset_cache()
    yield mgr
    aa._reset_cache()


def _creds(akid="ASIAONE", minutes=60):
    return aa.Creds(akid, "secret-" + akid, "token-" + akid,
                    datetime.now(timezone.utc) + timedelta(minutes=minutes))


@pytest.fixture
def account(cfg, monkeypatch):
    """An ADA record that resolves to ACCT through a fake resolver and STS."""
    cfg.update({aa.RECORD_KEY: {"source": "ada", "account_id": ACCT, "region": "us-east-1",
                                "ada": {"role": "Admin", "provider": "isengard", "bin": "/x/ada"}}})
    answer = {"Account": ACCT, "Arn": f"arn:aws:sts::{ACCT}:assumed-role/Admin/me"}
    keys = {"next": "ASIAONE"}
    monkeypatch.setitem(aa._RESOLVERS, "ada", lambda rec: _creds(keys["next"]))
    monkeypatch.setattr(aa, "_sts_identity", lambda c, r: dict(answer))
    return answer, keys


# ── 1. the CLI's settings ──────────────────────────────────────────────────────

def test_cli_gets_the_credential_export_only_with_a_resolvable_account_on_bedrock(cfg, account):
    s = aa.cli_settings()
    assert list(s) == ["awsCredentialExport"]
    import shlex
    assert shlex.split(s["awsCredentialExport"]) == aa.backend_command()
    cfg.update({"auth_method": "bedrock_api_key"})
    assert aa.cli_settings() == {}
    cfg.update({"auth_method": "ada", "use_bedrock": False})   # an old Anthropic-direct flag:
    assert list(aa.cli_settings()) == ["awsCredentialExport"]  # chat runs on Bedrock regardless
    cfg.update({"use_bedrock": True, aa.RECORD_KEY: {"source": "bogus", "account_id": ACCT}})
    assert aa.cli_settings() == {}                      # not a source this version resolves
    cfg.update({aa.RECORD_KEY: None})
    assert aa.cli_settings() == {}


def test_a_hive_keeps_its_instance_role_path(cfg, account, monkeypatch):
    monkeypatch.setenv("SWARMAI_MODE", "hive")
    assert not aa.active() and aa.cli_settings() == {}


def test_the_production_spawn_settings_carry_it_and_never_fail_a_spawn(cfg, account, monkeypatch):
    from core import prompt_builder
    assert prompt_builder._aws_account_cli_settings(cfg) == aa.cli_settings()
    monkeypatch.setattr(aa, "cli_settings", lambda c=None: 1 / 0)
    assert prompt_builder._aws_account_cli_settings(cfg) == {}


def test_the_settings_flag_reaches_the_cli_command(cfg, account):
    from claude_agent_sdk import ClaudeAgentOptions
    from claude_agent_sdk._internal.transport.subprocess_cli import SubprocessCLITransport
    t = SubprocessCLITransport(prompt="p", options=ClaudeAgentOptions(settings=json.dumps(aa.cli_settings())))
    t._cli_path = "/bin/true"
    cmd = t._build_command()
    assert json.loads(cmd[cmd.index("--settings") + 1])["awsCredentialExport"]


# ── 2. the daemon's own AWS calls ──────────────────────────────────────────────

def test_boto_session_signs_with_the_pinned_key_and_refreshes_through_resolve(cfg, account):
    _, keys = account
    sess = aa.boto_session()
    assert sess.get_credentials().get_frozen_credentials().access_key == "ASIAONE"
    keys["next"] = "ASIATWO"
    aa._cache = _creds("ASIAONE", minutes=1)            # stale: the next refresh resolves again
    creds = sess.get_credentials()
    creds._expiry_time = datetime.now(timezone.utc)     # botocore must refresh now
    assert creds.get_frozen_credentials().access_key == "ASIATWO"


def test_an_unresolvable_account_raises_and_never_uses_the_default_chain(cfg, account, monkeypatch):
    answer, _ = account
    answer.update(Account=OTHER)
    with pytest.raises(aa.AccountMismatch):
        aa.boto_session()
    import jobs.bedrock as jb
    called = []
    monkeypatch.setattr(jb, "_resolve_credentials", lambda: called.append(1) or {})
    with pytest.raises(aa.AccountMismatch):
        jb.get_client(force_new=True)
    assert called == []


def test_without_an_account_the_default_chain_stays(cfg):
    sess = aa.boto_session("us-west-2")
    assert sess.region_name == "us-west-2"
    assert not getattr(sess._session, "_credentials", None)  # botocore resolves it itself


def test_jobs_bedrock_uses_the_pinned_key(cfg, account):
    import jobs.bedrock as jb
    client = jb.get_client(force_new=True)
    assert client._request_signer._credentials.get_frozen_credentials().access_key == "ASIAONE"


def test_the_gateway_verifies_with_the_key_the_cli_signs_with(cfg, account):
    from core import bedrock_thinking_gateway as gw
    frozen, exp = gw._current_credentials(refresh=False)
    assert frozen.access_key == "ASIAONE" and frozen.secret_key == "secret-ASIAONE"
    assert exp is not None
    gw.set_listen_port(18321)
    assert gw.gateway_env_for_session(cfg, channel_context=None, thinking_display="summarized")
    cfg.update({"auth_method": "bedrock_api_key"})
    assert gw.gateway_env_for_session(cfg, channel_context=None, thinking_display="summarized") == {}



def _gateway_client(monkeypatch):
    """The gateway route over a recording upstream (nothing leaves the machine)."""
    import httpx
    from fastapi import FastAPI
    from fastapi.testclient import TestClient
    from core import bedrock_thinking_gateway as gw
    seen = []

    class _Body(httpx.AsyncByteStream):  # a streamed body, as Bedrock answers
        async def __aiter__(self):
            yield b"ok"

    def upstream(request):
        request.read()
        seen.append(request)
        return httpx.Response(200, stream=_Body(), headers={"content-type": "application/json"})

    monkeypatch.setattr(gw, "_http_client", httpx.AsyncClient(transport=httpx.MockTransport(upstream)))
    monkeypatch.setattr(gw, "_config_region", lambda: "us-east-1")
    monkeypatch.setattr(gw, "_cred_history", gw._CredentialHistory())
    monkeypatch.setattr(gw, "_last_refresh", float("-inf"))
    app = FastAPI()
    app.include_router(gw.router, prefix=gw.GATEWAY_PREFIX)
    return TestClient(app, base_url="http://127.0.0.1:18321"), seen


_GW_PATH = "/bedrock-gw/model/us.anthropic.claude-opus-5-5/invoke-with-response-stream"
_GW_BODY = b'{"messages": []}'


def _signed_by(akid):
    from botocore.auth import SigV4Auth
    from botocore.awsrequest import AWSRequest
    from botocore.credentials import Credentials
    req = AWSRequest(method="POST", url=f"http://127.0.0.1:18321{_GW_PATH}", data=_GW_BODY,
                     headers={"content-type": "application/json"})
    SigV4Auth(Credentials(akid, "secret-" + akid, "token-" + akid), "bedrock",
              "us-east-1").add_auth(req)
    h = {k.lower(): v for k, v in req.headers.items()}
    h["host"] = "127.0.0.1:18321"
    return h


def test_a_key_the_pin_moved_past_still_verifies_until_it_expires(cfg, account, monkeypatch):
    """A CLI keeps the key it got through awsCredentialExport until that key expires; the
    pin moves on before that (ada mints a new key on every run; a failed or forced
    resolution runs it again). Measured 2026-12-02: chat requests refused with
    unknown_access_key while the CLI's key was still valid."""
    _, keys = account
    client, seen = _gateway_client(monkeypatch)
    aa.resolve()                                  # the CLI gets ASIAONE
    for nxt in ("ASIATWO", "ASIATHREE"):          # the pin moves on twice
        keys["next"] = nxt
        aa.resolve(force=True)
    r = client.post(_GW_PATH, content=_GW_BODY, headers=_signed_by("ASIAONE"))
    assert r.status_code == 200, r.text
    # verified with the CLI's key, forwarded with the CURRENT pin
    assert seen[0].headers["authorization"].startswith("AWS4-HMAC-SHA256 Credential=ASIATHREE/")
    # a key the daemon never handed out (the person's own default chain) stays refused
    r = client.post(_GW_PATH, content=_GW_BODY, headers=_signed_by("ASIADEFAULTCHAIN"))
    assert r.status_code == 403 and "unknown_access_key" in r.text
    assert len(seen) == 1


def test_an_issued_key_stops_verifying_once_expired_or_under_another_record(cfg, account):
    aa.resolve()
    rec_key = aa._identity_key(aa.get_record())
    aa._note_issued(rec_key, _creds("ASIAEXPIRED", minutes=-1))
    assert aa.issued_credentials("ASIAEXPIRED") is None
    assert "ASIAEXPIRED" not in aa._issued        # dropped, not only hidden
    assert aa.issued_credentials("ASIAONE").secret_access_key == "secret-ASIAONE"
    rec = dict(aa.get_record())
    rec["ada"] = {**rec["ada"], "role": "ReadOnly"}  # another identity: its keys are not ours
    cfg.update({aa.RECORD_KEY: rec})
    assert aa.issued_credentials("ASIAONE") is None
    aa._reset_cache()
    assert aa._issued == {}


def test_a_rotated_static_key_and_another_records_keys_are_dropped_when_a_key_is_noted(cfg):
    static = aa.Creds("AKIASTATICOLD", "s-old", None, None)
    aa._note_issued(("id-1",), static)
    aa._note_issued(("id-1",), aa.Creds("AKIASTATICNEW", "s-new", None, None))
    assert "AKIASTATICOLD" not in aa._issued      # nothing else would ever end its life
    aa._note_issued(("id-1",), _creds("ASIAEXPIRING"))   # has an expiry: only the
    aa._note_issued(("id-2",), _creds("ASIAOTHER"))      # identity rule can drop it
    assert set(aa._issued) == {"ASIAOTHER"}       # another identity's keys are gone


def test_connecting_the_same_account_again_keeps_the_keys_running_clis_hold(cfg, account):
    aa.resolve()                                   # a CLI holds ASIAONE
    rec = dict(aa.get_record())
    rec.update({"caller_arn": f"arn:aws:sts::{ACCT}:assumed-role/Admin/me"})
    aa.commit(rec, _creds("ASIARECONNECT"))
    assert aa.issued_credentials("ASIAONE") is not None
    assert aa.issued_credentials("ASIARECONNECT") is not None


def test_an_issued_key_with_the_wrong_secret_is_still_refused(cfg, account, monkeypatch):
    from botocore.auth import SigV4Auth
    from botocore.awsrequest import AWSRequest
    from botocore.credentials import Credentials
    _, keys = account
    client, seen = _gateway_client(monkeypatch)
    aa.resolve()
    keys["next"] = "ASIATWO"
    aa.resolve(force=True)
    req = AWSRequest(method="POST", url=f"http://127.0.0.1:18321{_GW_PATH}", data=_GW_BODY,
                     headers={"content-type": "application/json"})
    SigV4Auth(Credentials("ASIAONE", "attacker-guess", "token-ASIAONE"), "bedrock",
              "us-east-1").add_auth(req)
    h = {k.lower(): v for k, v in req.headers.items()}
    h["host"] = "127.0.0.1:18321"
    assert client.post(_GW_PATH, content=_GW_BODY, headers=h).status_code == 403
    assert seen == []


# ── 3. pre-flight and readiness ────────────────────────────────────────────────

async def _preflight(cfg):
    from core.session_unit import SessionUnit
    unit = SessionUnit(session_id="aa-preflight", agent_id="default")
    events = []
    with patch.object(unit, "_spawn", new=AsyncMock()) as spawn:
        async for ev in unit._ensure_spawned(object(), None):
            events.append(ev)
    return events, spawn


@pytest.mark.asyncio
async def test_preflight_stops_on_an_expiry_and_on_another_account(cfg, account, monkeypatch):
    monkeypatch.setitem(aa._RESOLVERS, "ada",
                        lambda rec: (_ for _ in ()).throw(aa.NeedsLogin("Midway has expired")))
    events, spawn = await _preflight(cfg)
    ev = next(e for e in events if e.get("code") == "CREDENTIALS_EXPIRED")
    assert "mwinit -f" in ev["suggested_action"] and "ada credentials update" not in ev["suggested_action"]
    spawn.assert_not_called()
    answer, _ = account
    monkeypatch.setitem(aa._RESOLVERS, "ada", lambda rec: _creds())
    answer.update(Account=OTHER)
    events, spawn = await _preflight(cfg)
    ev = next(e for e in events if e.get("code") == "CREDENTIALS_EXPIRED")
    assert "different account" in ev["message"]
    spawn.assert_not_called()


@pytest.mark.asyncio
async def test_readiness_reports_another_account_as_needing_the_user(cfg, account, monkeypatch):
    from core import readiness_sampler as rs
    seen = {}
    monkeypatch.setattr(rs.readiness_cache, "update", lambda db, auth: seen.update(auth=auth))
    answer, _ = account
    answer.update(Account=OTHER)
    with pytest.raises(aa.AccountMismatch):  # e.g. a CLI's credential request
        aa.resolve()
    calls = []
    monkeypatch.setattr(aa, "resolve", lambda force=False: calls.append(1))
    await rs._sample_once()
    assert seen["auth"] == "expired" and calls == []    # the record's state, no network
    cfg.update({aa.RECORD_KEY: {**aa.get_record(), "state": aa.CONNECTED}})
    await rs._sample_once()
    assert seen["auth"] == "valid"


def test_the_view_carries_the_banner_text_for_a_state_that_needs_the_user(cfg, account):
    cfg.update({aa.RECORD_KEY: {**aa.get_record(), "state": aa.MISMATCH}})
    assert "different account" in aa.view()["remediation"]["message"]
    cfg.update({aa.RECORD_KEY: {**aa.get_record(), "state": aa.NEEDS_LOGIN}})
    assert aa.view()["remediation"]["settings_tab"] == "aws-account"
    cfg.update({aa.RECORD_KEY: {**aa.get_record(), "state": aa.CONNECTED}})
    assert aa.view()["remediation"] is None


# ── 4. one reader for the chat path; a legacy sign-in change moves the record ──

def test_the_chat_path_follows_the_legacy_settings_exactly_as_before(cfg):
    assert aa.get_chat_via() == "aws"
    cfg.update({"auth_method": "bedrock_api_key"})
    assert aa.get_chat_via() == "bedrock_key"
    # Anthropic direct is not supported: the old settings that chose it give Bedrock
    cfg.update({"auth_method": "apikey", "use_bedrock": False})
    assert aa.get_chat_via() == "aws"
    cfg.update({"auth_method": "ada", "use_bedrock": 0})
    assert aa.get_chat_via() == "aws"


def test_a_legacy_sign_in_change_rederives_the_record(cfg, account, monkeypatch):
    new = {"source": "profile", "profile": "corp", "account_id": OTHER, "region": "us-east-1"}
    rec = aa.get_record()
    # a record the person connected (wizard / account page) is never re-derived
    monkeypatch.setattr(aa, "derive_from_legacy", lambda c: (dict(new), "aws"))
    cfg.update({"auth_method": "sso"})
    assert aa.rederive(cfg)["account_id"] == ACCT
    aa.save_record({**rec, "derived": True})            # one derived from the old settings is
    monkeypatch.setattr(aa, "derive_from_legacy", lambda c: (dict(new), "aws"))
    for method in ("apikey", "bedrock_api_key", "iam_role"):   # not an AWS sign-in: no move
        cfg.update({"auth_method": method})
        assert aa.rederive(cfg)["account_id"] == ACCT
    cfg.update({"auth_method": "ada"})                         # a fall-back profile ≠ ada
    assert aa.rederive(cfg)["account_id"] == ACCT
    cfg.update({"auth_method": "sso"})
    monkeypatch.setattr(aa, "derive_from_legacy",
                        lambda c: ({**new, "account_id": None}, "aws"))
    assert aa.rederive(cfg)["account_id"] == ACCT              # never to an unpinned record
    monkeypatch.setattr(aa, "derive_from_legacy", lambda c: (dict(new), "aws"))
    assert aa.rederive(cfg)["account_id"] == OTHER
    assert aa.get_record()["profile"] == "corp"
    monkeypatch.setattr(aa, "derive_from_legacy", lambda c: (None, "aws"))
    assert aa.rederive(cfg)["account_id"] == OTHER             # nothing to derive: keep it


# ── 5. headless CLI jobs ───────────────────────────────────────────────────────

def test_jobs_get_the_settings_flag_and_no_frozen_keys(cfg, account, monkeypatch):
    from jobs import executor
    for method in ("ada", "apikey", "bedrock_api_key"):  # a job runs Bedrock whatever chat uses
        cfg.update({"auth_method": method, "use_bedrock": method == "ada"})
        assert executor._get_aws_credentials() == {}
        args = executor._aws_settings_args()
        assert args[0] == "--settings" and "awsCredentialExport" in json.loads(args[1])
    monkeypatch.delenv("AWS_REGION", raising=False)
    monkeypatch.delenv("AWS_DEFAULT_REGION", raising=False)
    cfg.update({"aws_region": "eu-west-1"})
    env = executor._build_cli_env({})
    assert env["AWS_REGION"] == "eu-west-1" and "AWS_ACCESS_KEY_ID" not in env


def test_without_an_account_jobs_keep_their_old_path(cfg, monkeypatch):
    from jobs import executor
    from core import aws_account
    assert executor._aws_settings_args() == []
    monkeypatch.delenv("AWS_REGION", raising=False)
    monkeypatch.delenv("AWS_DEFAULT_REGION", raising=False)
    monkeypatch.setattr(executor, "_get_aws_credentials", lambda: {})
    # the job runs in the main region, account or not: its model id takes its profile
    # geography from the same reader (design 2026-11-01-bedrock-id-follows-region §3);
    # the old fixed us-west-2 would call an eu. id from a US region
    assert executor._build_cli_env({})["AWS_REGION"] == aws_account.region()


def test_the_fail_fast_client_uses_the_pinned_key_too(cfg, account, monkeypatch):
    import jobs.bedrock as jb
    called = []
    monkeypatch.setattr(jb, "_resolve_credentials", lambda: called.append(1) or {})
    c = jb.build_timeout_client(read_timeout=5, max_attempts=1, region="us-east-1")
    assert c._request_signer._credentials.get_frozen_credentials().access_key == "ASIAONE"
    assert called == []


@pytest.mark.asyncio
async def test_preflight_stops_on_a_broken_setup_and_goes_ahead_on_a_slow_check(cfg, account, monkeypatch):
    monkeypatch.setitem(aa._RESOLVERS, "ada", lambda rec: (_ for _ in ()).throw(
        aa.AccountError("ada_not_found", "ada was not found where it was at setup")))
    events, spawn = await _preflight(cfg)
    ev = next(e for e in events if e.get("code") == "CREDENTIALS_EXPIRED")
    assert "can't sign in" in ev["message"]
    spawn.assert_not_called()
    import time
    from core import session_unit
    monkeypatch.setattr(session_unit, "_ACCOUNT_PREFLIGHT_TIMEOUT_S", 0.2)
    monkeypatch.setattr(aa, "auth_check", lambda: time.sleep(2) or "expired")  # too late
    events, spawn = await _preflight(cfg)
    assert not any(e.get("code") == "CREDENTIALS_EXPIRED" for e in events)
    spawn.assert_called()


def test_a_non_owner_channel_cannot_repoint_the_account(cfg):
    from fastapi.testclient import TestClient
    from core import caller_identity
    from main import app
    before = cfg.get("auth_method")
    key = caller_identity.agent_key("sess-non-owner-channel", restricted=True)
    r = TestClient(app).post("/api/system/auth-method", json={"method": "sso"},
                             headers={caller_identity.HEADER: key})
    assert r.status_code == 403
    assert cfg.get("auth_method") == before


def test_polly_follows_an_account_connected_after_the_first_call(cfg, account, monkeypatch):
    from core import voice_synthesize as vs
    vs._get_polly_client.cache_clear()
    monkeypatch.setattr(aa, "active", lambda: False)
    first = vs._get_polly_client()
    monkeypatch.setattr(aa, "active", lambda: True)
    second = vs._get_polly_client()
    assert first is not second
    assert second._request_signer._credentials.get_frozen_credentials().access_key == "ASIAONE"
    vs._get_polly_client.cache_clear()


# ── Anthropic-direct is retired (design 2026-11-01-settings-account-merge §3) ──

def test_an_old_anthropic_direct_install_moves_onto_bedrock(cfg, account):
    cfg.update({"use_bedrock": False, "auth_method": "apikey"})
    cfg.set_secret("anthropic_api_key", "sk-old")
    assert aa.retire_anthropic_direct(cfg) is True
    assert cfg.get("use_bedrock") is True
    assert cfg.get("auth_method") == "ada"                 # the record's own sign-in
    assert cfg.get("anthropic_api_key") == "sk-old"        # nothing the person saved is deleted
    assert aa.retire_anthropic_direct(cfg) is False        # once


def test_without_a_record_the_method_is_unset_not_guessed(cfg):
    cfg.update({"use_bedrock": False, "auth_method": "apikey"})
    assert aa.retire_anthropic_direct(cfg) is True
    assert cfg.get("use_bedrock") is True and cfg.get("auth_method") is None
    cfg.update({"auth_method": "sso"})                     # a Bedrock install is left alone
    assert aa.retire_anthropic_direct(cfg) is False and cfg.get("auth_method") == "sso"



def test_a_bedrock_method_left_with_use_bedrock_false_is_kept(cfg):
    """Only an Anthropic-key method is replaced: a Bedrock key chosen with a stale
    use_bedrock=false keeps its method (and so its injected token)."""
    for method in ("bedrock_api_key", "sso"):
        cfg.update({"use_bedrock": False, "auth_method": method})
        assert aa.retire_anthropic_direct(cfg) is True
        assert cfg.get("use_bedrock") is True and cfg.get("auth_method") == method


def test_the_move_writes_no_secret_to_config_json(cfg, tmp_path):
    import json
    cfg.set_secret("anthropic_api_key", "sk-old")
    cfg.update({"use_bedrock": False, "auth_method": "apikey"})
    aa.retire_anthropic_direct(cfg)
    on_disk = json.loads((tmp_path / "config.json").read_text(encoding="utf-8"))
    assert on_disk["use_bedrock"] is True and "anthropic_api_key" not in on_disk


def test_model_names_are_translated_for_bedrock_whatever_the_old_flag_says(cfg):
    """Every spawn runs on Bedrock, so a stale use_bedrock=false must not send a bare
    model name (the CLI would hand it to Bedrock, which refuses it)."""
    from unittest.mock import MagicMock
    from core.prompt_builder import PromptBuilder
    from jobs import model_resolve as mr
    c = MagicMock()
    c.get = MagicMock(side_effect=lambda k, d=None: {"use_bedrock": False, "bedrock_model_map": {},
                                                     "default_model": "claude-sonnet-4-6"}.get(k, d))
    chat = PromptBuilder(config=c).resolve_model({})
    job = mr.resolve_job_model({"default_model": "claude-sonnet-4-6", "use_bedrock": False})
    assert chat.startswith("us.anthropic.") and job.startswith("us.anthropic."), (chat, job)


def test_jobs_find_node_22_in_the_shared_location_too(cfg, tmp_path, monkeypatch):
    """On a Hive, hive/bin/task-tools installs mise's tools into the replay user's shared
    location (core/feature_map/replay_user.shared_dir), not the home: a job's MCP servers
    still get the newest Node >= 22 from there."""
    from jobs import executor
    monkeypatch.setattr(executor, "_get_aws_credentials", lambda: {})
    monkeypatch.setenv("HOME", str(tmp_path / "home"))
    (tmp_path / "home" / ".local/share/mise/installs/node/20.1.0/bin").mkdir(parents=True)
    shared = tmp_path / "shared"
    node = shared / "mise" / "installs" / "node" / "22.21.1" / "bin"
    node.mkdir(parents=True)
    shared.chmod(0o750)
    monkeypatch.setenv("SWARM_REPLAY_SHARED_DIR", str(shared))
    assert executor._build_cli_env({})["PATH"].split(":")[0] == str(node)
    monkeypatch.setenv("SWARM_REPLAY_SHARED_DIR", "")
    assert not executor._build_cli_env({})["PATH"].startswith(str(shared))
