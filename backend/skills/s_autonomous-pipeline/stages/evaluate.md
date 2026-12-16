# EVALUATE

Read `artifacts/knowledge.md` first: what the project DDD (PRODUCT, PROJECT) and the Library hold for this request, and a map of everything the DDD holds. It is a starting set, not the whole DDD: when a requirement depends on the domain, look it up with your own words (`"$SWARM_BACKEND_BIN" cognition find --project <P> --query "<words>"`). Entries are leads; check them against the code. List the ids of entries you relied on in `knowledge_refs` (optional): an id from knowledge.md or from `cognition find` / `get`; any other id is refused.

One requirement is one run, however many parts it has: list every part as a task in PLAN, do them all in BUILD, and REVIEW and DELIVER the whole change once. Make separate runs only for requirements that do not depend on each other (each useful and revertible on its own), or when the user asks for separate landings. Decide it here, before any design is spent: when the requirement has more than one part, write `split` in requirements.json (`{"decision": "one" | "separate", "parts": [["R1"], ["R2", "R3"]], "reason"}`, every requirement in exactly one part) and say in `reason` what the parts depend on. `separate`: the next step lists the parts; abandon this run and create one run per part (independent parts are candidates for the person's Hives at the same time, AGENT R1). A wide plan's PLAN reply still lists task groups that share no file (`split_hint`), as a late second look.

Write `artifacts/requirements.json` using the full REQUIREMENTS schema. Use structured EARS fields; do not write `REQUIREMENTS.md`.

Required checks: RQ-1, RQ-2, RQ-4 (bugfix), RQ-5, RQ-6, RQ-8. Whether each acceptance criterion is verifiable and its negative / universal flags match its text is judged by the Gate-0 reviewer, in any language (no word list): weigh what it names and fix what you judge right; its verdict is a finding the REPORT shows, never the run's outcome.

Gate-0 is dispatched only for bugfix, or when `understanding.readings` has at least two reasonable readings. Before stage completion run `"$SWARM_BACKEND_BIN" pipeline-v1 gate0-start --project <P> --run-id <R> --artifact <json>`; if `required` is true, dispatch its handout `prompt` unchanged (four lines; the expert reads `PROMPT-FILE`). A negative/unparsed first answer requires exactly one second `gate0-start`; no third round. An answer that has not come back holds nothing: `stage-complete` goes on. `next` names whichever of these is due. Ask the user only through `decision-request` when the JSON passes DC-1, then follow INSTRUCTIONS "Asking a person".

Complete with `"$SWARM_BACKEND_BIN" pipeline-v1 stage-complete --project <P> --run-id <R> --artifact <json>` and continue.

A valid example of this stage's document, with placeholders for your own values: `"$SWARM_BACKEND_BIN" pipeline-v1 template requirements`.
