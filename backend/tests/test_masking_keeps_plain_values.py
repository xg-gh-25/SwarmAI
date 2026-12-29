"""What stands behind a secret's name and is no credential stays readable
(core/credential_patterns.plain_value_end), and every real one stays masked.

Measured in tool output: the most frequent masked thing was a test result
(``Counter({'pass': 12})``), then the name in a Secrets Manager ARN and the clock time of a
``date -u`` format. The agent then read a wrong result, and ``"last_pass":{`` lost its
bracket, which broke the JSON.

Both directions, on the three paths that mask: a tool's output for the model
(``redact_tool_text``), a displayed tool row (``redact_display``), a channel message and a
command's stderr (``redact_credentials``). Every value here is made up.
"""
from __future__ import annotations

import json
import time

import pytest

from core.credential_patterns import redact_credentials
from core.tool_summarizer import redact_display, redact_tool_text

ARN = "arn:aws:secretsmanager:us-east-1:111122223333:secret:"
PATHS = {
    "tool output": redact_tool_text,
    "display": lambda t: redact_display(t, 100_000),
    "channel": redact_credentials,
    "stderr": lambda t: redact_credentials(t, command_output=True),
}

PLAIN = [
    "Counter({'pass': 12})",
    "Counter({'pass': 12, 'fail': 1})",
    '{"pass": 12, "fail": 0}',
    '{"fail":0,"pass":12}',
    '"n_pass": 3',
    "nPass: 3, lastPass: 4",
    "total_pass=118 total_fail=0",
    '"last_pass":{"at":"2026-12-29T10:00:00Z","n":4}',
    '"last_pass": [1, 2]',
    '"last_pass": null, "pass": true',
    "pass: 98.5%",
    "pass: 12.",
    "last_pass=2026-12-29T10:00:00Z",
    '"last_pass": "2026-12-29 10:00:00"',
    '{"token": 5, "secret": false, "credentials": null}',
    '{"out": "{\\"n_pass\\": 3, \\"last_pass\\": {\\"at\\": 1}}"}', "pass: 12\\n",
    '"credentials": {}, "secret": []',
    f"{ARN}app/db-AbCdEf",
    f'"SecretArn": "{ARN}app/db-AbCdEf",',
    f'"valueFrom": "{ARN}app/db-AbCdEf:password::"',
    f"DB_PASSWORD={ARN}app/db-AbCdEf",
    f"see `{ARN}app/db-AbCdEf`.",
    "arn:aws-cn:secretsmanager:*:*:secret:app/*",
    "arn:aws:secretsmanager:${AWS::Region}:${AWS::AccountId}:secret:app/db-??????",
    "date -u +%Y-%m-%dT23:59:59Z",
    "date -u '+%Y-%m-%dT%H:%M:%SZ'",
    "date -u +%FT%H:%M",
    "date -u +%H:%M:%S",
    "date -ud2026-12-29T23:59:59Z +%s",
    "git log -u --since=2026-12-29T23:59:59Z",
]


@pytest.mark.parametrize("path", PATHS)
@pytest.mark.parametrize("text", PLAIN)
def test_a_value_that_is_no_credential_is_left(text, path):
    assert PATHS[path](text) == text


def test_the_json_around_an_object_stays_json():
    text = json.dumps({"last_pass": {"at": "2026-12-29", "n": 3}, "pass": 12})
    assert json.loads(redact_tool_text(text)) == json.loads(text)


# (text, the value that must not be readable). ``VALUE`` stands for a made-up one, put together
# here so that no line of this file pairs a secret's name with something that looks like one
MADE_UP = "x9F" + "kq2Lm"
REAL = [
    # digits only, behind a name that means a password
    ("password=84920175", "84920175"), ("password: 1234", "1234"), ('"passwd": 90210', "90210"),
    ("DB_PWD=84920175", "84920175"), ("db_pass=84920175", "84920175"), ("dbPass: 8492", "8492"),
    ("SMTP_PASS=8492", "8492"), ("userpass=8492", "8492"),
    # a digit run behind ``pass`` no count of tests has, and a flag's value
    ("pass=84920175", "84920175"), ("mysql --pass=8492", "8492"), ("deploy --token=849201", "849201"),
    # a number too long to be a count, and a quoted digit string
    ("token=" + "8492017536" * 3, "8492017536"), ('"token": "84920175"', "84920175"),
    ("token: 849201", "849201"), ('"access_token": [849201753648]', "849201753648"), ("client_secret=849201753648", "849201753648"),
    ('"access_token":849201753648', "849201753648"), ("secret=849201", "849201"),
    ("pass=849201", "849201"), ("USER=admin DB_PASS=8492", "8492"),
    # a value that only starts like a plain one
    ("pass=12ab34cd", "12ab34cd"), ("pass: 12|hunter2x", "hunter2x"), ("token=true4Fkq2", "true4Fkq2"),
    ("password=[VALUE]", "VALUE"), ("password={VALUE", "VALUE"),
    ("credentials={bob:VALUE}", "VALUE"), ("token={}VALUE", "VALUE"),
    ("token=[12]VALUE", "VALUE"), ("last_pass=2026-12-29x9Fk", "x9Fk"),
    ("password=2026-12-29", "2026-12-29"),
    ("password=[849201", "849201"), ("--token={8492}", "8492"), ("db_pass={8492", "8492"),
    ("password={}}.VALUE", "VALUE"), ("token=8492</|VALUE", "VALUE"),
    # a backslash that ends nothing
    ("password={\\VALUE", "VALUE"), ("token=8492\\VALUE", "VALUE"),
    ("token=true\\nVALUE", "VALUE"), ("password={}\\VALUE", "VALUE"),
    # a secret inside an object that is left open
    ('"last_pass":{"pass' + 'word":"VALUE"}', "VALUE"),
    ('"credentials": {"user": "bob", "secret' + '_key": "VALUE"}', "VALUE"),
    # no Secrets Manager ARN in front of it, or something put on to one
    ("app:secret:VALUE", "VALUE"), ("arn:aws:other:r:1:secret:VALUE", "VALUE"),
    (f"{ARN}app|VALUE", "VALUE"), (f"{ARN}app=VALUE", "VALUE"),
    (f"{ARN}app:password:VALUE", "VALUE"),
    # a user and a password that look a little like a time
    ("curl -u admin12:34:56 https://h", "34:56"), ("curl -u bob23:59 https://h", ":59 "),
    ("curl -u d2026-12-29T23:59x9Fk https://h", "59x9Fk"),
]


@pytest.mark.parametrize("path", ["tool output", "display"])
@pytest.mark.parametrize("text,value", REAL)
def test_a_real_one_stays_masked(text, value, path):
    text, value = text.replace("VALUE", MADE_UP), value.replace("VALUE", MADE_UP)
    out = PATHS[path](text)
    assert value not in out and "[REDACTED]" in out
    assert PATHS[path](out) == out, "a second pass changes nothing"


@pytest.mark.parametrize("path", ["channel", "stderr"])
@pytest.mark.parametrize("text,value", [
    ("password=849201753648", "849201753648"), ('"password": 849201753648', "849201753648"),
    ("--api-key=849201753648", "849201753648"), ("api_key=849201753648", "849201753648"),
    ("SECRET_KEY: 8492017536481", "8492017536481"), ("auth_token=849201753648", "849201753648"),
    ('"access_token":849201753648', "849201753648"), ("session_token=849201753648", "849201753648"), ("api_key=" + "84920175" * 3, "84920175"),
    ("api_key: 849201753648abcd", "849201753648"),
])
def test_long_digits_stay_masked_in_a_channel_message(text, value, path):
    assert value not in PATHS[path](text)


def test_the_reading_stays_linear():
    for text in ('"pass": 1, ' * 60_000, '"last_pass":{' * 40_000, "token=" + "[" * 300_000,
                 "token=" + "9" * 300_000, (ARN + "a|") * 10_000, ARN + "a" * 300_000,
                 "-u +" + "%H" * 100_000, "pass=" * 60_000):
        start = time.perf_counter()
        redact_tool_text(text)
        assert time.perf_counter() - start < 2.0, text[:20]
