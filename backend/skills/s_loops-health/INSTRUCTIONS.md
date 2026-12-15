# Self-Loops Health — Maintenance Engine

Diagnostic scan of SwarmAI's self-management loops. It reports what it found and
escalates only genuine judgment calls; it changes nothing itself.

**Core principle:** Detect → Report → Escalate only what needs human judgment.

## When to Run

- User asks "are loops healthy?", "check memory", "brain health"
- Proactively after shipping a major feature (>5 files changed)

## How to Run

Execute the health check script:

```bash
"$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/loops_health_check.py --json
```

The script is diagnostics only: it changes nothing (`--auto-fix` is accepted and ignored).

## Output Interpretation

The script outputs JSON with:
- `overall_score`: 0-100 (min of all dimension scores)
- `scores`: per-dimension breakdown
- `found`: how many checks did not pass
- `findings`: what was found (pass/warn/fail per check)

## Dimensions

| Name | Checks | What It Covers |
|------|--------|----------------|
| Probe self-validation | P0 | The MEMORY.md anchors the probes read still exist |
| Self-Context | C1, C2, C4 | Files present, agent-file freshness, uncommitted |
| Self-Memory | M1, M5, M6 | Distillation recency, DailyActivity archive, duplicate entry ids |
| Cross-Loop | X3 | DailyActivity→Memory lag |
| Brain Safety | B1-B4 | Remote exists, push recency, push health, critical files committed |
| Infrastructure | I1, I2, I5, I6 | Hook proof, DailyActivity today, stale locks, stale paused pipelines |

Corrections are not counted here: how often they recur is the north star's measure
(`"$SWARM_BACKEND_BIN" py -m scripts.north_star`).

## After Running

1. **Present the report** to the user: what was found, and which of those findings need
   their decision (Pending) — you judge that from each finding's detail
2. **For Pending items** — present options with your recommendation (use CONFLICT/MISSING template)
3. **If score <70** — suggest a focused investigation session
4. **If score ≥90** — brief confirmation, no details needed

## Report Format

```
## Summary: Found X | Pending Z

| Dimension | Score | Found |
|-----------|-------|-------|
| ...       | ...   | ...   |

## Pending (needs your decision)
| # | Finding | Options | My Lean |
...
```

## Scripts & Entry Points

| Script | Purpose |
|--------|---------|
| `scripts/loops_health_check.py` | Main engine — all checks + reporting |

## Verification

- [ ] Script ran without errors
- [ ] Score reported (0-100)
- [ ] Every dimension above checked
- [ ] Pending items presented with options
