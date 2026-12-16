---
title: MCP tool approval decided by declarations, not by tool names
created: 2026-12-16
updated: 2026-12-16
project: SwarmAI
status: implemented
follows: docs/design/2026-12-16-approval-model-redesign.md §3.1 item 5
---

# MCP tool approval decided by declarations

## 0. Conclusion

`external_approval_gate` used to guess from the words in a tool's name whether an MCP tool
leaves the machine (`core/tool_risk.py`'s verb table). The guess was wrong in both
directions: CamelCase names were never split and verbs such as submit, complete or cancel
were not listed, so remote writes like `FooUpdateTask` or `complete_intake` counted as
reads, while every extra word added to the list fixed one tool and missed the next. The
server's own MCP annotations never reached the hook, and any agent could write the override
file and exempt itself.

Now one function, `core/tool_risk.decide`, names the class of a call from declarations
only, and the verb table is deleted (no word list stays as a fallback).

## 1. The order

| Step | Source | Who writes it |
|---|---|---|
| 1 | The person's override for the tool (`mcp__<server>__<tool>`) or for its whole server (`mcp__<server>__*`): `<app data>/tool_risk_overrides.json` | The person, in their own editor |
| 2 | The declaration table: `core/mcp_declarations.PRODUCT_DECLARATIONS` for SwarmAI's own MCP servers, then `mcp-declarations.json` in the internal toolkit for a deployment's own servers (same shape: `{"servers": {"<server>": {"<tool>" or "*": "read" / "write_local" / "external"}}}`) | The product; the deployment's toolkit package |
| 3 | The server's MCP tool annotations, as the CLI reports them in `get_mcp_status()`: `readOnlyHint` true → read; `openWorldHint` false → local write; any other hint → external (the MCP defaults are not read-only and open world) | The server; recorded by the backend in `<app data>/mcp_tool_annotations.json` |
| 4 | Nothing declared: the card is shown with a third button, "Approve and remember for this tool"; the remembered answer is used the next time | The person's answer, through the person-only decision route, in `<app data>/mcp_tool_answers.json` |

Built-in tools keep their fixed classes; Bash stays with `dangerous_command_gate`.

A server that does not run on this machine as a local process (http or sse, or a stdio
command with a URL anywhere in its arguments or environment, that is a proxy) cannot make
a tool look safer: its read-only or closed-world claim is ignored and the tool counts as
undeclared, unless the same server also says the tool reaches outside, which makes it
external.

**A server is its config, not its name.** Each session's MCP servers are described in its
hook session context when its options are built (`mcp_declarations.note_session_servers`:
a fingerprint of each config's transport, command and arguments or URL, whether it is
local, whether it is the product server of that name). A recorded annotation and a
remembered answer are kept with the fingerprint of the server they came from and count
only where the session's server of that name has the same fingerprint; a product entry
counts only for the server SwarmAI itself started under that name. A reconfigured server,
or another one that shares a name, is undeclared until its own status is read. A tool is
always recorded under the name of the server that reported it, so one server cannot write
another's record. Toolkit entries are matched by name: the toolkit is the deployment's own.

## 2. Where the annotations come from

The CLI already reports every connected server's tools with their annotations in its MCP
status. `SessionUnit._check_mcp_health` reads that status after a session's first answer,
re-probing while a server is still starting, and hands each response to
`mcp_declarations.record_status` together with the server configs SwarmAI started (these
decide whether a server is local). The hook only reads the recorded file: it never starts
a process or sends the CLI a request. A server whose status has not been read yet (its
first turn on a new install) is undeclared until it is, so the person may be asked once.

## 3. What the gate does

| Class | A person's session | A dispatched task, or approval off |
|---|---|---|
| read, local write | runs | runs |
| external | asked: Deny / Approve | refused, nobody asked |
| undeclared, answer remembered | runs | runs (refused where the task reserves external messages for the person) |
| undeclared | asked: Deny / Approve / Approve and remember for this tool | refused, nobody asked |

The card says in plain words what the call does, to which server, whether it can be undone,
and which declaration said so. For an undeclared tool it says the tool declares nothing,
and its approval class is `unknown` (an external one is `off_machine`); both are the
person's to answer, never a dispatching agent's. "Approve and remember" is offered only
for a server the session knows, and the person-only route records it only while a hook
still waits on the request. A session nobody watches (`unattended`) refuses instead of
asking.
There is no session trust and nothing adaptive: the answer is remembered only when the
person chose that button, per tool, and only for an undeclared tool.

## 4. No agent writes the stores

The three files are the person's (`core/mcp_declarations.person_only_rules`):

- every chat session's file tools are denied them in every permission mode
  (`prompt_builder._chat_cli_settings`);
- they are control files (`core/protected_paths.control_rules`), so a job may not write
  them and the sandbox denies them to Bash;
- `dangerous_command_gate` refuses a Bash command that uses one as a path (after a `/`, a
  redirect or `tee`); a bare mention, such as a grep pattern or a commit message, passes;
- `mcp_declarations.remember` takes only `decided_by="person"`, and its one caller is
  `POST /api/chat/cmd-permission-continue`, which already requires the person's key and
  records the answer only for a request the gate stored as rememberable.

The Bash refusal helps against mistakes and is not a boundary: a file name assembled at
run time passes it. The boundary is the deny rules and, where it is on, the sandbox.

## 5. Not done

- MCP tools called through a script from Bash do not pass through this gate.
- No verb, word or server-name list is added anywhere, and a tool's description is not read.
