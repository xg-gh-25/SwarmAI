# Computer use

Operate the apps on the person's Mac through the `swarm_computer` tools. The tools carry
the safety rules in code, so they hold whatever this text says:

- apps that are never operated (terminals, editors and IDEs with a built-in terminal,
  script runners, Finder, System Settings, the keychain, password managers, SwarmAI itself)
  are refused by bundle id;
- the first input of a task borrows the foreground: SwarmAI notes which app was in front,
  brings the target app forward and shows the person a bar with a Stop button; `stop()`,
  the end of the turn, an error or the person's Stop gives the foreground back;
- before every key or click, the app in front is checked; if it is not the target,
  nothing is sent;
- an element that sends, deletes, pays or signs in, has no name (an icon-only button may
  be Send), or has a name in a writing system SwarmAI knows no words in, is refused by
  `act`: use `act_confirmed`, which the person approves on a card naming the app, the
  element as observed and your `why`; the call then runs only on that element (observe
  again in between and it is refused);
- `press` takes only chords that move the focus or edit (tab, arrows, escape, cmd+a/c/x/v/z,
  cmd+n/t/f/s …): Return, Space, Delete and app shortcuts that send are refused; text typed
  as keystrokes may not hold a line break.

## When to use

| The task | Use |
|---|---|
| a Mac app on this machine (Notes, Mail, Calendar, Slack's or Teams' desktop app…) | **this skill** (`swarm_computer`) |
| a one-off screenshot of an app window | `observe(app)` alone |
| a web page | `s_browser-agent` (logged-in mode for the person's own Chrome) |
| files, data, anything a tool or script reaches directly | the tool or script: never drive a UI for it |

**This machine only.** A Hive has none of the person's apps and does not offer these
tools: never send a computer-use task to a Hive or to Elastic Workers. The tools also
exist only in the person's own desktop sessions on macOS, after the person turned on
**Computer use** in Capabilities (which installs a pinned peekaboo and opens the Screen
Recording and Accessibility settings to grant). If the tools are missing, say which of
those is not the case; do not reach for peekaboo, or System Events keystrokes, in Bash
(refused there; peekaboo may only read: `see`, `image`, `list`, `permissions`, `capture`).

## How: a fast sub-agent, observe → act → observe, with a step budget

Run the loop in a sub-agent on a fast model, so the main conversation keeps its context
and the screen work is quick. Give it the app, the goal, the exact text to write (already
composed: the main session has the memory and context, the sub-agent does not) and a
step budget, for example:

> Using the swarm_computer tools only, in the app "Notes": create a new note whose body is
> exactly the text below. Budget: 12 tool calls. Loop: observe → one act/type/press →
> observe to read back the effect. Stop at the budget and say where you are stuck. Call
> stop() when done or abandoned. Never use act_confirmed unless the goal says to send,
> or a step the goal needs was refused because SwarmAI cannot read the element's name.
> Text: …

The loop, inside the sub-agent:

1. `observe(app)` — screenshot plus a numbered element table (role, name, `settable`,
   `actionable`). Element numbers are valid only for that observe.
2. One action:
   - `act(app, element, "press")` for buttons and menu items (an accessibility press, no
     simulated input); `"focus"` clicks into an element; `"set_value"` with `value` sets
     a field;
   - `type(app, element, text)` writes text into a field: it sets the value when the field
     takes one (replacing what it holds), otherwise focuses it and types;
   - `press(app, keys)` for moving and editing chords such as `tab` or `cmd+n`; for
     anything else act on the app's button or menu item.
3. `observe(app)` again and check the effect before the next step. Never assume an action
   worked.
4. At the budget, or when the same step fails twice, stop and report what is on the
   screen and what is blocking. Then `stop()`.

A refusal is information, not an obstacle to work around: "is in front, not X" means the
person or another app took the foreground (observe again, or stop); "may send, delete,
pay or sign in" means the step needs `act_confirmed` and a `why` the person will read;
"cannot read the name" means the same, and there `why` says what you take the element to be;
"refused: the person stopped computer use" means stop and say where you stopped.

## Sending, deleting, paying, signing in

Only when the person's request asks for it (an element whose name SwarmAI cannot read: when
the task needs that step). Use `act_confirmed(app, element, action, why)` on the element
that does it; `why` is one plain sentence the person reads on the approval card ("Sends the
reply to Daniel you asked for"). A denied card means the step is not done: say so, do not
look for another way.

## Report

Say what was done in which app, what was read back to confirm it, and that the
foreground was given back (or why not).
