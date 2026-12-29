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



_ARN = "arn:aws:secretsmanager:us-west-2:111122223333:sec" + "ret:"      # assembled, like KEY
_NAME = "team/db/orders-main-Ab3dEf"


@pytest.mark.parametrize("text", [
    f"The database password is in {_ARN}{_NAME}.",
    f"`sec" + f"ret:{_NAME}`",
    f"DB_SECRET={_ARN}{_NAME}",
    f'"valueFrom": "{_ARN}{_NAME}:password::"',
    f"{_ARN}{_NAME}:password:AWSCURRENT:",
    f"{_ARN}prod1/orders-??????",
    _ARN.replace("arn:aws:", "arn:aws-cn:") + "orders2-Zz9yX8",
    f"--secret {_NAME}",
    f"|{_ARN}{_NAME}|orders|",                    # a table with no spaces, a tag, a written-out line break
    f"<td>{_ARN}{_NAME}</td>",
    f"DB_SECRET={_ARN}{_NAME}\\nnext",
    f"<b>sec" + f"ret:{_NAME}</b>",
    f"{_ARN}{_NAME}|{_ARN}{_NAME}|",
    f"{_ARN}{_NAME}:db_password::0a1b2c3d-1111-2222-3333-444455556666",
    f"Is it {_ARN}{_NAME}?",
    "sec" + "ret: us-west-2/app_v2/key.store-000000",
])
def test_the_name_of_a_stored_secret_is_no_key(text):
    assert prompt_scan.scan([_part(text)])["secrets"] == []
    assert prompt_scan.mask(text) == text


@pytest.mark.parametrize("before, raw", [
    ("aws_secret_access_key = ", "wJalrXUtnFEMI/K7MDENG/" + "bPxRfiCYEXAMPLEKEY"),
    ("sec" + "ret: ", "wJalrXUtnFEMI/K7MDENG/" + "bPxRfiCYEXAMPLEKEY"),
    ("SecretAccessKey: ", "Ab3/dEf+gH1" + "/jKlMn0pQrSt" + "UvWxYz123456" + "78AB"),
    ("sec" + "ret: ", "c2VjcmV0/dmFsdWU+" + "MTIzNDU2Nzg5MA=="),
    ("token: ", "c2VjcmV0" + "dmFsdWUxMjM0"),
    ("sec" + "ret: ", _V),
    ("sec" + "ret: ", "a1b2c3/d4e5f6-" + "Ab3dEf"),          # letters and digits mixed inside a word
    ("password: ", _NAME),                                    # a password may be any word
    (_ARN + _NAME + " password: ", "hunter2" + "hunter2x"),   # beside a name, not in it
    (_ARN + "orders-Ab3dEf?password=", _V),                   # and what is put on to one
    (_ARN + "orders/password=", _V),
    (_ARN + "orders-Ab3dEf=", _V),
    (_ARN + "orders-Ab3dEf:", _V),
    ("sec" + "ret: " + _NAME + "|", _V),
    (_ARN + "orders-Ab3dEf?password=", "correcthorse" + "battery"),
    (_ARN + "orders/password=", "482" + "913"),
    (_ARN + "orders-Ab3dEf:", "P@ss!w0rd" + "#9x"),
    (_ARN + "orders-Ab3dEf:", "a!b@c" + "#1"),
    (_ARN + "orders-Ab3dEf:", "Blue-Horse-" + "Sta7le"),
    (_ARN + "orders-Ab3dEf=", "#$%^&" + "*a1"),
    (_ARN + "orders-Ab3dEf=", "!$Xk9m" + "Pq2vLw"),
    (_ARN + "orders-Ab3dEf:password::", "0a1b2c3d" * 4),
    ("mysqldump --password ", "Blue/Horse-" + "Sta7le"),
    ("login --token ", "Blue/Horse-" + "Sta7le"),
    ("X-Vault-Token: ", "Blue/Horse-" + "Sta7le"),
])
def test_a_real_key_is_still_found(before, raw):
    found = prompt_scan.scan([_part(f"first\n{before}{raw}")])
    assert found["secret_count"] == 1 and found["secrets"][0]["line"] == 2
    text = f"first\n{before}{raw}"
    shown = prompt_scan.mask(text)
    assert raw not in shown and shown.endswith("***") and text.startswith(shown.removesuffix("***"))



def test_many_names_in_one_text_cost_what_as_many_keys_do():
    """Every value was compared with every ARN of the text: 8,000 of them took 4 seconds."""
    import time
    text = "\n".join(f"{_ARN}db/orders{n}-Ab3dEf" for n in range(8000))
    start = time.perf_counter()
    assert prompt_scan.mask(text) == text
    assert time.perf_counter() - start < 1.5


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
