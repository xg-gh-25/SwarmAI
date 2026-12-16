# Token Estimator

## Overview

**Agents use the bundled script to estimate token counts for files.** Never perform manual calculations - always run the script for accurate, formatted results.

## Usage

When users need to:
- Estimate token count for files before AI processing
- Check if files fit within context windows
- Analyze file size for token budgeting
- Understand context window utilization

**Concrete triggers:**
- "estimate tokens for this file"
- "how many tokens is this?"
- "will this fit in context?"
- "count tokens in file"

## Instructions

You **MUST** use the bundled script for all token estimation requests. You **MUST NOT** perform manual calculations or math.

### Token Estimation Process

1. Run the script with the file path:
   ```bash
   "$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/estimate_tokens.py <filepath>
   # --window N: context window used for the % calc (default: the context-file budget
   #             of a 1M model; --help prints the live value). Pass a different window
   #             only when sizing against another budget:
   "$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/estimate_tokens.py --window 200000 <filepath>
   ```

2. **Preferred**: For command output, pipe directly from the source command:
   ```bash
   command | "$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/estimate_tokens.py
   ```

3. Alternative: Use echo only when direct piping isn't feasible:
   ```bash
   echo "content" | "$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/estimate_tokens.py
   ```

4. Present the script output directly to the user

### Best Practices

- **Always prefer piping from source commands** over echo when possible
- Run the actual command that generates the output rather than recreating it
- Use echo only as a fallback when the source command cannot be executed

## Deterministic Scripts

### scripts/estimate_tokens.py
Calculates token estimates with formatted output.

**Parameters:**
- `<filepath> [filepath ...]` - Files for token estimation
- Accepts piped input from stdin when no filepath provided
- `--window N` - context window for the percentage

**What it does:**
- Counts tokens with the same estimator the prompt assembly uses
  (`ContextDirectoryLoader.estimate_tokens`), so the number matches what enters context
- Calculates the percentage of the window
- Fails loudly if it cannot find that estimator, never a guessed number

**Output format:**
```
File: filename.txt
Estimated tokens: <N>
Context usage: <P>% of <window> tokens
```

An approximation suitable for planning, not exact counting.

## Common Mistakes

### Using Echo Instead of Source Commands
**Problem:** Using `echo` to recreate command output instead of running the source command
**Preferred:** `command | "$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/estimate_tokens.py`
**Acceptable:** `echo "content" | "$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/estimate_tokens.py` (when source unavailable)

### Manual Calculation or Guessing
**Problem:** Agent performs math or gives a number without running the script
**Fix:** Always run the script - never calculate manually
