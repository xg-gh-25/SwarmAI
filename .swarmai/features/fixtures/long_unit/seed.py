"""Start state `long-unit`: one thing learned today whose Chinese text is longer than the
backend sends at once, for the walk that reads its raw record to the end. The text is made up;
the store is the backend's own.
"""
import json
from contextlib import closing
from datetime import datetime, timezone

from core.ingestion.store import connect_rw

TEXT = "开头。" + "这一段要能一直读到最后。" * 1000 + "结尾。"
now = datetime.now(timezone.utc).isoformat()
claim = json.dumps({"kind": "cognition", "type": "guideline", "title": "Read a long record to its end", "what": TEXT}, ensure_ascii=False)
with closing(connect_rw()) as conn:
    conn.execute("""INSERT INTO ingestion_inbox
        (id,idem_key,source,source_ref,lane,payload,payload_schema,content_hash,envelope,
         project_snapshot,project_candidates,state,versions,created_at,source_v2)
        VALUES('cand-long','long','S7','session-1','session',?,'cognition:v2','h','{}','{}','[]','done','{}',?,'S7')""", (claim, now))
    conn.execute("""INSERT INTO ingestion_units
        (unit_id,candidate_id,claim_group,decision,destination,reason,state,updated_at)
        VALUES('cand-long.unit','cand-long',?,'{}',?,'already_exists','rejected',?)""",
        (claim, json.dumps({"store": "MEMORY", "relative_path": ".context/MEMORY.md"}), now))
    conn.commit()
