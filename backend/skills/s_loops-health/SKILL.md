---
name: loops-health
disable-model-invocation: true
description: "Self-maintenance scan of context, memory, brain backup and infrastructure: report what it found, escalate only judgment calls. TRIGGER: \"loops health\", \"self-maintenance scan\", \"system self-check\", \"自检\"."
trigger:
  - loops health
  - self-loops health
  - are loops healthy
  - check self-evolution
  - memory health
  - knowledge health
  - context health
  - brain health
do_not_use:
  - post-change test runs and regressions (use qa)
  - machine or SwarmAI process health, CPU/RAM (use system-health)
tier: lazy
platform: all
---
# loops-health

> This skill loads full instructions on activation. Read INSTRUCTIONS.md before proceeding.
