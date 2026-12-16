# Skill Builder

Create Agent skills to production quality.

## Skill Files

| File | Purpose |
|------|---------|
| `SKILL.md` | This workflow |
| `TEMPLATES.md` | Starter templates and patterns (MUST READ before creating) |
| `EXAMPLES.md` | Before/after examples |
| `CHECKLIST.md` | Validation checklist |

---

## Create a New Skill

### Step 1: Gather Requirements

Ask the user:
1. **What does the skill do?** (core capability)
2. **When should it activate?** (trigger contexts)
3. **What tools/scripts are needed?** (dependencies)
4. **What's the expected output?** (deliverables)
5. **What input quality issues are common?** (see Input Decomposition below)
6. **What does this assume the user knows?** (see User Assumptions below)

#### Input Decomposition

> [!IMPORTANT]
> **Most real-world inputs are messy.** If the domain typically has vague, incomplete, or poorly-structured input, the skill MUST include a transformation step.

Ask: "What does bad input look like in this domain?"

| Input Quality | Skill Must Include |
|---------------|-------------------|
| Usually clean and structured | No transformation needed |
| Sometimes vague or incomplete | Validation step that asks for clarification |
| Often messy or ambiguous | **Decomposition step** with probing questions to transform input |

**Decomposition step pattern:**
```markdown
### Step N: Decompose Input

Transform raw input into structured form using these probes:

| Probe | Purpose |
|-------|---------|
| "What specifically happened?" | Extract concrete actions |
| "What was the outcome?" | Capture measurable results |
| "How often does this occur?" | Establish patterns |
```

#### User Capability Assumptions

List what the skill assumes the user can do. For each assumption, either:
- **(a) Remove it** by adding a compensating step, OR
- **(b) Document it** as a prerequisite

| Assumption | Compensation Strategy |
|------------|----------------------|
| User can provide structured input | Add decomposition step |
| User knows domain terminology | Add glossary or explain inline |
| User can make judgment calls | Add decision logic with explicit criteria |
| User knows quality standards | Add validation checklist |

### Step 1.5: Identify the Hardest Parts

> [!CRITICAL]
> **State-of-the-art skills solve the hard problems, not just the easy ones.** Before designing the workflow, identify where experts struggle and novices get stuck.

Ask: "What are the 2-3 hardest judgment calls in this domain?"

**Signs of a hard judgment call:**
- Experts disagree on the right answer
- Multiple valid options exist
- Context determines the best choice
- Novices consistently get it wrong

**For each hard part, the skill MUST include:**

| Hard Part Type | Required Solution |
|----------------|-------------------|
| Ambiguous categorization | Disambiguation logic with explicit criteria |
| Quality/intensity judgment | Calibration guidance with thresholds |
| Context-dependent choice | Decision matrix or if/then rules |
| Subjective evaluation | Rubric with concrete examples |

**Example pattern for disambiguation:**
```markdown
| If X could be A or B... | Ask this to disambiguate |
|-------------------------|--------------------------|
| [Ambiguous situation 1] | Was the emphasis on [criterion]? → A. On [other criterion]? → B |
| [Ambiguous situation 2] | Did it primarily [test for A] or [test for B]? |
```

> [!WARNING]
> **A lookup table is not disambiguation.** If your skill has a reference table but no logic for handling cases that match multiple entries, it's incomplete.

### Step 1.7: Design for Progressive Disclosure

> [!IMPORTANT]
> **Skills share the context window.** Claude is already very smart -- only add information it doesn't already possess. Every token in a skill costs context budget.

**Three-tier context loading model (aligned with AIM progressive disclosure):**

| Tier | What | Budget | When Loaded |
|------|------|--------|-------------|
| **Metadata** | Frontmatter `name` + `description` | under 250 characters | Always (skill discovery) |
| **SKILL.md body** | Core workflow, steps, rules | <5,000 words | When skill is triggered |
| **Bundled resources** | references/, scripts/ | Unlimited on disk | Conditionally, on demand |

**Lazy skill pattern (default for all new skills):**
- SKILL.md = minimal stub (frontmatter + one-line purpose)
- INSTRUCTIONS.md = full workflow (what would otherwise be the SKILL.md body)
- At session start: agent sees one-liner for routing
- On invocation: agent reads INSTRUCTIONS.md for full instructions, then reference files as needed

**Design rules:**
- Metadata must be ruthlessly concise -- it's loaded in every session for routing
- Description must be under 250 characters (SwarmAI cuts a longer one in the skill listing)
- For always-tier skills: SKILL.md contains the complete workflow
- For lazy-tier skills: SKILL.md is a stub, INSTRUCTIONS.md has the workflow
- Move variant-specific details, lookup tables, and large reference data into separate files
- Use "Read REFERENCE.md for..." links instead of inlining everything
- If SKILL.md exceeds 300 lines, refactor: extract reference material to supporting files

**Context budget test:** Before finalizing, ask: "If I removed this section, would the skill still work for 80% of cases?" If yes, move it to a reference file.

### Step 2: Assess Complexity & Choose Structure

> [!CAUTION]
> **Default to Simple.** Only upgrade complexity if the skill genuinely needs it. Ask: "Would this skill work without this file?" If yes, don't add it.

**Complexity Assessment:**

| If the skill... | Then it's... |
|-----------------|--------------|
| Does ONE thing, linear flow, no scripts, <5 decision points | **Simple** |
| Multi-step workflow, needs reference tables, moderate domain knowledge | **Standard** |
| Many conditionals, requires scripts, extensive domain expertise, high failure modes | **Complex** |

**Structure by Complexity:**

| Complexity | Structure |
|------------|-----------|
| Simple | `SKILL.md` only |
| Standard | `SKILL.md` + `REFERENCE.md` or `EXAMPLES.md` |
| Complex | Above + `scripts/` + optional `TESTING.md` |

> [!TIP]
> **Signs you're over-engineering:**
> - Adding TESTING.md with obvious scenarios ("it should work")
> - Creating REFERENCE.md that repeats the workflow
> - Writing EXAMPLES.md when 2 inline examples suffice
>
> **Read TEMPLATES.md** for starter templates.

### Step 3: Determine Output Location

All user-created skills are saved to:
```
~/.swarm-ai/skills/<name>/SKILL.md
```

This is the standard location for user-created skills in the three-tier model (Built-in, User, Plugin).

### Step 4: Write the SKILL.md

Use templates from TEMPLATES.md. Ensure:
1. **Frontmatter** — valid YAML with `name` (must match folder name), `description`, and `tier`
2. **Description schema** — MUST follow this exact pattern (max 250 chars total):
   ```yaml
   name: skill-name
   description: >
     One-line purpose sentence.
     TRIGGER: "phrase1", "phrase2", "phrase3".
     DO NOT USE: when condition (use alternative-skill instead).
   tier: lazy
   platform: all
   ```
   - `name`: lowercase, hyphens, numbers only. Max 64 chars. Must match folder name.
   - `description`: max 250 characters. First line = purpose. Then TRIGGER, DO NOT USE.
   - `tier`: `lazy` (default — stub + INSTRUCTIONS.md) or `always` (full workflow in SKILL.md)
   - `platform`: `all` (default — works everywhere), `macos` (requires macOS APIs/hardware), or `desktop` (requires local display/audio/hardware). Skills tagged `macos` or `desktop` are automatically excluded on Hive (EC2 Linux). **Always ask: would this skill work on a headless Linux server?** If no → set `macos` or `desktop`.
   - `TRIGGER:` — quoted phrases the user would say to invoke this skill
   - `DO NOT USE:` — when a similar skill should be used instead, with explicit boundary
3. **"Why?" line** — one sentence after title explaining the problem this solves
4. **Workflow** — clear, numbered steps
5. **Progressive disclosure** — link to supporting files (only if needed)

**For lazy-tier skills (default):** Write the full workflow into `INSTRUCTIONS.md`. SKILL.md should be a minimal stub:
```markdown
---
name: my-skill
description: >
  One-line purpose.
  TRIGGER: "phrase1", "phrase2".
  DO NOT USE: when X (use Y instead).
tier: lazy
platform: all
---
# My Skill

> This skill loads full instructions on activation. Read INSTRUCTIONS.md before proceeding.
```

> [!TIP]
> The description's `TRIGGER:` and `DO NOT USE:` parts are critical for skill discovery and disambiguation.
> Without them, the agent guesses — and guesses wrong on similar skills.

### Step 4.5: Write Guardrails Section

> [!CRITICAL]
> **Every skill MUST have a Guardrails section.** This is the single most effective pattern for preventing agent execution failures. Without explicit prohibitions, LLMs take the shortest path and skip validation.

Add a `## Guardrails` section with 3-5 "DO NOT" rules specific to this skill's failure modes. These are **hard constraints**, not suggestions.

**Pattern:**
```markdown
## Guardrails

- DO NOT [skip specific validation step]. [Run/check] it even if output looks correct.
- DO NOT [assume common incorrect assumption]. Verify by [specific method].
- DO NOT [produce output without specific evidence/checkpoint].
- DO NOT [common shortcut that causes quality problems].
```

**How to identify guardrails:**
1. Ask: "What would a lazy execution of this skill look like?" → prohibit each shortcut
2. Ask: "What does this skill assume that might not be true?" → require verification
3. Ask: "When this skill fails, what's the root cause?" → prohibit the root cause behavior

**Examples by skill type:**

| Skill Type | Example Guardrails |
|------------|-------------------|
| Research | DO NOT synthesize conclusions from fewer than 3 sources. DO NOT cite a source without reading its full content via WebFetch. |
| Code generation | DO NOT skip the build/test step. DO NOT generate code without reading the existing codebase patterns first. |
| Document generation | DO NOT produce output without verifying all data points against source material. DO NOT use placeholder text in final output. |
| Data analysis | DO NOT report statistics without showing the underlying data. DO NOT skip outlier analysis. |

> [!TIP]
> **"DO NOT" is more reliable than "please verify"** for controlling LLM behavior. Positive instructions ("verify the output") are treated as suggestions. Negative constraints ("DO NOT skip verification") create hard boundaries. This is empirically validated across multi-agent systems.

### Step 4.6: Scripts (Complex skills only)

Name each script, what it does and its arguments in SKILL.md, which the agent reads when
the skill is used.

The agent runs scripts directly: `"$SWARM_BACKEND_BIN" py {SKILL_DIR}/scripts/generate.py --scope gcr`

### Step 5: Save and Notify User

After creating the skill file, inform the user:

**Skill saved to:** `~/.swarm-ai/skills/<name>/SKILL.md`

**⚠️ Important:** The new skill will be available in your **next chat session**. To use it now, start a new chat session.

**Why?** The Claude SDK client scans for skills once when a chat session starts, then reuses the same client throughout the session for performance. New skills created during the session are saved to disk and symlinked to `.claude/skills/`, but the current client won't detect them until it restarts. Starting a new chat session creates a new client that will discover the new skill.

---

## Validation Checklist (Quick)

Before declaring complete:
- [ ] `name` in frontmatter matches folder name (lowercase, hyphens, numbers, max 64 chars)
- [ ] `description` has: purpose sentence + `TRIGGER:` phrases + `DO NOT USE:` boundary (max 250 chars)
- [ ] `tier` is set: `lazy` (default) or `always`
- [ ] `platform` is set: `all` (default), `macos`, or `desktop` — ask "would this work on headless Linux?"
- [ ] **"Why?" line** present after title
- [ ] **Guardrails section** present with 3-5 "DO NOT" rules
- [ ] For lazy-tier: SKILL.md is stub, full workflow in INSTRUCTIONS.md
- [ ] For always-tier: SKILL.md contains full workflow, under 500 lines
- [ ] Structure matches complexity (not over-engineered)
- [ ] Examples show concrete input/output
- [ ] Consistent terminology throughout

Full checklist: **CHECKLIST.md**

---

## Troubleshooting

| Problem | Solution |
|---------|----------|
| Skill not discovered | Check description has trigger keywords |
| Frontmatter errors | Validate YAML syntax, check for reserved words |
| User confused by skill | Add Quick Start, improve decision density |

---

## Reference

- **TEMPLATES.md** — Starter templates and common patterns
- **EXAMPLES.md** — Before/after examples
- **CHECKLIST.md** — validation checklist
