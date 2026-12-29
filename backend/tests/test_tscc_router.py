"""``GET /api/chat/{id}/system-prompt``: the parts with their texts, for the "What Swarm
sees in this chat" panel.

Checked against the in-memory registry: the parts and their total come back, a chat that has
not run answers with none (200, never a 404), a secret value never leaves in a text, and
what the panel's cards need (``missing``, ``degraded``, ``window``, ``facts``) survives the
response model, which drops any field it does not declare.
"""
import pytest
from fastapi.testclient import TestClient

from core import prompt_parts, session_registry

SID = "tscc-parts"


@pytest.fixture
def published():
    def put(*parts, **extra):
        session_registry.system_prompt_metadata[SID] = prompt_parts.publish(
            {"fixed": list(parts), "window": 200_000, **extra})
    yield put
    session_registry.system_prompt_metadata.pop(SID, None)


def _get(client):
    resp = client.get(f"/api/chat/{SID}/system-prompt")
    assert resp.status_code == 200
    return resp.json()


def test_the_parts_come_with_their_texts_and_their_sum(client: TestClient, published):
    published(prompt_parts.part("soul", "## Soul\njudgment", file="SOUL.md"),
              prompt_parts.part("days", "## Daily Activity\n- a", facts={"count": 22}))
    body = _get(client)
    assert [(p["id"], p["group"], p["file"]) for p in body["parts"]] == [
        ("days", "chat", None), ("soul", "works", "SOUL.md")]
    assert body["parts"][0]["facts"] == {"count": 22}
    assert body["parts"][1]["text"] == "## Soul\njudgment"
    assert body["total_tokens"] == sum(p["tokens"] for p in body["parts"]) > 0
    assert body["window"] == 200_000 and body["degraded"] == ""
    assert "fixed" not in body


def test_a_file_that_changed_since_reaches_the_panel_and_its_place_does_not(client: TestClient, published, tmp_path):
    path = tmp_path / "STEERING.md"
    path.write_text("## Rules\nAsk.\n", encoding="utf-8")
    st = path.stat()
    published(prompt_parts.part("steering", "## Rules\nAsk.", file="STEERING.md", path=str(path),
                                facts={"load": "whole", "version": f"{st.st_mtime_ns}:{st.st_size}"}))
    assert "changed" not in _get(client)["parts"][0]["facts"]
    path.write_text("## Rules\nAsk, then say why.\n", encoding="utf-8")
    body = _get(client)
    assert body["parts"][0]["facts"]["changed"] == 1 and body["parts"][0]["facts"]["now_tokens"] > 0
    assert str(tmp_path) not in str(body)


def test_a_chat_that_has_not_run_has_no_parts(client: TestClient):
    body = client.get("/api/chat/nonexistent-session/system-prompt")
    assert body.status_code == 200
    assert body.json()["parts"] == [] and body.json()["total_tokens"] == 0


def test_what_did_not_go_in_reaches_the_panel(client: TestClient, published):
    published(prompt_parts.missing_part("soul", file="SOUL.md"),
              degraded="missing_core_sections: Soul")
    body = _get(client)
    assert body["degraded"] == "missing_core_sections: Soul"
    assert body["parts"][0]["missing"] is True and body["total_tokens"] == 0


def test_a_key_never_leaves_in_a_text(client: TestClient, published):
    key = "AKIA" + "ABCDEFGHIJKLMNOP"
    published(prompt_parts.part("tools", f"## Tools\naws_access_key_id = {key}\nend", file="TOOLS.md"))
    body = _get(client)
    assert key not in str(body)
    assert body["parts"][0]["text"] == "## Tools\naws_access_key_id = AK***\nend"
