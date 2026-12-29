---
title: The approval list is judged when the program runs, not by reading the command
created: 2026-12-29
updated: 2026-12-29
project: SwarmAI
status: accepted (XG 2026-12-29), extends 2026-12-16-approval-model-redesign.md
---

# The approval list is judged when the program runs

## 1. Why

`core/security_hooks.py` was 489 lines on 2026-06-01 and is 8,372 now. The 2026-12-16 redesign
moved local mistakes (`git` discards, `rm`) to wrappers that see the real arguments, but the
person's approval list (§3.1 there) still works by reading the command text before it runs. Text
can name a program through a variable, a nested shell, a script, an alias or a path, so every
review found one more spelling and every fix taught the reader that spelling (`a3fa40ce9`,
`8d715bbcf`, `7baf6ed12` in the last two weeks). The reader is now thousands of lines and refuses
ordinary work.

Measured, 2026-12-18 to 12-29 on one machine:

| Fact | Count |
|---|---:|
| Approvals the list asked for | 1 (`gh release delete v2.10.0 --yes`, a plain command, approved) |
| Of 12,000 real commands, asked before and after the last spelling fix | 1 and 1 |
| Text fallback for "a wrapper was bypassed": `rm` refused | 17 |
| Sessions where the wrappers could not be installed | 0 |
| Commands refused only because their text contained a rule's name | 2 (a log query; this document) |

These checks help an honest agent. None is a boundary: an agent that means to can call the real
program by its path. What must hold against a deliberate caller is the credential or the server.

## 2. What it becomes

**A. The wrappers judge the list, and only they.** The shim directory (`core/exec_shims`) gets the
programs whose arguments decide it: `git` (already there), the code host CLIs the code host
profiles declare (`gh`, …), the publishers (`_PUBLISHERS` in `security_hooks`, plus `finch`),
`sudo` and `doas`. One shared `sh` body: a cheap look at the words decides "cannot be listed" and
runs the real program at once; otherwise `core.exec_guard` judges the real argument list with the
functions that exist (`_segment_remote_effect`, `_segment_reserved`). Two facts about real
arguments: they are already expanded, so a `$` or a backtick in one is plain text (`_hidden` must
not see it: a GraphQL query has `$owner`), and a push whose resolved push URL is a local path or
`file://` changes no remote, so it is not listed (test suites push to temporary bare repositories).
A git alias is what it expands to, as `_discard_calls` already does.

**B. One way to ask.** For a listed action with no approval the wrapper writes a record (id, effect,
program and arguments, directory, time) in the shim directory and exits 1 with: "Not run: it <what
it does>, which the person approves first. Ask them with `"$SWARM_BACKEND_BIN" py -m core.exec_guard
ask <id>`, then run your command again." `dangerous_command_gate` recognises exactly that command,
loads the record and shows the card, built from the real arguments and directory. The gate does not
look for `git`, code host or publishing commands in the text at all, so there is nothing to parse
and nothing to match. It costs one more step on an action that came up once in eleven days.

**C. An approval names what was approved.** Approve writes the program, its exact arguments, the
directory and an expiry (30 minutes) to the approvals file the `rm` wrapper reads today
(`approve_deletes`); for publishing, the program alone, so a script with several uploads finishes.
No session id is compared: a prewarmed session has none in its environment.

**D. What no wrapper can see stays in the gate, in its plain form.** The system patterns (`kill -9`,
`chmod 777`, `chown -R … /`, `mkfs`, `dd if=`, a download piped to a shell, a write to a device or
`/etc`), moving a Brain, a Pipeline v1 authorization, the person's own patterns, and the rule
against sending keys and clicks to the Mac's apps. One small reader: split at `;`, `&&`, `||`, `|`,
`&` and newlines outside quotes, skip heredoc bodies, shell keywords, `(` and leading `NAME=value`,
drop a launcher with the existing `command_tokens` (`timeout 5 kill -9 3`), first word = the program
by its file name. `sh -c "$(curl …)"` is kept as one literal pattern: it is how installers are
written.

**E. Nobody to ask.** The environment says so, and which actions are reserved (`push`, `open_pr`,
`publish_release`): for a dispatched task it is set in `prompt_builder.build_options` from
`current_pin(session_context)` (a broken pin reserves everything); for `hive_exec` right after
`agent_env`; for a background job (`jobs/executor`), which has the wrappers but no gate, with
nothing reserved. The wrapper then refuses with "nobody is asked here: do it another way, or say in
your result why it could not be done" and writes no record. The credential the session holds stays
the real control. `hive_exec` judges the script of `sh -c` / `bash -c` as the command (no shell
reads its arguments, so that is how a pipe is written there).

## 3. What is deleted

Everything that reads a command it cannot see: `_read_command` and `_Read` with name following and
nested lines, the asked-list readers of text (`_remote_effects`, `_publish_parts`,
`_is_reserved_action` on text, the `_*_FALLBACK_RE` guesses), `_stdin_shells`,
`_script_candidates`, `_shim_bypassed`, `_rm_fallback_reason`, the discard fallback in
`_local_verdict` (`_discard_dirs`, `_preserve_repo` and what only they use; the daemon route the
`git` wrapper asks keeps its own check of other sessions' work), `_judge_with_bodies`,
`_executed_bodies`, `_python_runs` and the `_py_*` readers, `_inner_shell_scripts`,
`_nested_command_lines`, the readers of nested commands for keys and clicks, the parts of
`core/command_wrappers.py` no other module needs, and the tests of all these.

**Kept:** `_store_file_plan` and `_known_vars` (saving a Brain file before Bash overwrites it: no
wrapper sees `cp`, `mv` or `>`). Its nested part goes: a store write inside `bash -c` is no longer
saved first; the hourly snapshot has it.

The other Bash gates (run amend, active-run commit, ship, background) use the plain reader of D.
`background_command_guard` counts a `wait` or `kill` only after the last `&` (`pkill -f srv; ./srv &`
is the ordinary restart that leaves a server behind).
A gate that turns out to need more is listed in the result with the reason, not kept silently.

## 4. Invariants (the final test set)

1. For each listed action of A, written plainly, through a variable, in `bash -c`, a script file,
   `timeout`, `xargs` and a git alias: the real program does not run, `ask <id>` shows a card with
   the real arguments and directory, and after an approval the same command runs, once per approved
   arguments (another directory or other arguments are refused again).
2. For each item of D, its plain form, in a loop, an `if`, a `( … )` and behind `timeout`, is asked
   before it runs.
3. In a dispatched task, in `hive_exec` and in a background job: refused, no card, no record. A push
   to a local bare repository runs everywhere.
4. A call that is not listed costs one short `sh` start and no Python (`gh pr list`, `git status`,
   `npm test`, `cargo build`): measured before and after.
5. Product scripts that push or publish (`prod.sh`, `scripts/media-tools/release_ffmpeg.py`,
   `hive/agentcore/build_image.sh`; look for more) end with an error when their publish step is
   refused, never "finished", and work after the approval. `prod.sh` turns it into a warning today.
6. `git` run by a git hook, and a wrapper first on another install's PATH, still reach the real
   program.
7. A command that only contains a rule's name, a quoted dangerous command, or a heredoc that
   mentions one, runs; `gh api graphql` with `$variables` in a read-only query runs.
8. `core/security_hooks.py`, `core/command_wrappers.py`, `core/exec_shims.py` and
   `core/exec_guard.py` together shrink by at least 2,000 lines.

## 5. Accepted

A program called by its full path, with `env -i`, or by a library instead of a program is not seen.
A script that ran half before its publish step was refused runs again after the approval, as after
any failed step.

## 6. Also in this change

- `git rebase --abort` and resolving a conflict in a dispatched task's own checkout were refused
  while its pipeline run was open, so a task that brings its work onto the newest main got stuck.
  Finishing or aborting an operation in progress there is allowed.
- `AGENTS.md` § Security Architecture, `backend/context/SELF.md` § My Gates and the docstrings say
  what is true after the change, in fewer words.
