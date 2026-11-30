"""CDF v2 evidence-source adapters.

Public modules ``s1_user``, ``s2_session``, ``s3_run``, ``s4_code`` and
``s6_external`` extract typed source units and hand them only to
``core.ingestion.api_v2``. There is no S5 module: the cross-run metrics source
was deleted, and the S5 id is kept only for stored rows.
"""

__all__ = ["s1_user", "s2_session", "s3_run", "s4_code", "s6_external"]
