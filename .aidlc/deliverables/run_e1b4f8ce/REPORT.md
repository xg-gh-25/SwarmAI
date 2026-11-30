# 已经build重启 你把两个ToDo 清理干净 —— ToDo 1b97de01：Pipeline 门禁一个会话只能写一个 run，且拒绝 pipeline-… · Audit through DELIVER

Delivered: 已经build重启 你把两个ToDo 清理干净 —— ToDo 1b97de01：Pipeline 门禁一个会话只能写一个 run，且拒绝 pipeline-v1 --help。缺陷一：worktree 写入门禁（backend/core/worktree\_write\_gate.py → run\_worktree.own\_isolated\_run）只让同一会话里 run.json 最近修改的那个. Landing checks passed.

## Run Audit

| Dimension | Result | This run |
|---|---|---|
| Run Isolation | PASS | isolated · 1/1 repos · 0 contamination |
| Speed | PASS | 2h 31m wall · 2h 31m active · 26.9% budget |
| Quality | WARN | 1/1 verification · 3/4 findings closed (5 reported; within 10 lines of one file they count once) (1 test-closed, confirmed by review) · 3 fail-to-pass · tests not run again after main moved · +1 more |
| Autonomy | PASS | 0 answers · 0 rescues · 0 required approvals (approvals are oversight, not interventions) |
| Token Cost | WARN | 1.5M comparable · 1.3M input · 142k output · 51.8M cache reads, not counted · 53.3M billed · host-session responses in the run window · 110.3% budget |

Project Agent: SwarmAI · code-change · 11 checks · 6 rules · 2 watches

Knowledge: requirement recalled · 7 · design recalled · 7 · cited 3 · searched the DDD 3×

## Decisions

- D1 · R1.1 lets a session write the worktree of any run it owns, while the acceptance asks that two runs of one session writing each other's worktree be refused. The gate sees only the session id, so what tells which run a call acts for? → The call's cwd (hook input \`cwd\`): when it lies inside a worktree of one owned run, that run is the acting run and a write into another run's worktree is refused; a call from outside every owned worktree (main checkout, SwarmWS, /tmp) may write any owned run's worktree. Why: cwd is the only per-call signal the PreToolUse hook carries; a Bash call that runs inside run A's tree and writes run B's tree is exactly the cross-write to refuse, and a call made from neutral ground has no run to cross from. For a single-run session nothing changes (its cwd can only be in its own run's tree or a foreign one, which is not an owned run) (DESIGN\_SPEC, agent)
- D2 · Which callers of own\_isolated\_run mean 'the run this session is driving' and which mean 'may this session write here'? → Only worktree\_write\_gate.\_state means 'may this session write here' and moves to own\_isolated\_runs. security\_hooks.\_session\_run\_state (run\_amend\_gate: is a run active, name it in the deny) and main\_dirty\_scan.\_scan (report main-checkout edits next to the run's worktrees, with its seen-state stored per run dir) keep own\_isolated\_run's single newest-run answer. Why: The amend gate only needs whether some run is active (any one denies the amend, and a name for the message); the dirty-scan reporter is a report, not a permission, and keeps one seen-map in one run directory; switching it to several runs would change its state layout for no requirement. Both keep their exact behaviour (U4) (DESIGN\_SPEC, agent)
- D3 · With several owned runs on the same main checkout, which worktree does a main-checkout deny name? → The newest owned run whose main checkout holds the target (same as today's single-run choice); a lazy run's 'unisolated repo' deny uses the newest lazy owned run, and only when no owned run isolates that repo. Why: Keeps the single-run messages identical and protects the main checkout of every owned run, not only the newest one's (DESIGN\_SPEC, agent)
- D4 · What exactly is a help call for the owner gate? → A pipeline-v1 call whose argv is non-empty and consists only of \`--help\` / \`-h\`. Why: That is the call the refusal message recommends; anything else without a subcommand (no args, \`--bogus\`, \`--help --bogus\`) stays refused, and a named unknown subcommand is refused by argparse as today (DESIGN\_SPEC, agent)
- D5 · Should a help call with a steering variable (FOO=1 ... pipeline-v1 --help) also pass? → No: the help-only call goes on through the owner gate's remaining checks, so a steering assignment is still refused. Why: Only the no-subcommand refusal is lifted for help; every other check stays as it is (BUILD report · swarmai, agent)
- D6 · Cross-run refusal for git commands (git -C &lt;other run's worktree&gt; add) from inside one run's worktree? → Not added: git work-tree commands into a run worktree are not judged by the write gate today (also not for another session's run); only the run-branch ref check now follows the worktree git runs in. Why: Out of the requirement's scope; noted as an open item rather than widening the gate in this run (BUILD report · swarmai, agent)

## Findings

Considered and not taken:

- A2 · Keep a single run but pick it by the target path (the run whose worktree holds the target) instead of by run.json mtime. Not taken: A single pick cannot also protect the main checkouts of the session's other runs or tell which run a call acts for, and a target outside every worktree (main checkout, other repo) still needs a 'session's run' answer, which brings back the newest-run rule.
- A3 · Allow any write into a worktree of any owned run, with no cross-run check. Not taken: The user's acceptance requires that the two runs writing each other's worktree is refused; with no notion of the acting run the gate could not refuse it.
- A4 · Let the owner gate pass every call without a subcommand (or every option-only call). Not taken: The requirement keeps every unknown call refused; only the help call the gate's own message recommends is let through.

Requirements analysis:

- missing\_edge (R1.1): A just-created run with no worktree yet (lazy, with\_empty) is the newest run and today shadows the older run that has worktrees: that is exactly the run\_82c0dafd / run\_c513afe4 lockout. Every owned live isolated run counts, with or without a worktree yet. → rewritten
- missing\_edge (R1.3): With several owned runs the run-branch check must use the run of the directory the git command runs in, not the session's newest run; otherwise git in the older run's worktree could change the newer run's branch or vice versa. → rewritten
- missing\_edge (R1.4): Two owned runs on different repos: today only the newest run's main checkout is protected. The main-checkout rule is applied to the main checkout of every owned run (the rule itself is unchanged: an isolated run's main checkout is not written). → rewritten
- missing\_edge (R2.2, R2.3): Today the gate refuses only calls with no subcommand; a named unknown subcommand passes the gate and is refused by the CLI's argparse. Both refusals stay as they are; only the help-only call is let through. → rewritten

## Review coverage (from each expert's transcript)

- gate0-skeptic · evaluate r1: read 100% of its prompt · 4/25 tool calls
- security · review r1: read 100% of its prompt · 11/25 tool calls
- correctness · review r1: read 100% of its prompt · 17/25 tool calls
- correctness · review r2: read 100% of its prompt · 6/25 tool calls
- security · review r2: read 100% of its prompt · 5/25 tool calls
- correctness · review r1: read 100% of its prompt · 2/25 tool calls
- security · review r1: read 100% of its prompt · 3/25 tool calls

Full machine-readable audit is stored with this run.

## Tests (reported by the agent, not rerun by the pipeline; review experts read these reports)

- build · swarmai @ 4b3eb85ce7f6: 13 pass, 0 fail, 0 not run
- test · swarmai @ 44c56d45429d: 7 pass, 0 fail, 0 not run
- the Brain's checks (code-change), as the TEST reports name them:
  - backend-import-smoke: pass
  - backend-problem-values: pass
  - backend-security-scan: pass
  - skills-lint: not run
  - experts-lint: not run
  - desktop-typecheck: not run
  - desktop-contract-lint: not run
  - desktop-build: not run
  - version-check: not run
  - backend-bvt: not run
  - frontend-run-frontend-tests: not run

## Feature checks

**swarmai**:
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/0/0-0-test-finished-1.png
- ✓ first-run-setup-q8rx · setup wizard, then Configure later [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/1/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/2/0-0-test-finished-1.png
- ✓ pipeline-view-vmna · opens from the left nav and closes [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/3/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/4/0-0-test-finished-1.png
- ✓ todo-view-55s5 · opens from the left nav and closes [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/5/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/6/0-0-test-finished-1.png
- ✓ jobs-view-k98s · opens from the left nav and closes [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/7/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/8/0-0-test-finished-1.png
- ✓ settings-view-ze9a · opens with its sections, Escape closes [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/9/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/10/0-0-test-finished-1.png
- ✓ brain-hub-bvcc · shows the built-in Brains [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/11/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/12/0-0-test-finished-1.png
- ✓ capabilities-view-6qa4 · lists the apps, and the other views can be chosen [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/13/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/14/0-0-test-finished-1.png
- ✓ chat-tab-draft-nfu9 · a new tab starts empty and the first keeps its draft [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/15/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/16/0-0-test-finished-1.png
- ✓ no-account-banner-6atk · the banner opens Settings [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/17/0-0-test-finished-1.png
- ✓ api-health-q56c · The backend answers health checks [command] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/18/0-0-app-walk-api-health-q56c.log
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/19/0-0-test-finished-1.png
- ✓ chat-send-stream-h4kw · send, stream, survive a reload [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/20/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/21/0-0-test-finished-1.png
- ✓ chat-tool-card-m2rp · a Bash step, then the answer that quotes it [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/22/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/23/0-0-test-finished-1.png
- ✓ chat-tabs-apart-x7tn · two tabs stream at once, each keeps its own reply [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/24/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/25/0-0-test-finished-1.png
- ✓ chat-stop-p9ds · Stop ends the reply, adds nothing after, and the chat goes on [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/26/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/27/0-0-test-finished-1.png
- ✓ chat-model-error-b3qz · one error, no spinner, the next message works [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/28/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [compact] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/29/0-0-test-finished-1.png
- ✓ chat-thinking-t5wq · a thought, its answer, and the turn after [regular] pass
  - /Users/gawan/.swarm-ai/SwarmWS/Projects/SwarmAI/.artifacts/runs/run\_e1b4f8ce/artifacts/feature-checks/swarmai/30/0-0-test-finished-1.png
- changed paths the targets ignore: backend/tests/test\_pipeline\_v1\_owner.py, backend/tests/test\_run\_worktree.py, backend/tests/test\_worktree\_gates.py


TEST · swarmai:
- perl -e 'alarm 115; exec @ARGV or die' .venv/bin/python -m pytest tests/test\_worktree\_gates.py tests/test\_run\_worktree.py tests/test\_pipeline\_v1\_owner.py -q --timeout=60 -p no:cacheprovider --maxfail= → pass
- perl -e 'alarm 110; exec @ARGV or die' .venv/bin/python -m pytest tests/test\_native\_not\_blocked.py -q --timeout=60 -p no:cacheprovider --maxfail=1000 → pass
- perl -e 'alarm 110; exec @ARGV or die' .venv/bin/python -m pytest tests/test\_worktree\_signed\_authority.py tests/test\_worktree\_gate\_heredoc\_hint.py tests/test\_pipeline\_v1\_live\_gates.py tests/test\_gate\_ → pass
- .venv/bin/python ../scripts/smoke\_import.py → pass
- .venv/bin/python ../scripts/lint\_problem\_values.py → pass
- backend/.venv/bin/python scripts/security\_scan.py → pass
- "$SWARM\_BACKEND\_BIN" py -m scripts.feature\_map replay --affected --run run\_e1b4f8ce → pass

Tests were not run again after main moved: tests carried over a main move: swarmai (main 55b1c9b50fb2-&gt;b8f96e89cea5): main's new commits change none of the run's files, so the TEST report from before the sync stands
