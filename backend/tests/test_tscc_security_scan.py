"""Where a password or a key stands in what a chat is given (``core.prompt_scan`` and
``GET /api/chat/{id}/security-scan``).

What must hold: each place names its part and the line in that part's text, and that line of
the text the panel shows is the one that holds the value; no raw value is ever returned; one
secret matched by two rules is one; a name in code is not a key; everything the model is
given is looked through, what a message carried included.
"""
import pytest
from fastapi.testclient import TestClient

from core import prompt_parts, prompt_scan, session_registry

KEY = "AKIA" + "ABCDEFGHIJKLMNOP"          # assembled, so no scanner takes this file for a leak
PEM = "-----BEGIN RSA PRIVATE " + "KEY-----\nMIIabc\ndef\n-----END RSA PRIVATE " + "KEY-----"
SID = "tscc-scan"


def _part(text, pid="tools"):
    return prompt_parts.part(pid, text)


@pytest.fixture
def scanned(client: TestClient):
    def go(*parts):
        session_registry.system_prompt_metadata[SID] = prompt_parts.publish({"fixed": list(parts)})
        resp = client.get(f"/api/chat/{SID}/security-scan")
        assert resp.status_code == 200
        return resp
    yield go
    session_registry.system_prompt_metadata.pop(SID, None)


def test_nothing_found(scanned):
    assert scanned(_part("ordinary words")).json() == {
        "scanned": True, "secrets": [], "secret_count": 0, "emails": []}


def test_a_key_is_named_by_its_part_and_its_line(scanned):
    resp = scanned(_part("rules", "soul"), _part(f"## Tools\n\n- region\naws_access_key_id = {KEY}\nmore"))
    assert resp.json()["secrets"] == [{"part": "tools", "line": 4, "value": "AK***"}]
    assert resp.json()["secret_count"] == 1
    assert KEY not in resp.text


@pytest.mark.parametrize("secret, value", [
    (f"key {KEY} here", "AK***"),
    ("password: " + "hunter2hunter2x", "hu***"),
    ("see https://u:" + "s3cretpass@example.com/x", "s3***"),
    (PEM, "--***"),
])
def test_the_line_named_is_the_line_shown_with_its_value_hidden(secret, value):
    text = f"first\nsecond\n{secret}\nlast"
    (place,) = prompt_scan.scan([_part(text)])["secrets"]
    shown = prompt_scan.mask(text).split("\n")
    assert place["line"] == 3 and place["value"] == value and value in shown[2]
    assert len(shown) == len(text.split("\n")) and shown[-1] == "last"
    for raw in (KEY, "hunter2hunter2x", "s3cretpass", "MIIabc"):
        assert raw not in "\n".join(shown)


def test_one_key_in_two_places_is_two_places_and_one_key():
    found = prompt_scan.scan([_part(f"a {KEY}"), _part(f"b\nc {KEY}", "days")])
    assert found["secret_count"] == 1
    assert [(s["part"], s["line"]) for s in found["secrets"]] == [("tools", 1), ("days", 2)]


_V = "abc123" + "DEF456xyz"          # assembled, like KEY


@pytest.mark.parametrize("secret, raw", [
    ("curl -u admin:" + "hunterpass https://x", "hunterpass"),
    ("export DB_PASSWORD=" + _V, _V),
    ("X-Vault-Token: hvs." + _V, _V),
    ("Authorization: Basic " + "dXNlcjpwYXNzd29yZA==", "dXNlcjpwYXNz"),
    ("Cookie: session=" + _V, _V),
    ("deploy --token " + _V, _V),
    ("DB_PASS=" + _V, _V),
    ("password: " + "s3cret.word", "s3cret"),
    ("glpat-" + "abcdefghij1234567890", "abcdefghij"),
    ("password: " + "correcthorsebattery", "correcthorse"),
    ("password: " + "482913", "482913"),
    ("-----BEGIN RSA PRIVATE " + "KEY-----\nMIIabc\ndef", "MIIabc"),      # its end was cut off
])
def test_what_a_terminal_or_a_config_prints_is_hidden_and_counted(secret, raw):
    found = prompt_scan.scan([_part(f"first\n{secret}")])
    assert found["secret_count"] == 1 and found["secrets"][0]["line"] == 2
    shown = prompt_scan.mask(f"first\n{secret}")
    assert raw not in shown and shown.count("\n") == f"first\n{secret}".count("\n")


def test_a_private_key_cut_off_is_hidden_whatever_follows_it():
    body = "MII" + "abc123" * 10
    text = "\n".join(["-----BEGIN ENCRYPTED PRIVATE " + "KEY-----", body, body, "$ export DB_PASSWORD=" + _V, "last"])
    shown = prompt_scan.mask(text).split("\n")
    assert body not in "\n".join(shown) and _V not in shown[3]
    assert shown[3].startswith("$ export DB_PASSWORD=") and shown[4] == "last"
    assert [s["line"] for s in prompt_scan.scan([_part(text)])["secrets"]] == [1, 4]


@pytest.mark.parametrize("text", [
    "Second pass: re-check the callers", "PASS: tests/test_a.py", "bypass: read-only", "token: per-session",
    "credentials: ~/.aws/credentials", "token: 每个会话一个新的", "git log -u main:file.py", 'api_key: "$OPENAI_API_KEY"',
    'password = "{password}"', '"api_key": "<your-key>"', "secret: tests/test_2.py", "token: https://example.com/a1b2c3",
    "password: get_password_from_env", "api_key = [REDACTED]", "", "allow_credentials=True", "`allow_credentials=True`.",
    "token: newSessionToken", "sessionToken: string)", "password=$PW", "curl -u user:password x", "PWD=/home/x/y1",
    "pass: 120/120", "max_token: 128000", '"token": "the next word"', "Authorization: every request needs a header",
    "docker run -u 1000:1000", "token: <your token here>"])
def test_a_name_in_code_a_placeholder_or_a_hidden_value_is_no_key(text):
    assert prompt_scan.scan([_part(text)])["secrets"] == []
    assert prompt_scan.mask(text) == text


def test_addresses_are_listed_once_and_masked(scanned):
    resp = scanned(_part("jordan@example.com and jordan@example.com, kim@example.org"))
    assert resp.json()["emails"] == ["jo***@example.com", "ki***@example.org"]
    assert "jordan@" not in resp.text


def test_what_a_message_carried_is_looked_through_too():
    """The resumed history and an attached terminal ride the message, not the system prompt,
    and hold the text most likely to carry a key."""
    from core.session_unit import SessionUnit
    from tests.test_prompt_parts import sent_with
    unit = SessionUnit(session_id=SID, agent_id="default")
    sent_with(unit, [_part(f"User: my key is {KEY}", "resume"), _part("password: " + "abcd1234efgh5678", "terminal")])
    meta = prompt_parts.publish({"fixed": [_part("clean", "soul")]}, unit)
    assert {s["part"] for s in prompt_scan.scan(meta["parts"])["secrets"]} == {"resume", "terminal"}


def test_a_chat_that_has_not_run_is_not_called_clean(client: TestClient):
    assert client.get("/api/chat/no-such-session/security-scan").json()["scanned"] is False
