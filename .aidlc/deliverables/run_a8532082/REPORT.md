# Rewrite the s\_pollinate deck starting point (html-template.md, viewport-base.cs… · Audit through DELIVER

Delivered: Rewrite the s\_pollinate deck starting point (html-template.md, viewport-base.css, animation-patterns.md, deck.md), add a Theme CSS block with Simplified-safe loadable CJK fonts and a runtime counter m. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | N/A | 39m 58s wall · 39m 58s active · no baseline yet (0/5 runs) |
| Quality | WARN | 1/1 verification · 2 not run · 2/2 findings closed (1 test-closed, confirmed by review) · review coverage: security r1 read 15% of its prompt; correctness r1 read 15% of its prompt |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | N/A | 838k comparable · 633k input · 204k output · 48.8M cache reads, not counted · 49.7M billed · host-session responses in the run window · no baseline yet (0/5 runs) |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement none · 0 · design recalled · 7 · cited 1 (+4 found on demand) · searched the DDD 2×

## Decisions

- D1 · Which font replaces LXGW WenKai TC for Simplified Chinese → LXGW WenKai (the Simplified cut) from cdn.jsdelivr.net/npm/lxgw-wenkai-webfont@1.7.0/lxgwwenkai-regular.css. Why: same kai design the systems chose; measured through the product renderer: draws 真 unlike 眞 (TC draws them identically), covers the sample, no face fails to load (DESIGN\_SPEC, agent)
- D2 · What replaces Noto Sans Mono CJK SC, Yozai and the dead CDN links → Noto Sans SC for labels and Yozai body roles; ZCOOL XiaoWei / ZCOOL KuaiLe from Google Fonts instead of chinese-fonts-cdn.deno.dev; Smiley Sans Oblique from cn-fontsource-smiley-sans-oblique-regular. Why: Noto Sans Mono CJK SC is not served (HTTP 400); Yozai has three faces that fail to load in the renderer, which fails every cut; the deno host does not resolve and two cn-fontsource URLs return 404 (DESIGN\_SPEC, agent)
- D3 · How the recommender knows a request's register → a register field (professional \| editorial \| expressive \| playful) in each design.md front matter; the request register comes from the tone, else from the context at half weight; an affinity table adds or removes score. Why: keyword overlap alone ranks every 'considered' editorial system above blue-professional; a register is one explicit axis the person's words map to (DESIGN\_SPEC, agent)
- D4 · Missing thumbnails in a fresh workspace → the recommender returns thumbnail\_url null and thumbnail\_missing true for a missing file, plus a make\_thumbnails command that renders only those systems (render\_style\_thumbnails.py --only). Why: kinds/deck.md already says the thumbnailer makes them once; starting a browser inside the recommender would make a ranking call slow and fail without a browser (DESIGN\_SPEC, agent)
- D5 · Slide counter until the deck runtime numbers slides → an empty &lt;span data-slide-counter&gt;&lt;/span&gt; marker, styled by each Theme CSS. Why: the task's interim convention; a source that never holds a number does not change when slides are added (DESIGN\_SPEC, agent)
- D6 · The sample render showed deck-stage's controls pill inside every captured slide PNG → deck-stage.js hides its overlay and tap zones under :host(\[noscale\]), the capture mode the renderer and PPTX exporter set. Why: shared/ is owned by this package; work\_render.py is not; a test checks the slide bottom strip (BUILD report · swarmai, agent)
- D7 · cobalt-grid's Google link asked for DM Mono:wght@400..500, which Google silently drops (DM Mono is not variable) → DM+Mono:wght@400;500. Why: found by the new link test; the family the Theme CSS names must load (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Keep viewport-base.css minimal and give each design.md a free-form CSS block with its own selector names. Not taken: an agent then still writes the glue between the template and each system, and neither the thumbnailer nor a test can read a system's colour and font from a known place
- A3 · Generate theme CSS at init from the design.md front matter (a script). Not taken: work.py is out of this package's scope, the front matter sizes are viewport-fluid (vw/clamp) and need judgment to translate, and a generated file the agent never reads hides the system's choices
- A4 · Store the register in the s\_frontend-design preview cards the recommender already reads. Not taken: those cards belong to another skill; the design system's own design.md is the record this package owns and that the agent loads after picking

Requirements analysis:

- missing\_edge (R3.3, R3.4): the font checks need the network and the pinned browser; offline they cannot run (handled: the table and link checks run offline in the default set; the fetch and glyph tests are marked slow and skip when the network or browser is unavailable) → confirmed
- missing\_edge (R3.1): three CJK CDN links in the systems are dead (cn-fontsource lxgw 404, smiley-sans 404, chinese-fonts-cdn.deno.dev does not resolve) → rewritten
- missing\_edge (R5.2): the deck runtime does not fill the marker yet (another package does); until then the marker renders empty (handled: accepted) → confirmed

## Review coverage (from each expert's transcript)

- security · review r1: read 15% of its prompt · 14/30 tool calls
- correctness · review r1: read 15% of its prompt · 15/30 tool calls
- security · review r2: read 100% of its prompt · 9/25 tool calls
- correctness · review r2: read 100% of its prompt · 8/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 61f54e7f8b5f: 6 pass, 0 fail, 0 not run
- test · swarmai @ 2220da0008d7: 8 pass, 0 fail, 2 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: pass
  - experts-lint: pass
  - desktop-typecheck: not run
  - desktop-contract-lint: not run
  - desktop-build: not run
  - version-check: not run
  - backend-bvt: not run
  - frontend-run-frontend-tests: not run

## Feature checks

**swarmai**:
- – capabilities-view-6qa4 · \* [\*] not\_run: runtime unavailable
- – chat-tab-draft-nfu9 · \* [\*] not\_run: runtime unavailable
- – api-health-q56c · The backend answers health checks [command] not\_run: runtime unavailable
- – chat-send-stream-h4kw · \* [\*] not\_run: runtime unavailable
- – chat-tool-card-m2rp · \* [\*] not\_run: runtime unavailable
- – chat-tabs-apart-x7tn · \* [\*] not\_run: runtime unavailable
- – chat-stop-p9ds · \* [\*] not\_run: runtime unavailable
- – chat-model-error-b3qz · \* [\*] not\_run: runtime unavailable
- – chat-thinking-t5wq · \* [\*] not\_run: runtime unavailable


TEST · swarmai:
- python scripts/smoke\_import.py → pass
- python scripts/lint\_problem\_values.py → pass
- python scripts/security\_scan.py → pass
- python scripts/lint\_skills.py → pass
- python scripts/lint\_experts.py → pass
- perl -e 'alarm 110; exec @ARGV' .venv/bin/python -m pytest skills/s\_pollinate/tests/test\_deck\_starting\_point.py skills/s\_pollinate/tests/test\_style\_selection.py skills/s\_pollinate/tests/test\_html\_deck → pass
- POLLINATE\_REQUIRE\_NETWORK=1 python -m pytest skills/s\_pollinate/tests/test\_deck\_fonts\_online.py -m slow --timeout=380 → pass
- python -m pytest skills/s\_pollinate/tests/test\_work\_render.py skills/s\_pollinate/tests/test\_export\_pptx.py skills/s\_pollinate/tests/test\_work\_integration.py -q → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_a8532082 → not\_run (environment: the replay sandbox's IMDS network rule (swarmai-replay-imds.service) is not active on this Hive and needs root to load; all 9 reached walks report not\_run, runtime unavailable. The change)
- desktop-typecheck / desktop-contract-lint / desktop-build / frontend tests / version-check / backend-bvt → not\_run (not touched by this change (no desktop, version or backend core files); run through task\_checks on the landed branch at delivery)

## Not run (the agent's reason, not checked)

- swarmai · "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_a8532082: environment: the replay sandbox's IMDS network rule (swarmai-replay-imds.service) is not active on this Hive and needs root to load; all 9 reached walks report not\_run, runtime unavailable. The change touches only s\_pollinate skill files (docs, templates, two skill scripts), no app code.
- swarmai · desktop-typecheck / desktop-contract-lint / desktop-build / frontend tests / version-check / backend-bvt: not touched by this change (no desktop, version or backend core files); run through task\_checks on the landed branch at delivery

## Files delivered without being added to git

These files were untracked in the run's worktree (not ignored, never added to git), so they are in this delivery. Check that they belong before pushing: build or test output here usually means the repo's ignore rules do not cover it.

- swarmai: backend/skills/s\_pollinate/tests/test\_deck\_fonts\_online.py
- swarmai: backend/skills/s\_pollinate/tests/test\_deck\_starting\_point.py
