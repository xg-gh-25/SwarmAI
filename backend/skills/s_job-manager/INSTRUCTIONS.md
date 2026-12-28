# Job Manager Skill

Manage scheduled background jobs in the Swarm Job System. System jobs are
defined in product code (`backend/jobs/system_jobs.py`). User jobs live in
`SwarmWS/Services/swarm-jobs/user-jobs.yaml`. The scheduler looks for due jobs every
minute inside the backend. Short jobs run one after another; long ones (every
`agent_task`, and a `script` whose `safety.timeout_seconds` is over 300) run beside them,
one at a time, so two long jobs due together run in turn.

## Tool — REST API (preferred)

`"$SWARM_BACKEND_BIN" api` calls the local daemon and sends this session's caller
credential itself (a write without one is refused): exit 0 on success, 1 with
`HTTP <status>: <reason>` on stderr, 2 when the daemon is not running.

```bash
# List all jobs with status
"$SWARM_BACKEND_BIN" api GET /api/jobs/ | "$SWARM_BACKEND_BIN" py -m json.tool

# Force-run a specific job (HTTP 409: it is already running, no second run was started)
"$SWARM_BACKEND_BIN" api POST /api/jobs/run --json '{"job_id":"weekly-maintenance"}'

# A job that takes minutes: start it in the backend and return at once
"$SWARM_BACKEND_BIN" api POST /api/jobs/run --json '{"job_id":"weekly-maintenance","background":true}'

# Scheduler status overview
"$SWARM_BACKEND_BIN" api GET /api/jobs/status | "$SWARM_BACKEND_BIN" py -m json.tool
```

## Tool — CLI (when backend unavailable)

```bash
"$SWARM_BACKEND_BIN" py -m jobs.job_manager <command> [options]
```

## Commands

### List all jobs
```bash
"$SWARM_BACKEND_BIN" py -m jobs.job_manager list
```
Returns array of all jobs (system + user) with status, last run, failure count.

### Create a user job
```bash
"$SWARM_BACKEND_BIN" py -m jobs.job_manager create --json '{
  "name": "<short name>",
  "type": "agent_task",
  "schedule": "0 1 * * 1-5",
  "prompt": "<what the job does each run>",
  "config": {},
  "safety": {
    "allowed_tools": ["mcp__<server>__<tool>"]
  }
}'
```
`allowed_tools` takes the real tool names of the MCP servers the user has connected
(`mcp__<server>__<tool>`; the Capabilities page lists them). `"allow_network": false` in
`safety` keeps the job's Bash off the network (an `agent_task` only; a `script` is refused).

### Edit a user job
```bash
"$SWARM_BACKEND_BIN" py -m jobs.job_manager edit JOB_ID --json '{
  "schedule": "0 0 * * 1-5",
  "prompt": "Updated prompt here"
}'
```

### Pause / Resume / Delete
```bash
"$SWARM_BACKEND_BIN" py -m jobs.job_manager pause JOB_ID
"$SWARM_BACKEND_BIN" py -m jobs.job_manager resume JOB_ID
"$SWARM_BACKEND_BIN" py -m jobs.job_manager delete JOB_ID
```

### Show full details
```bash
"$SWARM_BACKEND_BIN" py -m jobs.job_manager show weekly-maintenance
```

### Validate a cron expression
```bash
"$SWARM_BACKEND_BIN" py -m jobs.job_manager validate-cron "0 9 * * 1-5"
```

### Force-run a job immediately
```bash
"$SWARM_BACKEND_BIN" py -m jobs.scheduler --run-now JOB_ID
```

## Job Types

| Type | What It Does | Key Config |
|------|-------------|------------|
| `agent_task` | Headless Claude CLI with MCP tools | `prompt`, `safety.allowed_tools` |
| `script` | Run a shell command (a Python script: `python3 <path>`) | `config.command` |
| `maintenance` | Prune caches, clean state | System only (read-only) |

## Parsing User Intent

When a user requests a scheduled job, extract these fields:

1. **name** — Short descriptive name
2. **schedule** — Convert natural language to cron in UTC (see Timezone Conversion). For a
   user at UTC+8:
   - "every morning at 9am" → `"0 1 * * *"` (9:00 UTC+8 = 1:00 UTC)
   - "weekdays at 8am" → `"0 0 * * 1-5"` (8:00 UTC+8 = 0:00 UTC)
   - "every Monday at 10am" → `"0 2 * * 1"` (10:00 UTC+8 = 2:00 UTC)
   - "every hour" → `"0 * * * *"`
   - "twice daily" → `"0 2,14 * * *"` (10am, 10pm UTC+8)
   - "every Friday at 5pm" → `"0 9 * * 5"` (17:00 UTC+8 = 9:00 UTC)
3. **type** — Usually `agent_task` for natural-language tasks, `script` for commands
4. **prompt** — The task description (for `agent_task`)
5. **safety.allowed_tools** — Which MCP tools the job needs

### CRITICAL: Timezone Conversion

All cron schedules run in **UTC**. The user's timezone is in USER.md; if it is not there,
ask once. Always convert: `UTC_hour = user_hour - UTC_offset` (wrap around midnight; a wrap
also moves the day-of-week field).

Examples for a user at UTC+8:
- User says "9am" → `1` in cron (hour field)
- User says "8am" → `0` in cron
- User says "6pm" → `10` in cron
- User says "midnight" → `16` in cron (previous day in UTC)

### Common Tool Mappings

| User says | allowed_tools |
|-----------|--------------|
| "send me a Slack message" | `["mcp__slack-mcp__post_message", "mcp__slack-mcp__open_dm_channel"]` |
| "check my calendar" | the connected calendar MCP's view and search tools |
| "search the web" | `["WebFetch"]` |
| "write files" | (a file-writing tool is never given; the job writes through its result or its sandboxed Bash) |

## Workflow

### Creating a job from user request

1. Parse user intent into name, schedule, type, prompt, tools
2. **Validate the cron**: run `validate-cron` first
3. Run `create --json '{...}'`
4. Report in one line: name, schedule (user's local time), job ID, next run time

### Listing jobs

1. Run `list`
2. Format as a readable table with status indicators
3. Group by category (system vs user)

### Editing a job

1. Show current job details first (`show JOB_ID`)
2. Run `edit JOB_ID --json '{...}'` with only changed fields

## Safety Rules

- System jobs (`weekly-maintenance`, `ddd-refresh`, `log-patrol`, ...) are **read-only** from this skill
- Watched feeds (RSS, Hacker News, GitHub releases/trending, ...) are not jobs: the Inbox pulls them
  (its feed settings, or `feeds:` in `Services/swarm-jobs/config.yaml`)
- The time limit (`safety.timeout_seconds`) only catches a hang: it defaults to two hours.
  Leave it unset unless the job really must end sooner. A `script` that takes more than a
  few minutes is the exception: give it the limit it needs (over 300), so it does not hold
  the short jobs

## Error Handling

All commands return JSON. Check for `"error"` key in response:
```json
{"error": "User job 'uj-foo' not found"}
```

Common errors:
- Invalid cron expression → show the validation error, help user fix
- System job modification → explain it's read-only (system jobs are product code)
- Duplicate job ID → auto-resolved with timestamp suffix

