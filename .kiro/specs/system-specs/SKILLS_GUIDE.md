# SwarmAI Skills Guide

Skills extend your AI agents with specialized capabilities — packaged as `SKILL.md` files that Claude discovers and invokes automatically based on your request.

---

## How Skills Work

1. Skills are directories containing a `SKILL.md` file with YAML frontmatter + Markdown instructions
2. When you enable a skill for an agent, it becomes available as a tool
3. Claude reads the skill's description and autonomously decides when to use it
4. The skill's instructions guide Claude on how to complete the task

```
User sends message → Claude matches skill by description → Invokes skill tool → Follows instructions → Returns result
```

---

## Skill Structure

### Minimal Skill (single file)

```
my-skill/
└── SKILL.md
```

### Multi-file Skill

```
pdf-processor/
├── SKILL.md           # Required — main skill definition
├── REFERENCE.md       # Optional supporting docs
└── scripts/
    └── fill_form.py   # Optional helper scripts
```

---

## SKILL.md Format

YAML frontmatter followed by Markdown instructions:

```yaml
---
name: pdf-processor
description: >
  Extract text, fill forms, merge PDFs.
  Use when working with PDF files, forms, or document extraction.
---

# PDF Processing

## Instructions
1. Use Read tool to open PDF files
2. Extract text using pdfplumber
3. Return structured output

## Requirements
- pypdf
- pdfplumber
```

### Frontmatter Fields

| Field | Required | Description |
|-------|----------|-------------|
| `name` | Yes | Unique skill identifier (kebab-case) |
| `description` | Yes | What the skill does — Claude uses this to decide when to invoke it |
| `tier` | No | `always` or `lazy` (default: `lazy`). Always-tier skills have their full SKILL.md injected into the system prompt (~100 tokens each, currently 15 skills). Lazy-tier skills get a stub injection (~25 tokens each, currently 46 skills) and the agent reads INSTRUCTIONS.md on invoke. |
| `platform` | No | `all`, `macos`, or `desktop` (default: `all`). ProjectionLayer filters skills by the current `SWARMAI_MODE` environment variable — skills with a non-matching platform are not projected. |

The description is critical — it's how Claude discovers your skill. Be specific about when it should be used.

### Injection Tiering

Skills use a two-tier injection model to balance discoverability against token budget:

- **Always-tier** (`tier: always`): Full SKILL.md content injected into system prompt. Use for high-frequency skills that must be instantly available (e.g., self-evolution, save-memory). ~100 tokens per skill, 15 skills currently.
- **Lazy-tier** (`tier: lazy`): Only a stub (name + description + trigger hints) injected into system prompt. When the agent decides to invoke the skill, it reads the full INSTRUCTIONS.md at runtime. ~25 tokens per stub, 46 skills currently.

Platform filtering happens at projection time: `ProjectionLayer` checks each skill's `platform` field against `SWARMAI_MODE` and only projects matching skills into the workspace.

---

## Three-Tier Skill System

Skills are discovered from three directories in precedence order (first-seen folder name wins):

| Tier | Location | Precedence | How Added |
|------|----------|------------|-----------|
| Built-in | `backend/skills/` | Highest | Ships with app, always projected |
| User | `~/.swarm-ai/skills/` | Medium | Uploaded via ZIP or created with AI |
| Plugin | `~/.swarm-ai/plugin-skills/` | Lowest | Installed via Plugin Manager |

### Skill Discovery via SkillManager

`SkillManager` scans all three tier directories, applies precedence, and maintains an in-memory cache:

```python
cache = await skill_manager.scan_all()
# Returns: dict[str, SkillInfo] keyed by folder_name
# SkillInfo: name, description, path, source_tier, is_builtin
```

Cache is invalidated when a Brain or plugin changes the skill set and rebuilt with an asyncio lock to prevent races.

### Skill Projection (ProjectionLayer)

Skills are projected as symlinks into the workspace for Claude SDK discovery:

```
~/.swarm-ai/skills/my-skill/SKILL.md
        ↓ symlink
~/.swarm-ai/SwarmWS/.claude/skills/my-skill → ~/.swarm-ai/skills/my-skill
        ↓ SDK discovery
setting_sources=["project"] → SDK scans {cwd}/.claude/skills/
```

Projection rules:
- Built-in skills: always projected unconditionally
- User/plugin skills: projected based on agent's `allowed_skills` list or `allow_all` flag
- Stale symlinks (skills no longer available) cleaned up on every projection pass
- Symlink targets validated against known tier directories before creation

---

## Managing Skills

Skills are folders on disk (a `SKILL.md` each): add, edit or remove one in its tier
directory; the skill cache is rebuilt at the next start (or when a Brain or plugin is
installed).

### Install from Plugin Marketplace

1. In chat, `/plugin install {name}@{marketplace}` installs from a marketplace an
   earlier version already cloned (nothing clones or refreshes a marketplace now)
2. Plugin skills are extracted to `~/.swarm-ai/plugin-skills/`

The `PluginManager` handles:

- **Plugin install**: Extracts skill directories from the marketplace repo to `~/.swarm-ai/plugin-skills/`, writes `PluginMetadata` JSON
- **Plugin uninstall**: Removes skill directory and cleans up symlinks
- **Cache**: Marketplace data cached locally in `~/.swarm-ai/marketplace-cache/{marketplace_name}/`

---

## Writing Effective Skills

### Description Tips

The `description` field determines when Claude uses your skill. Good descriptions:

```yaml
# ✅ Good — specific trigger conditions
description: >
  Generate PowerPoint presentations from outlines or data.
  Use when the user asks to create slides, presentations, or .pptx files.

# ❌ Bad — too vague
description: Help with documents
```

### Instruction Tips

- Be specific about which tools to use (Read, Write, Bash, etc.)
- Include step-by-step procedures
- Specify output formats and file paths
- Add safety rules for destructive operations
- Reference helper scripts if included

### Example: Code Review Skill

```yaml
---
name: code-review
description: >
  Review code for bugs, security issues, and best practices.
  Use when the user asks for a code review or wants feedback on their code.
---

# Code Review

## Instructions
1. Use Read tool to examine the specified files
2. Analyze for:
   - Logic errors and edge cases
   - Security vulnerabilities
   - Performance issues
   - Code style and readability
3. Provide structured feedback with severity levels
4. Suggest specific fixes with code examples

## Output Format
- Group findings by severity (Critical, Warning, Info)
- Include file path and line number for each finding
- Provide a summary at the end
```

### Example: Report Generator Skill

```yaml
---
name: weekly-report
description: >
  Generate weekly status reports from project data.
  Use when the user asks for a weekly report, status update, or progress summary.
---

# Weekly Report Generator

## Instructions
1. Gather data from the current project context
2. Identify completed tasks, in-progress work, and blockers
3. Generate a structured report with:
   - Executive summary (2-3 sentences)
   - Completed items
   - In-progress items with status
   - Blockers and risks
   - Next week priorities

## Safety Rules
- Never include sensitive credentials or API keys in reports
- Summarize rather than copy raw data
```

---

## Security

Skills run within the agent's security sandbox with multiple protection layers:

### PreToolUse Hook (Layer 4: skill_access_checker)

```python
# Only added when enable_skills=True AND allow_all_skills=False
def create_skill_access_checker(allowed_skills, builtin_skills):
    async def checker(tool_name, tool_input):
        skill_name = tool_input.get("skill_name")
        if skill_name in builtin_skills:
            return "allow"  # Built-in always allowed
        if skill_name not in allowed_skills:
            return "deny"   # Not in agent's allowed list
        return "allow"
```

### Additional Protections

- **Workspace isolation**: File access restricted to agent's sandbox directory
- **Bash command protection**: Regex blocks operations outside workspace boundary
- **Symlink validation**: Targets verified against known tier directories
- **System-managed folder protection**: HTTP 403 on delete/rename of system folders

---

## Troubleshooting

| Issue | Solution |
|-------|----------|
| Skill not appearing in agent config | Check that `SKILL.md` exists and has valid YAML frontmatter |
| Skill not being invoked | Improve the `description` — Claude matches on this text |
| Skill invocation blocked | Verify the skill is enabled for the agent |
| Symlinks missing after adding a skill | Restart the app (the skill cache and projection are rebuilt at start) |
| Plugin skill shadowed | Built-in > user > plugin precedence; rename to avoid conflicts |
| Skill cache stale | Restart the app |
