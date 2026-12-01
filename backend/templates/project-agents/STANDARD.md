# The Project Agent standard

A Brain's Project Agent tells a Hive run how to do the Brain's work. It lives in the Brain
as `project-agent.yaml`. The standard one is written when the Brain is created and drafted
from the Brain's knowledge; the agent keeps it current. Nothing in it is confirmed: a
dispatch uses the latest definition, and when admission finds something wrong the agent
fixes the definition and says so. The code is `core/project_agent_standard.py`; what counts
as an error is decided by `project_agent.validate`.

The actions a Project Agent session always asks the person for (push, opening a pull
request, publishing a release, sending a message outside) are the product's, the same for
every Brain. The session itself never pushes: its commits land on the person's machine,
where SHIP pushes them if the repository's ship grant is `auto` and the person does if it is
`off`. What comes back from a run (an answer, a document or commits) is chosen when
the task is dispatched.

## Two reference definitions

SwarmAI ships two definitions, one for each shape of Brain.

| Brain | Shape | File | Standard modes |
|---|---|---|---|
| **General** (Knowledge/Library) | no repo: its knowledge is documents | `runner.yaml`, the Runner Agent | research, write |
| **SwarmAI** (the default Brain) | no repo on a fresh install: its knowledge is the four seed documents | `swarmai.yaml` | research, write |

A Brain with a repo bound in `bindings.yaml` gets `code-change` and `research` instead
(draft it with `artifact_cli project-agent-draft --project <Brain>`).

## Fields

Only how the Brain's work runs. The definition holds no knowledge (design
`docs/design/2026-12-01-project-agent-from-ddd.md`): what the Brain is (its identity) is the
"What this DDD is" section of its `AGENTS.md`, and the person's standing requirements for it
(its policies) are the entries of its DDD that CDF recorded as resting on their words. Both
are read from the DDD when the contract is rendered, and reach the chat, the pipeline's
reviewers and a Hive task as text. The repos are the ones `bindings.yaml` binds. A Brain
is chosen for a task by its identity and its modes' `when`.

| Field | What it is for |
|---|---|
| `intake.aliases` | The person's own names for this Brain (a customer, a system, a person): a Bot matches them word for word. Never drafted; a redraft keeps them. |
| `modes[].id` / `when` | One kind of work and the kind of request it handles. The agent picks the mode whose `when` matches the task. |
| `modes[].repos` | The repos this mode works in; the Hive clones them. |
| `modes[].tools` | The tools the CI job gets from its setup actions (`setup-python`, `setup-node`, `setup-bun`, `rust-toolchain`, ...) or the repo's version files name, as `{tool: <tool>@<version>, source}` (`python@3.11`, `node@22`, `rust@stable`). On a Hive they are installed before the setup lines (`task-tools`). |
| `modes[].setup` | Install steps run first, copied verbatim from the file the repo declares them in (`source`). |
| `modes[].validations` | Checks the run must pass before it finishes, copied verbatim from `validations.json` or CI (`source`). |
| `modes[].skills` | The Brain's skills the mode uses. A desktop-only skill is not listed on a Hive. |
| `gates.enforce` (and a mode's own `gates`) | The Brain's gates (`3-gates/`) run before each command and file write. A mode only adds gates. |
| `default_mode` | The mode used when a task names none. |

Before a dispatch the host checks that every `tools` / `setup` / `validations` row's `source` is in
the repository; a row whose source is missing refuses the dispatch until it is fixed.

Keys an older definition may still carry (`status`, `reviewed_at`, `reviewed_by`,
`reserved_for_human`, `placements`, `delivery`, `pr_remote`, `confidence`, `sources`,
`identity` (its `summary`), `intake.handles` / `repos` / `placement` /
`proposed_aliases`, `watches`, `rules`, a mode's `profile` / `profile_rules`) are not read,
and the next write drops them. The person's `rules` are first kept word for word in the
Brain's `.artifacts/project-agent/rules-archive.md` (the startup migration).

A Brain gets a skeleton definition when it is created: the standard modes and its repos'
checks. A Brain is not ready while it has no identity (its `AGENTS.md` has no "What this
DDD is") or no mode has a `when`.

## Modes

The standard modes of one shape of Brain never overlap:

| Mode | For | `when` |
|---|---|---|
| `code-change` | a Brain with a repo | a change to the code of a bound repo |
| `research` | every Brain | with a repo: a question, an investigation or a design, with no change to code. Without: a question or an investigation, answered in the conversation |
| `write` | a Brain without a repo | a document or a report as the deliverable |

The model may propose more modes (a release mode, a reporting mode), each with a `when`
and the source it comes from. How one task of a mode runs (native, or a pipeline profile)
is not part of the mode: it is picked for each request when the task is dispatched.
