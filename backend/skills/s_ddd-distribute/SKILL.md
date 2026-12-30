---
name: ddd-distribute
description: "Package a DDD as an Open-Plugins plugin and/or an internal package (e.g. AIM) for the destination the person names. TRIGGER: \"distribute this ddd\", \"package ddd\", \"make a plugin from this ddd\". NOT FOR: creating a DDD (s_project-manager)."
tier: lazy
---
# DDD Distribute (s_ddd-distribute) — the distribution step of the DDD lifecycle

Render a **grown DDD** into a **distributable capability package** so another agent
host (Claude Code, Kiro, a public consumer, ...) can install and use it: an **Open-Plugins
plugin** (target `open-plugin`) and/or a package for an internal package manager (e.g. AIM)
(target `aim-capabilities`).

This skill is a **thin human-in-the-loop wrapper** — all packaging logic lives in
`core/ddd_packager.py`. The skill's job is: ask the person for the destination → call the
packager → surface warnings and the built path.

## The reach model (READ BEFORE RUNNING)

Publishing from a Brain is on demand, to one destination the person names, under that
destination's own rules (SWARMAI.md § My Brain). Nothing about reach is declared in the
Brain ahead of time, and a `distribution` block an older version kept in `aim.json` is
not read.

- **The person names the destination.** Ask which package it is (`open-plugin`, an
  Open-Plugins plugin; `aim-capabilities`, a package for the internal package manager)
  and where it goes. Never pick a destination for them.
- **Inside or outside.** A destination outside the organization (a public repository,
  for example) is `--external`: refused for a project that is not public (its level is on its
  Brain page, and only the person lowers one), the internal-string filter then applies, and
  the AIM package leaves the internal toolchain skills out.
- **Emit ≠ publish.** `--publish` is a publish, always outside (it implies `--external`):
  every content-scan finding blocks it. An emit-only pass still blocks on secrets and
  home-machine paths.
- **Two filters, always.** Private knowledge and SwarmAI-specific content stay in; the
  packager's content-safety scan runs over the emitted tree, and the person reviews the
  package before it is delivered.

## Workflow

1. **Locate the DDD** — resolve `<workspace>/Projects/<name>/` (the DDD dir).
2. **Ask for the destination** — which target(s), where they go, and whether this is an
   emit-only pass or a publish.
3. **Render** — run `scripts/distribute.py` with those targets. The packager: emits each
   target tree, runs the content-safety scan over the EMITTED tree, and aborts
   (fail-closed) on any secret / host-path (any target) or internal-string (an external
   destination's publish).
4. **Return the path(s)** — report the built package dir(s) + any scan warnings +
   which skills were included (class-B domain) vs excluded (class-A enablement /
   internal toolchain). With `--with-enablement` the declared native skills (`s_ddd-manager`,
   `s_ddd-persist`) come from SwarmAI's current templates, not from the Brain: relay any
   warning that a Brain's own copy was not shipped or a declared skill has no source
   (a retired template such as `s_ddd-pipeline` is no longer shipped). Point the human at the install command:
   - external → push to the public code host, then `bash install.sh` (or the agent host's
     plugin install command)
   - internal → a code review / PR into the internal package, then the internal package
     manager's install command (e.g. `aim plugins install <Pkg>`)

## Invocation

```bash
# Read-only staleness check — run this FIRST when a package already exists:
"$SWARM_BACKEND_BIN" py scripts/distribute.py --ddd <path/to/Projects/NAME> --out <out_dir> --check-stale

# Emit:
"$SWARM_BACKEND_BIN" py scripts/distribute.py --ddd <path/to/Projects/NAME> --out <out_dir> \
  --targets open-plugin[,aim-capabilities] [--external] [--publish]
```

- `--targets` → the destination kind(s) the person named; required to emit.
- `--external` → the destination is outside the organization (internal-string filter on).
- `--publish` → a publish: every scan finding blocks it (implies `--external`).
- `--check-stale` → **do NOT emit; answer "did the source move since we last packaged?"**
  Exit codes: **0** = at least one target checked and all fresh · **1** = at least one target
  is stale (re-emit) · **2** = nothing was checked (no emitted target under `--out`, or a
  typo'd path — deliberately NOT 0, so a CI/job cannot read "checked nothing" as green).
  Run it before emitting: a package built before a source fix stays wrong indefinitely and
  nothing else reports it — that silence is the failure this flag exists to break.
- The script only ORCHESTRATES — it never contains packaging logic.

## What this skill does NOT do

- It does not run the package manager, `git`, or `gh` — building/committing/pushing the emitted
  package is the human's step (crosses auth + build-duration walls).
- It does not choose a destination, ever: the person names it each time.
