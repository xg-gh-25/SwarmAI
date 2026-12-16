---
name: frontend-design
description: "Build production-grade frontend UIs with a design database (styles, palettes, fonts, industry rules). TRIGGER: \"build a landing page\", \"create a website\", \"design a UI\", \"frontend prototype\". NOT FOR: reviewing an existing design."
version: 2.0.0
tier: lazy
---
# Frontend Design

> This skill loads full instructions on activation. Read INSTRUCTIONS.md before proceeding.

## Design system generator

Run the design system generator to get industry-specific style, color, typography, and anti-pattern recommendations:

```bash
"$SWARM_BACKEND_BIN" py scripts/search.py "<product description>" --design-system -p "ProjectName" -f markdown
```

## Before writing HTML, CSS or client-side JS for a UI pattern

Search the pinned Modern Web Guidance guides and follow the ones that match
(INSTRUCTIONS.md, section "Modern web guidance"):

```bash
"$SWARM_BACKEND_BIN" py scripts/web_guidance.py search "<2-5 word capability>"
```
