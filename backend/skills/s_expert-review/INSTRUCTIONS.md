# Expert review — native mode

You wrote and tested a change natively (no pipeline run). Before you commit it, decide
whether it needs review experts, and which. This is your judgment (AGENT.md R2, design
`2026-10-24-swarmai-usable-by-anyone.md` P6); nothing gates the commit. In a pipeline run
do NOT use this skill: the pipeline runs its own Gate-0 and REVIEW stage (except a research
run, which has no REVIEW stage: its THINK card sends the report's claims here).

## 1. Decide who reviews

Read the diff, then pick from CATALOG.md:

| The change | Call |
|---|---|
| Ordinary logic of some size (more than a few lines of real code) | `correctness` |
| Auth, permissions, input validation, credentials, network, file paths, shell commands | `security` (when the risk is high or the diff is large, ask it to do its "High-risk change" section) |
| Concurrency, locks, async, retries, shared state | `concurrency` |
| A state machine or lifecycle | `state-machine` |
| A public interface, schema or data format | `api-contract` |
| Several modules, or callers changed | `integration` |
| A hot path or large data | `performance` |
| Background jobs, retries, timeouts, logging, failure recovery | `operational` |
| A page or a mockup, new or laid out anew (before you show it to anyone), or a UI interaction | `ux` |
| The same, when the page persuades (a product or launch page, not a tool or a report) | `ux` and `content-visual` |
| A tiny change or docs only | usually nobody |

A content work (a deck, poster, long page or report, or platform copy; usually from the
content engine `s_pollinate`) is reviewed by the content experts instead. They read the
work, not a code diff:

| The work | Call |
|---|---|
| States facts, numbers, quotes or positioning | `content-accuracy` |
| Is rendered (deck, poster, page) | `content-visual` |
| Has copy for readers on a platform, or slide text | `content-copy` |

A repository's own guidance can ask for more (its AGENTS.md or `.swarmai/review.md`,
injected when you start working there): follow it in that repository. If the user said
not to review, do not.

## 2. Run them

One sub-agent per expert, in parallel, with the Agent tool:

- `subagent_type: "pipeline-expert"` (no edit tools, bounded effort); the prompt's
  first line is `EXPERT-ID: <id>`.
- Name the expert's prompt file by its absolute path: this skill's base directory joined
  with the relative path in CATALOG.md.
- Give the expert what it needs and nothing it does not: the repository root (the
  absolute path of the checkout under review, on its own `Repository:` line, with the
  sentence "Read code only here; never search the filesystem for it."), the changed
  files (or the exact `git diff` command), how its code is run (the interpreter or test
  command, on a `Run:` line), what the change is for, and anything in
  `.swarmai/review.md`. When this change is not the first fix of the same area or
  symptom family in this piece of work (the session, or earlier rounds of the same run),
  list the earlier fixes in one line each on an `Earlier fixes:` line: the correctness
  expert then judges whether this one removes their shared cause or patches one more path. An expert that is not told where the code is searches the whole
  disk for it, which takes minutes and makes macOS ask the person for their Photos and
  other apps' data.
- Close a code expert's prompt with the two lists of the example below, as they are written.
  `security` and `ux` often cannot run a finding: tell them that a concrete failure path (who
  does what, what they get), or what is visible in the picture, then stands in for the command.
- Before writing the prompts, run once:
  `"$SWARM_BACKEND_BIN" py -m core.code_intel.changed --repo <the checkout under review> [--base <ref>]`
  (`--base` when the change includes commits: the ref before them; default is the
  uncommitted change). It lists every function, method and class the diff touches, the
  callers of each outside the change, and the code files that name it without a call the
  graph saw (passed as a value, mocked by its dotted path). A caller under "will break"
  breaks as written, with the reason (it passes a parameter the change removes, or not
  one it makes required, or calls something it removes): fix those before the review,
  then paste the output into every expert's prompt as it is. That is where a contract
  change breaks, and the expert greps the files that name a symbol without a call. When
  the checkout has no code graph the output says so; paste that too, so the expert knows
  to grep the callers itself.
- Just before you dispatch the experts, store the change they will read:
  `"$SWARM_BACKEND_BIN" py -m scripts.expert_verdicts snapshot --repo <the checkout under review> [--base <ref>]`
  (the same `--base` as above). It prints a snapshot id; keep it for step 4. Once you fix
  a finding, the code the experts saw is gone, and the record must name that code.
- When the repository is bound to a project with a DDD, paste the output of
  `"$SWARM_BACKEND_BIN" cognition map --project <P> --brief` into the prompt and say it may
  look things up there with `cognition find --project <P> --query "<words>"` when a finding
  needs it. An expert is a sub-agent: it does not get your system prompt, so this is its
  only way to know the project's domain knowledge exists.

For `ux`, add screenshots (absolute paths) of every page the change draws, light and dark
where both exist, one with about twenty entries and one empty, and one of a neighbouring page
of the same product. When the page exists today, also today's own screenshots in the same
states, and at the end the person's request in their own words with what was agreed in earlier
rounds: without them nobody can see what went missing. Do not describe the layout or say what you meant by it: the expert's first
look is worth something only while it does not know. A mockup alone has no diff: skip the two
code commands and give the file.

For a content expert, skip the two code commands above (`core.code_intel.changed` and
the snapshot). Instead give: the work directory, its source file (`src/deck.html` with one
`<section data-slide-id=...>` per slide, `src/index.html` or `src/copy.md`), the brief
(audience, platform, language), the sources the work cites and the person's own words on
the subject; for `content-visual` also the `review/` images (contact sheet and full-size
frames) and the version's `measure.json` and `checks.json` (a page built in code has neither:
give its screenshots and say so), and whether the work persuades, is operated or is read. Ask for findings with
severity, the slide id (or `main`, or the copy section), the exact text or measured value
(it stands in for the command), and what is wrong, in the same two lists. When you record
the review (step 4), give the git repository that holds the work as `"repo"` (no snapshot),
its source file as `file`, and put the slide id in the claim.

Example prompt:

```
EXPERT-ID: correctness
Prompt file: <skill base dir>/../../experts/code/correctness.md
Repository: /path/to/repo   (Read code only here; never search the filesystem for it.)
Run: <the interpreter or test command of this checkout>
Diff: git -C /path/to/repo diff HEAD -- src/a.py src/b.py
Goal of the change: <one sentence>
Earlier fixes: <one line each, or none>
<the output of core.code_intel.changed, as it is>
Native review, no pipeline run. Report every failure you found, in two lists:
PROVEN: SEVERITY | file:line | what breaks | the exact command you ran | what it printed | what the goal requires instead | fix
UNPROVEN: SEVERITY | file:line | what breaks | why no command shows it, in a few words | fix
SEVERITY is CRITICAL, HIGH, MEDIUM or LOW. Try to prove each one: a repro is a file in a new
folder from `mktemp -d`, outside the repository, or a read-only call of the real code. Never
edit the repository; point the code's data and settings at that folder, never at live ones.
What you could not run goes under UNPROVEN, never left out. Do not report code style, naming or
structure, or "could matter if someone later changes X".
```

## 3. Handle findings

- A finding counts once a run shows it. Re-run the command of each PROVEN CRITICAL or HIGH
  one yourself: it is real when the output shows the failure and that failure breaks what the
  change is for. For an UNPROVEN one, try once to write the repro: if it runs, it is proven;
  if not, record it `unverified` and name it to the person as unproven. An unproven finding is
  not fixed as if it were a defect, and does not hold the hand-over.
- A `security`, `ux` or content finding that cannot be run counts when you followed its path
  in the code, or see it in the picture or the text; its record says `read`.
- Sort the real ones before you fix any. **Before the hand-over:** CRITICAL and HIGH, and
  what the person would run into in the use they asked for. Fix these in one pass, re-run
  the affected tests (not a wider set), and decide whether the fix itself needs a second
  look (re-run the same expert on the new diff only when the fix was non-trivial).
- **Then hand over**, naming the rest in a line. **After it:** the remaining real findings,
  and an older defect the review met, as their own small change. The person never waits for
  them: a feature that works and is held back for minor findings looks like silence.
- Two rounds at most. A HIGH still open after the second round means the design keeps
  producing new failure modes: stop, report it to the user, and ask whether the mechanism
  should exist at all, rather than patching a third round.
- Once one round ran and tests are green, the user saying "commit" ends the rounds.

## 4. Record what you found out

Before you commit, record the first round once, with the snapshot id from step 2, every
expert you called (also one that found nothing) and your verdict on each finding:
`real` (it breaks as claimed), `false_positive` (it does not) or `unverified` (no run shows
it, or you did not check it). `checked` says how you know: `run` (a command showed it) or
`read` (you only read the code, text or picture). Severity is the expert's own (CRITICAL,
HIGH, MED or MEDIUM, LOW). A real or false-positive verdict carries its evidence: the
command, or the `path:line` you read. These verdicts are what a later check of the
experts themselves is measured against, so give the verdict you reached, not the one
that reads well.

```
"$SWARM_BACKEND_BIN" py -m scripts.expert_verdicts record --file - <<'EOF'
{"snapshot": "<id from step 2>", "goal": "<one sentence>", "model": "<your model>",
 "experts": [{"expert": "correctness", "prompt_file": "<absolute path of its prompt file>",
              "findings": [{"severity": "HIGH", "file": "src/a.py", "line": 12,
                            "claim": "<what breaks>", "verdict": "real",
                            "checked": "run", "evidence": "<command or path:line>"}]}]}
EOF
```

Without a snapshot, give `"repo"` (and `"base"`, default HEAD) instead: the record then
holds the code as it is now, fixes included, and says so. The command refuses a
document with a missing or wrong field and says which; fix it and run it again. Only
`checked` is never refused: without it the finding counts as unknown.
`"$SWARM_BACKEND_BIN" py -m scripts.expert_verdicts stats` shows, per expert and prompt
version, how many of its checked findings were real, and how many of those were run.

## 5. Report

In your reply (and, briefly, the commit message): who reviewed, what they found, what
you fixed, what stays unproven, and what risk remains open. If you decided no review was
needed, say why in one line.
