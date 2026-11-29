"""Which features.yaml schema a Hive reads does not decide where a task goes
(core/swarm_out, core/carriers): a Hive behind the Host lists the repo's feature folder in
the run's feature check instead (core/feature_map/pipeline ``facts``).

Questions: (1) is a running EC2 or SSH Hive that reports an older schema, or none, still
offered; (2) does opening a round on such a Hive go ahead; (3) does a Hive's admission state
still give its build; (4) is Elastic Workers on another build of the Host's version still
current, and one on another version behind.
"""
from __future__ import annotations

import asyncio

import httpx

from core import swarm_out
from core.carriers import ec2, ssh


def _probe(schema):
    return {"streaming": 0, "saturated": False, "memory_percent": 10.0, "capable": True,
            "features_schema": schema, "build_id": None}


# ── (1) offers ──

def test_a_running_hive_on_an_older_schema_is_offered():
    for schema in (None, 1, 2):
        assert ec2.running_blocked(_probe(schema)) is None
        assert ssh.blocked(_probe(schema), {"general_tasks": True}, swarm_out.Needs()) is None
    assert ec2.running_blocked({**_probe(1), "saturated": True}) == ec2.SATURATED


# ── (2) the open ──

def test_opening_a_round_on_a_hive_on_an_older_schema_goes_ahead(monkeypatch):
    seen: list = []

    def handler(request):
        seen.append(request.url.path)
        return httpx.Response(200, json={"saturated": False, "work_orders": True, "fixed_reserved": True,
                                         "zero_touch": True, "features_schema": 1})
    monkeypatch.setattr(swarm_out, "_client", lambda inst, timeout=None: httpx.AsyncClient(
        base_url="http://hive", transport=httpx.MockTransport(handler)))
    assert asyncio.run(swarm_out._require_work_orders({"name": "old"}))["features_schema"] == 1
    assert seen == ["/api/chat/sessions/admission-state"]


# ── (3) what a Hive says ──

def test_admission_gives_the_build():
    base = {"streaming_count": 0, "saturated": False, "work_orders": True, "fixed_reserved": True,
            "zero_touch": True}
    assert ec2.parse_admission(base)["build_id"] is None
    from core import build_identity as bi
    ident = {"commit": "a" * 40, "digest": "b" * 64}
    ident["id"] = bi._tool().make_id(ident["commit"], ident["digest"])
    assert ec2.parse_admission({**base, "build": ident})["build_id"] == ident["id"]
    assert ec2.parse_admission({**base, "build": {**ident, "id": "f" * 16}})["build_id"] is None


# ── (4) Elastic Workers' image ──

def test_elastic_workers_of_another_build_is_current_and_another_version_behind():
    from core.carriers import agentcore as ac
    host_image = "2.5.5-b0123456789abcdef"
    assert not ac.image_behind("2.5.5", host_image) and not ac.image_behind("2.5.5-bffffffffffffffff", host_image)
    assert ac.image_behind("2.5.4-b0123456789abcdef", host_image)
