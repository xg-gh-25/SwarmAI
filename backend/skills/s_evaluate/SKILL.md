---
name: evaluate
description: "Evaluate a request against the project's DDD: GO/DEFER/REJECT/ESCALATE with scope and acceptance criteria. TRIGGER: \"evaluate this request\", \"should we build this\", \"triage this\", \"值不值得做\". NOT FOR: open research (deep-research)."
tier: always
---
# Requirement Evaluation

Evaluates any incoming requirement, feature request, or task against the 4 DDD
questions before work on it starts.

Works at L0 (structures any request with effort/impact). Gets autonomous
judgment at L2 (DDD docs provide strategic alignment, feasibility, and history).

## The 4 Questions

Every evaluation answers these, in order:

| # | Question | Source | Without DDD |
|---|----------|--------|-------------|
| 1 | **Should we do this?** | PRODUCT.md (strategic alignment) | Ask the user |
| 2 | **Can we do this?** | TECH.md (feasibility, constraints) | Estimate from request |
| 3 | **Have we tried this?** | IMPROVEMENT.md (past lessons) | No historical context |
| 4 | **Should we do it now?** | PROJECT.md (current priorities) | Assume yes |

## Workflow

### Step 1: Parse the Request

From the user's message, extract:
- **What:** one-sentence description of the requirement
- **Why:** stated motivation or inferred business value
- **Who:** who benefits (end user, developer, internal team)
- **Constraints:** deadlines, dependencies, blockers mentioned

If the request is too vague to parse (e.g., "improve things"), ESCALATE immediately:
> "I need more specifics to evaluate this. What specifically should improve, and what would success look like?"

### Step 2: Answer the four questions (L2 with DDD docs)

Read the DDD docs and answer each question with the evidence it rests on (the doc and
section it came from):

- **Strategic alignment** (PRODUCT.md): which priority it serves, or which non-goal it conflicts with
- **Feasibility** (TECH.md): an existing pattern or a new one, the unknowns, the rough size
- **Historical lessons** (IMPROVEMENT.md): "What Failed" for similar past attempts, "What Worked" for applicable patterns
- **Current priority** (PROJECT.md): whether it unblocks the current focus, supports it, or distracts from it

The recommendation in Step 4 is argued from those four answers.

### Step 3: At L0 (No DDD Docs)

Instead of the four answers, structure the request:

```markdown
## Evaluation: <requirement title>

### What
<one-sentence description>

### Effort Estimate
<T-shirt size: S/M/L/XL based on request complexity>

### Impact Estimate
<T-shirt size: S/M/L/XL based on stated motivation>

### Questions Before Proceeding
1. <what's unclear>
2. <what could go wrong>
3. <what's the success criteria>

### Recommendation
<GO / DEFER / ESCALATE with reasoning>
```

### Step 4: Produce Recommendation

Based on the four answers (L2) or the structured analysis (L0):

| Recommendation | When | Action |
|---------------|------|--------|
| **GO** | Aligned, feasible, not contradicted by history, and worth doing now; no blockers | Define scope + acceptance criteria. |
| **DEFER** | Worth doing but not now, or blocked by current priorities | Add to PROJECT.md backlog with reasoning. |
| **REJECT** | Conflicts with non-goals, or the same approach already failed with nothing changed | Explain why. Suggest alternative if one exists. |
| **ESCALATE** | Ambiguous scope, conflicting signals, or information missing to answer the questions | Surface specific questions to user. Don't guess. |

### Step 5: Output

**Present to user:**

```markdown
## Evaluation: <requirement title>

### Answers (L2 only)
| Question | Answer | Evidence |
|----------|--------|----------|
| Strategic alignment | Serves priority #2 | PRODUCT.md § Strategic Priorities |
| Feasibility | Needs a new pattern, ~3 sessions | TECH.md § Architecture |
| Historical lessons | A similar approach worked for context loading | IMPROVEMENT.md § What Worked |
| Current priority | Important but not blocking the current focus | PROJECT.md § Current Focus |

### Recommendation: GO

### Scope
<what's included and what's excluded>

### Acceptance Criteria
1. <criterion 1>
2. <criterion 2>
3. <criterion 3>
```

**Structured form (L1+, shown with the evaluation):**
```json
{
  "requirement": "...",
  "answers": {
    "strategic": "...",
    "feasibility": "...",
    "historical": "...",
    "priority": "..."
  },
  "recommendation": "GO",
  "scope": "...",
  "acceptance_criteria": ["...", "..."],
  "escalation_questions": []
}
```

## Rules

- **Never REJECT without explaining why** — the user deserves reasoning
- **DEFER is not REJECT** — deferred items get logged in PROJECT.md for future triage
- **L0 evaluation is still valuable** — structuring a vague request IS the evaluation

## Inside a pipeline run

Stage progress is recorded by `"$SWARM_BACKEND_BIN" pipeline-v1`
(`stage-complete --project <PROJECT> --run-id <RUN_ID>`), never by this skill. Standalone,
the evaluation shown to the user is the whole hand-off.

## Verification

Before marking this task complete, show evidence for each:

- [ ] **Four questions answered** — each with the evidence behind it (or T-shirt sizing at L0)
- [ ] **Recommendation stated** — explicit GO / DEFER / REJECT / ESCALATE with reasoning tied to the four answers
- [ ] **Acceptance criteria defined** — numbered, testable criteria for what "done" looks like (GO) or clear rationale for deferral/rejection
- [ ] **Scope boundaries set** — what is included and what is explicitly excluded from the scope
- [ ] **Evaluation recorded** — the structured form shown in chat (L1+), or the structured output (L0)
