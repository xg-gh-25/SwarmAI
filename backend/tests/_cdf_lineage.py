"""Real evidence roots for tests that build CDF inbox rows by hand.

A unit's origin is never read from its envelope: ``pipeline_v2._resolved`` asks
``provenance.lineage_origin`` (and ``lineage_person_only``) about its lineage on every read.
A hand-built row therefore says what it cites through the roots it names, registered in
the test's own CDF store (``SWARM_DATA_DIR`` is isolated per test):

- ``person``: a person's message (``user_message``, user trust): own work, and the person's
  words only;
- ``own``: own work that is not the person's words (a declared check's exit status,
  ``measured_field``);
- ``third_party``: a web page (``web_document``);
- ``unknown``: a root id in no store: its origin cannot be told.
"""
from __future__ import annotations

import uuid

ORIGINS = ("person", "own", "third_party", "unknown")


def roots(*origins: str) -> list[str]:
    """One root per name in *origins* (``ORIGINS``), registered where it needs to be; their
    ids, in order."""
    from core.ingestion import api_v2
    out = []
    for origin in origins or ("person",):
        tag = uuid.uuid4().hex
        if origin == "person":
            out.append(api_v2.register_root("user_message", f"s:input:{tag}", tag, "user"))
        elif origin == "own":
            out.append(api_v2.register_root("measured_field", f"s:input:{tag}", tag, "measured"))
        elif origin == "third_party":
            out.append(api_v2.register_root("web_document", f"https://example.com/{tag}", tag,
                                            "external"))
        elif origin == "unknown":
            out.append(f"root-unknown-{tag}")
        else:
            raise ValueError(f"unknown origin {origin!r}")
    return out


def legacy(cited_external: bool, strength: str = "user_explicit") -> list[str]:
    """The roots a fixture written for the envelope's old ``cited_external`` flag meant:
    external content whose origin cannot be told when set (an id in no store, as before);
    otherwise the person's message when it rests on their words, else own work."""
    if cited_external:
        return roots("unknown")
    return roots("person" if strength == "user_explicit" else "own")
