# Feature Map — instructions

A Feature Map is what a product does for its users, written so a program can prove each
feature still works. You write the knowledge (`features.yaml`) and the walks (standard
Playwright specs); the product replays them in a sandbox it builds, with no model, and
records every result itself. Use it to check your own user-visible change, to reproduce a
report, and in a pipeline run's TEST.

## Where the files are

Run `"$SWARM_BACKEND_BIN" py -m scripts.feature_map where` in the checkout. It prints the
feature folder and records its place on the Brain's binding the first time: the repo's
`.swarmai/features/` for a working checkout (commit the files with the change, like
tests), the Brain's `.artifacts/feature-map/<repo>/` for a managed mirror or when the
person asks to keep it out of the repo (`--keep-out-of-repo`).

```
features.yaml          # the feature knowledge
targets/<id>.yaml      # how to start each runnable part of the product
specs/*.spec.ts        # Playwright tests, one file per feature
fixtures/              # stub bodies and start-state data
```

## What a feature is

Something a user does and can see the result of, reached from a start state, small enough
that one walk shows it works. Write the product's main paths first (a handful per target,
never every button). Each entry:

```yaml
schema: 1
features:
  - id: settings-view-k3f9        # slug + 4 random characters, assigned once, never renamed
    title: Settings opens from the left nav
    reach: Click Settings in the left nav       # how a user gets there, in words
    expect: The settings open inside the window
    target: web
    spec: specs/settings-view-k3f9.spec.ts
  - id: api-health-7q2m
    title: The API answers health checks
    target: api
    run: [curl, -sf, "http://127.0.0.1:{port.api}/health"]   # a command walk: exit 0 = pass
```

## Targets

```yaml
id: web
kind: web                         # web (Playwright specs) | command (command walks only)
root: desktop/                    # a change under here reaches this target
paths: [shared/ui/]               # more paths that reach it (optional)
needs: [api]                      # targets started first (optional)
prepare: [[npm, ci], [npm, run, build]]          # run to completion, in a copy of the checkout
services:
  - {id: ui, argv: [npx, vite, preview, --port, "{port.ui}", --strictPort], ready: "http://127.0.0.1:{port.ui}/"}
base_url: "http://127.0.0.1:{port.ui}/"
env: {VITE_API_URL: "http://127.0.0.1:{port.api}"}
start_states:
  home: {setup: [[curl, -sf, -X, PUT, "http://127.0.0.1:{port.api}/api/system/onboarding-complete"]]}
```

A SwarmAI backend refuses a write that carries no caller credential; the replay sandbox
supplies one, so a setup line or spec needs no header: a `curl` setup line to the
sandbox's own `{port.<service>}` on 127.0.0.1, localhost or [::1] gets it from a header
file (not with `-L`, a proxy or an option the sandbox does not know, and never for
another host), and the browser and the request fixture get it, by the same rule, from the
sandbox's proxy they reach loopback through (only on requests to the sandbox's own
services over http, judged again after every redirect; an https service gets no key from the
browser or the request fixture, only from a curl line, which adds the header itself). The Playwright process has no key
in its environment; the key is still no secret from code in the sandbox, and it opens only
the throwaway replay backend.

### Which changes replay which walks: `ignore` and `owns` (schema 2)

By default a change under a target's `root` or `paths` replays every feature of the
target. Two optional declarations narrow that; both need `schema: 2` in `features.yaml`.

```yaml
# targets/web.yaml
ignore: ["desktop/**/__tests__/**", "desktop/**/*.test.ts"]   # globs, repo-relative
# features.yaml
  - id: settings-view-k3f9
    owns: [desktop/src/pages/pipeline/]     # repo-relative prefixes
```

- **`ignore`** names files the target does not build or serve: this repo's test files
  and test folders, and docs the app never reads. Never a pattern that can match shipped
  code or product text (a `**/*.md` in a repo that ships Markdown as content). A matched
  path is not a change to the target and is listed as ignored in every answer. `**` is
  any number of folders (at least one at the end: `app/tests/**` is what is inside
  `app/tests`), `*` stays inside one name; a pattern with neither is a prefix.
- **`owns`** names what is this feature's alone: its page, its route, its handler. Never
  shared code (the app shell, the API client, a component another feature also renders).
  A path some feature owns replays only its owners; a path no feature owns replays the
  target's core (below), or every feature of the target when it has none; a feature that
  owns nothing is always replayed. A prefix that no
  longer exists is listed as stale and treated as not declared, so moved code replays
  more, never less. `owns` is not part of a walk's identity: changing it keeps the walk's
  history.

Several features may own the same path (all of them are replayed). Code no walk
exercises can be owned by the walk that proves the part still starts: back-end code that
only runs at start-up by a health walk, a view no walk opens by the walk that loads the
UI. A change there then replays that one walk instead of all of them.

**The core.** Once a target has more than about ten features, give it a core: put `"**"`
(whatever no other feature owns) in the `owns` of the one quick walk that proves the product
still works: it starts and does its main action. A second walk there runs for every change to
a file nobody listed and says nothing of the page that change is about; give it the paths of
what it opens instead.
Without one, any file nobody listed replays everything, and in a large map most changes
touch such a file. With one, never list a file only to keep it from replaying everything.
Then replay all of them once before a release (`replay` with no feature named), not for a
change.

The risk you accept: a feature that depends on a file another feature owns, or on an
unowned one, may not be replayed when only that file changes; the replay before a release
finds it. When in doubt, leave a path unowned.

After a `git commit` outside a pipeline run, a line in your context names the features
the session's commits reached since the last replay in that repo, with the command to
replay them: run it once before you report the work done.

Every command is an argv list, never a shell string. Placeholders: `{port.<service>}`,
`{sandbox}`, `{checkout}`, `{state_dir}` (the current start state's own folder,
`<sandbox>/state/<state>`; it expands in service argv, `env`, `ready` URLs and setup),
`{runtime}` (the pinned Node, Playwright and Chromium the walks run on, for an app that drives a
browser itself and cannot download one in a replay; empty where no spec runs).

### Start states

Each start state starts from fresh services: before it, the product stops every running
service, gives the state an empty `{state_dir}`, starts the target and the targets it
needs again (on the same ports), and then runs the state's `setup`. Keep the app's data
under `{state_dir}` (`env: {DATA_DIR: "{state_dir}/data"}`), so no state sees what
another state's setup changed; what the app keeps elsewhere (the sandbox `HOME`, the
checkout copy) is shared by the states. `prepare` runs once per target. A state's setup waits
for what it needs by asking the app, never by a fixed time. Command walks run in `default`.

**Walks run in groups at once** when the target marks a service `shared: true`: one that
keeps no state and is ready without the others (a server of built files), started once for all
of them. The groups take the
start states between them, and a long state in several parts, whole specs. Each group gets every other
service on its own ports, with its own `{state_dir}` and `HOME`, so a walk still has the app
to itself. Before you mark one: every service that keeps data keeps it under `{state_dir}` or
`HOME` (a fixture says so with `to: "{state_dir}/…"`), never at a fixed place in the checkout, `{sandbox}` or the
temp folder; what `prepare` makes for them
is in the checkout, since a later group's `HOME` starts empty. A page may be built with the
ports in it: the browser's requests to them reach its own group's services. Without the mark
the states run in turn (`default` first, then by name) and their walks one after another.

## Writing a spec

```ts
import { test, expect } from '@playwright/test';

test('from home', { tag: '@start:home' }, async ({ page }) => {
  await page.goto('/');
  await page.getByTestId('nav-settings').click();
  const settings = page.getByRole('region', { name: 'Settings' });
  await expect(settings).toBeVisible();
  await expect(settings).toBeInViewport({ ratio: 1 });
});
```

- **Start state**: the tag `@start:<name>` (none = `default`); the walk starts from that
  state's fresh services (see Start states above), never from what an earlier state left.
- **Stable handles**: `getByRole` + name where the label is product copy, `getByTestId`
  where it is not. Never a CSS path or an index.
- **In-viewport rule**: every walk that opens a dialog, popover or menu asserts
  `toBeInViewport({ ratio: 1 })` on it. There are two windows, `regular` 1440×900 and
  `compact` 1024×640. For a change a walk runs in `regular`; one tagged `@small` runs in
  `compact` too. `verify` and the replay before a release run every walk in both, so
  something that only fits a large window is found there.
- **No fixed sleeps**: wait on elements (`expect(...).toBeVisible()`), never
  `waitForTimeout`.
- **No network**: a page reaches only the sandbox (loopback). A response the page needs
  from elsewhere is a stub you write: `page.route('**/api/x', r => r.fulfill({ path: 'fixtures/x.json' }))`.
  Never capture a stub from a live call.
- Relative URLs only (`page.goto('/')`); the product sets `baseURL`.

### The smallest walk: once, the main way

- **A walk goes the feature's main way once.** No loop over theme, zoom, language or window
  in a walk, and no second test that is the first in another theme.
- **A variation is checked where a change can break it, once, on the smallest thing that
  shows it**: a unit test for a computed place or size (a popover's position at 120 %, a
  colour picked by theme); one extra test in the walk only for the one case that broke
  before, with a line saying what broke. Never two variations crossed (dark × 120 % × small).
- **`@small` only where the window's size is the question** (the page fits its window; a menu
  that once left it), on the test, with one line why above it:
  `test('…', { tag: ['@start:home', '@small'] }, …)`. Few walks have it: a walk that merely
  opens a page does not. A walk that failed in the small window for a real reason gets it.
- **A walk that looks at many pages is split by page**, each part owning its page's folder and
  sharing one helper: else a change to one page looks at all of them. What all pages stand on
  belongs to the core and to the one part most likely to show a fault there.

## Checking

```
"$SWARM_BACKEND_BIN" py -m scripts.feature_map verify <feature>      # before committing a new or edited walk
"$SWARM_BACKEND_BIN" py -m scripts.feature_map affected              # which features your change reaches
"$SWARM_BACKEND_BIN" py -m scripts.feature_map replay --affected     # replay them: the one check of a change's pages
"$SWARM_BACKEND_BIN" py -m scripts.feature_map replay                # every feature, both windows: once, before a release
"$SWARM_BACKEND_BIN" py -m scripts.feature_map status [<feature>]    # last result, at which commit, commits since
```

Exit codes: 0 all passed; 1 a walk failed; 3 none failed but one was flaky (failed, then
passed on the retry — reported as flaky, never as a pass); 2 nothing could be judged (a
bad file, the runtime unavailable, the target could not start): the reason is in the
output; it is not a failure of the product.

**How much to replay for a change:** what `replay --affected` picks, once, after the last
edit. Not every feature, not `verify` for walks the change did not edit, and no walk by hand
in further windows, themes or zooms; each further variation needs the question it answers.
A walk that passed on a commit of the change is not replayed after newer upstream commits came
in, while the change is still the same change (`carried` names that commit).
`windows` in the output says what ran where. `open_failures` names walks whose last result in
the small window failed and that were not run there now: `verify` those.

Commit a new or edited walk only after `verify` is green. The first replay installs the
pinned runtime (Node, Playwright, Chromium) into the app data folder; that takes a few
minutes once.

In a pipeline run, TEST's `next` names the command: run it in the run's worktree with
`--run <run id>`. The run's TEST check reads what that command recorded, not your report
row: a failed reached walk keeps TEST red (unless it also fails at the run's base, which
the command checks itself); a reached feature not replayed on the final tree keeps TEST
red too, so replay again after the last edit. A walk that could not run for an
environment reason (`not_run` with its reason) is listed, never blocking. The REPORT and
the run card show the results, the screenshots, and every expected result the run changed.

## When a walk fails

First decide whether the product is broken or the walk is outdated, and say which.

- The change meant it (a label renamed on purpose): update the walk in the same commit;
  the changed expectation is listed in the REPORT for the person.
- The product is broken: fix the product, replay, report.
- Most walks fail at their first step: the target did not come up (look at the not_run
  reason and the service log), not N regressions.
- A walk that passes on one machine and fails on another depends on that machine (a tool
  the app detects, the person's files): take the app's own way to the state the walk checks
  (a switch, a setup step), so it gives the same result everywhere.

Never edit an expectation just to make a walk pass. Flaky walks are quarantined after 3
flakes in their last 10 results and come back after 5 passes in a row (a quarantined walk
is still replayed, never blocks): fix the walk (a missing wait), do not retry it green.

## What the sandbox does and does not contain

It keeps your credentials (environment, HOME, AWS files) and the person's working tree
away from the replayed app, and keeps the browser off the network. It does not contain the
app's own server-side network calls or the repo's own files (a repo-local `.env` is part of
the copy): replaying is as trusted as running the repo's tests. Replay runs only when you or
the person ask for it.

On a machine with an instance metadata service (a Hive, any cloud machine) the service
would hand the instance's credentials to the replayed app, so the replay runs in a private
network, process and file view made by bubblewrap (an Elastic Workers microVM, the Hive
container on an SSH machine), or as a separate replay user the host's firewall keeps off the
service (an EC2 Hive, one replay at a time). In the private view only the target's `prepare`
steps can download, from public addresses; its services and walks have no network but their own
loopback, so everything a target needs from the internet belongs in `prepare`. Where neither
boundary can be used (a Hive image from before bubblewrap was in it, a container whose settings
refuse namespaces), the walks are `not_run: runtime unavailable` with the reason, never run
without one, and nothing is downloaded for them. Report them as not run there, never as passed.

Not covered by a walk: native windows, menus and dialogs of desktop apps, mobile apps,
colour and contrast, timing races, live third-party services.
