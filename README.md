<div align="center">

# SwarmAI

### One brain, many hands — an Agent OS whose work compounds, so it needs less of your attention.

#### Human directs. AI delivers.

English | [中文](./README.zh-CN.md)

[![License](https://img.shields.io/badge/License-MIT-green.svg?style=flat)](./LICENSE)
[![Platform](https://img.shields.io/badge/platform-macOS%20·%20Windows%20·%20Linux-blue.svg?style=flat)](#quick-start)
[![Built with](https://img.shields.io/badge/built%20with-Claude%20Agent%20SDK-8A2BE2.svg?style=flat)](https://github.com/anthropics/claude-code)

[**Watch the film**](https://xg-gh-25.github.io/SwarmAI/media/swarmai-intro-en.mp4) · [**Quick start**](#quick-start) · [**How it works**](#how-it-works) · [**The operating model**](#autonomous-factory-the-operating-model) · [**Download**](https://github.com/xg-gh-25/SwarmAI/releases/latest)

![SwarmAI: you set the goal, one Brain decides the work, many hands deliver it, and every lesson comes home](./assets/readme/hero-en.webp)

</div>

> **SwarmAI in one sentence:** it does the work by itself, in parallel on your own cloud machines, driven by one brain of domain knowledge that pulls the judgment out of every session automatically, so each task compounds into the next and needs less of your attention than the last.

---

## What SwarmAI is

**An executable reference implementation of an Autonomous Engineering Operating Model.**

Its value is not only a desktop agent product, and not only a coding agent orchestrator. It is becoming an autonomous engineering operating model that other organizations can take, test, copy and evolve.

![The autonomous development loop](./assets/readme/loop-en.webp)

1. **Human / Owner** sets the goal, the boundaries and what needs approval.
2. **Swarm Dispatch** splits the work and sends it to different Hives.
3. **Hive Execution** develops and tests on its own, and resolves Git conflicts.
4. **Review & Verification**: the host reviews the returned changes and runs quality checks.
5. **Land & Learn** merges the code and feeds what was learned back to the Brain.

**The goal: every round of work improves the conditions for the next one.**

An operating model is usually a slide. Here each question it has to answer is something that runs:

| The operating model asks | What runs in SwarmAI |
|---|---|
| Where does expert judgment live? | A **Brain** per domain: decisions, pitfalls and rules in plain files, read before the work and updated after it |
| How does work go on without a person at every step? | **Swarm Out** and the **Autonomous Pipeline**: tasks run in parallel to the end, and the agent that sent them answers for them |
| How do quality and security hold before the merge? | Tests, review experts and deterministic checks on every change; gates on dangerous and off-machine actions |
| When is a person needed? | **Needs You**: one place, only for what a person alone can decide |
| How does the organization learn? | **CDF**: every session and run hands in its lessons, and facts are checked before anything is kept |
| Is autonomy really growing? | The share of runs accepted with no one stepping in, corrections and repeated corrections, all measured |

The model itself, in 27 moving slides: [Autonomous Factory](#autonomous-factory-the-operating-model).

---

## See it

<div align="center">

[![SwarmAI in 76 seconds](./docs/media/swarmai-intro-preview.webp)](https://xg-gh-25.github.io/SwarmAI/media/swarmai-intro-en.mp4)

<sub>▶ [Watch it with sound, 76 seconds](https://xg-gh-25.github.io/SwarmAI/media/swarmai-intro-en.mp4) · [中文版](https://xg-gh-25.github.io/SwarmAI/media/swarmai-intro-zh.mp4). Recorded in the real app; the shop, its data and the replies are made up for the film.</sub>

</div>

| | |
|---|---|
| ![A chat with its Canvas](./assets/readme/ui-chat-canvas.png) **Chat and Canvas:** the result stands beside the chat. Comment on the words, and see exactly what changed. | ![Runs in parallel](./assets/readme/ui-runs.png) **Swarm Out:** three parts of one task on three machines at once, each reviewed and merged. |
| ![The Brain page](./assets/readme/ui-brain.png) **Brain:** everything SwarmAI knows, what you corrected and what was decided this week. | ![Needs You](./assets/readme/ui-needs-you.png) **Needs You:** only what a person has to decide. |

<sub>Screens of the real app from the `main` branch, with made-up data.</sub>

**Also in the app:**

- **Bots** work on what comes in by themselves: your Slack and mail inbox, code reviews, GitHub, watched feeds and scheduled jobs. A Social Bot takes one topic a day from your own material and writes a post of its own for each platform you turn on (Xiaohongshu and X), for you to publish. They draft; a reply or a review comment goes out when you send it, unless you turned that on.
- **Outputs** keeps everything SwarmAI made, by day, with pictures and the way back to the chat that made it.
- **Computer use and voice** (macOS): SwarmAI can operate your Mac's own apps, and a shortcut lets you say what you want. Password managers and system settings are off limits; sending, deleting and paying need your confirmation.
- **Chats go on by themselves** after a restart or when the model could not be reached, and each one says plainly whether the work is finished and what is still open.

---

## Why SwarmAI

**The scarce resource in agent work is no longer what an agent can do. It is your attention.** Agents can write code, research and work for hours on their own. What breaks is the person around them: one more chat tab to watch, one more approval to click, one more agent that forgot what the last one learned. A team of agents often makes this worse, because you become its dispatcher, reviewer and memory.

SwarmAI is built for one purpose: **compounding.** Every task should leave the system sharper than it found it, so the next one needs less of you. Three moves get there, and they only work together:

| | |
|---|---|
| **Brain-driven** | Domain knowledge decides what to build, how to review it and how a task should run. The agent stops asking you what the Brain already knows. |
| **Autonomous, in parallel** | Work runs to the end on its own, on your computer or on several **Hives** at once: your own SwarmAI on another machine of yours, or in your AWS account. |
| **Self-evolving** | Every run and every session sends its lessons back. A mistake you corrected once should not need correcting again. |

**How we measure it: less correction, less repetition, more verified delivery.** Not how much is stored or how many agents run. The share of sessions in which you had to correct SwarmAI should fall, the share of corrections that repeat an earlier one should reach zero, and the share of work delivered and verified without you should rise. The numbers are on the Brain page, under **Is it getting better**.

---

## How it works

**One brain, many hands.** The common design gives every agent in a team its own memory and role. Knowledge then splits and drifts, every hand-off loses context, and you end up as the integrator. SwarmAI keeps one brain: many domain Brains and a General Brain, one set of rules for how knowledge is written, checked and used. Hives and reviewers are hands. They get what they need to do the work, keep nothing for themselves and send every lesson home, so a lesson learned on any Hive improves the next task everywhere.

### 1 · The Brain decides the work

![The Brain: six sections, read before a task and updated after it](./assets/readme/brain-en.webp)

Each project has a **Brain** (a DDD: its domain knowledge as one standard set of plain files). The same six sections fit every domain, governing `0..N` assets: a code repo, a data source, a document corpus, or nothing at all. Its **Project Agent** is the standard definition of how work runs there. A Brain holds only what is in force: every change adds, overrides or withdraws an entry, and the history is kept outside.

<details>
<summary><b>A lightweight ontology underneath, not a knowledge graph</b></summary>

**A lightweight ontology underneath, not a knowledge graph.** Every Brain rests on one small ontology: **classification × relations**, kept as plain text the agent reads directly, with no graph database and no query language. *Classification:* every entry is one of seven types in three layers — meta-cognitive (principle, correction), cognitive (decision, model) and operational (guideline, pitfall, process) — and its type decides where it lives and how much weight it carries. *Relations:* when new knowledge comes in, the agent that has the context declares how it relates to what is already there (new, the same, adds to, replaces, or repeats an earlier correction), so every change is an add, an override or a withdrawal. Code intelligence applies the same idea to code (symbols and call edges), so the blast radius of a change is one query. The ontology is there to help the agent decide, not to store more: classification and relations let it find the right piece, and the gates, approvals and audit trail turn that into action someone owns. Long version: [Ontology isn't a knowledge graph, it's a decision layer](https://github.com/xg-gh-25/SwarmAI/discussions/100).

</details>

### 2 · The Autonomous Pipeline owns the two ends

![The Autonomous Pipeline: eight stages from intent to a landed commit](./assets/readme/pipeline-en.webp)

An optional delivery mode for code, used when a change is risky. The front end understands the need (EVALUATE with Gate-0, THINK, PLAN); the back end guards quality (REVIEW with Gate-2, TEST, DELIVER, REFLECT). How the code is written is the agent's call; **whether it is done is decided by deterministic checks**. Review experts find problems, tests decide, and review rounds stop at a cap.

### 3 · Swarm Out: in parallel, on your own machines

![Swarm Out: tasks go out to your Hives in parallel; commits, files and lessons come home](./assets/readme/swarm-out-en.webp)

**Swarm Out** sends one sentence of work to a Hive and brings everything home. SwarmAI picks the machine: your own over SSH first, then **Elastic Workers** (a fresh isolated environment for each task, in your AWS account), then an EC2 Hive. Parts that do not depend on each other go out at the same time. Commits are reviewed before they land, a merge conflict goes back to the Hive to resolve, and every lesson passes one check on your machine. The agent that sent a task watches it and answers what it may answer; anything off-machine, irreversible or touching your data stays yours.

**After the merge.** For a repository you allow, SwarmAI also pushes what landed, watches its CI, and wakes the chat that made the change when CI turns red. For every other repository, pushing stays yours.

### 4 · CDF: work becomes judgment

![CDF, the Cognitive Distillation Flow: from every source, through five steps, into the Brain](./assets/readme/cdf-en.webp)

Nobody has to say "remember this". When a session ends, the agent that did the work reads back its own record and declares what changed its judgment: your correction, a decision, a pitfall. **CDF** (the Cognitive Distillation Flow) checks the facts behind each one and files it in the right place. Only your own words or a measurement may enter the files read on every turn. Nothing decays on a timer, but validity is still checked: commits merged to the main branch are read, and an entry the code has made untrue is corrected or retired, never your own words.

<details>
<summary><b>The read side: how the right piece reaches the agent when it decides</b></summary>

Writing knowledge down is half of it. The other half is putting it in front of the agent at the moment of decision:

| Door | What arrives |
|---|---|
| **Every-turn context** | Principles, rules, your profile and Memory in full, the rule behind each mistake made more than once, recent activity and the north-star headline, assembled fresh each session. |
| **Automatic recall** | Relevant Library knowledge and past sessions (keyword / FTS5 / BM25, no vector store), at session start and on new messages. |
| **DDD recall** | When the project is detected, pointers (`file:line`) to the Brain entries that bear on the task, so the agent reads the source. |
| **`cognition` CLI** | The agent searches every store itself (Brains, Knowledge, Memory, Evolution, Timeline, past sessions, the code graph) with the words of the solution. |
| **Repository guidance** | The first time a session touches a repo: its own `AGENTS.md`, review patterns and lessons from earlier runs. |
| **A pipeline run's knowledge** | Files the run writes for its stages (product and decisions for EVALUATE; tech, improvement and lessons for THINK and PLAN; project knowledge for the reviewer), with ids its documents must cite. |

Every unit arrives whole: recall decides which entries to show, never how much of one. The size of what is read on every turn and the time to first token are measured; when it grows, entries are consolidated or moved to be read on demand, never cut. **What Swarm sees in this chat** shows you all of it, part by part.

</details>

---

## Autonomous Factory: the operating model

**An organization's advantage is not how many AI agents it uses, but whether its people + agents model keeps compounding its intelligence.** This is the model SwarmAI implements. Gold light is where a person decides, white boxes are tasks, green is knowledge.

▶ **[Open the full deck, 27 slides](https://xg-gh-25.github.io/SwarmAI/decks/autonomous-factory/en.html)** · [中文](https://xg-gh-25.github.io/SwarmAI/decks/autonomous-factory/zh.html) (it plays in the browser; ← → turn pages)

[![From intent to production, people judge only where it matters](./assets/readme/factory/whole-picture-en.webp)](https://xg-gh-25.github.io/SwarmAI/decks/autonomous-factory/en.html)

**Agents move the work. People hold three gates.** Knowledge, checks and the agent itself settle most decisions, so fewer and fewer reach a person.

[![Agents move the work, people hold three gates](./assets/readme/factory/three-gates-en.webp)](https://xg-gh-25.github.io/SwarmAI/decks/autonomous-factory/en.html)

**What this run learned, the next one uses.** Corrections and verdicts become knowledge that every person and every agent reads.

[![What this run learned, the next one uses](./assets/readme/factory/knowledge-compounds-en.webp)](https://xg-gh-25.github.io/SwarmAI/decks/autonomous-factory/en.html)

<details>
<summary><b>Four more slides: two loops, the independent judge, work into knowledge, the Autonomous Rate</b></summary>

**Settle the requirement first, then get the tasks done.** Two loops share one Project Agent and one body of domain knowledge.

[![Two loops](./assets/readme/factory/two-loops-en.webp)](https://xg-gh-25.github.io/SwarmAI/decks/autonomous-factory/en.html)

**What an agent did, an independent judge verifies.** The agent that did the work never scores itself.

[![An independent judge verifies](./assets/readme/factory/independent-judge-en.webp)](https://xg-gh-25.github.io/SwarmAI/decks/autonomous-factory/en.html)

**How work turns into knowledge.** Sessions, corrections and eval gaps are sorted into seven types, then added, overridden or withdrawn.

[![How work turns into knowledge](./assets/readme/factory/work-to-knowledge-en.webp)](https://xg-gh-25.github.io/SwarmAI/decks/autonomous-factory/en.html)

**Judge by what is delivered.** The Autonomous Rate, the share of work done with no one stepping in between, is the steering wheel. Quality and security are the floor.

[![The Autonomous Rate](./assets/readme/factory/autonomous-rate-en.webp)](https://xg-gh-25.github.io/SwarmAI/decks/autonomous-factory/en.html)

</details>

<sub>The road that led here, from AI-Driven to AI-Autonomous, is in an earlier 30-page deck: [English](https://xg-gh-25.github.io/SwarmAI/decks/beyond-ai-adoption-v3/beyond-ai-adoption-v3-en.html) · [中文](https://xg-gh-25.github.io/SwarmAI/decks/beyond-ai-adoption-v3/beyond-ai-adoption-v3-zh.html) · [page by page, in Chinese](https://github.com/xg-gh-25/SwarmAI/discussions/119).</sub>

---

## Quick Start

**Install the app:** download it from [Releases](https://github.com/xg-gh-25/SwarmAI/releases) — macOS `.dmg` (Apple Silicon or Intel), Windows `-setup.exe`, Linux `.AppImage` (`chmod +x`, then run it).

- You need an **AWS account** with access to Claude models on Amazon Bedrock: chat always runs on Bedrock. The setup wizard connects one SwarmAI AWS account (or a Bedrock API key), and the app, Bedrock and your Hives all use it.
- The installed app needs **git** (on Windows, Git for Windows with Git Bash). It brings its own Python backend and Claude CLI.
- macOS: the app is not signed by Apple yet — the first time, open System Settings → Privacy & Security and click **Open Anyway**.

**Build from source** (needs git, Node.js 18+, Python 3.11+, Rust, [uv](https://astral.sh/uv); on Windows also Git Bash):

```bash
git clone https://github.com/xg-gh-25/SwarmAI.git && cd SwarmAI
cd backend && uv sync && cp .env.example .env
cd ../desktop && npm install && npm run tauri:dev
```

> 📖 Full setup guide: [QUICK_START.md](./QUICK_START.md)

---

## Architecture

![Architecture: you, many hands, one Brain, the harness, and where it runs](./assets/readme/architecture-en.png)

**The model proposes, the OS disposes.** The agent with the context decides the meaning; tests, exit codes, diffs and people decide what stands.

<details>
<summary><b>Every part, with its design document or code</b></summary>

| Part | What it does | Read |
|------|-------------|------|
| **Context & Memory** | The governed files assembled into every prompt, what each one owns and how it changes | [SWARMAI.md](./backend/context/SWARMAI.md) |
| **CDF (write side)** | One flow from every session and run into the brain; the agent with the context decides, code checks facts | [design](./docs/design/2026-10-26-swarm-cognitive-distillation-flow.md) · [agent decides](./docs/design/2026-10-30-cdf-agent-decides.md) |
| **Brains (DDD)** | Domain brains whose main files hold only what is in force: add, override, withdraw | [design](./docs/design/2026-10-30-brain-driven.md) |
| **Read side** | Recall, DDD recall, the `cognition` CLI, repository guidance, a run's knowledge files | [cognition](./docs/design/2026-11-01-cognition-entrance.md) · [run knowledge](./docs/design/2026-10-26-run-knowledge.md) |
| **Autonomous Pipeline** | Intent to a landed commit; the pipeline owns the two ends, deterministic checks decide | [design](./docs/design/2026-10-26-pipeline-two-ends.md) |
| **Swarm Out & Hives** | Dispatch to your Hives in parallel; everything comes home; the dispatching agent owns the run | [design](./docs/design/2026-12-28-swarm-out-and-settings.md) · [your own machine](./docs/design/2026-12-14-persistent-ssh-machine-hive.md) · [agent owns its runs](./docs/design/2026-10-31-swarm-out-agent-owns-its-runs.md) |
| **Authorization** | Whoever dispatches answers for the work; one registry of every Swarm Out and Hive operation | [approvals](./docs/design/2026-10-31-hive-approvals-person-and-host.md) · [registry](./docs/design/2026-10-31-swarm-out-ops-registry.md) |
| **Ship loop** | After the merge: push, watch CI, and hand a red build to the chat that caused it, for repositories you allow | [design](./docs/design/2026-12-01-ship-loop.md) |
| **Bots** | Agents that each own a source: inbox, code reviews, GitHub, feeds, social platforms, scheduled jobs | [design](./docs/design/2026-12-27-bots-redesign.md) |
| **Canvas** | Read, comment, edit and finish a result beside the chat | [design](./docs/design/2026-12-27-canvas-review-in-place.md) |
| **Computer use** | Operates native Mac apps through one guarded tool layer | [design](./docs/design/2026-12-18-computer-use.md) |
| **Code intelligence** | A code graph per repo, built automatically; reviews see which callers a change can break | [design](./docs/design/2026-10-29-code-intel-unification.md) |
| **Product gates** | Dangerous or off-machine actions and person-only questions; a gate never blocks normal coding | [code](./backend/core/security_hooks.py) |
| **Sessions & hooks** | Concurrent isolated tabs, steer into a running turn, between-session hooks so no session starts cold | [code](./backend/core/hook_builder.py) · [store](./desktop/src/stores/MessageStore.ts) |
| **Eval** | System-level self-evaluation of the deployed system: golden set plus scoring of real sessions | [design](./docs/design/2026-10-26-eval-as-product.md) |
| **Pollinate** | Decks, posters, long images, reports and copy you revise many times: each round changes only the agreed slides and never loses your own edits | [docs](./docs/Pollinate-Content-Engine.md) |

</details>

---

## 🤖 For AI Agents

Coding in this repo? Start with **[`AGENTS.md`](./AGENTS.md)** — data flow, process topology, conventions and invariants. It is the agent-facing entry point; this README is the human one.

---

## Design Philosophy

1. **One brain, many hands.** One mind holds the knowledge and the judgment; agents, pipelines, Hives and reviewers are hands. Division of labor between minds is a workaround for limited human bandwidth, not good design.
2. **Attention is the scarce resource; compounding is the goal.** Every task should leave the system needing less of you, and the north star measures exactly that.
3. **The model proposes, the OS disposes.** The agent with the context decides the meaning; code checks facts; a gate decides from a test, an exit code, a diff or a person's decision, never from a model's opinion of its own work.
4. **Evolution is cognitive, not data.** One edited line in `SOUL.md` shifts judgment more than a thousand memory rows, and every change is a `git diff`. A recurring error class gets a structural fix, not one more logged lesson.
5. **The brain holds only what is in force.** Knowledge changes by add, override or withdrawal, decided when the new knowledge arrives. Nothing leaves on a timer, and nothing is cut to fit a budget.
6. **Quality converges through deterministic checks.** Carefulness does not scale; checks do. Reviews find, tests decide, and review rounds stop at a cap.
7. **If you can't measure it, you didn't build it.** Eval, a golden set and the north star, all tied to git.

**The thesis behind it:** one builder + AI + a self-evolving system can deliver at team scale, in code and in everything else. SwarmAI is that experiment, and this repository is its evidence.

> 📖 Full thesis: [docs/THESIS.md](./docs/THESIS.md) · [Latest release](https://github.com/xg-gh-25/SwarmAI/releases/latest)

---

## Stack

**Tauri 2.0** (Rust) · **React 19** · **FastAPI** · **Claude Agent SDK + Bedrock** · **SQLite** (WAL + FTS5)

Four-platform backend (compile-time isolation): macOS daemon (`.dmg`) · Hive (your own SSH machine, Elastic Workers, EC2) · Windows (`-setup.exe`) · Linux (`.AppImage`).

---

## Resources

| What | Link |
|------|------|
| **Release notes** | [latest](https://github.com/xg-gh-25/SwarmAI/releases/latest) · [all releases](https://github.com/xg-gh-25/SwarmAI/releases) |
| **Design docs** | [docs/design/](./docs/design/) |
| **Thesis** | [THESIS.md](./docs/THESIS.md) |
| **AI Agent Pitfall Guide** | [EN PDF](./docs/ai-agent-pitfall-guide-en.pdf) · [中文 PDF](./docs/ai-agent-pitfall-guide.pdf) |
| **For AI Agents** | [AGENTS.md](./AGENTS.md) |
| **Contributing** | [CONTRIBUTING.md](./CONTRIBUTING.md) |

---

[MIT License](./LICENSE)

---

<div align="center">

**SwarmAI — Human directs. AI delivers.**

</div>
